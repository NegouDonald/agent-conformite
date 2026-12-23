"""Étape 2 du pipeline : conversion des documents en segments ancrés."""

from .lecteurs import ChampFormulaire, LectureDocument, SegmentBrut, deviner_type, lire_document, type_d_apres_nom

__all__ = ["ChampFormulaire", "LectureDocument", "SegmentBrut", "deviner_type", "lire_document", "type_d_apres_nom"]
