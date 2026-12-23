"""Étape 5c : évaluation des contrôles applicables.

- Méthode « regle » : la fonction Python fait foi.
- Méthode « llm » / « mixte », modèle configuré : un appel par catégorie de contrôles
  (moins d'appels, donc moins de coût), avec les résultats des règles comme indices
  pour les contrôles « mixte ». Un contrôle oublié par le modèle est relancé seul une fois.
- Sans modèle (mode hors ligne) : les heuristiques de regles.py.
- Modèle indisponible en cours d'analyse (réseau, clé, quota…) : les contrôles restants
  passent aux heuristiques, chacun signalé comme repli.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from pydantic import ValidationError

from ..llm import ClientLLM, ErreurLLM
from ..llm.prompts import (
    SCHEMA_CONTRE_LECTURE,
    SCHEMA_EVALUATION,
    formater_segments,
    prompt_contre_lecture,
    prompt_evaluation,
)
from ..referentiel import Controle, Grille, Loi
from ..schemas import ConstatPropose
from .contexte import Contexte
from .regles import evaluer_par_regle


@dataclass
class ResultatControle:
    controle: Controle
    constat: ConstatPropose
    source: str  # regle | heuristique | llm


def _restaurer(constat: ConstatPropose, restaurer) -> ConstatPropose:
    constat.constat = restaurer(constat.constat) or constat.constat
    constat.correction_proposee = restaurer(constat.correction_proposee)
    constat.extrait_document.passage = restaurer(constat.extrait_document.passage)
    return constat


def _appeler(client: ClientLLM, controles: list[Controle], loi: Loi, ctx: Contexte, textes, indices, pseudonymiser) -> dict[str, ConstatPropose]:
    # Tout ce qui part vers le modèle est pseudonymisé : segments, fiche et indices.
    fiche_json = pseudonymiser(json.dumps(ctx.fiche.model_dump(), ensure_ascii=False, indent=1))
    indices = {k: pseudonymiser(v) for k, v in (indices or {}).items()}
    non_fournis = [d for d in ("registre", "formulaire", "politique") if not ctx.a_document(d)]
    systeme, utilisateur = prompt_evaluation(
        controles, loi, fiche_json, formater_segments(ctx.segments, textes), indices, non_fournis
    )
    brut = client.generer_json(systeme, utilisateur, SCHEMA_EVALUATION, "constats_conformite")
    attendus = {c.id for c in controles}
    resultats: dict[str, ConstatPropose] = {}
    for item in brut.get("constats", []):
        try:
            constat = ConstatPropose.model_validate(item)
        except ValidationError:
            continue  # format invalide : le contrôle sera relancé seul
        if constat.controle_id in attendus and constat.controle_id not in resultats:
            resultats[constat.controle_id] = constat
    return resultats


def evaluer(
    applicables: list[Controle],
    ctx: Contexte,
    grille: Grille,
    loi: Loi,
    client: ClientLLM | None = None,
    textes_pseudonymises: dict[str, str] | None = None,
    restaurer=lambda t: t,
    progression=lambda message: None,
    pseudonymiser=lambda t: t,
) -> list[ResultatControle]:
    resultats: list[ResultatControle] = []
    for categorie in grille.categories:
        controles = [c for c in applicables if c.categorie == categorie]
        if not controles:
            continue
        progression(f"Contrôles {categorie}")
        par_regle = [c for c in controles if c.methode == "regle" or client is None]
        par_llm = [c for c in controles if c.methode != "regle" and client is not None]
        for c in par_regle:
            source = "regle" if c.methode == "regle" else "heuristique"
            resultats.append(ResultatControle(c, evaluer_par_regle(ctx, c), source))
        if not par_llm:
            continue
        indices = {}
        for c in par_llm:
            if c.methode == "mixte":
                h = evaluer_par_regle(ctx, c)
                indices[c.id] = f"{h.verdict} — {h.constat}"
        try:
            obtenus = _appeler(client, par_llm, loi, ctx, textes_pseudonymises, indices, pseudonymiser)
        except ErreurLLM:
            obtenus = {}
        for c in par_llm:
            constat = obtenus.get(c.id)
            if constat is None and not client.indisponible:  # oublié ou mal formé : une seconde chance, seul
                try:
                    seul = {k: v for k, v in indices.items() if k == c.id}
                    constat = _appeler(client, [c], loi, ctx, textes_pseudonymises, seul, pseudonymiser).get(c.id)
                except ErreurLLM:
                    constat = None
            if constat is None:  # repli sur l'heuristique, signalé comme tel
                repli = evaluer_par_regle(ctx, c)
                raison = "modèle indisponible" if client.indisponible else "le modèle n'a pas donné de réponse exploitable"
                repli.constat += f" [Repli sur les règles : {raison}.]"
                resultats.append(ResultatControle(c, repli, "heuristique"))
            else:
                resultats.append(ResultatControle(c, _restaurer(constat, restaurer), "llm"))
    return resultats


def contre_lecture(
    client: ClientLLM,
    controle: Controle,
    loi: Loi,
    constat: ConstatPropose,
    ctx: Contexte,
    textes_pseudonymises: dict[str, str] | None = None,
    pseudonymiser=lambda t: t,
) -> tuple[bool, str]:
    """Second appel chargé de contester un écart critique. Renvoie (accord, justification).

    Lève ErreurLLM si la contre-lecture n'a pas pu avoir lieu : l'appelant envoie alors l'écart à l'humain."""
    seg = ctx.segment(constat.extrait_document.localisation or "")
    contexte_segment = formater_segments([seg], textes_pseudonymises) if seg else "(constat d'absence : pas de passage)"
    donnees = constat.model_dump()
    if donnees["extrait_document"].get("passage"):
        donnees["extrait_document"]["passage"] = pseudonymiser(donnees["extrait_document"]["passage"])
    donnees["constat"] = pseudonymiser(donnees["constat"])
    systeme, utilisateur = prompt_contre_lecture(controle, loi, donnees, contexte_segment)
    brut = client.generer_json(systeme, utilisateur, SCHEMA_CONTRE_LECTURE, "contre_lecture")
    if not isinstance(brut.get("accord"), bool):  # sans avis explicite, l'écart n'est pas confirmé
        raise ErreurLLM("Contre-lecture sans avis « accord » exploitable.")
    return brut["accord"], str(brut.get("justification", ""))
