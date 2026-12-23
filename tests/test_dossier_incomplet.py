"""Dossier incomplet (une politique seule) : l'agent ne conclut pas à un écart sur ce qu'il n'a
pas pu lire, regroupe les « pièces à fournir » à part de la revue, et lit la politique pour ce
qu'elle dit vraiment (âge minimal, cession à des tiers, liste des données collectées)."""

import re

import pytest
from fastapi.testclient import TestClient

from conformite import services
from conformite.controles import motifs as M
from conformite.controles.contexte import Contexte
from conformite.journal import entrees, verifier_chaine
from conformite.referentiel import charger_grille
from conformite.score import pieces_a_fournir
from conformite.texte import SegmentVue, normaliser
from conformite.web.app import creer_application

from .conftest import charger_dossier

MBOA = "carte-fidelite-mboa"


def _trouve(motifs, texte):
    return any(re.search(m, normaliser(texte)) for m in motifs)


def _constats(analyse):
    return {c.controle_id: c for c in analyse.constats}


# --- Lecture du texte ----------------------------------------------------------------------

@pytest.mark.parametrize("texte, mineurs", [
    ("La carte est ouverte à toute personne âgée de 16 ans révolus.", True),
    ("Réservé aux personnes âgées de plus de 16 ans.", True),
    ("Inscription dès 13 ans révolus.", True),
    ("Âge minimum : 15 ans.", True),
    ("Les données sont conservées 5 ans.", False),  # une durée n'est pas un âge
    ("Archivage pendant 10 ans révolus.", False),
    ("Atelier pour les personnes âgées de 65 ans.", False),
    ("Offre réservée aux clients âgés de 18 ans.", False),
])
def test_age_minimal_inferieur_a_18_ans(texte, mineurs):
    assert _trouve(M.MINEURS, texte) is mineurs


def test_cession_a_des_tiers_pour_leur_prospection():
    phrase = ("Vos coordonnées peuvent être communiquées à nos partenaires commerciaux (banques, opérateurs "
              "téléphoniques) afin qu'ils vous adressent leurs propres offres.")
    assert _trouve(M.TIERS_PROSPECTION, phrase)
    assert not _trouve(M.TIERS_PROSPECTION, "Nos partenaires logistiques livrent vos commandes.")


def test_la_preuve_est_le_texte_plutot_que_le_titre():
    titre = SegmentVue(ancre="POL-p1-§1", document_type="politique", texte="SMS promotionnels", genre="titre")
    texte = SegmentVue(ancre="POL-p1-§2", document_type="politique", texte="Vous recevez nos SMS promotionnels.")
    assert Contexte(segments=[titre, texte]).premier(M.PROSPECTION).segment.ancre == "POL-p1-§2"
    assert Contexte(segments=[titre]).premier(M.PROSPECTION).segment.ancre == "POL-p1-§1"  # faute de mieux


# --- Verdicts sur la politique seule ---------------------------------------------------------

def test_politique_seule_verdicts(session):
    analyse = charger_dossier(session, MBOA)
    c = _constats(analyse)
    assert analyse.indicateurs["mineurs"] and analyse.indicateurs["tiers_prospection"]
    # Mineurs de 16 et 17 ans, sans consentement parental
    assert c["BAS-06"].verdict == "ecart" and "16 ans révolus" in c["BAS-06"].passage
    # La cession aux banques et opérateurs est le fait principal ; la prospection directe est aussi citée
    assert c["BAS-07"].verdict == "ecart" and "tiers" in c["BAS-07"].constat
    assert "banques" in c["BAS-07"].passage and "POL-p1-" in c["BAS-07"].constat
    # Minimisation lue dans la liste « Quelles données ? » de la politique
    for cid in ("MIN-01", "MIN-02"):
        assert c[cid].verdict == "ecart" and "pièce d'identité" in c[cid].constat and "CNI" in c[cid].passage


def test_les_messages_ne_citent_que_les_documents_lus(session):
    c = _constats(charger_dossier(session, MBOA))
    for constat in c.values():
        texte = constat.constat
        if "Aucune mention" in texte:
            lus = texte.split(" dans : ", 1)[1].split(".", 1)[0]
            assert lus == "politique", (constat.controle_id, texte)
    assert "formulaire" not in c["SEN-01"].constat and "registre" not in c["SEN-01"].constat
    assert c["SEN-01"].verdict == "conforme" and "politique" in c["SEN-01"].constat


def test_absence_dans_un_dossier_incomplet_n_est_pas_un_ecart(session):
    c = _constats(charger_dossier(session, MBOA))
    # La procédure de violation se trouve d'habitude dans le registre, non fourni
    assert c["SEC-05"].verdict == "information_manquante" and "registre (non fourni)" in c["SEC-05"].constat
    assert c["INF-05"].verdict == "information_manquante" and "formulaire (non fourni)" in c["INF-05"].constat
    # Information qui ne peut être que dans la politique : l'absence reste un écart
    assert c["DRT-04"].verdict == "ecart"


def test_dossier_complet_inchange(session):
    """Quand tous les documents sont là, une absence reste un écart et rien n'est « pièce à fournir »."""
    analyse = charger_dossier(session, "ecole-les-manguiers")
    c = _constats(analyse)
    assert c["SEC-05"].verdict == "ecart" and c["SEC-05"].constat.endswith("dans : registre, politique.")
    assert not pieces_a_fournir(charger_grille(), analyse)


# --- Pièces à fournir ------------------------------------------------------------------------

def test_pieces_a_fournir_regroupees_hors_de_la_file(session):
    analyse = charger_dossier(session, MBOA)
    pieces = pieces_a_fournir(charger_grille(), analyse)
    assert pieces.documents == ["registre", "formulaire"]
    assert all(c.verdict == "information_manquante" for c, _ in pieces.constats)
    assert {"FRM-01", "SEC-05", "INF-05", "MIN-03"} <= {c.controle_id for c, _ in pieces.constats}
    file = services.file_de_revue(analyse)
    assert file and not pieces.ids & {c.id for c in file}
    # La validation du rapport attend toujours ces constats
    assert len(services.constats_a_revoir(analyse)) == len(file) + len(pieces.en_attente)
    # Le score se décompose : écarts relevés + pièces manquantes
    assert pieces.points > 0
    assert 0 < 100 - analyse.score - pieces.points < 100


def test_confirmation_groupee(session):
    analyse = charger_dossier(session, MBOA)
    pieces = pieces_a_fournir(charger_grille(), analyse)
    nombre, score = len(pieces.en_attente), analyse.score
    analyste = services.utilisateur_par_defaut(session)
    assert services.confirmer_pieces_manquantes(session, analyse, analyste) == nombre
    session.expire_all()
    pieces = pieces_a_fournir(charger_grille(), analyse)
    assert not pieces.en_attente and len(pieces.constats) == nombre  # toujours regroupés, désormais confirmés
    assert analyse.score == score  # confirmer une information manquante ne change pas le score
    decisions = [e for e in entrees(session, analyse.dossier_id) if e.type == "decision_humaine"]
    assert len(decisions) == nombre and all("Confirmation groupée" in e.contenu["commentaire"] for e in decisions)
    assert verifier_chaine(session, analyse.dossier_id)["valide"]
    with pytest.raises(services.ErreurMetier):
        services.confirmer_pieces_manquantes(session, analyse, analyste)


def test_pieces_dans_l_api_les_pages_et_le_rapport():
    with TestClient(creer_application()) as client:
        from conformite import executeur

        from .conftest import EXEMPLES

        u = {x["role"]: x["id"] for x in client.get("/api/utilisateurs").json()}
        did = client.post("/api/dossiers", json={"nom": MBOA}).json()["id"]
        for f in sorted((EXEMPLES / MBOA).iterdir()):
            client.post(f"/api/dossiers/{did}/documents", files={"fichier": (f.name, f.read_bytes())})
        aid = client.post(f"/api/dossiers/{did}/analyses").json()["id"]
        executeur.attendre_tout(60)

        p = client.get(f"/api/analyses/{aid}").json()["pieces_a_fournir"]
        assert p["documents"] == ["registre", "formulaire"] and p["en_attente"] == len(p["controles"]) > 0

        page = client.get(f"/analyses/{aid}").text
        assert "Pièces à fournir : registre, formulaire" in page and "Pièces manquantes (" in page
        assert "Points perdus" in page
        onglet = client.get(f"/analyses/{aid}?filtre=pieces").text
        assert onglet.count("Pièce attendue") == len(p["controles"])

        rapport = client.get(f"/api/analyses/{aid}/rapport?format=json").json()
        assert len(rapport["pieces_a_fournir"]["controles"]) == len(p["controles"])
        ids_pieces = {x["id"] for x in rapport["pieces_a_fournir"]["controles"]}
        assert not ids_pieces & {x["id"] for x in rapport["en_attente_de_revue"] + rapport["ecarts"]}  # pas de doublon
        assert "Pièces à fournir" in client.get(f"/analyses/{aid}/rapport").text

        # Confirmation par l'API, puis refus d'une seconde confirmation
        r = client.post(f"/api/analyses/{aid}/pieces-manquantes", headers={"X-Utilisateur": str(u["analyste"])})
        assert r.status_code == 200 and r.json()["constats_decides"] == len(p["controles"])
        assert r.json()["analyse"]["pieces_a_fournir"]["en_attente"] == 0
        r = client.post(f"/api/analyses/{aid}/pieces-manquantes", headers={"X-Utilisateur": str(u["analyste"])})
        assert r.status_code == 400
        # La page : confirmation par le formulaire refusée elle aussi, avec un message
        r = client.post(f"/analyses/{aid}/pieces-manquantes", follow_redirects=False)
        assert r.status_code == 303 and "erreur=" in r.headers["location"]
