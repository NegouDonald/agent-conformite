"""Connexion à la base : SQLite par défaut, PostgreSQL en production (Docker Compose)."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .config import parametres
from .modeles import Base, Utilisateur

_moteur: Engine | None = None
_fabrique: sessionmaker | None = None

UTILISATEURS_DEMO = [
    ("Analyste (démo)", "analyste"),
    ("Référent juridique (démo)", "referent"),
    ("Administrateur (démo)", "admin"),
]


def moteur() -> Engine:
    global _moteur, _fabrique
    if _moteur is None:
        url = parametres().base_de_donnees
        options: dict = {"pool_pre_ping": True}
        if url.startswith("sqlite"):
            chemin = url.replace("sqlite:///", "")
            if chemin and chemin != ":memory:":
                Path(chemin).parent.mkdir(parents=True, exist_ok=True)
            options["connect_args"] = {"check_same_thread": False, "timeout": 30}
        _moteur = create_engine(url, **options)
        if url.startswith("sqlite"):

            @event.listens_for(_moteur, "connect")
            def _pragma(connexion, _):  # écritures concurrentes plus sûres
                curseur = connexion.cursor()
                curseur.execute("PRAGMA journal_mode=WAL")
                curseur.execute("PRAGMA foreign_keys=ON")
                curseur.close()

        _fabrique = sessionmaker(bind=_moteur, expire_on_commit=False)
    return _moteur


def nouvelle_session() -> Session:
    moteur()
    assert _fabrique is not None
    return _fabrique()


@contextmanager
def session_scope():
    session = nouvelle_session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def initialiser_base() -> None:
    """Crée les tables et les utilisateurs de démonstration s'ils n'existent pas."""
    Base.metadata.create_all(moteur())
    with session_scope() as s:
        if not s.scalars(select(Utilisateur)).first():
            for nom, role in UTILISATEURS_DEMO:
                s.add(Utilisateur(nom=nom, role=role))


def reinitialiser_moteur() -> None:
    """Utile dans les tests : oublie la connexion courante."""
    global _moteur, _fabrique
    if _moteur is not None:
        _moteur.dispose()
    _moteur = None
    _fabrique = None
