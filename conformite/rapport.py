"""Étape 8 : rapport de conformité (HTML, PDF, JSON).

Le rapport est construit à partir des décisions humaines :
- les écarts listés sont ceux que l'humain a validés ou modifiés ;
- tant que des constats attendent une décision, le rapport est marqué « BROUILLON »
  et ces constats apparaissent dans une section à part ;
- les contrôles impossibles à évaluer faute d'une pièce (registre, formulaire…) sont
  regroupés sous « Pièces à fournir », avec les points de score qu'ils retirent ;
- le rapport porte l'identifiant de l'analyse, l'empreinte de chaque document
  et l'empreinte de tête du journal : il est vérifiable.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy.orm import Session

from .journal import tete, verifier_chaine
from .modeles import Analyse
from .referentiel import charger_grille, charger_loi
from .score import LIBELLES_CLASSEMENT, gravite_effective, pieces_a_fournir, score_analyse, verdict_effectif
from .services import constats_a_revoir

GABARITS = Path(__file__).parent / "web" / "templates"
ORDRE_GRAVITE = {"critique": 0, "majeure": 1, "mineure": 2}
LONGUEUR_EXTRAIT_ARTICLE = 280


def _extrait_article(texte: str | None) -> str:
    """Version courte d'un article pour le rapport imprimé (le texte complet reste dans le JSON)."""
    if not texte:
        return ""
    texte = " ".join(texte.replace("\n- ", " ").replace("\n• ", " ").split())  # les puces finissent déjà par « ; »
    if len(texte) <= LONGUEUR_EXTRAIT_ARTICLE:
        return texte
    coupe = texte[:LONGUEUR_EXTRAIT_ARTICLE].rsplit(" ", 1)[0]
    return coupe.rstrip(" ;,:") + " […]"


def _env() -> Environment:
    return Environment(loader=FileSystemLoader(GABARITS), autoescape=select_autoescape(["html"]))


def donnees_rapport(s: Session, analyse: Analyse) -> dict:
    grille, loi = charger_grille(), charger_loi()
    dossier = analyse.dossier
    ecarts, attente, conformes, non_applicables, a_fournir = [], [], [], [], []
    pieces = pieces_a_fournir(grille, analyse)
    pieces_par_constat = {c.id: docs for c, docs in pieces.constats}
    for c in analyse.constats:
        ctl = grille.controle(c.controle_id)
        v = verdict_effectif(c.statut, c.verdict, c.verdict_final)
        g = gravite_effective(c.statut, c.gravite, c.gravite_finale)
        ligne = {
            "id": c.id, "controle_id": c.controle_id, "intitule": ctl.intitule, "categorie": grille.categories[c.categorie],
            "verdict": v, "gravite": g, "constat": c.constat, "passage": c.passage, "ancre": c.ancre,
            "document": c.document_type,
            "articles": [{"ref": r, "texte": loi.texte(r), "extrait": _extrait_article(loi.texte(r))} for r in c.articles],
            "references_bonnes_pratiques": c.references_bonnes_pratiques, "nature": ctl.nature,
            "correction": c.correction_finale if c.statut in ("valide", "modifie") else c.correction,
            "statut": c.statut, "sanctions": ctl.sanctions, "source": c.source,
            "decision": c.decisions[-1] if c.decisions else None,
        }
        if c.id in pieces_par_constat:
            ligne["pieces"] = pieces_par_constat[c.id]
            a_fournir.append(ligne)
        elif v == "non_applicable":
            non_applicables.append(ligne)
        elif c.statut == "en_attente" and v in ("ecart", "a_verifier_humain", "information_manquante"):
            attente.append(ligne)
        elif v in ("ecart", "information_manquante"):
            ecarts.append(ligne)
        else:
            conformes.append(ligne)
    tri = lambda l: (ORDRE_GRAVITE.get(l["gravite"], 9), l["controle_id"])
    ecarts.sort(key=tri)
    attente.sort(key=tri)
    a_fournir.sort(key=tri)
    score = score_analyse(grille, analyse)
    chaine = verifier_chaine(s, dossier.id)
    return {
        "dossier": dossier, "analyse": analyse, "grille_version": grille.version,
        "est_brouillon": analyse.statut_rapport != "valide" or bool(constats_a_revoir(analyse)),
        "nb_en_attente": len(constats_a_revoir(analyse)),
        "pieces": pieces, "a_fournir": a_fournir,
        "score": score, "classement": LIBELLES_CLASSEMENT.get(score.classement, score.classement),
        "ecarts": ecarts, "attente": attente, "conformes": conformes, "non_applicables": non_applicables,
        "documents": dossier.documents, "tete_journal": tete(s, dossier.id), "chaine": chaine,
        "genere_le": datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),
        "source_loi": loi.meta.get("titre"),
    }


def rapport_html(s: Session, analyse: Analyse) -> str:
    return _env().get_template("rapport.html").render(**donnees_rapport(s, analyse))


def rapport_pdf(s: Session, analyse: Analyse) -> bytes:
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as e:  # WeasyPrint et ses bibliothèques système (Pango) sont optionnels
        raise RuntimeError("Export PDF indisponible : installez WeasyPrint (voir README).") from e
    return HTML(string=rapport_html(s, analyse)).write_pdf()


def rapport_json(s: Session, analyse: Analyse) -> dict:
    d = donnees_rapport(s, analyse)
    nettoyer = lambda lignes: [{k: v for k, v in l.items() if k != "decision"} for l in lignes]
    return {
        "dossier": {"id": d["dossier"].id, "nom": d["dossier"].nom, "organisation": d["dossier"].organisation},
        "analyse": {
            "id": analyse.id, "version_grille": analyse.version_grille, "version_prompts": analyse.version_prompts,
            "fournisseur": analyse.fournisseur, "modele": analyse.modele, "statut_rapport": analyse.statut_rapport,
            "replis_regles": analyse.replis_regles,
        },
        "brouillon": d["est_brouillon"],
        "score": d["score"].valeur, "classement": d["score"].classement,
        "ecarts": nettoyer(d["ecarts"]), "en_attente_de_revue": nettoyer(d["attente"]),
        "pieces_a_fournir": {
            "documents": d["pieces"].documents, "points_perdus": d["pieces"].points, "controles": nettoyer(d["a_fournir"]),
        },
        "nb_conformes": len(d["conformes"]), "nb_non_applicables": len(d["non_applicables"]),
        "documents": [{"nom": x.nom_fichier, "type": x.type, "sha256": x.sha256} for x in d["documents"]],
        "journal": {"tete": d["tete_journal"], "chaine_valide": d["chaine"]["valide"]},
        "genere_le": d["genere_le"],
    }
