"""Bout en bout, hors ligne : les dossiers d'exemple donnent les verdicts attendus."""

import json

import pytest

from conformite.qualite import evaluer_dossiers

from .conftest import EXEMPLES, RACINE, charger_dossier

ATTENDUS = json.loads((RACINE / "exemples" / "attendus.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("nom", [k for k in ATTENDUS if not k.startswith("_")])
def test_verdicts_attendus(session, nom):
    analyse = charger_dossier(session, nom)
    assert analyse.statut == "terminee", analyse.erreur
    obtenus = {c.controle_id: c.verdict for c in analyse.constats}
    erreurs = {k: (v, obtenus.get(k)) for k, v in ATTENDUS[nom].items() if obtenus.get(k) != v}
    assert erreurs == {}


def test_un_constat_par_controle(session):
    analyse = charger_dossier(session, "ecole-les-manguiers")
    assert len(analyse.constats) == 66
    assert len({c.controle_id for c in analyse.constats}) == 66


def test_toute_citation_est_verifiee_et_tout_ecart_legal_cite_un_article(session):
    analyse = charger_dossier(session, "microfinance-epargne-plus")
    for c in analyse.constats:
        if c.passage:
            assert c.citation_verifiee, c.controle_id
        if c.verdict in ("ecart", "a_verifier_humain") and c.references_bonnes_pratiques == []:
            assert c.articles, c.controle_id


def test_dossier_conforme_bien_classe(session):
    analyse = charger_dossier(session, "boutique-kmer-artisanat")
    assert analyse.score >= 90 and analyse.classement == "globalement_conforme"


def test_ecart_critique_rend_non_conforme(session):
    analyse = charger_dossier(session, "ecole-les-manguiers")
    assert analyse.classement == "non_conforme"


def test_indicateurs_ignorent_les_phrases_negatives(session):
    analyse = charger_dossier(session, "boutique-kmer-artisanat")
    assert analyse.indicateurs["transfert"] is False  # « Aucun transfert n'a lieu hors du Cameroun »
    assert analyse.indicateurs["profilage"] is False  # « droit de ne pas faire l'objet… y compris le profilage »


def test_bilan_qualite(session):
    bilan = evaluer_dossiers(EXEMPLES, ATTENDUS)
    assert bilan.rappel_critiques >= 0.95
    assert bilan.precision >= 0.8
    assert bilan.citations_verifiees == 1.0
