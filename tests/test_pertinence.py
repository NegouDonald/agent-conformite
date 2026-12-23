"""Dossier hors champ : des documents qui ne décrivent aucun traitement de données personnelles
ne sont pas audités (sinon ils seraient classés « non conformes » faute d'informations)."""

import pytest
from fastapi.testclient import TestClient

from conformite import executeur
from conformite.controles.contexte import Contexte
from conformite.extraction import evaluer_pertinence
from conformite.ingestion import ChampFormulaire
from conformite.journal import entrees
from conformite.texte import SegmentVue
from conformite.web.app import app

from .conftest import EXEMPLES, charger_dossier
from .test_llm import FauxModele

HORS_CHAMP = "hors-champ-rapport-technique"


def _ctx(*textes, champs=()):
    segs = [SegmentVue(ancre=f"ANX-p1-§{i}", document_type="annexes", texte=t) for i, t in enumerate(textes, 1)]
    return Contexte(segments=segs, champs=list(champs))


def test_seuil_de_pertinence():
    # Une seule mention ne suffit pas (pied de page d'un document technique)
    assert not evaluer_pertinence(_ctx("Mentions légales et politique de confidentialité sur notre site."))["pertinent"]
    # Deux thèmes de la protection des données : pertinent
    assert evaluer_pertinence(_ctx("Finalité : gestion des abonnés.", "Durée de conservation : 3 ans."))["pertinent"]
    # Un formulaire qui collecte une donnée personnelle suffit
    champ = ChampFormulaire(libelle="Adresse e-mail", nom="email", type="email")
    assert evaluer_pertinence(_ctx("Inscrivez-vous à la lettre d'information.", champs=[champ]))["pertinent"]


def test_les_dossiers_d_exemple_reels_sont_pertinents(session):
    for nom in ("ecole-les-manguiers", "microfinance-epargne-plus", "boutique-kmer-artisanat"):
        assert charger_dossier(session, nom).classement != "hors_champ", nom


def test_dossier_hors_champ_n_est_ni_audite_ni_note(session):
    analyse = charger_dossier(session, HORS_CHAMP)
    assert analyse.statut == "terminee", analyse.erreur
    assert analyse.classement == "hors_champ" and analyse.score is None
    assert len(analyse.constats) == 66 and all(c.verdict == "non_applicable" for c in analyse.constats)
    assert analyse.indicateurs["hors_champ"] is True
    journal = [e for e in entrees(session, analyse.dossier_id) if e.type == "pertinence"]
    assert journal and journal[0].contenu["pertinent"] is False and journal[0].contenu["forcee"] is False


def test_dossier_hors_champ_aucun_appel_au_modele(session):
    faux = FauxModele()
    analyse = charger_dossier(session, HORS_CHAMP, fournisseur=faux)
    assert analyse.classement == "hors_champ"
    assert faux.appels == 0  # rien n'est envoyé au modèle : ni coût, ni transfert de données


def test_forcer_l_analyse(session):
    analyse = charger_dossier(session, HORS_CHAMP, forcer=True)
    assert analyse.classement != "hors_champ" and analyse.score is not None
    assert analyse.indicateurs["hors_champ"] is False and analyse.indicateurs["hors_champ_force"] is True
    assert {c.controle_id: c.verdict for c in analyse.constats}["REG-01"] == "ecart"  # les contrôles tournent


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_forcer_par_l_api_et_la_page(client):
    did = client.post("/api/dossiers", json={"nom": "Tests de charge"}).json()["id"]
    for f in (EXEMPLES / HORS_CHAMP).iterdir():
        client.post(f"/api/dossiers/{did}/documents", files={"fichier": (f.name, f.read_bytes())})
    aid = client.post(f"/api/dossiers/{did}/analyses").json()["id"]
    executeur.attendre_tout(60)
    assert client.get(f"/api/analyses/{aid}").json()["classement"] == "hors_champ"
    assert "Analyser quand même" in client.get(f"/analyses/{aid}").text
    assert "HORS CHAMP" in client.get(f"/analyses/{aid}/rapport").text

    forcee = client.post(f"/api/dossiers/{did}/analyses?forcer=true").json()["id"]
    executeur.attendre_tout(60)
    assert client.get(f"/api/analyses/{forcee}").json()["classement"] != "hors_champ"
    assert "Analyse forcée" in client.get(f"/analyses/{forcee}").text

    r = client.post(f"/dossiers/{did}/analyses", data={"forcer": "1"}, follow_redirects=False)  # bouton de la page
    assert r.status_code == 303
