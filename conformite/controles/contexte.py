"""Contexte d'analyse : tout ce qu'un contrôle peut consulter sur un traitement."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..ingestion import ChampFormulaire
from ..schemas import FicheTraitement
from ..texte import Correspondance, SegmentVue, apres_deux_points, chercher, normaliser

_LIGNE_RUBRIQUE = re.compile(r"^[^:\n]{2,70}:\s*")
VALEUR_VIDE = re.compile(r"^(-+|—|néant|neant|non renseign[ée]e?|n/?a|à compléter|a completer|aucun|aucune|\.{3}|\?|tbd)?\s*\.?$", re.I)
# Une phrase négative (« aucun transfert n'a lieu ») ou l'énoncé d'un droit (« droit de ne pas faire
# l'objet d'une décision automatisée ») ne prouve pas que le traitement fait la chose.
NEGATION = re.compile(r"\b(aucun|aucune|jamais|ni)\b|\bn'|\bne\b|\bpas\b|\bsans\b|\bdroits?\b")


def est_rubrique(seg: SegmentVue) -> bool:
    """Ligne de la forme « Rubrique : valeur » (typique d'une fiche de registre)."""
    return seg.genre in ("texte", "tableau", "champ") and bool(_LIGNE_RUBRIQUE.match(seg.texte))


@dataclass
class Contexte:
    segments: list[SegmentVue]
    champs: list[ChampFormulaire] = field(default_factory=list)
    fiche: FicheTraitement = field(default_factory=FicheTraitement)
    indicateurs: dict[str, bool] = field(default_factory=dict)

    # --- Accès aux segments -------------------------------------------------
    @property
    def types_presents(self) -> set[str]:
        return {s.document_type for s in self.segments}

    def a_document(self, type_document: str) -> bool:
        return type_document in self.types_presents

    def segs(self, types: list[str] | tuple[str, ...] | None = None) -> list[SegmentVue]:
        if not types:
            return self.segments
        return [s for s in self.segments if s.document_type in types]

    def chercher(self, motifs, types=None) -> list[Correspondance]:
        return chercher(self.segs(types), motifs)

    @staticmethod
    def _meilleure(trouves: list[Correspondance]) -> Correspondance | None:
        """Un titre (« SMS promotionnels ») prouve moins que le texte qui le suit : on cite le texte s'il y en a."""
        return next((c for c in trouves if c.segment.genre != "titre"), trouves[0] if trouves else None)

    def premier(self, motifs, types=None) -> Correspondance | None:
        return self._meilleure(self.chercher(motifs, types))

    def present(self, motifs, types=None) -> bool:
        return self.premier(motifs, types) is not None

    def chercher_affirmatif(self, motifs, types=None) -> list[Correspondance]:
        """Comme chercher(), sans les phrases négatives, les énoncés de droits ni les rubriques vides."""
        resultats = []
        for c in self.chercher(motifs, types):
            if NEGATION.search(normaliser(c.phrase)):
                continue
            if est_rubrique(c.segment) and VALEUR_VIDE.match(apres_deux_points(c.segment.texte)):
                continue
            resultats.append(c)
        return resultats

    def affirme(self, motifs, types=None) -> bool:
        return bool(self.chercher_affirmatif(motifs, types))

    def premier_affirmatif(self, motifs, types=None) -> Correspondance | None:
        return self._meilleure(self.chercher_affirmatif(motifs, types))

    def segment(self, ancre: str) -> SegmentVue | None:
        for s in self.segments:
            if s.ancre == ancre:
                return s
        return None

    # --- Sections ---------------------------------------------------------
    def section(self, motifs_titre: list[str], types=None) -> list[SegmentVue]:
        """Segments qui suivent un titre (ou une rubrique) correspondant aux motifs.

        Exemple : « Finalités : » suivi d'une liste à puces → la rubrique et ses puces.
        """
        resultat: list[SegmentVue] = []
        segs = self.segs(types)
        i = 0
        while i < len(segs):
            s = segs[i]
            entete = normaliser(s.texte.split(":", 1)[0]) if est_rubrique(s) else s.norm
            if (s.genre == "titre" or est_rubrique(s)) and any(re.search(m, entete) for m in motifs_titre):
                if est_rubrique(s) and apres_deux_points(s.texte):
                    resultat.append(s)
                j = i + 1
                while j < len(segs) and segs[j].document_type == s.document_type:
                    suivant = segs[j]
                    if suivant.genre == "titre" or (est_rubrique(suivant) and suivant.genre != "liste"):
                        break
                    resultat.append(suivant)
                    j += 1
                i = j
                continue
            i += 1
        return resultat

    # --- Formulaire ---------------------------------------------------------
    def champs_correspondants(self, motifs: list[str] | str) -> list[ChampFormulaire]:
        if isinstance(motifs, str):
            motifs = [motifs]
        return [c for c in self.champs if any(re.search(m, normaliser(c.libelle + " " + c.nom)) for m in motifs)]

    def segment_du_champ(self, champ: ChampFormulaire) -> Correspondance | None:
        """Retrouve le segment du formulaire qui affiche ce champ, pour pouvoir le citer."""
        libelle = normaliser(champ.libelle).strip(" *:")
        if not libelle:
            return None
        for s in self.segs(["formulaire"]):
            pos = s.norm.find(libelle[:60])
            if pos >= 0:
                fin = pos + min(len(libelle), 60)
                return Correspondance(s, s.texte.strip(), libelle, pos, fin)
        return None
