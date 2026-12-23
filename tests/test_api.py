"""Parcours complet par l'API et les pages : dépôt, analyse, revue humaine, rapport, journal, lot."""

import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from conformite import executeur
from conformite.web.app import creer_application

from .conftest import EXEMPLES


@pytest.fixture
def client():
    with TestClient(creer_application()) as c:
        yield c


def _ids_utilisateurs(client):
    return {u["role"]: u["id"] for u in client.get("/api/utilisateurs").json()}


def _dossier_analyse(client, nom="ecole-les-manguiers"):
    did = client.post("/api/dossiers", json={"nom": nom}).json()["id"]
    for f in sorted((EXEMPLES / nom).iterdir()):
        r = client.post(f"/api/dossiers/{did}/documents", files={"fichier": (f.name, f.read_bytes())})
        assert r.status_code == 201
    r = client.post(f"/api/dossiers/{did}/analyses")
    assert r.status_code == 202
    executeur.attendre_tout(60)
    aid = r.json()["id"]
    assert client.get(f"/api/analyses/{aid}").json()["statut"] == "terminee"
    return did, aid


def test_parcours_revue_et_rapport(client):
    u = _ids_utilisateurs(client)
    did, aid = _dossier_analyse(client)
    constats = client.get(f"/api/analyses/{aid}/constats").json()
    ecart = next(c for c in constats if c["verdict"] == "ecart")
    delicat = next(c for c in constats if c["verdict"] == "a_verifier_humain")

    # Sans en-tête X-Utilisateur : refusé
    assert client.post(f"/api/constats/{ecart['id']}/decision", json={"action": "valider"}).status_code == 401
    # Rejet sans motif : refusé
    r = client.post(f"/api/constats/{ecart['id']}/decision", json={"action": "rejeter"}, headers={"X-Utilisateur": str(u["analyste"])})
    assert r.status_code == 400
    # Un analyste ne tranche pas un point délicat
    r = client.post(f"/api/constats/{delicat['id']}/decision", json={"action": "valider"}, headers={"X-Utilisateur": str(u["analyste"])})
    assert r.status_code == 403
    # Le référent peut
    r = client.post(f"/api/constats/{delicat['id']}/decision", json={"action": "valider"}, headers={"X-Utilisateur": str(u["referent"])})
    assert r.status_code == 200 and r.json()["constat"]["validation"]["verdict_final"] == "ecart"

    # Rapport final impossible tant que des constats attendent
    r = client.post(f"/api/analyses/{aid}/validation", headers={"X-Utilisateur": str(u["referent"])})
    assert r.status_code == 400

    # On décide tout le reste (un rejet motivé, des validations)
    a_revoir = [c for c in client.get(f"/api/analyses/{aid}/constats", params={"statut": "en_attente"}).json()
                if c["verdict"] in ("ecart", "a_verifier_humain", "information_manquante")]
    premier = True
    for c in a_revoir:
        corps = {"action": "rejeter", "motif": "faux_positif"} if premier else {"action": "valider"}
        premier = False
        r = client.post(f"/api/constats/{c['id']}/decision", json=corps, headers={"X-Utilisateur": str(u["referent"])})
        assert r.status_code == 200, r.text

    # Un analyste ne valide pas le rapport ; le référent oui
    assert client.post(f"/api/analyses/{aid}/validation", headers={"X-Utilisateur": str(u["analyste"])}).status_code == 403
    r = client.post(f"/api/analyses/{aid}/validation", headers={"X-Utilisateur": str(u["referent"])})
    assert r.status_code == 200 and r.json()["statut_rapport"] == "valide"

    rapport = client.get(f"/api/analyses/{aid}/rapport", params={"format": "json"}).json()
    assert rapport["brouillon"] is False and rapport["en_attente_de_revue"] == []
    assert rapport["journal"]["chaine_valide"]
    html = client.get(f"/api/analyses/{aid}/rapport", params={"format": "html"}).text
    assert "Rapport validé" in html and "BROUILLON" not in html
    pdf = client.get(f"/api/analyses/{aid}/rapport", params={"format": "pdf"})
    assert pdf.status_code in (200, 501)
    if pdf.status_code == 200:
        assert pdf.content[:4] == b"%PDF"

    journal = client.get(f"/api/dossiers/{did}/journal").json()
    assert journal["verification"]["valide"]
    types = {e["type"] for e in journal["entrees"]}
    assert {"document_depose", "extraction", "selection", "constats_proposes", "decision_humaine", "rapport_valide"} <= types


def test_import_par_lot(client):
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        for nom in ("ecole-les-manguiers", "boutique-kmer-artisanat"):
            for f in (EXEMPLES / nom).iterdir():
                z.write(f, f"{nom}/{f.name}")
    r = client.post("/api/lots", files={"archive": ("lot.zip", tampon.getvalue())})
    assert r.status_code == 202 and len(r.json()) == 2
    executeur.attendre_tout(60)
    assert all(client.get(f"/api/analyses/{a['id']}").json()["statut"] == "terminee" for a in r.json())


def test_pages_web(client):
    did, aid = _dossier_analyse(client, "boutique-kmer-artisanat")
    constat = client.get(f"/api/analyses/{aid}/constats").json()[0]
    for page in ["/", "/dossiers/nouveau", f"/dossiers/{did}", f"/analyses/{aid}", f"/analyses/{aid}?filtre=tous",
                 f"/constats/{constat['id']}", f"/dossiers/{did}/journal", "/lots", "/controles", f"/analyses/{aid}/rapport"]:
        r = client.get(page)
        assert r.status_code == 200, page


def test_document_refuse(client):
    did = client.post("/api/dossiers", json={"nom": "x"}).json()["id"]
    r = client.post(f"/api/dossiers/{did}/documents", files={"fichier": ("donnees.xlsx", b"PK...")})
    assert r.status_code == 400
