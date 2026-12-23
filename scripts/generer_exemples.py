"""Génère les fichiers Word et PDF des dossiers d'exemple à partir de leurs sources Markdown.

Usage : python scripts/generer_exemples.py
Les dossiers d'exemple couvrent ainsi les formats .md, .html, .docx et .pdf.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SOURCES = RACINE / "exemples" / "sources"
DOSSIERS = RACINE / "exemples" / "dossiers"


def lignes_tableau(md: str) -> list[list[str]]:
    lignes = []
    for l in md.splitlines():
        if l.startswith("|") and not re.fullmatch(r"\|[\s:|-]+\|", l.strip()):
            lignes.append([c.strip() for c in l.strip().strip("|").split("|")])
    return lignes


def md_vers_docx(source: Path, cible: Path) -> None:
    from docx import Document

    doc = Document()
    md = source.read_text(encoding="utf-8")
    titre = next((l.lstrip("# ").strip() for l in md.splitlines() if l.startswith("#")), source.stem)
    doc.add_heading(titre, level=1)
    lignes = lignes_tableau(md)
    if lignes:
        table = doc.add_table(rows=0, cols=len(lignes[0]))
        table.style = "Table Grid"
        for ligne in lignes[1:]:  # la première ligne est l'en-tête « Rubrique | Contenu »
            cellules = table.add_row().cells
            for i, texte in enumerate(ligne):
                cellules[i].text = texte
    doc.save(cible)


def md_vers_html(md: str) -> str:
    morceaux, liste = [], False
    for l in md.splitlines():
        l = l.rstrip()
        if l.startswith("- "):
            if not liste:
                morceaux.append("<ul>")
                liste = True
            morceaux.append(f"<li>{html.escape(l[2:])}</li>")
            continue
        if liste:
            morceaux.append("</ul>")
            liste = False
        if l.startswith("## "):
            morceaux.append(f"<h2>{html.escape(l[3:])}</h2>")
        elif l.startswith("# "):
            morceaux.append(f"<h1>{html.escape(l[2:])}</h1>")
        elif l:
            morceaux.append(f"<p>{html.escape(l)}</p>")
    if liste:
        morceaux.append("</ul>")
    return "<html><head><meta charset='utf-8'><style>body{font-family:sans-serif;font-size:11pt}</style></head><body>" + "".join(morceaux) + "</body></html>"


def md_vers_pdf(source: Path, cible: Path) -> None:
    from weasyprint import HTML

    HTML(string=md_vers_html(source.read_text(encoding="utf-8"))).write_pdf(cible)


def main() -> None:
    src = SOURCES / "microfinance-epargne-plus"
    dst = DOSSIERS / "microfinance-epargne-plus"
    md_vers_docx(src / "registre.md", dst / "registre_credits.docx")
    md_vers_pdf(src / "politique.md", dst / "politique_protection_donnees.pdf")
    print("Fichiers générés dans", dst)


if __name__ == "__main__":
    main()
