"""Type d'un document déposé : deviné en mots entiers d'après le nom, puis d'après le contenu,
et avertissements quand il risque de fausser l'analyse (formulaire sans champ, type deviné)."""

import pytest
from fastapi.testclient import TestClient

from conformite import executeur, services
from conformite.extraction import deviner_type_contenu
from conformite.ingestion import deviner_type, type_d_apres_nom
from conformite.web.app import creer_application

# Page web enregistrée depuis un navigateur : des mentions légales, et un formulaire d'inscription
# affiché par JavaScript, donc absent du fichier. Organisme fictif.
PAGE_MENTIONS = """<html><body>
<h1>Académie Kmer — Formation en trading</h1>
<p>Nos formations débutent chaque mois à Douala.</p>
<h2>Mentions légales et confidentialité</h2>
<p>Ce site est édité par l'Académie Kmer, Douala. Contact : contact@academie-kmer.example</p>
<h2>Données personnelles</h2>
<p>Lorsque vous remplissez le formulaire d'inscription, nous collectons votre nom, votre adresse e-mail et votre téléphone.</p>
<p>Ces informations servent uniquement à traiter votre inscription.</p>
<div id="inscription"></div><script>afficherFormulaire()</script>
</body></html>"""

FORMULAIRE_SANS_NOM = """<html><body><h1>Rejoignez-nous</h1><form>
<label for="n">Nom</label><input id="n" name="nom" required>
<label for="m">Adresse e-mail</label><input id="m" name="email" type="email">
</form></body></html>"""


@pytest.mark.parametrize("nom, attendu", [
    ("NTA Academy _ Formation en trading au Cameroun.html", None),  # « formation » n'est pas « form »
    ("Informations clients.pdf", None),
    ("plateforme-de-paiement.html", None),
    ("rapport_conformite.md", None),
    ("enregistrement.html", None),  # « enregistrement » n'est pas « registre »
    ("Registre_RH.docx", "registre"),
    ("fiche-traitement-paie.docx", "registre"),
    ("formulaire-inscription.html", "formulaire"),
    ("form_contact.html", "formulaire"),
    ("Inscription en ligne.html", "formulaire"),
    ("politique_confidentialite.pdf", "politique"),
    ("Politique de confidentialité & Protection des données — Tâmbour.html", "politique"),
    ("Mentions légales.html", "politique"),
    ("contrat_hebergeur.pdf", "annexes"),
    ("AIPD scoring.docx", "annexes"),
])
def test_type_d_apres_le_nom_en_mots_entiers(nom, attendu):
    assert type_d_apres_nom(nom) == attendu
    assert deviner_type(nom) == (attendu or "annexes")


def test_type_d_apres_le_contenu():
    politique = [("titre", "Données personnelles"), ("texte", "Nous collectons votre nom."),
                 ("texte", "Vous disposez d'un droit d'accès et de rectification.")]
    assert deviner_type_contenu(politique, []) == "politique"
    champs = [{"libelle": "Nom", "nom": "nom"}, {"libelle": "Adresse e-mail", "nom": "email"}]
    assert deviner_type_contenu([("titre", "Rejoignez-nous")], champs) == "formulaire"
    # Une politique complète garde son type même avec un petit formulaire « exercer mes droits »
    complete = politique + [("texte", "Finalités du traitement : gestion des comptes."),
                            ("texte", "Durée de conservation : 3 ans.")]
    assert deviner_type_contenu(complete, champs) == "politique"
    # Un document sans titre de politique ni champ reste une annexe
    assert deviner_type_contenu([("texte", "Résultats des tests de charge de l'API.")], []) is None


def test_page_web_reconnue_d_apres_son_contenu(session):
    dossier = services.creer_dossier(session, "Académie")
    doc = services.ajouter_document(session, dossier, "Académie Kmer _ Formation en trading.html", PAGE_MENTIONS.encode())
    assert doc.type == "politique" and doc.meta["type_origine"] == "contenu"
    assert doc.segments[0].ancre.startswith("POL-")
    avertissements = services.avertissements_document(doc)
    assert len(avertissements) == 1 and "deviné d'après le contenu : politique" in avertissements[0]

    autre = services.ajouter_document(session, dossier, "Rejoignez-nous.html", FORMULAIRE_SANS_NOM.encode())
    assert autre.type == "formulaire" and autre.meta["type_origine"] == "contenu"


def test_formulaire_sans_champ_signale(session):
    dossier = services.creer_dossier(session, "Académie")
    doc = services.ajouter_document(session, dossier, "page.html", PAGE_MENTIONS.encode(), "formulaire")
    assert doc.meta["type_origine"] == "choisi"
    (avertissement,) = services.avertissements_document(doc)
    assert "Aucun champ de saisie" in avertissement
    assert "JavaScript" in avertissement
    assert "ressemble plutôt à une politique de confidentialité" in avertissement

    # Un vrai formulaire, ou un document sans champ classé autrement, n'est pas signalé
    form = services.ajouter_document(session, dossier, "formulaire.html", FORMULAIRE_SANS_NOM.encode())
    assert services.avertissements_document(form) == []
    # Même fichier redéposé avec un autre type : le cache de lecture ne recopie pas l'ancien type
    pol = services.ajouter_document(session, dossier, "page.html", PAGE_MENTIONS.encode(), "politique")
    assert pol.meta["relu_depuis_cache"] and pol.meta["type_origine"] == "choisi"
    assert services.avertissements_document(pol) == []


def test_type_non_reconnu_signale(session):
    dossier = services.creer_dossier(session, "Divers")
    doc = services.ajouter_document(session, dossier, "scan_0042.txt", "Procès-verbal de la réunion du 3 mars.".encode())
    assert doc.type == "annexes" and doc.meta["type_origine"] == "defaut"
    assert "Type non reconnu" in services.avertissements_document(doc)[0]


def test_avertissements_dans_les_pages_et_l_api():
    with TestClient(creer_application()) as client:
        did = client.post("/api/dossiers", json={"nom": "Académie"}).json()["id"]
        r = client.post(f"/api/dossiers/{did}/documents", data={"type": "formulaire"},
                        files={"fichier": ("Académie Kmer _ Formation.html", PAGE_MENTIONS.encode())})
        assert r.status_code == 201
        doc = r.json()
        assert doc["type"] == "formulaire" and doc["type_origine"] == "choisi"
        assert "Aucun champ de saisie" in doc["avertissements"][0]

        # Dépôt par la page : le message de retour porte l'avertissement
        r = client.post(f"/dossiers/{did}/documents", data={"type": ""}, follow_redirects=False,
                        files={"fichier": ("Rejoignez-nous.html", FORMULAIRE_SANS_NOM.encode())})
        assert r.status_code == 303 and "Attention" in r.headers["location"]

        page = client.get(f"/dossiers/{did}").text
        assert "Aucun champ de saisie" in page and "deviné d&#39;après le contenu" in page

        aid = client.post(f"/api/dossiers/{did}/analyses").json()["id"]
        executeur.attendre_tout(60)
        page = client.get(f"/analyses/{aid}").text
        assert "Documents à vérifier" in page and "classé formulaire de collecte" in page


# --- Changer le type d'un document déposé ----------------------------------------------------

def _utilisateur(session, role="analyste"):
    from sqlalchemy import select

    from conformite.modeles import Utilisateur

    services.utilisateur_par_defaut(session)
    return session.scalars(select(Utilisateur).where(Utilisateur.role == role)).first()


def test_changer_le_type_d_un_document_analyse(session):
    from conformite.journal import entrees, verifier_chaine
    from conformite.modeles import Analyse

    dossier = services.creer_dossier(session, "Académie")
    doc = services.ajouter_document(session, dossier, "page.html", PAGE_MENTIONS.encode(), "formulaire")
    avant = services.lancer_analyse(session, dossier, synchrone=True)
    session.expire_all()
    avant = session.get(Analyse, avant.id)
    assert avant.indicateurs["politique_fourni"] is False
    cites = [c for c in avant.constats if c.ancre and c.ancre.startswith("FOR-")]
    assert cites

    services.changer_type_document(session, doc, "politique", _utilisateur(session))
    assert doc.type == "politique" and doc.meta["type_origine"] == "choisi"
    assert doc.meta["code"] == "POL" and doc.meta["codes_precedents"] == ["FOR"]
    assert all(sg.ancre.startswith("POL-") for sg in doc.segments)
    assert services.avertissements_document(doc) == []  # plus de « formulaire sans champ »

    # L'analyse déjà faite ne change pas, et ses citations retrouvent leur passage
    for c in cites:
        trouve = services.retrouver_segment(dossier, c.ancre)
        assert trouve and trouve[0].id == doc.id and trouve[0].segments[trouve[1]].ancre == "POL" + c.ancre[3:]

    # Tracé au journal, chaîne intacte ; la nouvelle analyse voit une politique
    (entree,) = [e for e in entrees(session, dossier.id) if e.type == "document_type_modifie"]
    assert entree.contenu["avant"] == "formulaire" and entree.contenu["apres"] == "politique"
    assert verifier_chaine(session, dossier.id)["valide"]
    apres = services.lancer_analyse(session, dossier, synchrone=True)
    session.expire_all()
    apres = session.get(Analyse, apres.id)
    assert apres.indicateurs["politique_fourni"] is True and apres.indicateurs["formulaire_fourni"] is False


def test_changer_le_type_refuse(session):
    dossier = services.creer_dossier(session, "Académie")
    doc = services.ajouter_document(session, dossier, "politique.html", PAGE_MENTIONS.encode())
    u = _utilisateur(session)
    with pytest.raises(services.ErreurMetier, match="déjà classé"):
        services.changer_type_document(session, doc, "politique", u)
    with pytest.raises(services.ErreurMetier, match="inconnu"):
        services.changer_type_document(session, doc, "facture", u)
    analyse = services.lancer_analyse(session, dossier, synchrone=True)
    analyse.statut = "en_cours"
    session.commit()
    with pytest.raises(services.ErreurMetier, match="en cours"):
        services.changer_type_document(session, doc, "annexes", u)


def test_un_code_d_ancre_n_est_jamais_reattribue(session):
    dossier = services.creer_dossier(session, "Académie")
    u = _utilisateur(session)
    a = services.ajouter_document(session, dossier, "politique.html", PAGE_MENTIONS.encode())
    assert a.segments[0].ancre.startswith("POL-")
    services.changer_type_document(session, a, "formulaire", u)
    # Les anciens constats citent POL-… : une nouvelle politique ne reprend pas ce code
    b = services.ajouter_document(session, dossier, "politique_v2.html", PAGE_MENTIONS.encode() + b"<p>v2</p>")
    assert b.segments[0].ancre.startswith("POL2-")
    # Le document qui l'a porté peut le reprendre : ce sont les mêmes segments
    services.changer_type_document(session, a, "politique", u)
    assert a.segments[0].ancre.startswith("POL-") and a.meta["codes_precedents"] == ["FOR"]


def test_changer_le_type_par_la_page_et_l_api():
    with TestClient(creer_application()) as client:
        u = {x["role"]: x["id"] for x in client.get("/api/utilisateurs").json()}
        did = client.post("/api/dossiers", json={"nom": "Académie"}).json()["id"]
        doc = client.post(f"/api/dossiers/{did}/documents", data={"type": "formulaire"},
                          files={"fichier": ("page.html", PAGE_MENTIONS.encode())}).json()
        aid = client.post(f"/api/dossiers/{did}/analyses").json()["id"]
        executeur.attendre_tout(60)
        assert "Changer le type" in client.get(f"/dossiers/{did}").text

        # Page : redirection avec message, puis erreur si le type ne change pas
        r = client.post(f"/documents/{doc['id']}/type", data={"type": "politique"}, follow_redirects=False)
        assert r.status_code == 303 and "Relancez" in r.headers["location"]
        r = client.post(f"/documents/{doc['id']}/type", data={"type": "politique"}, follow_redirects=False)
        assert "erreur=" in r.headers["location"]

        # Un constat de l'analyse d'avant garde son extrait, sous son ancre d'origine
        constats = client.get(f"/api/analyses/{aid}/constats").json()
        cite = next(c for c in constats if (c["extrait_document"]["localisation"] or "").startswith("FOR-"))
        page = client.get(f"/constats/{cite['id']}").text
        assert "le type du document a changé" in page and 'class="cite"' in page

        # API : utilisateur obligatoire, type contrôlé
        assert client.post(f"/api/documents/{doc['id']}/type", json={"type": "registre"}).status_code == 401
        entete = {"X-Utilisateur": str(u["analyste"])}
        assert client.post(f"/api/documents/{doc['id']}/type", json={"type": "facture"}, headers=entete).status_code == 422
        r = client.post(f"/api/documents/{doc['id']}/type", json={"type": "annexes"}, headers=entete)
        assert r.status_code == 200 and r.json()["type"] == "annexes"
