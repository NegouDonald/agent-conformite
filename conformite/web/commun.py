"""Éléments partagés par l'API et les pages : session, utilisateur courant, sérialisation, libellés."""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import nouvelle_session
from ..modeles import Analyse, Constat, Document, Dossier, Utilisateur
from ..referentiel import charger_grille
from ..schemas import LIBELLES_DOCUMENT
from ..score import LIBELLES_CLASSEMENT, pieces_a_fournir
from ..services import avertissements_document, utilisateur_par_defaut

LIBELLES_VERDICT = {
    "conforme": "Conforme",
    "ecart": "Écart",
    "information_manquante": "Information manquante",
    "non_applicable": "Non applicable",
    "a_verifier_humain": "À vérifier",
}
LIBELLES_STATUT = {"en_attente": "En attente", "valide": "Validé", "modifie": "Modifié", "rejete": "Rejeté"}
LIBELLES_ROLE = {"analyste": "Analyste", "referent": "Référent juridique", "admin": "Administrateur"}
LIBELLES_NATURE = {"obligation_legale": "obligation légale", "bonne_pratique": "bonne pratique", "point_de_vigilance": "point de vigilance"}
LIBELLES_SOURCE = {"regle": "Règle", "heuristique": "Heuristique", "llm": "Modèle de langage", "systeme": "Système"}


def session_db():
    s = nouvelle_session()
    try:
        yield s
    finally:
        s.close()


def utilisateur_page(request: Request, s: Session = Depends(session_db)) -> Utilisateur:
    """Pages web : l'utilisateur est choisi dans l'en-tête et gardé dans un cookie (démo)."""
    identifiant = request.cookies.get("utilisateur")
    u = s.get(Utilisateur, int(identifiant)) if identifiant and identifiant.isdigit() else None
    return u or utilisateur_par_defaut(s)


def utilisateur_api(x_utilisateur: int | None = Header(default=None), s: Session = Depends(session_db)) -> Utilisateur:
    """API : l'utilisateur qui décide est indiqué par l'en-tête X-Utilisateur (identifiant)."""
    if x_utilisateur is None:
        raise HTTPException(401, "En-tête X-Utilisateur manquant (identifiant de l'utilisateur qui décide).")
    u = s.get(Utilisateur, x_utilisateur)
    if u is None:
        raise HTTPException(401, "Utilisateur inconnu.")
    return u


def obtenir(s: Session, modele, identifiant: int):
    objet = s.get(modele, identifiant)
    if objet is None:
        raise HTTPException(404, f"{modele.__name__} {identifiant} introuvable.")
    return objet


def tous_utilisateurs(s: Session) -> list[Utilisateur]:
    return list(s.scalars(select(Utilisateur).order_by(Utilisateur.id)))


# --- Sérialisation JSON -------------------------------------------------------------------

def json_document(d: Document) -> dict:
    return {
        "id": d.id, "type": d.type, "nom_fichier": d.nom_fichier, "sha256": d.sha256, "taille": d.taille,
        "type_origine": (d.meta or {}).get("type_origine"),
        "segments": len(d.segments), "avertissements": avertissements_document(d),
        "champs_formulaire": len((d.meta or {}).get("champs", [])),
    }


def json_pieces(a: Analyse) -> dict:
    pieces = pieces_a_fournir(charger_grille(), a)
    return {
        "documents": pieces.documents, "points_perdus": pieces.points, "en_attente": len(pieces.en_attente),
        "controles": [{"constat_id": c.id, "controle_id": c.controle_id, "pieces": docs, "statut": c.statut} for c, docs in pieces.constats],
    }


def json_analyse(a: Analyse, avec_fiche: bool = False) -> dict:
    compte: dict[str, int] = {}
    for c in a.constats:
        compte[c.verdict] = compte.get(c.verdict, 0) + 1
    donnees = {
        "id": a.id, "dossier_id": a.dossier_id, "statut": a.statut, "etape": a.etape, "progression": a.progression,
        "fournisseur": a.fournisseur, "modele": a.modele, "version_grille": a.version_grille,
        "version_prompts": a.version_prompts, "score": a.score, "classement": a.classement,
        "statut_rapport": a.statut_rapport, "duree_secondes": a.duree_secondes, "erreur": a.erreur,
        "replis_regles": a.replis_regles,
        "constats_par_verdict": compte,
        "pieces_a_fournir": json_pieces(a),
        "cree_le": a.cree_le.isoformat() if a.cree_le else None,
        "termine_le": a.termine_le.isoformat() if a.termine_le else None,
    }
    if avec_fiche:
        donnees["fiche"] = a.fiche
        donnees["indicateurs"] = a.indicateurs
    return donnees


def json_dossier(d: Dossier) -> dict:
    return {
        "id": d.id, "nom": d.nom, "organisation": d.organisation, "cree_le": d.cree_le.isoformat(),
        "documents": [json_document(x) for x in d.documents],
        "analyses": [json_analyse(a) for a in d.analyses],
    }


def json_constat(c: Constat) -> dict:
    grille = charger_grille()
    ctl = grille.controle(c.controle_id)
    return {
        "id": c.id, "analyse_id": c.analyse_id, "controle_id": c.controle_id, "intitule": ctl.intitule,
        "categorie": c.categorie, "nature": ctl.nature, "source": c.source, "verdict": c.verdict, "gravite": c.gravite,
        "constat": c.constat,
        "extrait_document": {"document": c.document_type, "passage": c.passage, "localisation": c.ancre},
        "articles_cites": c.articles, "references_bonnes_pratiques": c.references_bonnes_pratiques,
        "correction_proposee": c.correction, "confiance": c.confiance, "citation_verifiee": c.citation_verifiee,
        "garde_fous": c.garde_fous, "priorite": c.priorite,
        "validation": {
            "statut": c.statut, "verdict_final": c.verdict_final, "gravite_finale": c.gravite_finale,
            "correction_finale": c.correction_finale,
            "decisions": [
                {"action": d.action, "utilisateur": d.utilisateur.nom, "motif": d.motif, "commentaire": d.commentaire,
                 "horodatage": d.horodatage.isoformat()}
                for d in c.decisions
            ],
        },
    }


def libelles() -> dict:
    return {
        "LIBELLES_VERDICT": LIBELLES_VERDICT, "LIBELLES_STATUT": LIBELLES_STATUT, "LIBELLES_ROLE": LIBELLES_ROLE,
        "LIBELLES_SOURCE": LIBELLES_SOURCE, "LIBELLES_NATURE": LIBELLES_NATURE, "LIBELLES_CLASSEMENT": LIBELLES_CLASSEMENT,
        "LIBELLES_DOCUMENT": LIBELLES_DOCUMENT,
    }
