"""Étape 4 : extraction de la fiche consolidée du traitement.

Deux moteurs :
- extraction heuristique (toujours exécutée) : recherche de rubriques et de mots-clés ;
- extraction par le modèle de langage (si configuré) : plus fine, elle remplace
  la valeur heuristique quand elle en trouve une, sinon la valeur heuristique est gardée.

Les indicateurs (mineurs, transfert, profilage…) décident quels contrôles s'appliquent.
"""

from __future__ import annotations

import re
from typing import Any

from .controles import motifs as M
from .controles.contexte import Contexte
from .llm import ClientLLM
from .llm.prompts import formater_segments, prompt_extraction, schema_extraction
from .referentiel import Grille
from .schemas import FicheTraitement, ValeurExtraite
from .texte import Correspondance, SegmentVue, chercher, contient, normaliser

MAX_VALEURS = 6
DOCS_DESCRIPTIFS = ["registre", "politique", "annexes"]


def _depuis_correspondances(corrs: list[Correspondance]) -> ValeurExtraite:
    phrases, ancres = [], []
    for c in corrs:
        if c.phrase and c.phrase not in phrases:
            phrases.append(c.phrase)
            ancres.append(c.segment.ancre)
        if len(phrases) >= MAX_VALEURS:
            break
    return ValeurExtraite(valeur=phrases or None, ancres=ancres)


def _depuis_segments(segs: list[SegmentVue]) -> ValeurExtraite:
    vus, valeurs, ancres = set(), [], []
    for s in segs:
        if s.ancre in vus:
            continue
        vus.add(s.ancre)
        valeurs.append(s.texte)
        ancres.append(s.ancre)
        if len(valeurs) >= MAX_VALEURS:
            break
    return ValeurExtraite(valeur=valeurs or None, ancres=ancres)


def _fusion(*valeurs: ValeurExtraite) -> ValeurExtraite:
    resultat = ValeurExtraite(valeur=[], ancres=[])
    for v in valeurs:
        if not v.valeur:
            continue
        items = v.valeur if isinstance(v.valeur, list) else [str(v.valeur)]
        for item, ancre in zip(items, v.ancres + [""] * len(items)):
            if item not in resultat.valeur:
                resultat.valeur.append(item)
                if ancre:
                    resultat.ancres.append(ancre)
    if not resultat.valeur:
        resultat.valeur = None
    return resultat


def sensibles_detectees(ctx: Contexte) -> dict[str, Correspondance | None]:
    """Données sensibles collectées : on regarde les champs du formulaire et les
    rubriques « données » du registre, pas le texte libre de la politique
    (« nous ne collectons pas de données de santé » ne doit pas déclencher d'alerte)."""
    trouvees: dict[str, Correspondance | None] = {}
    for categorie, motif in M.SENSIBLES.items():
        champs = ctx.champs_correspondants(motif)
        if champs:
            trouvees[categorie] = ctx.segment_du_champ(champs[0])
            continue
        section = ctx.section([r"donnees", r"categories de donnees", r"informations collectees"], ["registre", "formulaire"])
        corr = chercher(section, motif)
        if corr:
            trouvees[categorie] = corr[0]
    return trouvees


def services_etrangers(ctx: Contexte) -> dict[str, Correspondance]:
    trouves = {}
    for nom, motif in M.SERVICES_ETRANGERS.items():
        c = ctx.premier(motif)
        if c:
            trouves[nom] = c
    return trouves


def droits_mentionnes(ctx: Contexte) -> dict[str, Correspondance | None]:
    return {droit: ctx.premier(motif, ["politique", "formulaire"]) for droit, motif in M.DROITS.items()}


def extraire_heuristique(ctx: Contexte) -> FicheTraitement:
    champs: dict[str, ValeurExtraite] = {}
    champs["responsable"] = _fusion(
        _depuis_segments(ctx.section(M.TITRE_RESPONSABLE)), _depuis_correspondances(ctx.chercher(M.TITRE_RESPONSABLE))
    )
    champs["sous_traitants"] = _depuis_correspondances(ctx.chercher(M.SOUS_TRAITANT))
    champs["responsables_conjoints"] = _depuis_correspondances(ctx.chercher(M.CONJOINT))
    champs["finalites"] = _fusion(
        _depuis_segments(ctx.section(M.TITRE_FINALITE, DOCS_DESCRIPTIFS)),
        _depuis_correspondances(ctx.chercher(M.FINALITE_PHRASE, DOCS_DESCRIPTIFS)),
    )
    bases = M.BASE_CONSENTEMENT + M.BASE_INTERET_LEGITIME + M.BASE_CONTRAT + M.BASE_OBLIGATION + M.BASE_INTERET_PUBLIC + M.BASE_SANTE
    champs["base_legale_par_finalite"] = _fusion(
        _depuis_segments(ctx.section(M.TITRE_BASE, DOCS_DESCRIPTIFS)),
        _depuis_correspondances(ctx.chercher(bases, DOCS_DESCRIPTIFS)),
    )
    champs["personnes_concernees"] = _depuis_segments(
        ctx.section([r"personnes concernees", r"categories de personnes"], DOCS_DESCRIPTIFS)
    )
    libelles = [c.libelle for c in ctx.champs if c.libelle and c.type not in ("checkbox", "radio")]
    champs["donnees_collectees"] = _fusion(
        ValeurExtraite(valeur=libelles or None, ancres=[]),
        _depuis_segments(ctx.section(M.TITRE_CATEGORIES + [r"categories de donnees"], DOCS_DESCRIPTIFS)),
    )
    sens = sensibles_detectees(ctx)
    champs["donnees_sensibles"] = ValeurExtraite(
        valeur=list(sens) or None, ancres=[c.segment.ancre for c in sens.values() if c]
    )
    cases = [s for s in ctx.segs(["formulaire"]) if s.texte.startswith("[Case")]
    champs["modalites_consentement"] = _fusion(
        _depuis_segments(cases), _depuis_correspondances(ctx.chercher(M.CONSENTEMENT_IMPLICITE + M.RETRAIT_CONSENTEMENT))
    )
    champs["destinataires"] = _depuis_segments(ctx.section(M.TITRE_DESTINATAIRES, DOCS_DESCRIPTIFS))
    etrangers = services_etrangers(ctx)
    champs["transferts_hors_cameroun"] = _fusion(
        _depuis_correspondances(ctx.chercher(M.TRANSFERT_DECLARE)), _depuis_correspondances(list(etrangers.values()))
    )
    champs["duree_conservation"] = _fusion(
        _depuis_segments(ctx.section(M.TITRE_DUREE, DOCS_DESCRIPTIFS)),
        _depuis_correspondances(ctx.chercher(M.DUREE_VAGUE, DOCS_DESCRIPTIFS)),
    )
    champs["numero_autorisation"] = _depuis_correspondances(
        ctx.chercher(M.AUTORISATION_NUMERO + M.AUTORISATION_EN_COURS + M.GARANTIES_APPROPRIEES, ["registre", "annexes"])
    )
    champs["mesures_securite"] = _depuis_correspondances(ctx.chercher(list(M.SECURITE.values())))
    droits = droits_mentionnes(ctx)
    champs["droits_mentionnes"] = ValeurExtraite(
        valeur=[d for d, c in droits.items() if c] or None, ancres=[c.segment.ancre for c in droits.values() if c]
    )
    champs["canal_exercice_droits"] = _depuis_correspondances(
        [c for c in ctx.chercher(M.CANAL_DROITS, ["politique", "formulaire"]) if "droit" in c.segment.norm or "contact" in c.segment.norm]
    )
    champs["profilage_decision_automatisee"] = _depuis_correspondances(ctx.chercher(M.PROFILAGE + M.DECISION_AUTO))
    champs["interconnexion"] = _depuis_correspondances(ctx.chercher(M.INTERCONNEXION))
    champs["procedure_violation"] = _depuis_correspondances(ctx.chercher(M.VIOLATION))
    champs["evaluation_risque_impact"] = _depuis_correspondances(ctx.chercher(M.ANALYSE_RISQUE, ["registre", "annexes"]))
    return FicheTraitement(champs=champs)


def evaluer_pertinence(ctx: Contexte) -> dict[str, Any]:
    """Les documents décrivent-ils un traitement de données personnelles ?

    Pertinent si au moins PERTINENCE_THEMES_MIN thèmes de la protection des données apparaissent,
    ou si un formulaire collecte une donnée personnelle. Sinon le dossier est « hors champ » :
    il n'est pas audité, car l'agent le classerait « non conforme » faute d'y trouver les
    informations attendues. L'humain peut forcer l'analyse.
    """
    themes = {}
    for theme, motif in M.PERTINENCE.items():
        c = ctx.premier(motif)
        if c:
            themes[theme] = c.segment.ancre
    champs = [
        c.libelle or c.nom for c in ctx.champs
        if re.search(M.CHAMP_DONNEE_PERSONNELLE, normaliser(f"{c.libelle} {c.nom}"))
    ]
    return {
        "pertinent": len(themes) >= M.PERTINENCE_THEMES_MIN or bool(champs),
        "themes": themes,  # thème -> ancre du premier passage qui l'évoque
        "champs_donnees_personnelles": champs[:10],
    }


def calculer_indicateurs(ctx: Contexte) -> dict[str, Any]:
    """Faits qui décident de l'application des contrôles (champ « condition » de la grille)."""
    sens = sensibles_detectees(ctx)
    etrangers = services_etrangers(ctx)
    textes_base = ctx.section(M.TITRE_BASE, DOCS_DESCRIPTIFS) + [
        c.segment for c in ctx.chercher(M.BASE_CONSENTEMENT + M.BASE_OBLIGATION + M.BASE_INTERET_PUBLIC + M.BASE_SANTE, DOCS_DESCRIPTIFS)
    ]
    texte_base = normaliser(" ".join(s.texte for s in textes_base))
    cases_consentement = [
        c for c in ctx.champs if c.type == "checkbox" and contient(c.libelle, [r"j'accepte", r"consen", r"autorise"])
    ]
    ind: dict[str, Any] = {
        "registre_fourni": ctx.a_document("registre"),
        "formulaire_fourni": ctx.a_document("formulaire"),
        "politique_fourni": ctx.a_document("politique"),
        "annexes_fournies": ctx.a_document("annexes"),
        "nb_documents": len(ctx.types_presents),
        "mineurs": ctx.present(M.MINEURS),
        "prospection": ctx.affirme(M.PROSPECTION, ["formulaire", "politique", "registre"]),
        "tiers_prospection": ctx.affirme(M.TIERS_PROSPECTION),
        "services_etrangers": sorted(etrangers),
        "transfert": bool(etrangers) or ctx.affirme(M.TRANSFERT_DECLARE),
        "profilage": ctx.affirme(M.PROFILAGE),
        "decision_auto": ctx.affirme(M.DECISION_AUTO),
        "sous_traitant": ctx.affirme(M.SOUS_TRAITANT) or bool(etrangers),
        "conjoint": ctx.affirme(M.CONJOINT),
        "interconnexion": ctx.affirme(M.INTERCONNEXION),
        "sensibles": sorted(sens),
        "bancaire": "transactions bancaires" in sens or ctx.present(M.BANCAIRE, ["registre", "formulaire"]),
        "consentement_base": "consentement" in texte_base or bool(cases_consentement),
        "exception_invoquee": any(re.search(m, texte_base) for m in M.BASE_OBLIGATION + M.BASE_INTERET_PUBLIC + M.BASE_SANTE),
        "duree_indiquee": ctx.present([M.DUREE_CHIFFREE] + M.DUREE_VAGUE, DOCS_DESCRIPTIFS),
        "duree_chiffree": any(
            re.search(M.DUREE_CHIFFREE, s.norm) and re.search(r"conserv|archiv|supprim|duree", s.norm)
            for s in ctx.segs(DOCS_DESCRIPTIFS)
        ),
        "archivage": ctx.affirme(M.ARCHIVAGE, DOCS_DESCRIPTIFS),
        "autorisation_fournie": ctx.present([r"autorisation"], ["annexes"]),
        "surveillance": ctx.affirme(M.SURVEILLANCE),
        "informatise": not ctx.present(M.PAPIER_SEUL),
    }
    ind["risque_eleve"] = bool(
        ind["sensibles"] or ind["mineurs"] or ind["profilage"] or ind["decision_auto"]
        or ind["surveillance"] or ind["interconnexion"] or ind["transfert"]
    )
    return ind


def extraire_avec_llm(
    client: ClientLLM,
    grille: Grille,
    ctx: Contexte,
    textes_pseudonymises: dict[str, str],
    restaurer,
) -> FicheTraitement:
    """Extraction par le modèle, complétée par l'heuristique pour les champs restés vides."""
    systeme, utilisateur = prompt_extraction(grille, formater_segments(ctx.segments, textes_pseudonymises))
    brut = client.generer_json(systeme, utilisateur, schema_extraction(grille), "fiche_traitement")
    ancres_valides = {s.ancre for s in ctx.segments}
    heuristique = extraire_heuristique(ctx)
    champs: dict[str, ValeurExtraite] = {}
    for nom in grille.schema_extraction["champs"]:
        v = (brut.get("champs") or {}).get(nom) or {}
        valeur = v.get("valeur")
        if isinstance(valeur, list):
            valeur = [restaurer(x) for x in valeur if x]
        elif isinstance(valeur, str):
            valeur = restaurer(valeur)
        ancres = [a.strip("[]") for a in v.get("ancres", []) if a.strip("[]") in ancres_valides]
        if valeur:
            champs[nom] = ValeurExtraite(valeur=valeur, ancres=ancres)
        else:
            champs[nom] = heuristique.champs.get(nom, ValeurExtraite())
    contradictions = [restaurer(c) for c in brut.get("contradictions", []) if c]
    return FicheTraitement(champs=champs, contradictions=contradictions)
