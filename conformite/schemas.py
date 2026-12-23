"""Schémas Pydantic échangés entre les étapes du pipeline et avec l'API.

Le format d'un constat suit le champ « format_constat » de la grille.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Verdict = Literal["conforme", "ecart", "information_manquante", "non_applicable", "a_verifier_humain"]
Gravite = Literal["critique", "majeure", "mineure"]
TypeDocument = Literal["registre", "formulaire", "politique", "annexes"]

VERDICTS: tuple[str, ...] = ("conforme", "ecart", "information_manquante", "non_applicable", "a_verifier_humain")
TYPES_DOCUMENT: tuple[str, ...] = ("registre", "formulaire", "politique", "annexes")
CODES_DOCUMENT = {"registre": "REG", "formulaire": "FOR", "politique": "POL", "annexes": "ANX"}
LIBELLES_DOCUMENT = {
    "registre": "fiche de registre", "formulaire": "formulaire de collecte",
    "politique": "politique de confidentialité", "annexes": "annexe",
}

MOTIFS_REJET = {
    "faux_positif": "Faux positif",
    "mauvaise_citation": "Mauvaise citation",
    "hors_champ": "Hors champ",
    "deja_corrige": "Déjà corrigé",
    "autre": "Autre (préciser en commentaire)",
}


class ExtraitDocument(BaseModel):
    document: str | None = None  # registre | formulaire | politique | annexes
    passage: str | None = None  # citation exacte
    localisation: str | None = None  # ancre du segment, ex. POL-p1-§12


class ConstatPropose(BaseModel):
    """Ce que produit l'agent (règle, heuristique ou modèle de langage) pour un contrôle."""

    controle_id: str
    verdict: Verdict
    constat: str
    extrait_document: ExtraitDocument = Field(default_factory=ExtraitDocument)
    articles_cites: list[str] = Field(default_factory=list)
    references_bonnes_pratiques: list[str] = Field(default_factory=list)
    correction_proposee: str | None = None
    confiance: float = Field(default=0.7, ge=0, le=1)


class ResultatGardeFou(BaseModel):
    nom: str
    ok: bool
    detail: str = ""


class ValeurExtraite(BaseModel):
    valeur: str | list[str] | bool | None = None
    ancres: list[str] = Field(default_factory=list)


class FicheTraitement(BaseModel):
    """Fiche consolidée : chaque champ du schéma d'extraction et ses ancres justificatives."""

    champs: dict[str, ValeurExtraite] = Field(default_factory=dict)
    contradictions: list[str] = Field(default_factory=list)

    def valeur(self, nom: str):
        v = self.champs.get(nom)
        return v.valeur if v else None

    def renseigne(self, nom: str) -> bool:
        v = self.valeur(nom)
        if v is None or v is False:
            return False
        if isinstance(v, (list, str)):
            return len(v) > 0
        return True


class TypeDocumentEntree(BaseModel):
    type: Literal["registre", "formulaire", "politique", "annexes"]


class DecisionEntree(BaseModel):
    action: Literal["valider", "modifier", "rejeter"]
    verdict: Verdict | None = None
    gravite: Gravite | None = None
    correction: str | None = None
    motif: str | None = None
    commentaire: str | None = None


class DossierEntree(BaseModel):
    nom: str
    organisation: str | None = None
