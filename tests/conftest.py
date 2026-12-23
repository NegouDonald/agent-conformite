"""Chaque test tourne sur une base SQLite neuve, en mode hors ligne."""

from __future__ import annotations

from pathlib import Path

import pytest

from conformite import config, db, executeur

RACINE = Path(__file__).resolve().parent.parent
EXEMPLES = RACINE / "exemples" / "dossiers"


@pytest.fixture(autouse=True)
def environnement(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFORMITE_BASE_DE_DONNEES", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("CONFORMITE_DOSSIER_FICHIERS", str(tmp_path / "fichiers"))
    monkeypatch.setenv("CONFORMITE_FOURNISSEUR_LLM", "hors_ligne")
    config.reinitialiser_parametres()
    db.reinitialiser_moteur()
    db.initialiser_base()
    yield
    executeur.arreter()
    db.reinitialiser_moteur()
    config.reinitialiser_parametres()


@pytest.fixture
def session():
    s = db.nouvelle_session()
    yield s
    s.close()


def charger_dossier(session, nom: str, fournisseur=None, forcer: bool = False):
    """Crée un dossier à partir d'un exemple, l'analyse et renvoie l'analyse rechargée."""
    from conformite import services
    from conformite.modeles import Analyse

    dossier = services.creer_dossier(session, nom)
    for f in sorted((EXEMPLES / nom).iterdir()):
        services.ajouter_document(session, dossier, f.name, f.read_bytes())
    analyse = services.lancer_analyse(session, dossier, synchrone=True, fournisseur=fournisseur, forcer=forcer)
    session.expire_all()
    return session.get(Analyse, analyse.id)
