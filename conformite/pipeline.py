"""Le pipeline d'analyse, étape par étape.

    1. Dépôt          → services.ajouter_document (avant l'analyse)
    2. Ingestion      → ingestion.lire_document (au dépôt) ; ici : reconstruction des segments
    3. Pseudonymisation (seulement si un modèle externe est utilisé)
    4. Extraction de la fiche consolidée + indicateurs
    5. Sélection des contrôles applicables, puis évaluation (règles, heuristiques ou LLM)
    6. Garde-fous (et double lecture des écarts critiques en mode LLM)
    7. Revue humaine  → services.decider (après l'analyse)
    8. Rapport        → rapport.py

Chaque étape écrit dans le journal d'audit chaîné.
"""

from __future__ import annotations

import time
from collections import Counter
from datetime import datetime, timezone

from .config import parametres
from .controles.contexte import Contexte
from .controles.evaluation import contre_lecture, evaluer
from .controles.selection import selectionner
from .db import nouvelle_session
from .extraction import calculer_indicateurs, evaluer_pertinence, extraire_avec_llm, extraire_heuristique
from .garde_fous import verifier
from .ingestion import ChampFormulaire
from .journal import journaliser
from .llm import ErreurLLM, FournisseurLLM, creer_client
from .modeles import Analyse, Constat, Dossier
from .pseudonymisation import Pseudonymiseur, SansPseudonymisation
from .referentiel import charger_grille, charger_loi
from .schemas import ResultatGardeFou
from .score import calculer
from .texte import SegmentVue

ORDRE_TYPES = {"registre": 0, "formulaire": 1, "politique": 2, "annexes": 3}


def construire_contexte(dossier: Dossier) -> Contexte:
    segments: list[SegmentVue] = []
    champs: list[ChampFormulaire] = []
    for doc in sorted(dossier.documents, key=lambda d: (ORDRE_TYPES.get(d.type, 9), d.id)):
        for seg in doc.segments:
            segments.append(
                SegmentVue(
                    ancre=seg.ancre, document_type=doc.type, texte=seg.texte, page=seg.page,
                    ordre=seg.ordre, genre=seg.genre, document_id=doc.id,
                )
            )
        if doc.type == "formulaire":
            champs += [ChampFormulaire(**c) for c in (doc.meta or {}).get("champs", [])]
    return Contexte(segments=segments, champs=champs)


def executer_analyse(
    analyse_id: int, fournisseur: FournisseurLLM | None = None, session_factory=nouvelle_session, forcer: bool = False
) -> None:
    """forcer : auditer le dossier même s'il ne semble pas décrire un traitement de données personnelles."""
    p = parametres()
    grille, loi = charger_grille(), charger_loi()
    s = session_factory()
    debut = time.perf_counter()
    analyse = s.get(Analyse, analyse_id)
    dossier = analyse.dossier

    def etape(nom: str, pourcentage: int) -> None:
        analyse.etape, analyse.progression = nom, pourcentage
        s.commit()

    def journal(type_: str, contenu: dict) -> None:
        journaliser(s, dossier.id, type_, contenu, analyse.id)

    try:
        analyse.statut = "en_cours"
        etape("Préparation", 5)
        journal("analyse_demarree", {
            "version_grille": analyse.version_grille,
            "version_prompts": analyse.version_prompts,
            "fournisseur": analyse.fournisseur,
            "modele": analyse.modele,
            "documents": [{"nom": d.nom_fichier, "type": d.type, "sha256": d.sha256} for d in dossier.documents],
        })
        ctx = construire_contexte(dossier)
        if not ctx.segments:
            raise ValueError("Aucun document lisible dans ce dossier.")

        # Pertinence : un dossier qui ne décrit aucun traitement de données personnelles n'est pas
        # audité (sinon il serait classé « non conforme » faute d'y trouver les informations attendues).
        pertinence = evaluer_pertinence(ctx)
        hors_champ = not pertinence["pertinent"] and not forcer
        journal("pertinence", {**pertinence, "forcee": forcer and not pertinence["pertinent"]})

        # 3. Pseudonymisation : seulement si un modèle reçoit le texte (jamais pour un dossier hors champ)
        client = creer_client(fournisseur, session_factory) if (fournisseur and not hors_champ) else None
        pseudo = Pseudonymiseur() if (client and p.pseudonymiser) else SansPseudonymisation()
        textes = None
        if client:
            etape("Pseudonymisation", 15)
            textes = {seg.ancre: pseudo.appliquer(seg.texte) for seg in ctx.segments}
            categories = Counter(j.strip("[]").rsplit("_", 1)[0] for j in pseudo.table)
            journal("pseudonymisation", {"jetons": len(pseudo.table), "par_categorie": dict(categories)})

        # 4. Extraction (repli sur l'heuristique si le modèle échoue)
        etape("Extraction de la fiche", 30)
        fiche, repli_extraction = None, None
        if client:
            try:
                fiche = extraire_avec_llm(client, grille, ctx, textes, pseudo.restaurer)
            except ErreurLLM as e:
                repli_extraction = str(e)
        if fiche is None:
            fiche = extraire_heuristique(ctx)
        ctx.fiche = fiche
        ctx.indicateurs = calculer_indicateurs(ctx)
        ctx.indicateurs["hors_champ"] = hors_champ
        if forcer and not pertinence["pertinent"]:
            ctx.indicateurs["hors_champ_force"] = True
        analyse.fiche = fiche.model_dump()
        analyse.indicateurs = ctx.indicateurs
        journal("extraction", {
            "moteur": "llm" if (client and not repli_extraction) else "heuristique",
            "champs_renseignes": [k for k in fiche.champs if fiche.renseigne(k)],
            "contradictions": fiche.contradictions,
            "indicateurs": ctx.indicateurs,
            **({"repli": repli_extraction} if repli_extraction else {}),
        })

        # 5. Sélection puis évaluation
        etape("Sélection des contrôles", 40)
        applicables, ecartes = selectionner(grille, ctx.indicateurs)
        journal("selection", {"applicables": [c.id for c in applicables], "non_applicables": ecartes})

        nb_categories = max(1, len({c.categorie for c in applicables}))
        faites = {"n": 0}

        def progression(message: str) -> None:
            faites["n"] += 1
            etape(message, 40 + int(40 * faites["n"] / nb_categories))

        resultats = evaluer(applicables, ctx, grille, loi, client, textes, pseudo.restaurer, progression, pseudo.appliquer)

        # 6. Garde-fous
        etape("Garde-fous", 85)
        resume = []
        for r in resultats:
            v = verifier(r.constat, r.controle, ctx, loi, p.seuil_extrait, p.seuil_confiance)
            if client and p.double_lecture and r.source == "llm" and r.controle.gravite == "critique" and v.constat.verdict == "ecart":
                try:
                    accord, justification = contre_lecture(client, r.controle, loi, v.constat, ctx, textes, pseudo.appliquer)
                except ErreurLLM as e:  # écart critique non contre-lu : l'humain tranche
                    accord, justification = False, f"Contre-lecture impossible ({e}) : décision réservée à l'humain."
                v.garde_fous.append(ResultatGardeFou(nom="double_lecture", ok=accord, detail=pseudo.restaurer(justification)[:600]))
                if not accord:
                    v.constat.verdict = "a_verifier_humain"
                    v.priorite = 1
            c = v.constat
            s.add(Constat(
                analyse_id=analyse.id, controle_id=r.controle.id, categorie=r.controle.categorie, source=r.source,
                verdict=c.verdict, gravite=r.controle.gravite, constat=c.constat,
                document_type=c.extrait_document.document, passage=c.extrait_document.passage,
                ancre=c.extrait_document.localisation, articles=c.articles_cites,
                references_bonnes_pratiques=c.references_bonnes_pratiques, correction=c.correction_proposee,
                confiance=c.confiance, citation_verifiee=v.citation_verifiee,
                garde_fous=[g.model_dump() for g in v.garde_fous], priorite=v.priorite,
            ))
            resume.append({
                "controle": r.controle.id, "source": r.source, "verdict": c.verdict, "ancre": c.extrait_document.localisation,
                "garde_fous_echoues": [g.nom for g in v.garde_fous if not g.ok],
            })
        for identifiant, raison in ecartes.items():
            ctl = grille.controle(identifiant)
            s.add(Constat(
                analyse_id=analyse.id, controle_id=ctl.id, categorie=ctl.categorie, source="systeme",
                verdict="non_applicable", gravite=ctl.gravite, constat=raison, articles=[], references_bonnes_pratiques=[],
                confiance=1.0, priorite=9, garde_fous=[],
            ))
        s.commit()
        journal("constats_proposes", {"constats": resume})
        if client:
            for appel in client.appels:
                trace = {
                    "fournisseur": appel.fournisseur, "modele": appel.modele, "outil": appel.nom_outil,
                    "empreinte_prompt": appel.empreinte_prompt, "parametres": appel.parametres,
                    "depuis_cache": appel.depuis_cache, "duree_s": round(appel.duree_secondes, 2),
                }
                if appel.erreur:
                    journal("appel_llm_echec", {**trace, "erreur": appel.erreur})
                else:
                    journal("appel_llm", {**trace, "reponse_brute": appel.reponse})

        # Score
        s.refresh(analyse)
        score = calculer(grille, analyse.constats, hors_champ=hors_champ)
        analyse.score, analyse.classement = score.valeur, score.classement
        analyse.duree_secondes = round(time.perf_counter() - debut, 2)
        analyse.statut, analyse.etape, analyse.progression = "terminee", "Terminée", 100
        analyse.termine_le = datetime.now(timezone.utc)
        s.commit()
        fin = {
            "score": score.valeur, "classement": score.classement, "ecarts_critiques": score.ecarts_critiques,
            "a_verifier_humain": score.en_attente_humain, "duree_s": analyse.duree_secondes,
        }
        if client:  # mode dégradé : contrôles que le modèle devait évaluer et que les règles ont repris
            fin["replis_regles"] = sum(1 for r in resultats if r.source == "heuristique")
            fin["modele_indisponible"] = client.indisponible
        journal("analyse_terminee", fin)
    except Exception as erreur:  # l'analyse échoue proprement et l'erreur est tracée
        s.rollback()
        analyse = s.get(Analyse, analyse_id)
        analyse.statut, analyse.erreur, analyse.etape = "erreur", f"{type(erreur).__name__} : {erreur}", "Erreur"
        s.commit()
        journaliser(s, analyse.dossier_id, "analyse_erreur", {"erreur": analyse.erreur}, analyse.id)
    finally:
        s.close()
