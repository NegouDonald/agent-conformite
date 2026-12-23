"""Outils de texte : normalisation, recherche par motifs, découpage en phrases.

La normalisation met le texte en minuscules et retire les accents SANS changer
sa longueur : une position trouvée dans le texte normalisé est donc valable
dans le texte d'origine. C'est ce qui permet de citer le passage exact.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

_REMPLACEMENTS = {"\u2019": "'", "\u2018": "'", "\u00a0": " ", "\u202f": " ", "\u2013": "-", "\u2014": "-"}


def _normaliser_caractere(c: str) -> str:
    if c in _REMPLACEMENTS:
        return _REMPLACEMENTS[c]
    base = "".join(x for x in unicodedata.normalize("NFD", c) if not unicodedata.combining(x)).lower()
    return base if len(base) == 1 else c


def normaliser(texte: str) -> str:
    """Minuscules, sans accents, apostrophes et espaces unifiés. Même longueur que l'entrée."""
    return "".join(_normaliser_caractere(c) for c in texte)


def compacter(texte: str) -> str:
    """Normalise et réduit les espaces : sert aux comparaisons approximatives."""
    return re.sub(r"\s+", " ", normaliser(texte)).strip()


@dataclass
class SegmentVue:
    """Un morceau de document, avec son ancre stable (ex. POL-p2-§4)."""

    ancre: str
    document_type: str  # registre | formulaire | politique | annexes
    texte: str
    page: int = 1
    ordre: int = 0
    genre: str = "texte"  # texte | titre | liste | tableau | champ
    document_id: int | None = None
    _norm: str | None = field(default=None, repr=False)

    @property
    def norm(self) -> str:
        if self._norm is None:
            self._norm = normaliser(self.texte)
        return self._norm


@dataclass
class Correspondance:
    """Un motif trouvé dans un segment, avec la phrase exacte qui le contient."""

    segment: SegmentVue
    phrase: str
    motif: str
    debut: int
    fin: int


_FIN_PHRASE = re.compile(r"[.!?;\n]")


def phrase_autour(texte: str, debut: int, fin: int, max_long: int = 400) -> str:
    """Renvoie la phrase du texte d'origine qui contient la plage [debut, fin)."""
    gauche = debut
    while gauche > 0 and not _FIN_PHRASE.match(texte[gauche - 1]):
        gauche -= 1
    droite = fin
    while droite < len(texte) and not _FIN_PHRASE.match(texte[droite]):
        droite += 1
    if droite < len(texte) and texte[droite] in ".!?":
        droite += 1
    phrase = texte[gauche:droite].strip(" \t-•*")
    if len(phrase) > max_long:
        # phrase trop longue : on garde une fenêtre autour du motif
        a = max(gauche, debut - max_long // 2)
        b = min(len(texte), a + max_long)
        phrase = texte[a:b].strip()
    return phrase


def chercher(segments: list[SegmentVue], motifs: list[str] | str) -> list[Correspondance]:
    """Cherche des expressions régulières (écrites sans accents, en minuscules)."""
    if isinstance(motifs, str):
        motifs = [motifs]
    resultats: list[Correspondance] = []
    for seg in segments:
        for motif in motifs:
            m = re.search(motif, seg.norm)
            if m:
                resultats.append(
                    Correspondance(seg, phrase_autour(seg.texte, m.start(), m.end()), motif, m.start(), m.end())
                )
                break  # un seul résultat par segment suffit
    return resultats


def contient(texte: str, motifs: list[str] | str) -> bool:
    if isinstance(motifs, str):
        motifs = [motifs]
    n = normaliser(texte)
    return any(re.search(m, n) for m in motifs)


def apres_deux_points(texte: str) -> str:
    """Pour une ligne « Rubrique : valeur », renvoie la valeur."""
    if ":" in texte:
        return texte.split(":", 1)[1].strip()
    return ""
