"""Chargement de la base juridique : texte de la loi et grille de contrôle.

Le modèle de langage ne cite jamais la loi de mémoire : le texte des articles
vient toujours d'ici, et chaque référence citée est vérifiée ici.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

from .config import parametres

FICHIER_LOI = "loi_2024_017_articles.json"
FICHIER_GRILLE = "grille_controle_loi_2024_017.json"

REF_ARTICLE = re.compile(r"Art\.\s*(\d+)(?:\s*al\.\s*(\d+))?", re.IGNORECASE)


class Alinea(BaseModel):
    alinea: int
    texte: str


class Article(BaseModel):
    numero: int
    reference: str
    titre: str
    chapitre: str | None = None
    page_pdf: int
    texte: str
    alineas: list[Alinea] = []


class Controle(BaseModel):
    id: str
    categorie: str
    intitule: str
    question: str
    nature: str  # obligation_legale | bonne_pratique | point_de_vigilance
    articles: list[str] = []
    articles_connexes: list[str] = []
    references_bonnes_pratiques: list[str] = []
    documents: list[str] = []
    condition: str | None = None
    criteres_ecart: list[str] = []
    liste_a_verifier: list[str] = []
    gravite: str
    methode: str  # regle | llm | mixte
    correction_type: str
    sanctions: list[str] = []
    note: str | None = None
    verdict_par_defaut: str | None = None
    textes_application_attendus: bool = False


class Grille(BaseModel):
    meta: dict
    documents: dict[str, str]
    verdicts: dict[str, str]
    gravites: dict[str, dict]
    methodes: dict[str, str]
    score: dict
    schema_extraction: dict
    format_constat: dict
    categories: dict[str, str]
    controles: list[Controle] = Field(default_factory=list)

    @property
    def version(self) -> str:
        return self.meta.get("version", "inconnue")

    def controle(self, identifiant: str) -> Controle:
        for c in self.controles:
            if c.id == identifiant:
                return c
        raise KeyError(identifiant)

    def poids(self, gravite: str) -> float:
        return float(self.gravites[gravite]["poids"])


class Loi(BaseModel):
    meta: dict
    articles: list[Article]

    def article(self, numero: int) -> Article | None:
        for a in self.articles:
            if a.numero == numero:
                return a
        return None

    def existe(self, reference: str) -> bool:
        """Vrai si « Art. N » ou « Art. N al. M » existe dans le texte de la loi."""
        m = REF_ARTICLE.fullmatch(reference.strip()) or REF_ARTICLE.match(reference.strip())
        if not m:
            return False
        art = self.article(int(m.group(1)))
        if art is None:
            return False
        if m.group(2):
            return any(al.alinea == int(m.group(2)) for al in art.alineas)
        return True

    def texte(self, reference: str) -> str | None:
        """Texte d'un article ou d'un alinéa, pour l'afficher ou le donner au modèle."""
        m = REF_ARTICLE.match(reference.strip())
        if not m:
            return None
        art = self.article(int(m.group(1)))
        if art is None:
            return None
        if m.group(2):
            for al in art.alineas:
                if al.alinea == int(m.group(2)):
                    return al.texte
            return None
        return art.texte


def numero_article(reference: str) -> int | None:
    m = REF_ARTICLE.match(reference.strip())
    return int(m.group(1)) if m else None


def _lire(chemin: Path) -> dict:
    return json.loads(chemin.read_text(encoding="utf-8"))


@lru_cache
def charger_grille(dossier: str | None = None) -> Grille:
    base = Path(dossier) if dossier else parametres().dossier_referentiel
    return Grille(**_lire(base / FICHIER_GRILLE))


@lru_cache
def charger_loi(dossier: str | None = None) -> Loi:
    base = Path(dossier) if dossier else parametres().dossier_referentiel
    return Loi(**_lire(base / FICHIER_LOI))
