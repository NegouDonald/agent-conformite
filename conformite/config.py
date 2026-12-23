"""Paramètres de l'application, lus dans les variables d'environnement.

Toutes les variables commencent par CONFORMITE_. Un fichier .env à la racine
du projet est lu au démarrage s'il existe (voir .env.example).
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

RACINE = Path(__file__).resolve().parent.parent


def _lire_fichier_env(chemin: Path) -> None:
    """Charge un fichier .env simple (CLE=valeur) sans écraser l'environnement."""
    if not chemin.exists():
        return
    for ligne in chemin.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        cle, valeur = ligne.split("=", 1)
        os.environ.setdefault(cle.strip(), valeur.strip().strip('"').strip("'"))


class Parametres(BaseModel):
    # Stockage
    base_de_donnees: str = f"sqlite:///{RACINE / 'donnees' / 'conformite.db'}"
    dossier_fichiers: Path = RACINE / "donnees" / "fichiers"
    dossier_referentiel: Path = RACINE / "data" / "referentiel"

    # Modèle de langage : hors_ligne | anthropic | openai_compatible
    fournisseur_llm: str = "hors_ligne"
    modele_llm: str = "claude-sonnet-5-5"
    anthropic_api_key: str | None = None
    openai_base_url: str = "http://localhost:11434/v1"  # Ollama par défaut
    openai_api_key: str = "ollama"
    max_tokens: int = 16000  # la réflexion du modèle compte dans cette limite
    # API Claude : en cas de refus par les classifieurs de sécurité, l'API rejoue la requête
    # sur le modèle de repli recommandé (paramètre « fallbacks », en bêta)
    repli_serveur: bool = True

    # Exécution
    workers: int = 4

    # Garde-fous
    seuil_extrait: float = 90.0  # similarité minimale (0-100) entre le passage cité et le document
    seuil_confiance: float = 0.6  # en dessous, le constat passe en tête de la file de revue
    double_lecture: bool = True  # contre-lecture des écarts critiques par un second appel LLM

    # Pseudonymisation avant tout appel à un modèle externe
    pseudonymiser: bool = True


def _env(nom: str, defaut=None):
    return os.environ.get(f"CONFORMITE_{nom.upper()}", defaut)


@lru_cache
def parametres() -> Parametres:
    _lire_fichier_env(RACINE / ".env")
    valeurs = {}
    for champ, info in Parametres.model_fields.items():
        brut = _env(champ)
        if brut is None:
            continue
        annotation = info.annotation
        if annotation is bool:
            valeurs[champ] = brut.lower() in ("1", "true", "oui", "yes", "on")
        else:
            valeurs[champ] = brut
    if "anthropic_api_key" not in valeurs and os.environ.get("ANTHROPIC_API_KEY"):
        valeurs["anthropic_api_key"] = os.environ["ANTHROPIC_API_KEY"]
    return Parametres(**valeurs)


def reinitialiser_parametres() -> None:
    """Utile dans les tests : force une nouvelle lecture de l'environnement."""
    parametres.cache_clear()
