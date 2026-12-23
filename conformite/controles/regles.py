"""Étape 5b : les 66 contrôles en version « règles et heuristiques ».

- Contrôles de méthode « regle » : ces fonctions font foi, même avec un LLM configuré.
- Contrôles « llm » et « mixte » : ces fonctions servent en mode hors ligne, et
  d'indices pour le modèle quand il est configuré.

Chaque fonction reçoit le contexte (segments, champs du formulaire, fiche, indicateurs)
et le contrôle de la grille, et renvoie un ConstatPropose. Quand un écart repose sur
un passage, la preuve est la phrase exacte du document, avec son ancre.

Pour ajouter ou corriger un contrôle : modifier la fonction décorée par @controle("ID").
"""

from __future__ import annotations

import re
from typing import Callable

from rapidfuzz import fuzz

from ..extraction import donnee_listee, droits_mentionnes, segments_donnees, sensibles_detectees, services_etrangers, sources_donnees
from ..referentiel import Controle
from ..schemas import ConstatPropose, ExtraitDocument
from ..texte import Correspondance, SegmentVue, apres_deux_points, chercher, compacter, contient, phrase_autour
from . import motifs as M
from .contexte import VALEUR_VIDE, Contexte, est_rubrique

Regle = Callable[[Contexte, Controle], ConstatPropose]
REGISTRE: dict[str, Regle] = {}

DOCS = ["registre", "politique", "annexes"]  # documents qui décrivent le traitement
INFO = ["politique", "formulaire"]  # documents qui informent les personnes


def controle(*identifiants: str):
    def enregistrer(fonction: Regle) -> Regle:
        for i in identifiants:
            REGISTRE[i] = fonction
        return fonction

    return enregistrer


# --- Construction des constats ----------------------------------------------------

def preuve_segment(seg: SegmentVue) -> Correspondance:
    return Correspondance(seg, seg.texte.strip(), "", 0, len(seg.texte))


def _constat(c: Controle, verdict: str, texte: str, preuve: Correspondance | None, confiance: float, correction: str | None = None):
    extrait = ExtraitDocument()
    if preuve is not None:
        extrait = ExtraitDocument(document=preuve.segment.document_type, passage=preuve.phrase, localisation=preuve.segment.ancre)
    if verdict in ("ecart", "information_manquante", "a_verifier_humain") and correction is None:
        correction = c.correction_type
    return ConstatPropose(
        controle_id=c.id,
        verdict=verdict,
        constat=texte,
        extrait_document=extrait,
        articles_cites=list(c.articles),
        references_bonnes_pratiques=list(c.references_bonnes_pratiques),
        correction_proposee=correction,
        confiance=confiance,
    )


def conforme(c, texte, preuve=None, confiance=0.75):
    return _constat(c, "conforme", texte, preuve, confiance)


def ecart(c, texte, preuve=None, confiance=0.7, correction=None):
    return _constat(c, "ecart", texte, preuve, confiance, correction)


def manquant(c, texte, confiance=0.6):
    return _constat(c, "information_manquante", texte, None, confiance)


def a_verifier(c, texte, preuve=None, confiance=0.5):
    return _constat(c, "a_verifier_humain", texte, preuve, confiance)


def absent(ctx, c, quoi: str, types: list[str], confiance=0.7, preuve=None):
    """Constat d'absence. Il ne cite que les documents réellement lus. Si un document où
    l'information se trouve d'habitude n'a pas été fourni, l'absence ne prouve rien :
    information manquante, pas écart. Les annexes sont facultatives et ne comptent pas."""
    lus = [t for t in types if ctx.a_document(t)]
    non_fournis = [t for t in types if t != "annexes" and not ctx.a_document(t)]
    if not lus:
        return manquant(c, f"Impossible de vérifier la présence {quoi} : {', '.join(non_fournis or types)} non fourni(s).")
    if non_fournis:
        return manquant(
            c, f"Aucune mention {quoi} dans : {', '.join(lus)}. À vérifier dans : {', '.join(non_fournis)} (non fourni).",
            confiance=min(confiance, 0.6),
        )
    return ecart(c, f"Aucune mention {quoi} dans : {', '.join(lus)}.", preuve, confiance)


def non_evalue(c: Controle) -> ConstatPropose:
    return a_verifier(
        c,
        "Contrôle qui demande un jugement du modèle de langage. En mode hors ligne, un humain doit l'examiner.",
        confiance=0.0,
    )


def evaluer_par_regle(ctx: Contexte, c: Controle) -> ConstatPropose:
    """Point d'entrée : vérifie que les documents utiles sont là, puis applique la règle."""
    utiles = [d for d in c.documents if d != "annexes"]
    if c.id != "REG-01" and utiles and not any(ctx.a_document(d) for d in utiles):
        return manquant(c, f"Documents nécessaires non fournis : {', '.join(utiles)}.")
    regle = REGISTRE.get(c.id)
    if regle is None:
        return non_evalue(c)
    return regle(ctx, c)


# --- CHP : champ d'application ------------------------------------------------------

@controle("CHP-01")
def _chp01(ctx, c):
    p = ctx.premier(M.EXCLUSION, ["registre", "politique"])
    if p:
        return a_verifier(c, "Le document invoque une exclusion du champ de la loi (art. 3) : à confirmer.", p)
    return conforme(c, "Aucune exclusion invoquée : la loi n° 2024/017 s'applique au traitement.", confiance=0.8)


@controle("CHP-02")
def _chp02(ctx, c):
    for secteur, motif in M.SECTEURS.items():
        p = ctx.premier(motif, ["registre", "politique"])
        if p:
            return a_verifier(c, f"Traitement lié au domaine « {secteur} » : des textes spécifiques peuvent s'ajouter (art. 72).", p)
    return conforme(c, "Aucun domaine à régime spécifique détecté.", confiance=0.7)


# --- FRM : formalités préalables -----------------------------------------------------

@controle("FRM-01")
def _frm01(ctx, c):
    p = ctx.premier(M.AUTORISATION_EN_COURS, ["registre", "annexes"])
    if p:
        return a_verifier(c, "Autorisation indiquée « en cours » : vérifier son obtention avant la mise en œuvre.", p)
    p = ctx.premier(M.AUTORISATION_NUMERO + M.GARANTIES_APPROPRIEES, ["registre", "annexes"])
    if p:
        return conforme(c, "Le registre mentionne une autorisation de l'Autorité ou des garanties appropriées.", p, 0.85)
    rubrique = ctx.premier([r"autorisation"], ["registre"])
    return ecart(c, "Aucun numéro d'autorisation de l'Autorité ni document de garanties appropriées dans le registre.", rubrique, 0.8)


@controle("FRM-02")
def _frm02(ctx, c):
    i = ctx.indicateurs
    libelles = {
        "sensibles": "données sensibles", "mineurs": "mineurs", "profilage": "profilage",
        "decision_auto": "décision automatisée", "surveillance": "surveillance ou géolocalisation",
        "interconnexion": "interconnexion", "transfert": "transfert hors du Cameroun",
    }
    raisons = [v for k, v in libelles.items() if i.get(k)]
    p = ctx.premier(M.ANALYSE_IMPACT, ["registre", "annexes"])
    if p:
        return conforme(c, f"Évaluation d'impact mentionnée (indicateurs : {', '.join(raisons)}).", p, 0.8)
    return ecart(c, f"Indicateurs de risque élevé ({', '.join(raisons)}) sans évaluation d'impact mentionnée.", confiance=0.7)


@controle("FRM-03")
def _frm03(ctx, c):
    p = ctx.premier(M.ANALYSE_RISQUE, ["registre", "annexes"])
    if p:
        return conforme(c, "Une évaluation des risques est mentionnée.", p, 0.8)
    return absent(ctx, c, "d'une évaluation du risque", ["registre", "annexes"])


@controle("FRM-04")
def _frm04(ctx, c):
    p = ctx.premier(M.CERTIFICATION, DOCS)
    if p:
        return conforme(c, "Une certification est mentionnée.", p, 0.7)
    return ecart(c, "Aucune certification mentionnée. À trancher selon l'état du mécanisme de l'Autorité (art. 34).", confiance=0.4)


# --- FIN : finalité ------------------------------------------------------------------

def _segments_finalite(ctx: Contexte, types) -> list[SegmentVue]:
    segs = ctx.section(M.TITRE_FINALITE, types)
    if not segs:
        segs = [x.segment for x in ctx.chercher(M.FINALITE_PHRASE, types)]
    return segs


@controle("FIN-01")
def _fin01(ctx, c):
    segs = _segments_finalite(ctx, ["registre", "politique"])
    if not segs:
        return ecart(c, "Aucune finalité n'est indiquée dans le registre ni dans la politique.", confiance=0.75)
    vagues = chercher(segs, M.FINALITES_VAGUES)
    if vagues:
        return ecart(c, "Finalité vague ou ouverte : elle ne dit pas précisément à quoi servent les données.", vagues[0], 0.75)
    return conforme(c, f"{len(segs)} élément(s) de finalité formulé(s) précisément.", preuve_segment(segs[0]), 0.65)


@controle("FIN-02")
def _fin02(ctx, c):
    p = ctx.premier([r"surveiller (les|leurs) opinions", r"discrimin", r"fichage", r"liste noire"], DOCS)
    if p:
        return ecart(c, "Finalité potentiellement illicite ou portant atteinte aux libertés.", p, 0.6)
    return conforme(c, "Aucune finalité manifestement illicite détectée par les règles (jugement fin : mode LLM).", confiance=0.5)


@controle("FIN-03")
def _fin03(ctx, c):
    reg = [s for s in _segments_finalite(ctx, ["registre"]) if s.genre != "titre"]
    pol = [s for s in _segments_finalite(ctx, ["politique"]) if s.genre != "titre"]
    if not reg or not pol:
        return manquant(c, "Les finalités doivent figurer à la fois dans le registre et dans la politique pour être comparées.")
    textes_reg = [compacter(apres_deux_points(s.texte) or s.texte) for s in reg]
    for s in pol:
        texte = compacter(apres_deux_points(s.texte) if est_rubrique(s) else s.texte)
        if len(texte) < 12:
            continue
        meilleur = max(fuzz.token_set_ratio(texte, t) for t in textes_reg)
        if meilleur < 55:
            return ecart(c, "Finalité annoncée dans la politique sans équivalent dans le registre.", preuve_segment(s), 0.55)
    return conforme(c, "Les finalités de la politique se retrouvent dans le registre.", confiance=0.6)


@controle("FIN-04")
def _fin04(ctx, c):
    p = ctx.premier_affirmatif(M.REUTILISATION, ["politique", "registre", "formulaire"])
    if p:
        return ecart(c, "Réutilisation des données annoncée sans lien évident avec la finalité de collecte.", p, 0.7)
    return conforme(c, "Aucune réutilisation incompatible annoncée.", confiance=0.6)


# --- BAS : base légale et consentement -------------------------------------------------

BASES = M.BASE_CONSENTEMENT + M.BASE_OBLIGATION + M.BASE_INTERET_PUBLIC + M.BASE_SANTE + M.BASE_INTERET_LEGITIME + M.BASE_CONTRAT


@controle("BAS-01")
def _bas01(ctx, c):
    section = ctx.section(M.TITRE_BASE, DOCS)
    p = (chercher(section, BASES) or [None])[0] or ctx.premier(BASES, ["registre", "politique"])
    if p:
        return conforme(c, "Une base légale est indiquée.", p, 0.7)
    return absent(ctx, c, "de base légale", ["registre", "politique"], 0.8)


@controle("BAS-02")
def _bas02(ctx, c):
    p = ctx.premier(M.BASE_INTERET_LEGITIME + M.BASE_CONTRAT, ["registre", "politique"])
    if p:
        return ecart(c, "Base légale non prévue par l'art. 9 de la loi camerounaise (notion issue du RGPD).", p, 0.85)
    return conforme(c, "Les bases légales invoquées font partie de celles de l'art. 9.", confiance=0.7)


@controle("BAS-03")
def _bas03(ctx, c):
    p = ctx.premier(M.BASE_OBLIGATION, DOCS)
    if p and not re.search(M.REFERENCE_TEXTE, p.segment.norm):
        return ecart(c, "« Obligation légale » invoquée sans référence au texte qui l'impose.", p, 0.7)
    p2 = ctx.premier(M.BASE_INTERET_PUBLIC, DOCS)
    if p2:
        return a_verifier(c, "« Mission d'intérêt public » invoquée : vérifier que l'organisme a un mandat public.", p2)
    return conforme(c, "L'exception invoquée est accompagnée de sa référence.", p, 0.6)


def _cases_consentement(ctx):
    return [ch for ch in ctx.champs if ch.type == "checkbox" and contient(ch.libelle, [r"j'accepte", r"consen", r"autoris", r"accord"])]


@controle("BAS-04")
def _bas04(ctx, c):
    precochees = [ch for ch in ctx.champs if ch.type == "checkbox" and ch.coche]
    if precochees:
        ch = precochees[0]
        return ecart(c, f"Case pré-cochée « {ch.libelle} » : un consentement doit être un acte positif.", ctx.segment_du_champ(ch), 0.9)
    p = ctx.premier(M.CONSENTEMENT_IMPLICITE, ["formulaire", "politique"])
    if p:
        return ecart(c, "Consentement déduit d'une action de la personne (consentement implicite).", p, 0.85)
    cases = _cases_consentement(ctx)
    if not ctx.a_document("formulaire"):
        return manquant(c, "Formulaire non fourni : impossible de vérifier le recueil du consentement.")
    if not cases:
        return ecart(c, "Le consentement est la base déclarée mais le formulaire ne le recueille pas.", confiance=0.6)
    finalites = ctx.fiche.valeur("finalites") or []
    if len(cases) == 1 and isinstance(finalites, list) and len(finalites) >= 3 and ctx.indicateurs.get("prospection"):
        return ecart(c, "Un seul consentement couvre plusieurs finalités, dont la prospection (non spécifique).", ctx.segment_du_champ(cases[0]), 0.55)
    return conforme(c, "Consentement recueilli par case(s) à cocher non pré-cochée(s).", ctx.segment_du_champ(cases[0]), 0.75)


@controle("BAS-05")
def _bas05(ctx, c):
    p = ctx.premier(M.RETRAIT_CONSENTEMENT, INFO)
    if p:
        return conforme(c, "Les modalités de retrait du consentement sont indiquées.", p, 0.75)
    return absent(ctx, c, "des modalités de retrait du consentement", INFO)


@controle("BAS-06")
def _bas06(ctx, c):
    p = ctx.premier(M.CONSENTEMENT_PARENTAL, INFO)
    if p:
        return conforme(c, "Le consentement des parents ou du représentant légal est recueilli.", p, 0.75)
    contexte = ctx.premier(M.MINEURS)
    return ecart(c, "Des mineurs sont concernés mais aucun recueil du consentement des parents ou du représentant légal n'apparaît.", contexte, 0.75)


@controle("BAS-07")
def _bas07(ctx, c):
    cases = [ch for ch in ctx.champs if ch.type == "checkbox" and contient(ch.libelle, M.PROSPECTION + [r"partenaires"])]
    precochee = next((ch for ch in cases if ch.coche), None)
    if precochee:
        return ecart(c, f"Consentement à la prospection pré-coché : « {precochee.libelle} ».", ctx.segment_du_champ(precochee), 0.9)
    if cases:
        return conforme(c, "Une case distincte et non pré-cochée recueille le consentement à la prospection.", ctx.segment_du_champ(cases[0]), 0.8)
    tiers = ctx.premier_affirmatif(M.TIERS_PROSPECTION)
    propre = ctx.premier(M.PROSPECTION, ["formulaire", "politique"])
    if tiers:
        texte = "Données communiquées à des tiers pour leur propre prospection, sans consentement distinct."
        if propre and propre.segment is not tiers.segment:
            texte += f" La prospection directe ({propre.segment.ancre}) n'a pas non plus de consentement spécifique."
        return ecart(c, texte, tiers, 0.75)
    return ecart(c, "Prospection prévue sans recueil d'un consentement spécifique.", propre, 0.65)


# --- MIN : minimisation et qualité ------------------------------------------------------

def _donnees_suspectes(ctx) -> list[tuple[str, Correspondance | None]]:
    """Données dont la nécessité doit être justifiée, avec la preuve : champ du formulaire
    ou liste des données collectées (registre, section « Quelles données ? » de la politique)."""
    trouves = []
    for nom, motif in M.CHAMPS_SUSPECTS.items():
        champs = ctx.champs_correspondants(motif)
        if champs:
            trouves.append((nom, ctx.segment_du_champ(champs[0])))
            continue
        corr = donnee_listee(ctx, motif)
        if corr:
            trouves.append((nom, corr))
    return trouves


def _donnees_connues(ctx) -> bool:
    return bool(ctx.champs) or bool(segments_donnees(ctx))


def _lues_dans(ctx) -> str:
    return f"les données listées ({', '.join(sources_donnees(ctx))})"


@controle("MIN-01")
def _min01(ctx, c):
    if not _donnees_connues(ctx):
        return manquant(c, "Ni champ de formulaire lisible, ni liste des données collectées : impossible d'évaluer la minimisation.")
    suspects = _donnees_suspectes(ctx)
    if suspects:
        noms = ", ".join(n for n, _ in suspects)
        preuve = next((p for _, p in suspects if p), None)
        return ecart(c, f"Données dont la nécessité doit être justifiée par une finalité : {noms}.", preuve, 0.5)
    return conforme(c, f"Aucune donnée manifestement excessive dans {_lues_dans(ctx)}.", confiance=0.5 if ctx.champs else 0.4)


@controle("MIN-02")
def _min02(ctx, c):
    suspects = _donnees_suspectes(ctx)
    sens = list(sensibles_detectees(ctx))
    if suspects or sens:
        noms = ", ".join([n for n, _ in suspects] + sens)
        preuve = next((p for _, p in suspects if p), None)
        return ecart(c, f"Données collectées auprès de mineurs dont la nécessité n'est pas établie : {noms}.", preuve, 0.6)
    if not _donnees_connues(ctx):
        return manquant(c, "Ni champ de formulaire lisible, ni liste des données collectées : impossible de vérifier les données des mineurs.")
    return conforme(c, f"Aucune donnée manifestement non nécessaire collectée auprès des mineurs dans {_lues_dans(ctx)}.", confiance=0.5)


@controle("MIN-03")
def _min03(ctx, c):
    saisis = [ch for ch in ctx.champs if ch.type not in ("checkbox", "radio")]
    if not saisis:
        return manquant(c, "Aucun champ de saisie lisible dans le formulaire.")
    if any(ch.obligatoire for ch in saisis) or ctx.present([r"obligatoire", r"facultatif"], ["formulaire"]):
        return conforme(c, "Le formulaire distingue les champs obligatoires.", ctx.premier([r"obligatoire", r"facultatif", r"\*"], ["formulaire"]), 0.8)
    return ecart(c, "Aucun champ n'est marqué obligatoire ou facultatif.", confiance=0.75)


@controle("MIN-04")
def _min04(ctx, c):
    p = ctx.premier(M.MISE_A_JOUR, ["politique", "registre"])
    if p:
        return conforme(c, "La mise à jour ou la correction des données est prévue.", p, 0.7)
    return absent(ctx, c, "d'un moyen de mise à jour ou de correction des données", ["politique", "registre"], 0.6)


@controle("MIN-05")
def _min05(ctx, c):
    for motif in M.CHAMPS_DISCRIMINANTS:
        champs = ctx.champs_correspondants(motif)
        if champs:
            return a_verifier(
                c,
                f"Le formulaire collecte « {champs[0].libelle} », critère que l'art. 17 interdit de prendre en compte : "
                "vérifier qu'il n'influence aucune décision.",
                ctx.segment_du_champ(champs[0]),
                0.6,
            )
        corr = donnee_listee(ctx, motif)
        if corr:
            return a_verifier(
                c,
                "La liste des données collectées comprend un critère que l'art. 17 interdit de prendre en compte : "
                "vérifier qu'il n'influence aucune décision.",
                corr,
                0.6,
            )
    if not _donnees_connues(ctx):
        return manquant(c, "Ni champ de formulaire lisible, ni liste des données collectées : impossible de vérifier les critères collectés.")
    return conforme(c, f"Aucun critère discriminant dans {_lues_dans(ctx)}.", confiance=0.7 if ctx.champs else 0.6)


# --- SEN : données sensibles --------------------------------------------------------------

@controle("SEN-01")
def _sen01(ctx, c):
    sens = sensibles_detectees(ctx)
    if sens:
        preuve = next((v for v in sens.values() if v), None)
        return ecart(
            c,
            f"Données sensibles collectées : {', '.join(sens)}. Consentement exprès requis ; licéité à confirmer (art. 48 et 66).",
            preuve,
            0.8,
        )
    if not _donnees_connues(ctx):
        return manquant(c, "Ni champ de formulaire lisible, ni liste des données collectées : impossible de vérifier la présence de données sensibles.")
    return conforme(c, f"Aucune donnée sensible dans {_lues_dans(ctx)}.", confiance=0.65 if ctx.champs else 0.55)


@controle("SEN-02")
def _sen02(ctx, c):
    p = ctx.premier(M.BANCAIRE)
    auto = ctx.premier([r"autorisation.{0,100}(cobac|beac|ministere des finances|administrations? competentes?)"], DOCS)
    if auto:
        return conforme(c, "Une autorisation des administrations compétentes est mentionnée.", auto, 0.7)
    return ecart(c, "Données de transactions bancaires traitées sans autorisation mentionnée des administrations compétentes.", p, 0.6)


# --- CON : durée de conservation -----------------------------------------------------------

_NOMBRES = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "dix": 10}


def _durees(ctx, types) -> list[tuple[float, Correspondance]]:
    """Durées chiffrées liées à la conservation, converties en années."""
    trouvees = []
    for s in ctx.segs(types):
        if not re.search(r"conserv|archiv|supprim|duree|garde", s.norm):
            continue
        for m in re.finditer(M.DUREE_CHIFFREE, s.norm):
            n = _NOMBRES.get(m.group(1), None) if not m.group(1).isdigit() else int(m.group(1))
            if n is None:
                continue
            unite = m.group(2)
            annees = n if unite.startswith(("an", "annee")) else n / 12 if unite == "mois" else n / 365 if unite.startswith("jour") else n / 52
            trouvees.append((annees, Correspondance(s, phrase_autour(s.texte, m.start(), m.end()), M.DUREE_CHIFFREE, m.start(), m.end())))
    return trouvees


@controle("CON-01")
def _con01(ctx, c):
    p = ctx.premier(M.DUREE_VAGUE, DOCS)
    if p:
        return ecart(c, "Durée de conservation indéterminée.", p, 0.85)
    durees = _durees(ctx, DOCS)
    if durees:
        return conforme(c, "Une durée de conservation chiffrée est indiquée.", durees[0][1], 0.75)
    return absent(ctx, c, "de durée de conservation", ["registre", "politique"], 0.8)


@controle("CON-02")
def _con02(ctx, c):
    durees = _durees(ctx, DOCS)
    if not durees:
        return manquant(c, "Aucune durée chiffrée à évaluer (voir CON-01).", 0.5)
    longue = max(durees, key=lambda d: d[0])
    if longue[0] > 10:
        return ecart(c, "Durée de conservation de plus de 10 ans : à justifier par la finalité.", longue[1], 0.5)
    return conforme(c, "Durées a priori proportionnées ; plafonds à confirmer avec le référentiel de l'Autorité (art. 28).", longue[1], 0.5)


@controle("CON-03")
def _con03(ctx, c):
    annexe = {round(a, 2) for a, _ in _durees(ctx, ["annexes"])}
    autres = _durees(ctx, ["registre", "politique"])
    if not annexe:
        return manquant(c, "L'autorisation jointe ne précise pas de durée lisible.")
    divergente = next((d for d in autres if round(d[0], 2) not in annexe), None)
    if divergente:
        return ecart(c, "Durée différente de celle fixée dans l'autorisation.", divergente[1], 0.6)
    return conforme(c, "Les durées annoncées correspondent à l'autorisation.", confiance=0.6)


@controle("CON-04")
def _con04(ctx, c):
    p = ctx.premier(M.ARCHIVAGE, DOCS)
    ok = ctx.premier(M.FINS_ARCHIVAGE_OK, DOCS)
    if ok:
        return conforme(c, "La conservation prolongée est limitée à des fins historiques, statistiques ou de recherche.", ok, 0.7)
    return ecart(c, "Archivage ou conservation prolongée sans fin historique, statistique ou de recherche.", p, 0.65)


@controle("CON-05")
def _con05(ctx, c):
    p = ctx.premier(
        [
            r"(a l'issue|au terme|a l'expiration|a l'echeance|passe ce delai|au-dela de (ce|cette)).{0,100}(supprim|anonymis|detrui|effac)",
            r"(supprim|anonymis|detrui|effac)\w*.{0,80}(a l'issue|au terme|a l'expiration|a l'echeance)",
        ],
        DOCS,
    )
    if p:
        return conforme(c, "Le sort des données à l'échéance est prévu.", p, 0.7)
    return ecart(c, "Le sort des données à l'échéance (suppression, anonymisation) n'est pas indiqué.", confiance=0.6)


# --- INF : information des personnes --------------------------------------------------------

@controle("INF-01")
def _inf01(ctx, c):
    contact = ctx.premier([M.CONTACT], INFO)
    titre = ctx.premier(M.TITRE_RESPONSABLE, INFO)
    if contact:
        return conforme(c, "L'identité et les coordonnées du responsable sont indiquées.", titre or contact, 0.7)
    return ecart(c, "Identité ou coordonnées du responsable absentes de l'information.", titre, 0.75)


@controle("INF-02")
def _inf02(ctx, c):
    fin = ctx.premier(M.TITRE_FINALITE + M.FINALITE_PHRASE, INFO)
    cat = ctx.premier(M.TITRE_CATEGORIES, INFO)
    manque = [n for n, v in (("finalités", fin), ("catégories de données", cat)) if not v]
    if not manque:
        return conforme(c, "Finalités et catégories de données sont annoncées.", fin, 0.75)
    return ecart(c, f"Information incomplète : {', '.join(manque)} non annoncé(es).", fin or cat, 0.7)


@controle("INF-03")
def _inf03(ctx, c):
    section = ctx.section(M.TITRE_DESTINATAIRES, ["politique"])
    if not section:
        return absent(ctx, c, "des destinataires", ["politique"], 0.7)
    vagues = chercher(section, M.DESTINATAIRES_VAGUES)
    if vagues:
        return ecart(c, "Destinataires désignés de façon vague.", vagues[0], 0.7)
    return conforme(c, "Les destinataires sont indiqués.", preuve_segment(section[0]), 0.7)


@controle("INF-04")
def _inf04(ctx, c):
    droits = droits_mentionnes(ctx)
    manquants = [d for d, v in droits.items() if not v]
    etrangere = ctx.premier(M.AUTORITE_ETRANGERE, INFO)
    if etrangere:
        texte = "La réclamation est renvoyée vers une autorité étrangère au lieu de l'Autorité camerounaise de protection des données."
        if manquants:
            texte += f" Droits non mentionnés : {', '.join(manquants)}."
        return ecart(c, texte, etrangere, 0.9)
    if manquants:
        return ecart(c, f"Droits non mentionnés : {', '.join(manquants)}.", confiance=0.75)
    return conforme(c, "Les 12 droits de l'art. 21 sont mentionnés.", confiance=0.7)


@controle("INF-05")
def _inf05(ctx, c):
    p = ctx.premier(M.REFUS_FICHIER, INFO)
    if p:
        return conforme(c, "La possibilité de refuser de figurer au fichier est indiquée.", p, 0.8)
    return absent(ctx, c, "de la possibilité de refuser de figurer au fichier", INFO, 0.8)


@controle("INF-06")
def _inf06(ctx, c):
    durees = _durees(ctx, ["politique"])
    if durees:
        return conforme(c, "La durée de conservation est annoncée.", durees[0][1], 0.75)
    vague = ctx.premier(M.DUREE_VAGUE, ["politique"])
    if vague:
        return conforme(c, "Une durée est annoncée mais reste indéterminée : voir CON-01.", vague, 0.5)
    return absent(ctx, c, "de la durée de conservation", ["politique"], 0.8)


@controle("INF-07")
def _inf07(ctx, c):
    p = ctx.premier(M.TRANSFERT_DECLARE, ["politique"])
    if p:
        return conforme(c, "Les transferts hors du Cameroun sont annoncés.", p, 0.7)
    etrangers = services_etrangers(ctx)
    preuve = next(iter(etrangers.values()), None)
    return ecart(c, "Un transfert hors du Cameroun existe mais n'est pas annoncé aux personnes.", preuve, 0.7)


@controle("INF-08")
def _inf08(ctx, c):
    p = ctx.premier([r"logique", r"criteres (utilises|retenus|pris en compte)"], ["politique"])
    if p:
        return conforme(c, "La logique de la décision automatisée est expliquée.", p, 0.6)
    preuve = ctx.premier_affirmatif(M.PROFILAGE + M.DECISION_AUTO)
    return ecart(c, "La logique et les conséquences de la décision automatisée ne sont pas expliquées.", preuve, 0.7)


@controle("INF-09")
def _inf09(ctx, c):
    if not ctx.a_document("formulaire"):
        return manquant(c, "Formulaire non fourni : impossible de vérifier l'information au moment de la collecte.")
    p = ctx.premier(M.INFO_AU_FORMULAIRE, ["formulaire"])
    if p:
        return conforme(c, "Le formulaire informe les personnes ou renvoie vers la politique.", p, 0.75)
    return ecart(c, "Le formulaire ne contient ni mention d'information ni lien vers la politique de confidentialité.", confiance=0.8)


# --- DRT : exercice des droits ---------------------------------------------------------------

@controle("DRT-01")
def _drt01(ctx, c):
    excessif = ctx.premier(M.JUSTIFICATIFS_EXCESSIFS, ["politique"])
    if excessif:
        return ecart(c, "Justificatifs disproportionnés exigés pour exercer ses droits.", excessif, 0.7)
    section = ctx.section([r"vos droits", r"exercer", r"contact"], ["politique"])
    canal = (chercher(section, [M.CANAL_DROITS]) or [None])[0] or ctx.premier([M.CANAL_DROITS], ["politique"])
    if canal:
        return conforme(c, "Un canal permet d'exercer ses droits.", canal, 0.7)
    return absent(ctx, c, "d'un canal pour exercer ses droits (e-mail, adresse)", ["politique"], 0.75)


@controle("DRT-02")
def _drt02(ctx, c):
    frais = [x for x in ctx.chercher(M.FRAIS, ["politique"]) if re.search(r"acces|copie|portabilit", x.segment.norm)]
    if frais:
        return ecart(c, "Des frais sont demandés pour l'accès ou la portabilité.", frais[0], 0.6)
    return conforme(c, "Aucun frais excessif mentionné pour l'exercice des droits.", confiance=0.6)


def _simple(motifs_, types, ok_texte, ko_quoi, conf=0.7):
    """Fabrique une règle « présent → conforme, absent → écart »."""
    def regle(ctx, c):
        p = ctx.premier(motifs_, types)
        if p:
            return conforme(c, ok_texte, p, conf)
        return absent(ctx, c, ko_quoi, types, conf)

    return regle


controle("DRT-03")(_simple(M.DESINSCRIPTION, INFO, "Un moyen simple de s'opposer à la prospection est prévu.", "d'un moyen de désinscription ou d'opposition à la prospection"))
controle("DRT-04")(_simple(M.EFFACEMENT, ["politique"], "Le droit à l'effacement et sa procédure sont mentionnés.", "d'une procédure d'effacement"))
controle("DRT-05")(_simple(M.LIMITATION, ["politique"], "Le droit à la limitation est mentionné.", "du droit à la limitation", 0.65))
controle("DRT-06")(_simple(M.INTERVENTION_HUMAINE, ["politique"], "Un recours humain contre la décision automatisée est prévu.", "d'une intervention humaine ou d'un recours"))
controle("DRT-07")(_simple(M.POST_MORTEM, ["politique"], "Le sort des données après le décès est prévu.", "des directives post-mortem", 0.6))


# --- PRF : profilage et décisions automatisées ----------------------------------------------

@controle("PRF-01")
def _prf01(ctx, c):
    p = ctx.premier_affirmatif(M.PROFILAGE)
    if p:
        return ecart(c, "Profilage détecté : l'art. 65 le sanctionne pénalement. Licéité à confirmer par un juriste.", p, 0.8)
    return conforme(c, "Aucun profilage détecté.", confiance=0.7)


@controle("PRF-02")
def _prf02(ctx, c):
    consent = ctx.premier(M.CONSENTEMENT_EXPLICITE, INFO)
    if consent:
        return conforme(c, "La décision automatisée repose sur un consentement explicite.", consent, 0.65)
    return ecart(c, "Décision automatisée sans consentement explicite ni texte légal l'autorisant.", ctx.premier_affirmatif(M.DECISION_AUTO), 0.75)


# --- DST : destinataires, sous-traitants, responsables conjoints ------------------------------

@controle("DST-01")
def _dst01(ctx, c):
    p = ctx.premier(M.CONTRAT_SOUS_TRAITANCE, ["registre", "annexes", "politique"])
    if p:
        return conforme(c, "Un contrat de sous-traitance est mentionné.", p, 0.65)
    preuve = ctx.premier_affirmatif(M.SOUS_TRAITANT) or next(iter(services_etrangers(ctx).values()), None)
    return ecart(c, "Recours à un sous-traitant sans contrat de sous-traitance mentionné.", preuve, 0.65)


@controle("DST-02")
def _dst02(ctx, c):
    segs = [x.segment for x in ctx.chercher_affirmatif(M.SOUS_TRAITANT, ["registre", "annexes", "politique"])]
    p = (chercher(segs, M.GARANTIES_SOUS_TRAITANT) or [None])[0]
    if p:
        return conforme(c, "Les garanties du sous-traitant sont documentées.", p, 0.6)
    return ecart(c, "Aucune vérification des garanties de sécurité du sous-traitant n'est documentée.", preuve_segment(segs[0]) if segs else None, 0.6)


controle("DST-03")(_simple(M.CONVENTION, ["registre", "politique", "annexes"], "Une convention de responsabilité conjointe est mentionnée.", "d'une convention entre responsables conjoints"))


@controle("DST-04")
def _dst04(ctx, c):
    pub = ctx.premier_affirmatif(M.PUBLICATION, ["politique", "registre", "formulaire"])
    if pub:
        if re.search(r"consent|accord|autoris", pub.segment.norm):
            return conforme(c, "La publication de données est soumise au consentement.", pub, 0.6)
        return ecart(c, "Publication de données annoncée sans consentement des personnes.", pub, 0.7)
    return conforme(c, "Aucune publication de données annoncée.", confiance=0.6)


# --- TRF : transferts hors du Cameroun ---------------------------------------------------------

@controle("TRF-01")
def _trf01(ctx, c):
    etrangers = services_etrangers(ctx)
    declare = ctx.premier(M.TRANSFERT_DECLARE, ["registre", "politique"])
    if etrangers and not declare:
        preuve = next(iter(etrangers.values()))
        return ecart(c, f"Service(s) hébergé(s) hors du Cameroun utilisé(s) sans transfert déclaré : {', '.join(etrangers)}.", preuve, 0.8)
    if declare:
        return conforme(c, "Les transferts hors du Cameroun sont déclarés.", declare, 0.7)
    return conforme(c, "Aucun transfert ni service étranger détecté.", confiance=0.6)


controle("TRF-02")(_simple(M.AUTORISATION_TRANSFERT, ["registre", "annexes", "politique"], "Le transfert fait l'objet d'une autorisation de l'Autorité.", "d'une autorisation de transfert de l'Autorité", 0.75))
controle("TRF-03")(_simple(M.GARANTIES_TRANSFERT, ["registre", "annexes", "politique"], "Des garanties de transfert sont indiquées.", "de garanties de transfert (art. 32 al. 2)", 0.7))


# --- SEC : sécurité et confidentialité ---------------------------------------------------------

@controle("SEC-01")
def _sec01(ctx, c):
    trouvees = {k: ctx.premier(m, DOCS) for k, m in M.SECURITE.items()}
    presentes = [k for k, v in trouvees.items() if v]
    if len(presentes) >= 2 and (trouvees["chiffrement"] or trouvees["contrôle d'accès"]):
        preuve = trouvees["chiffrement"] or trouvees["contrôle d'accès"]
        return conforme(c, f"Mesures de sécurité décrites : {', '.join(presentes)}.", preuve, 0.75)
    vague = ctx.premier(M.SECURITE_VAGUE, DOCS)
    if vague:
        return ecart(c, "Formule de sécurité générale sans mesure concrète.", vague, 0.75)
    if presentes:
        return ecart(c, f"Mesures de sécurité insuffisamment décrites (seulement : {', '.join(presentes)}).", trouvees[presentes[0]], 0.55)
    return absent(ctx, c, "de mesures de sécurité", DOCS, 0.8)


controle("SEC-02")(_simple(M.HABILITATION, DOCS, "Les accès sont limités aux personnes habilitées.", "de gestion des habilitations ou d'engagement de confidentialité", 0.65))
controle("SEC-03")(_simple(M.JOURNALISATION, DOCS, "Les accès et opérations sont journalisés.", "de journalisation des accès", 0.65))
controle("SEC-04")(_simple(M.SAUVEGARDE, DOCS, "Des sauvegardes sont prévues.", "de sauvegardes", 0.7))


@controle("SEC-05")
def _sec05(ctx, c):
    violation = ctx.chercher(M.VIOLATION, DOCS)
    if not violation:
        return absent(ctx, c, "de procédure en cas de violation de données", DOCS, 0.8)
    # La procédure tient souvent en plusieurs phrases : on lit aussi les segments qui suivent.
    segs = []
    for x in violation:
        i = ctx.segments.index(x.segment)
        segs += [t for t in ctx.segments[i:i + 3] if t.document_type == x.segment.document_type]
    segs += ctx.section([r"violation", r"incident", r"fuite"], DOCS)
    autorite = chercher(segs, M.NOTIF_AUTORITE)
    personnes = chercher(segs, M.NOTIF_PERSONNES)
    condition = chercher(segs, M.NOTIF_CONDITIONNELLE)
    if condition:
        return ecart(c, "L'information des personnes est réservée aux risques élevés, alors que la loi l'impose dans tous les cas (art. 22).", condition[0], 0.8)
    manques = [n for n, v in (("l'Autorité", autorite), ("les personnes concernées", personnes)) if not v]
    if manques:
        return ecart(c, f"La procédure de violation ne prévoit pas d'informer {' ni '.join(manques)}.", violation[0], 0.7)
    return conforme(c, "La procédure prévoit d'informer l'Autorité et les personnes concernées.", autorite[0], 0.7)


@controle("SEC-06")
def _sec06(ctx, c):
    p = ctx.premier(M.REFERENTIEL_AUTORITE, ["registre", "annexes"])
    if p:
        return conforme(c, "Le référentiel ou le rapport annuel à l'Autorité est mentionné.", p, 0.6)
    return ecart(c, "Ni le référentiel de l'Autorité ni le rapport annuel ne sont mentionnés.", confiance=0.4)


# --- INT : interconnexion -------------------------------------------------------------------

@controle("INT-01")
def _int01(ctx, c):
    p = ctx.premier_affirmatif(M.INTERCONNEXION)
    if p and re.search(M.BASE_OBLIGATION[0], p.segment.norm):
        return conforme(c, "L'interconnexion est fondée sur une obligation légale.", p, 0.6)
    return ecart(c, "Interconnexion de fichiers sans obligation légale qui l'impose.", p, 0.65)


@controle("INT-02")
def _int02(ctx, c):
    p = ctx.premier(M.MINIMISATION, DOCS)
    if p:
        return conforme(c, "L'interconnexion est limitée aux données nécessaires.", p, 0.55)
    return ecart(c, "Aucune mesure de minimisation ou de sécurité décrite pour l'interconnexion.", ctx.premier(M.INTERCONNEXION), 0.6)


controle("INT-03")(_simple([r"autorisation.{0,80}interconnexion", r"interconnexion.{0,80}autoris"], ["registre", "annexes"], "L'interconnexion est autorisée par l'Autorité.", "d'une autorisation spécifique pour l'interconnexion", 0.7))


# --- REG : registre ------------------------------------------------------------------------



def _rubrique_renseignee(ctx: Contexte, motif: str) -> bool:
    if ctx.section([motif], ["registre"]):
        valeurs = [s for s in ctx.section([motif], ["registre"]) if not VALEUR_VIDE.match(apres_deux_points(s.texte) if est_rubrique(s) else s.texte)]
        return bool(valeurs)
    for s in ctx.segs(["registre"]):
        if re.search(motif, s.norm):
            if est_rubrique(s) and VALEUR_VIDE.match(apres_deux_points(s.texte)):
                continue
            return True
    return False


@controle("REG-01")
def _reg01(ctx, c):
    if ctx.a_document("registre"):
        return conforme(c, "Une fiche de registre est fournie.", preuve_segment(ctx.segs(["registre"])[0]), 0.9)
    return ecart(c, "Aucune fiche de registre fournie pour ce traitement.", confiance=0.9)


@controle("REG-02")
def _reg02(ctx, c):
    manquantes = [nom for nom, motif in M.REGISTRE_MENTIONS.items() if not _rubrique_renseignee(ctx, motif)]
    if ctx.indicateurs.get("sous_traitant") and not _rubrique_renseignee(ctx, r"sous-traitan|prestataire|hebergeur"):
        manquantes.append("nom du sous-traitant")
    if manquantes:
        return ecart(c, f"Mentions obligatoires absentes ou vides : {', '.join(manquantes)}.", confiance=0.8)
    return conforme(c, "Toutes les mentions de l'art. 29 al. 2 sont présentes.", confiance=0.8)


@controle("REG-03")
def _reg03(ctx, c):
    manquantes = [nom for nom, motif in M.REGISTRE_RECOMMANDEES.items() if not _rubrique_renseignee(ctx, motif)]
    if manquantes:
        return ecart(c, f"Rubriques recommandées absentes : {', '.join(manquantes)}.", confiance=0.8)
    return conforme(c, "Les rubriques recommandées sont présentes.", confiance=0.8)
