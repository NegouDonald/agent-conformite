"""Tables de la base de données (SQLAlchemy 2).

Le cycle complet tient en neuf tables métier, plus un cache des réponses du LLM :
utilisateur, dossier, document, segment, analyse, constat, decision, journal, cache_llm.
L'organisation auditée est un champ du dossier dans le MVP.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def maintenant() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Utilisateur(Base):
    __tablename__ = "utilisateur"
    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20))  # analyste | referent | admin


class Dossier(Base):
    """Un traitement de données à auditer."""

    __tablename__ = "dossier"
    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(200))
    organisation: Mapped[str | None] = mapped_column(String(200), nullable=True)
    cree_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=maintenant)

    documents: Mapped[list[Document]] = relationship(back_populates="dossier", cascade="all, delete-orphan")
    analyses: Mapped[list[Analyse]] = relationship(
        back_populates="dossier", cascade="all, delete-orphan", order_by="Analyse.id"
    )


class Document(Base):
    __tablename__ = "document"
    id: Mapped[int] = mapped_column(primary_key=True)
    dossier_id: Mapped[int] = mapped_column(ForeignKey("dossier.id"))
    type: Mapped[str] = mapped_column(String(20))  # registre | formulaire | politique | annexes
    nom_fichier: Mapped[str] = mapped_column(String(255))
    chemin: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    taille: Mapped[int] = mapped_column(Integer)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)  # champs de formulaire, avertissements
    cree_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=maintenant)

    dossier: Mapped[Dossier] = relationship(back_populates="documents")
    segments: Mapped[list[Segment]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="Segment.ordre"
    )


class Segment(Base):
    __tablename__ = "segment"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("document.id"))
    ancre: Mapped[str] = mapped_column(String(40), index=True)
    page: Mapped[int] = mapped_column(Integer, default=1)
    ordre: Mapped[int] = mapped_column(Integer)
    genre: Mapped[str] = mapped_column(String(20), default="texte")
    texte: Mapped[str] = mapped_column(Text)

    document: Mapped[Document] = relationship(back_populates="segments")


class Analyse(Base):
    __tablename__ = "analyse"
    id: Mapped[int] = mapped_column(primary_key=True)
    dossier_id: Mapped[int] = mapped_column(ForeignKey("dossier.id"))
    statut: Mapped[str] = mapped_column(String(20), default="en_attente")  # en_attente|en_cours|terminee|erreur
    etape: Mapped[str | None] = mapped_column(String(40), nullable=True)
    progression: Mapped[int] = mapped_column(Integer, default=0)  # 0 à 100
    version_grille: Mapped[str] = mapped_column(String(20))
    version_prompts: Mapped[str] = mapped_column(String(20))
    fournisseur: Mapped[str] = mapped_column(String(40))
    modele: Mapped[str | None] = mapped_column(String(80), nullable=True)
    fiche: Mapped[dict] = mapped_column(JSON, default=dict)
    indicateurs: Mapped[dict] = mapped_column(JSON, default=dict)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    classement: Mapped[str | None] = mapped_column(String(40), nullable=True)
    duree_secondes: Mapped[float | None] = mapped_column(Float, nullable=True)
    erreur: Mapped[str | None] = mapped_column(Text, nullable=True)
    statut_rapport: Mapped[str] = mapped_column(String(20), default="brouillon")  # brouillon | valide
    rapport_valide_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"), nullable=True)
    cree_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=maintenant)
    termine_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    dossier: Mapped[Dossier] = relationship(back_populates="analyses")
    constats: Mapped[list[Constat]] = relationship(
        back_populates="analyse", cascade="all, delete-orphan", order_by="Constat.id"
    )

    @property
    def replis_regles(self) -> int:
        """Mode LLM : contrôles que le modèle devait évaluer et que les règles ont repris
        (modèle indisponible ou réponse inexploitable). Toujours 0 en mode hors ligne."""
        if self.fournisseur == "hors_ligne":
            return 0
        return sum(1 for c in self.constats if c.source == "heuristique")


class Constat(Base):
    __tablename__ = "constat"
    id: Mapped[int] = mapped_column(primary_key=True)
    analyse_id: Mapped[int] = mapped_column(ForeignKey("analyse.id"), index=True)
    controle_id: Mapped[str] = mapped_column(String(10), index=True)
    categorie: Mapped[str] = mapped_column(String(5))
    source: Mapped[str] = mapped_column(String(20))  # regle | heuristique | llm | systeme
    # Proposition de l'agent
    verdict: Mapped[str] = mapped_column(String(30))
    gravite: Mapped[str] = mapped_column(String(10))
    constat: Mapped[str] = mapped_column(Text)
    document_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    passage: Mapped[str | None] = mapped_column(Text, nullable=True)
    ancre: Mapped[str | None] = mapped_column(String(40), nullable=True)
    articles: Mapped[list] = mapped_column(JSON, default=list)
    references_bonnes_pratiques: Mapped[list] = mapped_column(JSON, default=list)
    correction: Mapped[str | None] = mapped_column(Text, nullable=True)
    confiance: Mapped[float] = mapped_column(Float, default=0.7)
    citation_verifiee: Mapped[bool] = mapped_column(Boolean, default=True)
    garde_fous: Mapped[list] = mapped_column(JSON, default=list)
    priorite: Mapped[int] = mapped_column(Integer, default=5)  # 1 = à revoir en premier
    # Décision humaine
    statut: Mapped[str] = mapped_column(String(20), default="en_attente")  # en_attente|valide|modifie|rejete
    verdict_final: Mapped[str | None] = mapped_column(String(30), nullable=True)
    gravite_finale: Mapped[str | None] = mapped_column(String(10), nullable=True)
    correction_finale: Mapped[str | None] = mapped_column(Text, nullable=True)

    analyse: Mapped[Analyse] = relationship(back_populates="constats")
    decisions: Mapped[list[Decision]] = relationship(
        back_populates="constat", cascade="all, delete-orphan", order_by="Decision.id"
    )


class Decision(Base):
    __tablename__ = "decision"
    id: Mapped[int] = mapped_column(primary_key=True)
    constat_id: Mapped[int] = mapped_column(ForeignKey("constat.id"))
    utilisateur_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"))
    action: Mapped[str] = mapped_column(String(20))
    avant: Mapped[dict] = mapped_column(JSON)
    apres: Mapped[dict] = mapped_column(JSON)
    motif: Mapped[str | None] = mapped_column(String(40), nullable=True)
    commentaire: Mapped[str | None] = mapped_column(Text, nullable=True)
    horodatage: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=maintenant)

    constat: Mapped[Constat] = relationship(back_populates="decisions")
    utilisateur: Mapped[Utilisateur] = relationship()


class JournalEntree(Base):
    """Journal d'audit en ajout seul, chaîné par empreintes (une chaîne par dossier)."""

    __tablename__ = "journal"
    id: Mapped[int] = mapped_column(primary_key=True)
    dossier_id: Mapped[int] = mapped_column(ForeignKey("dossier.id"), index=True)
    analyse_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    type: Mapped[str] = mapped_column(String(40))
    contenu: Mapped[dict] = mapped_column(JSON)
    horodatage: Mapped[str] = mapped_column(String(40))  # ISO 8601, inclus dans l'empreinte
    hash_precedent: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class CacheLLM(Base):
    """Réponses du modèle déjà obtenues, indexées par l'empreinte de la requête."""

    __tablename__ = "cache_llm"
    cle: Mapped[str] = mapped_column(String(64), primary_key=True)
    modele: Mapped[str] = mapped_column(String(80))
    reponse: Mapped[dict] = mapped_column(JSON)
    cree_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=maintenant)
