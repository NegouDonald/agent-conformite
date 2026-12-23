"""Vidéo de démonstration de l'interface, enregistrée avec Playwright puis convertie en MP4.

Scénario : créer le dossier « Carte de fidélité Mboa+ », déposer sa politique de confidentialité
(PDF), lancer l'analyse, valider FIN-04, rejeter INF-03 (« Faux positif »), passer en référent
juridique pour valider PRF-01, puis montrer le journal d'audit et le rapport.

    python scripts/demo_video.py
    python scripts/demo_video.py --pdf chemin/politique.pdf --sortie demo.mp4 --visible

Le script lance son propre serveur sur une base et un dossier de fichiers temporaires : la base
de travail (donnees/conformite.db) n'est pas touchée. Le moteur est forcé en mode hors ligne
(aucun appel payant) ; --llm garde celui du fichier .env (environ 0,33 $ par analyse avec Claude).

Prérequis : pip install playwright ; python -m playwright install chromium ; ffmpeg.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

RACINE = Path(__file__).resolve().parent.parent
NOM_PDF = "politique_confidentialite_mboa_market.pdf"
NOM_DOSSIER = "Carte de fidélité Mboa+"
TAILLE = {"width": 1280, "height": 720}
PAUSE_MS = 2000  # temps passé sur chaque page
RALENTI_MS = 800  # délai ajouté à chaque action Playwright


def trouver_pdf(chemin: str | None) -> Path:
    if chemin:
        candidats = [Path(chemin).expanduser()]
    else:
        candidats = [Path.cwd() / NOM_PDF, RACINE / NOM_PDF, RACINE / "exemples" / NOM_PDF,
                     Path.home() / "Téléchargements" / NOM_PDF, Path.home() / "Downloads" / NOM_PDF]
    for c in candidats:
        if c.is_file():
            return c.resolve()
    raise SystemExit("PDF introuvable. Cherché : " + ", ".join(str(c) for c in candidats) + ". Indiquez-le avec --pdf.")


def port_occupe(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def lancer_serveur(port: int, temp: Path, llm: bool) -> tuple[subprocess.Popen, Path]:
    env = dict(os.environ)
    env["CONFORMITE_BASE_DE_DONNEES"] = f"sqlite:///{temp / 'demo.db'}"
    env["CONFORMITE_DOSSIER_FICHIERS"] = str(temp / "fichiers")
    if not llm:
        env["CONFORMITE_FOURNISSEUR_LLM"] = "hors_ligne"
    journal = temp / "serveur.log"
    with journal.open("w") as sortie:
        proc = subprocess.Popen(
            [sys.executable, "-m", "conformite", "serveur", "--hote", "127.0.0.1", "--port", str(port)],
            cwd=RACINE, env=env, stdout=sortie, stderr=subprocess.STDOUT,
        )
    limite = time.monotonic() + 30
    while time.monotonic() < limite:
        if proc.poll() is not None:
            break
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/sante", timeout=1) as r:
                if r.status == 200:
                    return proc, journal
        except OSError:
            time.sleep(0.3)
    arreter_serveur(proc)
    raise SystemExit("Le serveur n'a pas démarré. Fin de son journal :\n" + journal.read_text()[-2000:])


def arreter_serveur(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def convertir_mp4(webm: Path, mp4: Path) -> None:
    mp4.parent.mkdir(parents=True, exist_ok=True)
    commande = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(webm),
                "-c:v", "libx264", "-preset", "medium", "-crf", "23", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", str(mp4)]
    resultat = subprocess.run(commande, capture_output=True, text=True)
    if resultat.returncode != 0:
        raise SystemExit("Échec de la conversion ffmpeg :\n" + resultat.stderr)


# --- Le scénario --------------------------------------------------------------------------------

def etape(texte: str) -> None:
    print(f"  · {texte}", flush=True)


def pause(page: Page) -> None:
    page.wait_for_timeout(PAUSE_MS)


def soumettre(page: Page, action) -> None:
    """Déclenche un envoi de formulaire et attend la page suivante (après redirection)."""
    with page.expect_navigation():
        action()
    pause(page)


def defiler(page: Page, fois: int = 3, pas: int = 400) -> None:
    for _ in range(fois):
        page.mouse.wheel(0, pas)
        page.wait_for_timeout(700)


def revenir_a_l_analyse(page: Page, url_analyse: str) -> None:
    if "/constats/" in page.url:  # le lien « ← Analyse n° N » de la page du constat
        soumettre(page, lambda: page.get_by_role("link", name=re.compile(r"^← Analyse n°")).click())
    elif not page.url.split("?")[0].endswith(url_analyse.split("?")[0]):
        page.goto(url_analyse)
        pause(page)


def ouvrir_constat(page: Page, controle: str) -> None:
    soumettre(page, lambda: page.get_by_role("link", name=controle, exact=True).click())


def decider(page: Page, action: str, motif: str | None = None) -> None:
    """Fait défiler jusqu'au formulaire de décision (sous la ligne de flottaison en 1280×720),
    choisit le motif s'il y en a un, laisse le temps de le lire, puis clique."""
    bouton = page.get_by_role("button", name=action, exact=True)
    bouton.scroll_into_view_if_needed()
    page.wait_for_timeout(1000)
    if motif:
        page.locator("#motif").select_option(label=motif)
        page.wait_for_timeout(1000)
    soumettre(page, bouton.click)


def scenario(page: Page, base: str, pdf: Path, attente_analyse_ms: int) -> None:
    etape("Tableau de bord")
    page.goto(base)
    pause(page)

    etape(f"Création du dossier « {NOM_DOSSIER} »")
    soumettre(page, lambda: page.get_by_role("link", name="Nouveau dossier", exact=True).click())
    page.locator("#nom").fill(NOM_DOSSIER)
    soumettre(page, lambda: page.get_by_role("button", name="Créer seulement").click())

    etape(f"Dépôt de {pdf.name}")
    page.locator("#fichier").set_input_files(pdf)
    page.locator("#type").select_option("politique")
    soumettre(page, lambda: page.get_by_role("button", name="Ajouter", exact=True).click())

    etape("Analyse")
    soumettre(page, lambda: page.get_by_role("button", name="Lancer une analyse").click())
    page.locator("div.score").wait_for(timeout=attente_analyse_ms)  # la page se recharge pendant l'analyse
    url_analyse = page.url
    pause(page)

    etape("FIN-04 : valider")
    ouvrir_constat(page, "FIN-04")
    decider(page, "Valider")

    etape("INF-03 : rejeter, motif « Faux positif »")
    revenir_a_l_analyse(page, url_analyse)
    ouvrir_constat(page, "INF-03")
    decider(page, "Rejeter", motif="Faux positif")

    etape("Passage en référent juridique, PRF-01 : valider")
    soumettre(page, lambda: page.get_by_label("Utilisateur", exact=True).select_option(label="Référent juridique (démo)"))
    revenir_a_l_analyse(page, url_analyse)
    ouvrir_constat(page, "PRF-01")
    decider(page, "Valider")
    revenir_a_l_analyse(page, url_analyse)

    etape("Journal d'audit")
    soumettre(page, lambda: page.get_by_role("link", name="Journal d'audit et vérification de la chaîne").click())
    defiler(page)
    pause(page)

    etape("Rapport")
    page.goto(url_analyse)
    pause(page)
    lien = page.get_by_role("link", name="HTML", exact=True)
    lien.evaluate("a => a.removeAttribute('target')")  # même onglet : une seule vidéo
    soumettre(page, lambda: lien.click())
    defiler(page, fois=5)
    pause(page)


def main() -> None:
    p = argparse.ArgumentParser(description="Enregistre une vidéo de démonstration de l'interface (MP4).")
    p.add_argument("--pdf", help=f"politique à déposer (par défaut : {NOM_PDF}, cherché dans le dossier courant, "
                                 "le projet, exemples/ et Téléchargements)")
    p.add_argument("--sortie", default=str(RACINE / "donnees" / "demo_video.mp4"), help="fichier MP4 produit")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--llm", action="store_true", help="garder le moteur du fichier .env (appels payants)")
    p.add_argument("--visible", action="store_true", help="afficher le navigateur pendant l'enregistrement")
    args = p.parse_args()

    pdf = trouver_pdf(args.pdf)
    if shutil.which("ffmpeg") is None:
        raise SystemExit("ffmpeg est introuvable : installez-le (ex. sudo apt install ffmpeg).")
    if port_occupe(args.port):
        raise SystemExit(f"Le port {args.port} est déjà utilisé (un serveur déjà lancé ?). "
                         "Arrêtez-le ou choisissez un autre port avec --port.")
    base = f"http://127.0.0.1:{args.port}"
    sortie = Path(args.sortie).expanduser().resolve()

    with tempfile.TemporaryDirectory(prefix="demo_conformite_") as dossier_temp:
        temp = Path(dossier_temp)
        print(f"Serveur de démonstration sur {base} ({'moteur du .env' if args.llm else 'mode hors ligne'}, base temporaire)")
        serveur, _ = lancer_serveur(args.port, temp, args.llm)
        try:
            with sync_playwright() as pw:
                navigateur = pw.chromium.launch(headless=not args.visible, slow_mo=RALENTI_MS)
                contexte = navigateur.new_context(
                    viewport=TAILLE, record_video_dir=str(temp / "videos"), record_video_size=TAILLE, locale="fr-FR",
                )
                page = contexte.new_page()
                page.set_default_timeout(30_000)
                try:
                    scenario(page, base, pdf, attente_analyse_ms=(600_000 if args.llm else 60_000))
                finally:
                    video = Path(page.video.path())
                    contexte.close()  # la vidéo est écrite à la fermeture du contexte
                    navigateur.close()
        finally:
            arreter_serveur(serveur)
        print("Conversion en MP4…")
        convertir_mp4(video, sortie)
    print(f"Vidéo : {sortie}")


if __name__ == "__main__":
    main()
