"""Lecture des documents déposés : PDF, Word, HTML, Markdown, texte, images.

Chaque lecteur renvoie une liste de segments (un paragraphe, une ligne de tableau,
un élément de liste…) et des métadonnées. Pour un formulaire HTML, les champs
sont décrits un par un : libellé, obligatoire ou non, case pré-cochée ou non.
"""

from __future__ import annotations

import io
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..texte import normaliser

TAILLE_MAX_SEGMENT = 1200


@dataclass
class SegmentBrut:
    texte: str
    page: int = 1
    genre: str = "texte"  # texte | titre | liste | tableau | champ


@dataclass
class ChampFormulaire:
    libelle: str
    nom: str
    type: str
    obligatoire: bool = False
    coche: bool = False
    options: list[str] = field(default_factory=list)


@dataclass
class LectureDocument:
    segments: list[SegmentBrut] = field(default_factory=list)
    champs: list[ChampFormulaire] = field(default_factory=list)
    avertissements: list[str] = field(default_factory=list)

    def meta(self) -> dict:
        return {"champs": [asdict(c) for c in self.champs], "avertissements": self.avertissements}


# Mots du nom de fichier qui désignent un type, cherchés en mots entiers : « form » ne doit pas
# reconnaître « formation », « information » ni « plateforme ». Le premier type trouvé l'emporte.
MOTS_TYPE = (
    ("registre", r"\b(registres?|fiches?)\b"),
    ("formulaire", r"\b(formulaires?|forms?|inscriptions?)\b"),
    ("politique", r"\b(politiques?|confidentialite|privacy|mentions?|rgpd|vie privee|donnees personnelles)\b"),
    ("annexes", r"\b(annexes?|contrats?|conventions?|avenants?|autorisations?|aipd|dpa|cgu|cgv)\b"),
)


def type_d_apres_nom(nom_fichier: str) -> str | None:
    """Type désigné par un mot du nom du fichier, ou None si le nom ne dit rien."""
    mots = re.sub(r"[^a-z0-9]+", " ", normaliser(Path(nom_fichier).stem))
    for type_document, motif in MOTS_TYPE:
        if re.search(motif, mots):
            return type_document
    return None


def deviner_type(nom_fichier: str) -> str:
    """Type de document deviné à partir du nom du fichier (annexe si le nom ne dit rien)."""
    return type_d_apres_nom(nom_fichier) or "annexes"


def _decouper(texte: str) -> list[str]:
    """Coupe un paragraphe trop long en morceaux de phrases complètes."""
    texte = re.sub(r"[ \t]+", " ", texte).strip()
    if len(texte) <= TAILLE_MAX_SEGMENT:
        return [texte] if texte else []
    morceaux, courant = [], ""
    for phrase in re.split(r"(?<=[.!?;])\s+", texte):
        if courant and len(courant) + len(phrase) > TAILLE_MAX_SEGMENT:
            morceaux.append(courant.strip())
            courant = ""
        courant += phrase + " "
    if courant.strip():
        morceaux.append(courant.strip())
    return morceaux


def _depuis_lignes(lignes: list[str], page: int = 1) -> list[SegmentBrut]:
    """Texte brut ou Markdown : un segment par paragraphe, titre ou élément de liste."""
    segments: list[SegmentBrut] = []
    paragraphe: list[str] = []

    def vider():
        if paragraphe:
            for m in _decouper(" ".join(paragraphe)):
                segments.append(SegmentBrut(m, page, "texte"))
            paragraphe.clear()

    for brut in lignes:
        ligne = brut.strip()
        if not ligne:
            vider()
            continue
        if ligne.startswith("#"):
            vider()
            segments.append(SegmentBrut(ligne.lstrip("#").strip(), page, "titre"))
        elif re.match(r"^([-*+•]|\d+[.)])\s+", ligne):
            vider()
            texte = re.sub(r"^([-*+•]|\d+[.)])\s+", "", ligne)
            segments.append(SegmentBrut(texte, page, "liste"))
        elif ligne.startswith("|"):
            vider()
            cellules = [c.strip() for c in ligne.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cellules if c):
                continue  # ligne de séparation d'un tableau Markdown
            segments.append(SegmentBrut(" : ".join(c for c in cellules if c), page, "tableau"))
        else:
            paragraphe.append(ligne)
    vider()
    return segments


def lire_texte(contenu: bytes) -> LectureDocument:
    texte = contenu.decode("utf-8", errors="replace")
    return LectureDocument(segments=_depuis_lignes(texte.splitlines()))


def lire_docx(contenu: bytes) -> LectureDocument:
    from docx import Document as DocxDocument

    doc = DocxDocument(io.BytesIO(contenu))
    segments: list[SegmentBrut] = []
    corps = doc.element.body
    # On parcourt paragraphes et tableaux dans l'ordre du document.
    for bloc in corps.iterchildren():
        balise = bloc.tag.rsplit("}", 1)[-1]
        if balise == "p":
            from docx.text.paragraph import Paragraph

            p = Paragraph(bloc, doc)
            texte = p.text.strip()
            if not texte:
                continue
            style = (p.style.name or "").lower() if p.style is not None else ""
            genre = "titre" if style.startswith(("heading", "titre", "title")) else (
                "liste" if "list" in style or "liste" in style else "texte"
            )
            for m in _decouper(texte):
                segments.append(SegmentBrut(m, 1, genre))
        elif balise == "tbl":
            from docx.table import Table

            table = Table(bloc, doc)
            for ligne in table.rows:
                cellules = []
                for cellule in ligne.cells:
                    t = " ".join(cellule.text.split())
                    if t and (not cellules or cellules[-1] != t):  # cellules fusionnées
                        cellules.append(t)
                if cellules:
                    for m in _decouper(" : ".join(cellules)):
                        segments.append(SegmentBrut(m, 1, "tableau"))
    return LectureDocument(segments=segments)


def _ocr_images(images) -> tuple[list[str], list[str]]:
    try:
        import pytesseract
    except ImportError:
        return [], ["OCR indisponible : installez pytesseract et Tesseract (langue fra)."]
    textes = [pytesseract.image_to_string(img, lang="fra") for img in images]
    return textes, []


def lire_pdf(contenu: bytes) -> LectureDocument:
    from pypdf import PdfReader

    lecture = LectureDocument()
    lecteur = PdfReader(io.BytesIO(contenu))
    pages_vides = []
    for numero, page in enumerate(lecteur.pages, start=1):
        texte = page.extract_text() or ""
        if len(texte.strip()) < 20:
            pages_vides.append(numero)
            continue
        lecture.segments.extend(_segments_mis_en_page(texte, numero))
    if pages_vides and not lecture.segments:
        # Document scanné : on tente l'OCR si les outils sont installés.
        try:
            from pdf2image import convert_from_bytes

            images = convert_from_bytes(contenu, dpi=300)
            textes, avert = _ocr_images(images)
            lecture.avertissements.extend(avert)
            for numero, t in enumerate(textes, start=1):
                lecture.segments.extend(_segments_mis_en_page(t, numero))
        except ImportError:
            lecture.avertissements.append(
                "PDF sans couche texte (scan) : installez pdf2image, pytesseract et Tesseract pour l'OCR."
            )
    elif pages_vides:
        lecture.avertissements.append(f"Pages sans texte ignorées : {pages_vides}")
    return lecture


_PUCE = re.compile(r"^([-*+•▪◦]|\d+[.)])\s+")


def _est_titre(ligne: str, suivante: str | None) -> bool:
    """Ligne courte, sans ponctuation finale, suivie d'une ligne qui commence par une majuscule."""
    return (
        len(ligne) <= 80
        and ligne[:1].isupper()
        and not ligne.endswith((".", ",", ";", ":"))
        and (suivante is None or suivante[:1].isupper() or bool(_PUCE.match(suivante)))
    )


def _segments_mis_en_page(texte: str, page: int) -> list[SegmentBrut]:
    """Texte issu d'un PDF ou d'un OCR : les paragraphes sont coupés en lignes.
    On recolle les lignes d'un même paragraphe et on repère titres et puces."""
    lignes = [l.strip() for l in texte.splitlines()]
    segments: list[SegmentBrut] = []
    courant = ""

    def vider():
        nonlocal courant
        for m in _decouper(courant):
            segments.append(SegmentBrut(m, page, "texte"))
        courant = ""

    for i, l in enumerate(lignes):
        suivante = next((x for x in lignes[i + 1:] if x), None)
        if not l:
            vider()
            continue
        if _PUCE.match(l):
            vider()
            courant = _PUCE.sub("", l)
            if l.endswith((".", ";", "!", "?")):
                segments.append(SegmentBrut(courant, page, "liste"))
                courant = ""
            continue
        if not courant and _est_titre(l, suivante):
            segments.append(SegmentBrut(l, page, "titre"))
            continue
        courant = f"{courant} {l}".strip() if courant else l
        if l.endswith((".", "!", ":", ";")) or (l.endswith("?") and len(courant) < 120):
            vider()
    vider()
    return segments


def lire_image(contenu: bytes) -> LectureDocument:
    lecture = LectureDocument()
    try:
        from PIL import Image
    except ImportError:
        lecture.avertissements.append("Pillow non installé : impossible de lire l'image.")
        return lecture
    textes, avert = _ocr_images([Image.open(io.BytesIO(contenu))])
    lecture.avertissements.extend(avert)
    for t in textes:
        lecture.segments.extend(_segments_mis_en_page(t, 1))
    return lecture


BLOCS_HTML = ("h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "label", "tr", "dt", "dd", "legend", "option", "button")


def lire_html(contenu: bytes) -> LectureDocument:
    from bs4 import BeautifulSoup

    soupe = BeautifulSoup(contenu, "html.parser")
    for balise in soupe(["script", "style", "noscript", "template"]):
        balise.decompose()
    lecture = LectureDocument()

    # 1. Champs de formulaire
    for champ in soupe.find_all(["input", "select", "textarea"]):
        type_champ = (champ.get("type") or champ.name).lower()
        if type_champ in ("hidden", "submit", "button", "reset", "image"):
            continue
        libelle = ""
        if champ.get("id"):
            lab = soupe.find("label", attrs={"for": champ["id"]})
            if lab:
                libelle = lab.get_text(" ", strip=True)
        if not libelle and champ.find_parent("label"):
            libelle = champ.find_parent("label").get_text(" ", strip=True)
        if not libelle:
            libelle = champ.get("placeholder") or champ.get("aria-label") or champ.get("name") or ""
        libelle = " ".join(libelle.split())
        obligatoire = champ.has_attr("required") or "*" in libelle or "obligatoire" in libelle.lower()
        options = [o.get_text(" ", strip=True) for o in champ.find_all("option")] if champ.name == "select" else []
        lecture.champs.append(
            ChampFormulaire(
                libelle=libelle,
                nom=champ.get("name") or "",
                type=type_champ,
                obligatoire=obligatoire,
                coche=champ.has_attr("checked"),
                options=options,
            )
        )

    # 2. Texte, bloc par bloc, sans doublon (un <li> contenant un <p> n'est lu qu'une fois)
    deja_vus: set[int] = set()
    for bloc in soupe.find_all(BLOCS_HTML):
        if any(id(parent) in deja_vus for parent in bloc.parents):
            continue
        if bloc.name == "option":
            continue
        if bloc.name == "tr":
            cellules = [c.get_text(" ", strip=True) for c in bloc.find_all(["td", "th"])]
            texte = " : ".join(c for c in cellules if c)
            genre = "tableau"
        else:
            texte = bloc.get_text(" ", strip=True)
            genre = "titre" if bloc.name.startswith("h") or bloc.name == "legend" else (
                "liste" if bloc.name in ("li", "dd") else ("champ" if bloc.name == "label" else "texte")
            )
            # Une case à cocher garde son état dans le texte : la preuve devient citable.
            cases = bloc.find_all("input", attrs={"type": re.compile("checkbox", re.I)})
            if not cases and bloc.name == "label" and bloc.get("for"):
                cible = soupe.find(id=bloc.get("for"))
                if cible is not None and (cible.get("type") or "").lower() == "checkbox":
                    cases = [cible]
            if len(cases) == 1:
                etat = "pré-cochée" if cases[0].has_attr("checked") else "non cochée"
                texte = f"[Case {etat}] {texte}"
        deja_vus.add(id(bloc))
        texte = " ".join(texte.split())
        if texte:
            for m in _decouper(texte):
                lecture.segments.append(SegmentBrut(m, 1, genre))

    if not lecture.segments:
        lecture.segments = _depuis_lignes(soupe.get_text("\n").splitlines())
    return lecture


LECTEURS = {
    ".pdf": lire_pdf,
    ".docx": lire_docx,
    ".html": lire_html,
    ".htm": lire_html,
    ".md": lire_texte,
    ".markdown": lire_texte,
    ".txt": lire_texte,
    ".png": lire_image,
    ".jpg": lire_image,
    ".jpeg": lire_image,
}


def lire_document(nom_fichier: str, contenu: bytes) -> LectureDocument:
    extension = Path(nom_fichier).suffix.lower()
    lecteur = LECTEURS.get(extension)
    if lecteur is None:
        raise ValueError(
            f"Format non pris en charge : {extension or 'sans extension'}. "
            f"Formats acceptés : {', '.join(sorted(LECTEURS))}"
        )
    lecture = lecteur(contenu)
    if not lecture.segments:
        lecture.avertissements.append("Aucun texte n'a pu être extrait de ce document.")
    return lecture
