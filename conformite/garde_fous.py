"""Étape 6 : garde-fous. Aucun constat n'atteint l'humain sans ces vérifications en code.

| Garde-fou          | Vérification                                                          |
|--------------------|-----------------------------------------------------------------------|
| article_existant   | chaque article cité existe dans le texte de la loi, alinéa compris    |
| article_pertinent  | l'article cité fait partie des articles du contrôle                   |
| bonne_pratique     | un contrôle de bonne pratique ne cite aucun article comme obligation  |
| extrait_reel       | le passage cité se retrouve dans le document (similarité ≥ seuil) ;   |
|                    | une ancre recopiée en tête du passage (« [POL-p1-§8] … ») est retirée |
| piece_manquante    | un écart d'absence devient « information manquante » quand les règles |
|                    | jugent l'information invérifiable faute d'un document non fourni      |
| point_delicat      | les écarts des contrôles « verdict_par_defaut » vont à l'humain       |
| confiance          | une confiance faible fait remonter le constat dans la file de revue   |
| double_lecture     | les écarts critiques sont relus par un second appel (mode LLM)        |
"""

from __future__ import annotations

from dataclasses import dataclass, field

import re

from rapidfuzz import fuzz

from .controles.contexte import Contexte
from .controles.regles import evaluer_par_regle
from .referentiel import Controle, Loi, numero_article
from .schemas import ConstatPropose, ResultatGardeFou
from .texte import compacter

PRIORITE_PAR_GRAVITE = {"critique": 1, "majeure": 3, "mineure": 5}
# Ancre recopiée par le modèle en tête de sa citation : « [POL-p1-§8] Améliorer nos services. »
ANCRE_EN_TETE = re.compile(r"^\s*\[?([A-Z]{3}-p\d+-§\d+)\]?\s*[:—–-]?\s*")


@dataclass
class ConstatVerifie:
    constat: ConstatPropose
    garde_fous: list[ResultatGardeFou] = field(default_factory=list)
    citation_verifiee: bool = True
    priorite: int = 5


def _verifier_articles(constat: ConstatPropose, controle: Controle, loi: Loi) -> list[ResultatGardeFou]:
    resultats = []
    existants, inexistants = [], []
    for ref in constat.articles_cites:
        (existants if loi.existe(ref) else inexistants).append(ref)
    resultats.append(
        ResultatGardeFou(
            nom="article_existant",
            ok=not inexistants,
            detail=f"Articles inexistants retirés : {', '.join(inexistants)}" if inexistants else "Tous les articles cités existent.",
        )
    )
    autorises = {numero_article(r) for r in controle.articles + controle.articles_connexes}
    pertinents = [r for r in existants if numero_article(r) in autorises]
    hors_sujet = [r for r in existants if numero_article(r) not in autorises]
    resultats.append(
        ResultatGardeFou(
            nom="article_pertinent",
            ok=not hors_sujet,
            detail=f"Articles hors du contrôle retirés : {', '.join(hors_sujet)}" if hors_sujet else "Articles conformes au contrôle.",
        )
    )
    constat.articles_cites = pertinents
    if controle.nature == "bonne_pratique":
        ok = not constat.articles_cites
        constat.articles_cites = []
        constat.references_bonnes_pratiques = list(controle.references_bonnes_pratiques)
        resultats.append(
            ResultatGardeFou(
                nom="bonne_pratique",
                ok=ok,
                detail="Recommandation : aucun article présenté comme obligation." if ok else "Articles retirés : un contrôle de bonne pratique n'en cite pas.",
            )
        )
    elif not constat.articles_cites and constat.verdict in ("ecart", "a_verifier_humain"):
        # Un écart à une obligation légale doit toujours citer sa base juridique.
        constat.articles_cites = list(controle.articles)
        resultats.append(ResultatGardeFou(nom="article_pertinent", ok=False, detail="Articles du contrôle rétablis."))
    return resultats


def _verifier_extrait(constat: ConstatPropose, ctx: Contexte, seuil: float) -> tuple[ResultatGardeFou, bool]:
    ex = constat.extrait_document
    if not ex.passage:
        return ResultatGardeFou(nom="extrait_reel", ok=True, detail="Constat d'absence : pas de passage à vérifier."), True
    en_tete = ANCRE_EN_TETE.match(ex.passage)
    if en_tete and ex.passage[en_tete.end():].strip():
        ex.passage = ex.passage[en_tete.end():].strip()
        ex.localisation = ex.localisation or en_tete.group(1)
    passage = compacter(ex.passage)
    ancre = (ex.localisation or "").strip("[] ")
    candidats = []
    seg = ctx.segment(ancre) if ancre else None
    if seg is not None:
        candidats.append(seg)
    candidats += [s for s in ctx.segments if s is not seg and (not ex.document or s.document_type == ex.document)]
    meilleur, meilleur_seg = 0.0, None
    for s in candidats:
        score = fuzz.partial_ratio(passage, compacter(s.texte)) if len(passage) <= len(s.texte) + 5 else fuzz.ratio(passage, compacter(s.texte))
        if score > meilleur:
            meilleur, meilleur_seg = score, s
        if s is seg and score >= seuil:
            break
    if meilleur >= seuil and meilleur_seg is not None:
        if meilleur_seg is not seg:
            ex.localisation = meilleur_seg.ancre
            ex.document = meilleur_seg.document_type
            return ResultatGardeFou(nom="extrait_reel", ok=True, detail=f"Passage retrouvé ({meilleur:.0f} %), ancre corrigée en {meilleur_seg.ancre}."), True
        return ResultatGardeFou(nom="extrait_reel", ok=True, detail=f"Passage retrouvé ({meilleur:.0f} %)."), True
    return ResultatGardeFou(nom="extrait_reel", ok=False, detail=f"Passage introuvable dans le document (meilleure similarité {meilleur:.0f} %)."), False


def _verifier_piece(constat: ConstatPropose, controle: Controle, ctx: Contexte) -> ResultatGardeFou | None:
    """Un écart d'absence (sans passage) n'est pas établi si les règles jugent l'information
    invérifiable parce qu'un document où elle se trouve d'habitude n'a pas été fourni.
    Les règles le savent déjà (regles.absent) ; ce garde-fou l'impose aussi au modèle."""
    if constat.verdict != "ecart" or constat.extrait_document.passage or controle.id == "REG-01":
        return None  # REG-01 : l'absence du registre est elle-même l'écart
    non_fournis = [d for d in controle.documents if d != "annexes" and not ctx.a_document(d)]
    if not non_fournis or evaluer_par_regle(ctx, controle).verdict != "information_manquante":
        return None
    constat.verdict = "information_manquante"
    constat.constat += f" [Pièce non fournie : {', '.join(non_fournis)} ; l'absence ne prouve pas l'écart.]"
    return ResultatGardeFou(
        nom="piece_manquante", ok=False,
        detail=f"Écart d'absence ramené à « information manquante » : {', '.join(non_fournis)} non fourni(s).",
    )


def verifier(
    constat: ConstatPropose,
    controle: Controle,
    ctx: Contexte,
    loi: Loi,
    seuil_extrait: float = 90.0,
    seuil_confiance: float = 0.6,
) -> ConstatVerifie:
    """Applique les garde-fous déterministes (la double lecture est faite à part, en mode LLM)."""
    resultats = _verifier_articles(constat, controle, loi)
    extrait, citation_ok = _verifier_extrait(constat, ctx, seuil_extrait)
    resultats.append(extrait)
    if not citation_ok and constat.verdict == "ecart":
        constat.verdict = "a_verifier_humain"
        constat.constat += " [Citation non vérifiée : à contrôler.]"
    piece = _verifier_piece(constat, controle, ctx)
    if piece is not None:
        resultats.append(piece)

    if controle.verdict_par_defaut and constat.verdict == "ecart":
        constat.verdict = controle.verdict_par_defaut
        resultats.append(ResultatGardeFou(nom="point_delicat", ok=True, detail="Écart sur un point délicat : décision réservée à l'humain."))

    priorite = PRIORITE_PAR_GRAVITE.get(controle.gravite, 5)
    if constat.verdict in ("conforme", "non_applicable"):
        priorite = 9
    if constat.verdict == "a_verifier_humain":
        priorite = max(1, priorite - 1)  # un point délicat passe juste avant les écarts de même gravité
    if constat.confiance < seuil_confiance and constat.verdict not in ("conforme", "non_applicable"):
        priorite = max(1, priorite - 1)
        resultats.append(ResultatGardeFou(nom="confiance", ok=False, detail=f"Confiance {constat.confiance:.2f} < {seuil_confiance} : remonté dans la file."))
    return ConstatVerifie(constat=constat, garde_fous=resultats, citation_verifiee=citation_ok, priorite=priorite)
