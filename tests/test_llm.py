"""Mode LLM, avec un faux modèle : on vérifie la plomberie sans appel réseau.

Le faux modèle se trompe exprès (article inventé, passage inventé) pour prouver
que les garde-fous rattrapent ces erreurs, et on vérifie qu'aucune donnée
identifiante ne lui est envoyée.
"""

import re
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from conformite.journal import entrees
from conformite.llm import ErreurLLM, ModeleIndisponible
from conformite.llm.anthropic_fournisseur import FournisseurAnthropic, schema_sortie_structuree
from conformite.llm.prompts import SCHEMA_CONTRE_LECTURE, SCHEMA_EVALUATION, schema_extraction
from conformite.modeles import CacheLLM
from conformite.referentiel import charger_grille

from .conftest import charger_dossier


class FauxModele:
    nom = "faux"
    modele = "faux-modele-1"

    def __init__(self):
        self.messages: list[str] = []
        self.appels = 0

    def generer_json(self, systeme, utilisateur, schema, nom_outil):
        self.appels += 1
        self.messages.append(utilisateur)
        if nom_outil == "fiche_traitement":
            return {"champs": {}, "contradictions": ["La politique annonce une finalité absente du registre."]}
        if nom_outil == "contre_lecture":
            return {"accord": False, "justification": "L'extrait ne suffit pas à établir l'écart."}
        ids = re.findall(r"^- ([A-Z]{3}-\d{2}) —", utilisateur, flags=re.M)
        constats = []
        for i in ids:
            if i == "CON-01":  # passage inventé + article inventé
                constats.append({
                    "controle_id": i, "verdict": "ecart", "constat": "Durée indéterminée.",
                    "extrait_document": {"document": "politique", "passage": "Nous gardons tout pour l'éternité", "localisation": "POL-p1-§1"},
                    "articles_cites": ["Art. 13 al. 1", "Art. 999"], "correction_proposee": "Fixer une durée.", "confiance": 0.9,
                })
            elif i == "FIN-04":  # écart critique : sera contre-lu
                constats.append({
                    "controle_id": i, "verdict": "ecart", "constat": "Réutilisation suspecte.",
                    "extrait_document": {"document": None, "passage": None, "localisation": None},
                    "articles_cites": ["Art. 11"], "correction_proposee": None, "confiance": 0.8,
                })
            elif i == "INF-03":
                continue  # contrôle « oublié » : doit être relancé seul, puis repli sur les règles
            else:
                constats.append({
                    "controle_id": i, "verdict": "conforme", "constat": "RAS.",
                    "extrait_document": {"document": None, "passage": None, "localisation": None},
                    "articles_cites": [], "correction_proposee": None, "confiance": 0.7,
                })
        return {"constats": constats}


def test_mode_llm_garde_fous_et_pseudonymisation(session):
    faux = FauxModele()
    analyse = charger_dossier(session, "ecole-les-manguiers", fournisseur=faux)
    assert analyse.statut == "terminee", analyse.erreur
    par_id = {c.controle_id: c for c in analyse.constats}

    # Article inventé retiré, passage inventé → envoyé à l'humain
    con01 = par_id["CON-01"]
    assert con01.articles == ["Art. 13 al. 1"]
    assert not con01.citation_verifiee and con01.verdict == "a_verifier_humain"

    # Double lecture : le contradicteur n'est pas d'accord → l'humain tranche
    fin04 = par_id["FIN-04"]
    assert fin04.verdict == "a_verifier_humain"
    assert any(g["nom"] == "double_lecture" and not g["ok"] for g in fin04.garde_fous)

    # Contrôle oublié par le modèle : repli signalé
    assert "[Repli sur les règles" in par_id["INF-03"].constat
    assert par_id["INF-03"].source == "heuristique"

    # Contrôles « regle » : toujours évalués en Python
    assert par_id["REG-01"].source == "regle"

    # Aucune adresse e-mail n'est envoyée au modèle
    for message in faux.messages:
        assert "direction@lesmanguiers-exemple.cm" not in message
    assert any("[EMAIL_" in m for m in faux.messages)


def test_cache_par_empreinte(session):
    faux = FauxModele()
    charger_dossier(session, "boutique-kmer-artisanat", fournisseur=faux)
    premiers = faux.appels
    assert session.query(CacheLLM).count() > 0
    charger_dossier(session, "boutique-kmer-artisanat", fournisseur=faux)
    assert faux.appels == premiers  # deuxième analyse identique : zéro appel au modèle


# --- Fournisseur API Claude ---------------------------------------------------------------

class FauxClientAnthropic:
    """Imite anthropic.Anthropic : garde la requête reçue et renvoie une réponse préparée."""

    def __init__(self, texte='{"accord": true, "justification": "ok"}', stop_reason="end_turn", erreur=None):
        self.texte, self.stop_reason, self.erreur = texte, stop_reason, erreur
        self.kwargs: dict = {}
        self.voie = None
        client = self

        class _Messages:
            def __init__(self, voie):
                self.voie = voie

            def create(self, **kwargs):
                client.voie, client.kwargs = self.voie, kwargs
                if client.erreur is not None:
                    raise client.erreur
                blocs = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=client.texte)]
                return SimpleNamespace(stop_reason=client.stop_reason, stop_details=None, content=blocs)

        self.messages = _Messages("standard")
        self.beta = SimpleNamespace(messages=_Messages("beta"))


def _appeler(fournisseur):
    return fournisseur.generer_json("système", "message", SCHEMA_CONTRE_LECTURE, "contre_lecture")


def test_fournisseur_anthropic_sortie_structuree():
    client = FauxClientAnthropic()
    assert _appeler(FournisseurAnthropic("claude-test", None, client=client)) == {"accord": True, "justification": "ok"}
    k = client.kwargs
    # Les modèles récents rejettent (erreur 400) l'outil forcé et la température : ni l'un ni l'autre
    assert "tool_choice" not in k and "tools" not in k and "temperature" not in k
    assert k["output_config"]["format"]["type"] == "json_schema"
    assert client.voie == "standard"


def test_repli_serveur_seulement_pour_les_modeles_qui_l_acceptent():
    client = FauxClientAnthropic()
    _appeler(FournisseurAnthropic("claude-sonnet-5-5", None, client=client))
    assert client.voie == "beta"
    assert client.kwargs["betas"] == ["server-side-fallback-2026-07-01"]
    assert client.kwargs["extra_body"] == {"fallbacks": "default"}

    desactive = FauxClientAnthropic()
    _appeler(FournisseurAnthropic("claude-sonnet-5-5", None, client=desactive, repli_serveur=False))
    assert desactive.voie == "standard" and "extra_body" not in desactive.kwargs


def _noeuds(n):
    if isinstance(n, dict):
        yield n
        for v in n.values():
            yield from _noeuds(v)
    elif isinstance(n, list):
        for v in n:
            yield from _noeuds(v)


@pytest.mark.parametrize("nom", ["evaluation", "extraction", "contre_lecture"])
def test_schemas_conformes_a_la_sortie_structuree(nom):
    original = {"evaluation": SCHEMA_EVALUATION, "extraction": schema_extraction(charger_grille()),
                "contre_lecture": SCHEMA_CONTRE_LECTURE}[nom]
    noeuds = list(_noeuds(schema_sortie_structuree(original)))
    for noeud in noeuds:
        if noeud.get("type") == "object":
            assert noeud.get("additionalProperties") is False
        assert not isinstance(noeud.get("type"), list)
        assert not {"minimum", "maximum", "minLength", "maxLength"} & set(noeud)
    # L'API refuse au-delà de 16 paramètres à union (anyOf ou liste de types) : erreur 400 constatée
    # sur l'extraction, qui en avait 20.
    assert sum(1 for n in noeuds if "anyOf" in n) <= 16


def test_prompt_evaluation_signale_les_pieces_non_fournies():
    from conformite.llm.prompts import SYSTEME_COMMUN, prompt_evaluation
    from conformite.referentiel import charger_loi

    controles, loi = [charger_grille().controle("SEC-05")], charger_loi()
    _, avec = prompt_evaluation(controles, loi, "{}", "[POL-p1-§1] Texte", non_fournis=["registre", "formulaire"])
    assert "DOCUMENTS NON FOURNIS : registre, formulaire" in avec and "information_manquante" in avec
    _, sans = prompt_evaluation(controles, loi, "{}", "[POL-p1-§1] Texte")
    assert "NON FOURNIS" not in sans
    assert "sans l'ancre" in SYSTEME_COMMUN  # l'ancre va dans « localisation », pas dans le passage


def test_extraction_au_format_liste():
    """L'extraction répond par une liste {nom, valeur, ancres} : un champ inconnu est ignoré,
    une ancre inexistante écartée, un champ absent repris de l'heuristique."""
    from conformite.controles.contexte import Contexte
    from conformite.extraction import extraire_avec_llm
    from conformite.llm.base import ClientLLM
    from conformite.texte import SegmentVue

    class Reponse:
        nom, modele = "faux", "faux-1"

        def generer_json(self, systeme, utilisateur, schema, nom_outil):
            assert "CHAMPS DE LA FICHE" in utilisateur and "- finalites :" in utilisateur
            return {"champs": [
                {"nom": "finalites", "valeur": ["Gérer la carte de fidélité"], "ancres": ["POL-p1-§2", "POL-p9-§9"]},
                {"nom": "champ_invente", "valeur": ["x"], "ancres": []},
                {"nom": "destinataires", "valeur": [], "ancres": []},
            ], "contradictions": []}

    segs = [SegmentVue(ancre="POL-p1-§1", document_type="politique", texte="Finalités", genre="titre"),
            SegmentVue(ancre="POL-p1-§2", document_type="politique", texte="Gérer la carte de fidélité.")]
    fiche = extraire_avec_llm(ClientLLM(Reponse()), charger_grille(), Contexte(segments=segs), {}, lambda t: t)
    assert fiche.champs["finalites"].valeur == ["Gérer la carte de fidélité"]
    assert fiche.champs["finalites"].ancres == ["POL-p1-§2"]
    assert "champ_invente" not in fiche.champs
    assert set(fiche.champs) == set(charger_grille().schema_extraction["champs"])


def test_schema_adapte_sans_modifier_l_original():
    constat = schema_sortie_structuree(SCHEMA_EVALUATION)["properties"]["constats"]["items"]
    document = constat["properties"]["extrait_document"]["properties"]["document"]
    assert document["anyOf"] == [
        {"type": "string", "enum": ["registre", "formulaire", "politique", "annexes"]}, {"type": "null"},
    ]
    assert "maximum 1" in constat["properties"]["confiance"]["description"]  # borne rappelée au modèle
    assert SCHEMA_EVALUATION["properties"]["constats"]["items"]["properties"]["confiance"]["maximum"] == 1


@pytest.mark.parametrize("stop_reason, texte", [
    ("max_tokens", '{"accord": tr'),  # réponse tronquée
    ("refusal", ""),                  # refus du modèle
    ("end_turn", "pas du JSON"),
])
def test_reponse_inexploitable(stop_reason, texte):
    f = FournisseurAnthropic("claude-test", None, client=FauxClientAnthropic(texte, stop_reason))
    with pytest.raises(ErreurLLM) as e:
        _appeler(f)
    assert not isinstance(e.value, ModeleIndisponible)  # propre à cet appel : on peut réessayer


_REQUETE = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def _erreur_http(classe, code):
    return classe("erreur simulée", response=httpx.Response(code, request=_REQUETE), body=None)


@pytest.mark.parametrize("erreur, indisponible", [
    (anthropic.APIConnectionError(request=_REQUETE), True),
    (anthropic.APITimeoutError(request=_REQUETE), True),
    (_erreur_http(anthropic.AuthenticationError, 401), True),
    (_erreur_http(anthropic.NotFoundError, 404), True),
    (_erreur_http(anthropic.RateLimitError, 429), True),
    (_erreur_http(anthropic.InternalServerError, 500), True),
    (_erreur_http(anthropic.BadRequestError, 400), False),
])
def test_erreurs_de_l_api_converties(erreur, indisponible):
    f = FournisseurAnthropic("claude-test", None, client=FauxClientAnthropic(erreur=erreur))
    with pytest.raises(ErreurLLM) as e:
        _appeler(f)
    assert isinstance(e.value, ModeleIndisponible) is indisponible


def test_ollama_injoignable(monkeypatch):
    from conformite.llm.compatible_openai import FournisseurCompatibleOpenAI

    def refuser(*args, **kwargs):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(httpx, "post", refuser)
    with pytest.raises(ModeleIndisponible):
        FournisseurCompatibleOpenAI("modele", "http://localhost:11434/v1").generer_json("s", "u", {}, "outil")


# --- Repli de l'analyse quand le modèle échoue ----------------------------------------------

class ModeleEnPanne(FauxModele):
    def generer_json(self, systeme, utilisateur, schema, nom_outil):
        self.appels += 1
        raise ModeleIndisponible("API Claude injoignable : Connection error.")


class ModeleQuiDivague(FauxModele):
    def generer_json(self, systeme, utilisateur, schema, nom_outil):
        self.appels += 1
        raise ErreurLLM("JSON invalide renvoyé par le modèle")


class ContreLectureEnPanne(FauxModele):
    def generer_json(self, systeme, utilisateur, schema, nom_outil):
        if nom_outil == "contre_lecture":
            raise ErreurLLM("Réponse tronquée (contre_lecture)")
        return super().generer_json(systeme, utilisateur, schema, nom_outil)


def test_modele_indisponible_l_analyse_se_termine_avec_les_regles(session):
    hors_ligne = charger_dossier(session, "microfinance-epargne-plus")
    attendus = {c.controle_id: c.verdict for c in hors_ligne.constats}

    panne = ModeleEnPanne()
    analyse = charger_dossier(session, "microfinance-epargne-plus", fournisseur=panne)
    assert analyse.statut == "terminee", analyse.erreur
    assert panne.appels == 1  # après le premier échec, le modèle n'est plus sollicité
    assert {c.controle_id: c.verdict for c in analyse.constats} == attendus  # mêmes verdicts que les règles seules
    replis = [c for c in analyse.constats if c.source == "heuristique"]
    assert replis and all("modèle indisponible" in c.constat for c in replis)
    assert analyse.replis_regles == len(replis) and hors_ligne.replis_regles == 0

    journal = [e for e in entrees(session, analyse.dossier_id) if e.analyse_id == analyse.id]
    extraction = next(e for e in journal if e.type == "extraction")
    assert extraction.contenu["moteur"] == "heuristique" and "injoignable" in extraction.contenu["repli"]
    assert any(e.type == "appel_llm_echec" for e in journal)
    fin = next(e for e in journal if e.type == "analyse_terminee")
    assert fin.contenu["replis_regles"] == len(replis) and "injoignable" in fin.contenu["modele_indisponible"]


def test_echecs_repetes_le_modele_n_est_plus_sollicite(session):
    modele = ModeleQuiDivague()
    analyse = charger_dossier(session, "boutique-kmer-artisanat", fournisseur=modele)
    assert analyse.statut == "terminee", analyse.erreur
    assert modele.appels == 3  # extraction, catégorie, relance seule : puis plus aucun appel
    assert analyse.replis_regles > 0


def test_contre_lecture_impossible_l_ecart_va_a_l_humain(session):
    analyse = charger_dossier(session, "ecole-les-manguiers", fournisseur=ContreLectureEnPanne())
    assert analyse.statut == "terminee", analyse.erreur
    fin04 = next(c for c in analyse.constats if c.controle_id == "FIN-04")
    assert fin04.verdict == "a_verifier_humain"
    garde_fou = next(g for g in fin04.garde_fous if g["nom"] == "double_lecture")
    assert not garde_fou["ok"] and "Contre-lecture impossible" in garde_fou["detail"]
