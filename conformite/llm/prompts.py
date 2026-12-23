"""Prompts et schémas de sortie. Toute modification change VERSION_PROMPTS.

Règles communes données au modèle :
- il ne cite que les articles fournis dans le message, jamais de mémoire ;
- il recopie les passages du document mot pour mot et donne l'ancre du segment ;
- il ne présente jamais une bonne pratique comme une obligation légale.
"""

from __future__ import annotations

import json

from ..referentiel import Controle, Grille, Loi
from ..texte import SegmentVue

VERSION_PROMPTS = "1.1.0"

VERDICTS = ["conforme", "ecart", "information_manquante", "non_applicable", "a_verifier_humain"]

SYSTEME_COMMUN = """Tu es un auditeur de conformité spécialisé dans la loi camerounaise n° 2024/017 \
du 23 décembre 2024 relative à la protection des données à caractère personnel.
Règles impératives :
1. Tu t'appuies UNIQUEMENT sur les documents et les articles de loi fournis dans le message. \
Tu ne cites jamais un article de mémoire ni un texte étranger (RGPD, CNIL…) comme s'il s'appliquait au Cameroun.
2. Chaque passage cité est recopié MOT POUR MOT depuis un segment du document, avec l'ancre du segment \
entre crochets telle qu'elle apparaît (ex. POL-p1-§12). Si l'écart vient d'une absence, laisse le passage vide.
3. Un contrôle de nature « bonne_pratique » ne cite aucun article comme une obligation.
4. En cas de doute réel, utilise le verdict « a_verifier_humain » : un humain tranchera.
5. Réponds en français, de façon factuelle et brève."""


def formater_segments(segments: list[SegmentVue], textes: dict[str, str] | None = None) -> str:
    """Présente les segments au modèle : une ligne par segment, préfixée de son ancre."""
    lignes = []
    type_courant = None
    for s in segments:
        if s.document_type != type_courant:
            type_courant = s.document_type
            lignes.append(f"\n=== Document : {type_courant} ===")
        texte = (textes or {}).get(s.ancre, s.texte)
        lignes.append(f"[{s.ancre}] {texte}")
    return "\n".join(lignes).strip()


# --- Extraction -----------------------------------------------------------------

def schema_extraction(grille: Grille) -> dict:
    proprietes = {}
    for nom, description in grille.schema_extraction["champs"].items():
        proprietes[nom] = {
            "type": "object",
            "description": description,
            "properties": {
                "valeur": {
                    "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}, {"type": "null"}],
                    "description": "Valeur extraite, ou null si absente des documents.",
                },
                "ancres": {"type": "array", "items": {"type": "string"}, "description": "Ancres des segments justificatifs."},
            },
            "required": ["valeur", "ancres"],
        }
    return {
        "type": "object",
        "properties": {
            "champs": {"type": "object", "properties": proprietes, "required": list(proprietes)},
            "contradictions": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Contradictions entre documents (ex. finalité annoncée dans la politique mais absente du registre).",
            },
        },
        "required": ["champs", "contradictions"],
    }


def prompt_extraction(grille: Grille, segments_formates: str) -> tuple[str, str]:
    systeme = SYSTEME_COMMUN + "\n\nTâche : extraire la fiche consolidée du traitement décrit par les documents."
    utilisateur = (
        f"{grille.schema_extraction['consigne']}\n\n"
        "Pour chaque champ, donne la valeur (texte court ou liste) et les ancres des segments qui la justifient. "
        "Si les documents se contredisent, décris la contradiction.\n\n"
        f"DOCUMENTS :\n{segments_formates}"
    )
    return systeme, utilisateur


# --- Évaluation d'une catégorie de contrôles --------------------------------------

SCHEMA_CONSTAT = {
    "type": "object",
    "properties": {
        "controle_id": {"type": "string"},
        "verdict": {"type": "string", "enum": VERDICTS},
        "constat": {"type": "string", "description": "Description courte de ce qui est constaté."},
        "extrait_document": {
            "type": "object",
            "properties": {
                "document": {"type": ["string", "null"], "enum": ["registre", "formulaire", "politique", "annexes", None]},
                "passage": {"type": ["string", "null"], "description": "Citation exacte, mot pour mot."},
                "localisation": {"type": ["string", "null"], "description": "Ancre du segment cité."},
            },
            "required": ["document", "passage", "localisation"],
        },
        "articles_cites": {"type": "array", "items": {"type": "string"}, "description": "Ex. « Art. 9 al. 2 »."},
        "correction_proposee": {"type": ["string", "null"], "description": "Texte de correction prêt à l'emploi."},
        "confiance": {"type": "number", "minimum": 0, "maximum": 1},
    },
    "required": ["controle_id", "verdict", "constat", "extrait_document", "articles_cites", "correction_proposee", "confiance"],
}

SCHEMA_EVALUATION = {
    "type": "object",
    "properties": {"constats": {"type": "array", "items": SCHEMA_CONSTAT}},
    "required": ["constats"],
}


def _decrire_controle(c: Controle, loi: Loi) -> str:
    refs = c.articles + c.articles_connexes
    articles = "\n".join(f"    - {r} : {loi.texte(r) or '(introuvable)'}" for r in refs) or "    (aucun article : bonne pratique)"
    lignes = [
        f"- {c.id} — {c.intitule} (nature : {c.nature}, gravité : {c.gravite})",
        f"  Question : {c.question}",
    ]
    if c.condition:
        lignes.append(f"  Condition d'application : {c.condition}")
    lignes.append("  Critères d'écart : " + " | ".join(c.criteres_ecart))
    if c.liste_a_verifier:
        lignes.append("  Liste à vérifier : " + " | ".join(c.liste_a_verifier))
    if c.note:
        lignes.append(f"  Note : {c.note}")
    lignes.append(f"  Correction type : {c.correction_type}")
    lignes.append(f"  Articles autorisés pour ce contrôle (texte officiel) :\n{articles}")
    if c.references_bonnes_pratiques:
        lignes.append("  Références de bonne pratique (jamais présentées comme la loi) : " + ", ".join(c.references_bonnes_pratiques))
    return "\n".join(lignes)


def prompt_evaluation(
    controles: list[Controle],
    loi: Loi,
    fiche_json: str,
    segments_formates: str,
    indices: dict[str, str] | None = None,
) -> tuple[str, str]:
    """fiche_json et indices doivent déjà être pseudonymisés par l'appelant."""
    systeme = SYSTEME_COMMUN + (
        "\n\nTâche : évaluer chaque contrôle listé et renvoyer exactement un constat par contrôle, "
        "dans le format demandé. Les articles cités doivent faire partie des « articles autorisés » du contrôle."
    )
    blocs = "\n\n".join(_decrire_controle(c, loi) for c in controles)
    texte_indices = ""
    if indices:
        texte_indices = "\n\nINDICES DES RÈGLES AUTOMATIQUES (à vérifier, pas à recopier) :\n" + "\n".join(
            f"- {k} : {v}" for k, v in indices.items()
        )
    utilisateur = (
        f"CONTRÔLES À ÉVALUER :\n{blocs}\n\n"
        f"FICHE CONSOLIDÉE DU TRAITEMENT :\n{fiche_json}"
        f"{texte_indices}\n\nDOCUMENTS :\n{segments_formates}"
    )
    return systeme, utilisateur


# --- Contre-lecture des écarts critiques -------------------------------------------

SCHEMA_CONTRE_LECTURE = {
    "type": "object",
    "properties": {
        "accord": {"type": "boolean", "description": "Vrai si l'écart est bien établi par l'extrait et l'article."},
        "justification": {"type": "string"},
    },
    "required": ["accord", "justification"],
}


def prompt_contre_lecture(controle: Controle, loi: Loi, constat: dict, contexte_segment: str) -> tuple[str, str]:
    systeme = SYSTEME_COMMUN + (
        "\n\nTâche : tu es le contradicteur. Un premier auditeur a relevé un écart CRITIQUE. "
        "Cherche honnêtement s'il est mal fondé (extrait mal interprété, article inapplicable, condition non remplie)."
    )
    utilisateur = (
        f"CONTRÔLE :\n{_decrire_controle(controle, loi)}\n\n"
        f"CONSTAT À CONTESTER :\n{json.dumps(constat, ensure_ascii=False, indent=1)}\n\n"
        f"CONTEXTE DU DOCUMENT :\n{contexte_segment}"
    )
    return systeme, utilisateur
