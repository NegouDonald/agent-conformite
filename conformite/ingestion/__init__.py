"""Étape 2 du pipeline : conversion des documents en segments ancrés."""

from .lecteurs import ChampFormulaire, LectureDocument, SegmentBrut, deviner_type, lire_document

__all__ = ["ChampFormulaire", "LectureDocument", "SegmentBrut", "deviner_type", "lire_document"]
