"""Lecture des formats et découpage en segments."""

import io

from conformite.ingestion import deviner_type, lire_document
from conformite.texte import normaliser, phrase_autour

from .conftest import EXEMPLES


def test_normalisation_garde_la_longueur():
    texte = "Données à caractère personnel — l’Autorité"
    assert len(normaliser(texte)) == len(texte)
    assert normaliser(texte).startswith("donnees a caractere")


def test_phrase_autour():
    texte = "Première phrase. Nous conservons vos données 3 ans. Dernière."
    debut = texte.index("3 ans")
    assert phrase_autour(texte, debut, debut + 5) == "Nous conservons vos données 3 ans."


def test_deviner_type():
    assert deviner_type("Registre_RH.docx") == "registre"
    assert deviner_type("formulaire-inscription.html") == "formulaire"
    assert deviner_type("politique_confidentialite.pdf") == "politique"
    assert deviner_type("contrat_hebergeur.pdf") == "annexes"


def test_markdown_titres_et_listes():
    md = "# Titre\n\nFinalités :\n- Gestion des commandes\n- Facturation\n\n| A | B |\n|---|---|\n| x | y |\n"
    lecture = lire_document("registre.md", md.encode())
    genres = [s.genre for s in lecture.segments]
    assert genres == ["titre", "texte", "liste", "liste", "tableau", "tableau"]


def test_formulaire_html_champs_et_case_precochee():
    chemin = EXEMPLES / "ecole-les-manguiers" / "formulaire_preinscription.html"
    lecture = lire_document(chemin.name, chemin.read_bytes())
    champs = {c.nom: c for c in lecture.champs}
    assert champs["nom"].obligatoire and champs["region"].type == "select"
    assert champs["offres"].coche is True
    assert any(s.texte.startswith("[Case pré-cochée]") for s in lecture.segments)


def test_docx_tableau():
    from docx import Document

    doc = Document()
    doc.add_heading("Registre", level=1)
    t = doc.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "Finalités"
    t.rows[0].cells[1].text = "Gestion des commandes"
    tampon = io.BytesIO()
    doc.save(tampon)
    lecture = lire_document("registre.docx", tampon.getvalue())
    assert lecture.segments[0].genre == "titre"
    assert lecture.segments[1].texte == "Finalités : Gestion des commandes"


def test_pdf_titres_et_paragraphes():
    chemin = EXEMPLES / "microfinance-epargne-plus" / "politique_protection_donnees.pdf"
    lecture = lire_document(chemin.name, chemin.read_bytes())
    titres = [s.texte for s in lecture.segments if s.genre == "titre"]
    assert "Durée de conservation" in titres
    assert any("10 ans après la fin du crédit" in s.texte for s in lecture.segments)


def test_format_refuse():
    import pytest

    with pytest.raises(ValueError):
        lire_document("tableur.xlsx", b"...")
