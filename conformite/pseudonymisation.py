"""Étape 3 : pseudonymisation avant tout appel à un modèle de langage externe.

Appeler une API hébergée à l'étranger est un transfert au sens de l'art. 5 de la loi.
On remplace donc les données directement identifiantes par des jetons
([EMAIL_1], [TEL_1], [PERSONNE_1]…). La table de correspondance reste sur le serveur :
les réponses du modèle sont « restaurées » avant d'être vérifiées et affichées.

Détection : expressions régulières (e-mails, téléphones camerounais, numéros de CNI,
noms précédés d'une civilité). Si spaCy et le modèle fr_core_news_sm sont installés,
les noms de personnes détectés par le modèle sont aussi remplacés.
"""

from __future__ import annotations

import re

MOTIFS = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("TEL", re.compile(r"(?<![\w+])(?:\+?237[\s.-]?)?[62](?:[\s.-]?\d){8}(?!\d)")),
    (
        "CNI",
        re.compile(
            r"(?i)(?:CNI|carte nationale d'identit[ée]|pi[èe]ce d'identit[ée]|passeport)\s*(?:n[°o]\.?|num[ée]ro)?\s*:?\s*([A-Z0-9]{6,14})\b"
        ),
    ),
    (
        "PERSONNE",
        re.compile(
            r"\b(?:M\.|Mme|Mlle|Monsieur|Madame|Mademoiselle|Dr|Pr|Me)\s+((?:[A-ZÉÈÀÂÎÔÛÇ][\w'’-]+)(?:\s+[A-ZÉÈÀÂÎÔÛÇ][\w'’-]+){0,3})"
        ),
    ),
]


def _modele_spacy():
    try:
        import spacy

        return spacy.load("fr_core_news_sm")
    except Exception:  # spaCy absent ou modèle non téléchargé : on s'en passe
        return None


class Pseudonymiseur:
    def __init__(self, utiliser_spacy: bool = True):
        self.table: dict[str, str] = {}  # jeton -> valeur d'origine
        self._inverse: dict[str, str] = {}  # valeur d'origine -> jeton
        self._compteurs: dict[str, int] = {}
        self._nlp = _modele_spacy() if utiliser_spacy else None

    def _jeton(self, categorie: str, valeur: str) -> str:
        valeur = valeur.strip()
        if valeur in self._inverse:
            return self._inverse[valeur]
        self._compteurs[categorie] = self._compteurs.get(categorie, 0) + 1
        jeton = f"[{categorie}_{self._compteurs[categorie]}]"
        self.table[jeton] = valeur
        self._inverse[valeur] = jeton
        return jeton

    def appliquer(self, texte: str) -> str:
        for categorie, motif in MOTIFS:
            def remplacer(m: re.Match, categorie=categorie) -> str:
                if m.lastindex:  # seul le groupe capturé (le numéro, le nom) est remplacé
                    debut, fin = m.span(1)
                    return m.group(0)[: debut - m.start()] + self._jeton(categorie, m.group(1)) + m.group(0)[fin - m.start():]
                return self._jeton(categorie, m.group(0))

            texte = motif.sub(remplacer, texte)
        if self._nlp is not None:
            doc = self._nlp(texte)
            for ent in reversed(doc.ents):
                if ent.label_ == "PER" and not ent.text.startswith("["):
                    texte = texte[: ent.start_char] + self._jeton("PERSONNE", ent.text) + texte[ent.end_char:]
        return texte

    def restaurer(self, texte: str | None) -> str | None:
        if not texte:
            return texte
        for jeton, valeur in self.table.items():
            texte = texte.replace(jeton, valeur)
        return texte


class SansPseudonymisation(Pseudonymiseur):
    """Utilisé quand la pseudonymisation est désactivée (modèle local, par exemple)."""

    def __init__(self):
        super().__init__(utiliser_spacy=False)

    def appliquer(self, texte: str) -> str:
        return texte
