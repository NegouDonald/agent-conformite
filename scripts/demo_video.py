"""Vidéo de démonstration de l'interface, enregistrée avec Playwright puis convertie en MP4.

Scénario : créer le dossier « Carte de fidélité Mboa+ », déposer sa politique de confidentialité
(PDF), lancer l'analyse, valider FIN-04, rejeter INF-03 (« Faux positif »), tenter de valider
PRF-01 en analyste (refusé : point réservé au référent), passer en référent juridique pour le
valider, puis montrer le journal d'audit et le rapport.

Mise en scène : page zoomée à 125 %, bandeau de titre d'étape en haut, élément encadré en rouge
pendant 1 s avant chaque action, pauses de 7 s sur les écrans clés (résultat de l'analyse, revue
de FIN-04, refus sur PRF-01, journal) et de 3 s ailleurs, sous-titres incrustés dans la vidéo
(et écrits à côté, au format .srt).

    python scripts/demo_video.py
    python scripts/demo_video.py --pdf chemin/politique.pdf --sortie demo.mp4 --visible

Le script lance son propre serveur sur une base et un dossier de fichiers temporaires : la base
de travail (donnees/conformite.db) n'est pas touchée. Le moteur est forcé en mode hors ligne
(aucun appel payant) ; --llm garde celui du fichier .env (environ 0,33 $ par analyse avec Claude).

Prérequis : pip install playwright ; python -m playwright install chromium ; ffmpeg (avec libass
pour incruster les sous-titres).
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

from playwright.sync_api import Locator, Page, sync_playwright

RACINE = Path(__file__).resolve().parent.parent
NOM_PDF = "politique_confidentialite_mboa_market.pdf"
NOM_DOSSIER = "Carte de fidélité Mboa+"

TAILLE = {"width": 1280, "height": 720}  # fenêtre du navigateur et image de la vidéo
# Zoom CSS de la page. Un facteur d'échelle d'appareil (device_scale_factor) ne convient pas :
# la vidéo capture la fenêtre en points CSS et laisserait une bande grise autour de la page.
ZOOM = 1.25

RALENTI_MS = 800  # délai ajouté à chaque action Playwright
PAUSE_MS = 3000  # temps passé sur une page
PAUSE_LONGUE_MS = 7000  # écrans clés : résultat de l'analyse, revue de FIN-04, refus sur PRF-01, journal
CADRE_MS = 1000  # durée de l'encadré rouge avant une action

# Bandeau de titre d'étape, recréé à chaque chargement de page. Le titre est gardé dans le
# sessionStorage de l'onglet ; pointer-events: none laisse passer les clics vers la page.
BANDEAU_JS = """
(() => {
  const zoomer = () => { if (document.documentElement) document.documentElement.style.zoom = '%ZOOM%'; };
  zoomer();
  const poser = () => {
    zoomer();
    if (!document.body || document.getElementById('bandeau-demo')) return;
    const style = document.createElement('style');
    style.textContent = `
      #bandeau-demo { position: fixed; top: 0; left: 0; right: 0; z-index: 2147483647; pointer-events: none;
        min-height: 34px; padding: 6px 16px; display: flex; align-items: center; justify-content: center;
        background: #1f5fbf; color: #fff; font: 600 15px/1.3 system-ui, sans-serif; text-align: center;
        box-shadow: 0 2px 8px rgba(0, 0, 0, .3); }
      #bandeau-demo:empty { display: none; }
      body { padding-top: 46px !important; }
      html { scroll-padding-top: 60px; }`;
    document.head.appendChild(style);
    const bandeau = document.createElement('div');
    bandeau.id = 'bandeau-demo';
    bandeau.textContent = sessionStorage.getItem('etape-demo') || '';
    document.body.prepend(bandeau);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', poser); else poser();
})();
""".replace("%ZOOM%", str(ZOOM))

# Sous-titres incrustés (libass) : texte blanc sur un bandeau noir opaque (BorderStyle=3), lisible
# même au-dessus d'une page dense, en bas de l'image.
STYLE_SOUS_TITRES = ("FontName=DejaVu Sans,FontSize=11,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                     "BackColour=&H00000000,BorderStyle=3,Outline=4,Shadow=0,MarginV=14")


# --- Serveur, PDF, conversion ---------------------------------------------------------------------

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


def lancer_serveur(port: int, temp: Path, llm: bool) -> subprocess.Popen:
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
                    return proc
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


def convertir_mp4(webm: Path, mp4: Path, srt: Path | None, mode: str) -> None:
    """Convertit en MP4 (H.264). mode : « incrustes » (sous-titres dans l'image), « piste »
    (piste de sous-titres activable dans le lecteur) ou « aucun »."""
    mp4.parent.mkdir(parents=True, exist_ok=True)
    commande = ["ffmpeg", "-y", "-loglevel", "error", "-i", webm.name]
    if srt and mode == "incrustes":
        # Chemin relatif (ffmpeg lancé dans le dossier du fichier) : rien à échapper dans le filtre.
        commande += ["-vf", f"subtitles={srt.name}:charenc=UTF-8:force_style='{STYLE_SOUS_TITRES}'"]
    elif srt and mode == "piste":
        commande += ["-i", srt.name, "-map", "0:v", "-map", "1:s", "-c:s", "mov_text", "-metadata:s:s:0", "language=fra"]
    commande += ["-c:v", "libx264", "-preset", "medium", "-crf", "23", "-pix_fmt", "yuv420p",
                 "-movflags", "+faststart", str(mp4)]
    resultat = subprocess.run(commande, cwd=webm.parent, capture_output=True, text=True)
    if resultat.returncode != 0:
        raise SystemExit("Échec de la conversion ffmpeg :\n" + resultat.stderr)


# --- Sous-titres ----------------------------------------------------------------------------------

class SousTitres:
    """Phrases horodatées depuis le début de l'enregistrement, écrites ensuite au format SRT."""

    def __init__(self) -> None:
        self.debut = time.monotonic()
        self.repliques: list[tuple[float, float, str]] = []
        self._en_cours: tuple[float, str] | None = None

    def _maintenant(self) -> float:
        return time.monotonic() - self.debut

    def dire(self, texte: str) -> None:
        self.terminer()
        self._en_cours = (self._maintenant(), texte)

    def terminer(self) -> None:
        if self._en_cours:
            debut, texte = self._en_cours
            self.repliques.append((debut, self._maintenant(), texte))
            self._en_cours = None

    def srt(self) -> str:
        def horodatage(t: float) -> str:
            ms = int(round(t * 1000))
            return f"{ms // 3_600_000:02d}:{ms // 60_000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
        blocs = [f"{i}\n{horodatage(d)} --> {horodatage(f)}\n{t}\n" for i, (d, f, t) in enumerate(self.repliques, 1)]
        return "\n".join(blocs)


# --- Mise en scène --------------------------------------------------------------------------------

class Demo:
    def __init__(self, page: Page, sous_titres: SousTitres) -> None:
        self.page, self.st, self.numero = page, sous_titres, 0

    def etape(self, titre: str, sous_titre: str) -> None:
        """Nouveau titre dans le bandeau (aussi sur la page suivante) et nouveau sous-titre."""
        self.numero += 1
        titre = f"{self.numero}. {titre}"
        print(f"  · {titre}", flush=True)
        self.page.evaluate(
            "t => { sessionStorage.setItem('etape-demo', t); const b = document.getElementById('bandeau-demo');"
            " if (b) b.textContent = t; }", titre,
        )
        self.st.dire(sous_titre)

    def pause(self, ms: int = PAUSE_MS) -> None:
        self.page.wait_for_timeout(ms)

    def encadrer(self, cible: Locator) -> None:
        """Encadre l'élément en rouge pendant 1 s ; le cadre reste jusqu'à l'action."""
        cible.scroll_into_view_if_needed()
        cible.evaluate("e => { e.style.outline = '4px solid #e00000'; e.style.outlineOffset = '3px'; }")
        self.pause(CADRE_MS)

    def retirer_cadre(self, cible: Locator) -> None:
        cible.evaluate("e => { e.style.outline = ''; e.style.outlineOffset = ''; }")

    def agir(self, cible: Locator, action) -> None:
        """Action qui reste sur la page (saisie, choix dans une liste, fichier)."""
        self.encadrer(cible)
        action()
        self.retirer_cadre(cible)

    def naviguer(self, cible: Locator, action=None, pause_ms: int = PAUSE_MS) -> None:
        """Action qui mène à une autre page (clic, envoi d'un formulaire) : on attend la page suivante."""
        self.encadrer(cible)
        with self.page.expect_navigation():
            (action or cible.click)()
        self.pause(pause_ms)

    def lien(self, nom: str | re.Pattern, exact: bool = True) -> Locator:
        return self.page.get_by_role("link", name=nom, exact=exact if isinstance(nom, str) else None)

    def bouton(self, nom: str) -> Locator:
        return self.page.get_by_role("button", name=nom, exact=True)

    def revenir_a_l_analyse(self, url_analyse: str) -> None:
        if "/constats/" in self.page.url:  # le lien « ← Analyse n° N » de la page du constat
            self.naviguer(self.lien(re.compile(r"^← Analyse n°")))
        elif self.page.url.split("?")[0] != url_analyse.split("?")[0]:
            self.page.goto(url_analyse)
            self.pause()

    def defiler(self, fois: int = 3, pas: int = 350) -> None:
        for _ in range(fois):
            self.page.mouse.wheel(0, pas)
            self.page.wait_for_timeout(700)


def scenario(d: Demo, base: str, pdf: Path, attente_analyse_ms: int) -> None:
    page = d.page
    page.goto(base)
    d.etape("Tableau de bord", "Tableau de bord : un dossier par traitement de données personnelles à auditer.")
    d.pause()

    d.etape("Créer le dossier du traitement", f"On crée le dossier du traitement « {NOM_DOSSIER} ».")
    d.naviguer(d.lien("Nouveau dossier"))
    d.agir(page.locator("#nom"), lambda: page.locator("#nom").fill(NOM_DOSSIER))
    d.naviguer(d.bouton("Créer seulement"))

    d.etape("Déposer la politique de confidentialité",
            "On dépose sa politique de confidentialité (PDF) et on indique de quel document il s'agit.")
    d.agir(page.locator("#fichier"), lambda: page.locator("#fichier").set_input_files(pdf))
    d.agir(page.locator("#type"), lambda: page.locator("#type").select_option("politique"))
    d.naviguer(d.bouton("Ajouter"))

    d.etape("Lancer l'analyse", "L'agent lit le document et évalue les 66 contrôles de la loi n° 2024/017.")
    d.naviguer(d.bouton("Lancer une analyse"), pause_ms=0)
    page.locator("div.score").wait_for(timeout=attente_analyse_ms)  # la page se recharge pendant l'analyse
    url_analyse = page.url
    score = page.locator("div.score").inner_text().split()[0]
    classement = page.locator("div.score + strong").inner_text().lower()
    d.etape("Résultat de l'analyse",
            f"Score : {score} / 100, {classement}. Rien n'entre dans le rapport sans la revue d'un humain.")
    d.pause(PAUSE_LONGUE_MS)

    d.etape("FIN-04 : l'analyste examine et valide l'écart",
            "FIN-04 : l'agent cite le passage exact du document et l'article de loi ; l'analyste vérifie.")
    d.naviguer(d.lien("FIN-04"), pause_ms=PAUSE_LONGUE_MS)
    d.st.dire("L'analyste valide l'écart : sa décision est enregistrée et tracée au journal.")
    d.naviguer(d.bouton("Valider"))

    d.etape("INF-03 : l'analyste rejette un faux positif",
            "INF-03 : l'analyste n'est pas d'accord avec l'agent et rejette le constat.")
    d.revenir_a_l_analyse(url_analyse)
    d.naviguer(d.lien("INF-03"))
    d.st.dire("Un rejet exige un motif : ici « Faux positif ».")
    d.agir(page.locator("#motif"), lambda: page.locator("#motif").select_option(label="Faux positif"))
    d.naviguer(d.bouton("Rejeter"))

    d.etape("PRF-01 : un point réservé au référent juridique",
            "PRF-01 (profilage) est un point délicat : l'analyste tente de le valider…")
    d.revenir_a_l_analyse(url_analyse)
    d.naviguer(d.lien("PRF-01"))
    d.naviguer(d.bouton("Valider"), pause_ms=0)
    d.st.dire("… refusé : seul le référent juridique peut trancher un point « à vérifier ».")
    d.pause(PAUSE_LONGUE_MS)

    d.etape("Le référent juridique tranche PRF-01",
            "On passe en référent juridique, qui confirme l'écart de profilage.")
    selecteur = page.get_by_label("Utilisateur", exact=True)
    d.naviguer(selecteur, lambda: selecteur.select_option(label="Référent juridique (démo)"))
    d.naviguer(d.bouton("Valider"))

    d.etape("Journal d'audit",
            "Le journal chaîne chaque événement par empreinte SHA-256 : toute modification serait détectée.")
    d.revenir_a_l_analyse(url_analyse)
    d.naviguer(d.lien("Journal d'audit et vérification de la chaîne"), pause_ms=PAUSE_LONGUE_MS)
    d.defiler()
    d.pause()

    d.etape("Rapport de conformité",
            "Le rapport reprend le score, les écarts validés, les corrections proposées et les décisions humaines.")
    page.goto(url_analyse)
    d.pause()
    lien = d.lien("HTML")
    lien.evaluate("a => a.removeAttribute('target')")  # même onglet : une seule vidéo
    d.naviguer(lien)
    d.defiler(fois=5)
    d.pause()


def main() -> None:
    p = argparse.ArgumentParser(description="Enregistre une vidéo de démonstration de l'interface (MP4).")
    p.add_argument("--pdf", help=f"politique à déposer (par défaut : {NOM_PDF}, cherché dans le dossier courant, "
                                 "le projet, exemples/ et Téléchargements)")
    p.add_argument("--sortie", default=str(RACINE / "donnees" / "demo_video.mp4"), help="fichier MP4 produit")
    p.add_argument("--sous-titres", choices=["incrustes", "piste", "aucun"], default="incrustes",
                   help="incrustés dans l'image (défaut), piste activable dans le lecteur, ou aucun ; "
                        "le fichier .srt est écrit à côté de la vidéo dans les deux premiers cas")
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
        serveur = lancer_serveur(args.port, temp, args.llm)
        try:
            with sync_playwright() as pw:
                navigateur = pw.chromium.launch(headless=not args.visible, slow_mo=RALENTI_MS)
                contexte = navigateur.new_context(
                    viewport=TAILLE, locale="fr-FR", record_video_dir=str(temp / "videos"), record_video_size=TAILLE,
                )
                contexte.add_init_script(BANDEAU_JS)
                page = contexte.new_page()
                sous_titres = SousTitres()  # l'enregistrement commence avec la page
                page.set_default_timeout(30_000)
                try:
                    scenario(Demo(page, sous_titres), base, pdf, attente_analyse_ms=(600_000 if args.llm else 60_000))
                finally:
                    sous_titres.terminer()
                    video = Path(page.video.path())
                    contexte.close()  # la vidéo est écrite à la fermeture du contexte
                    navigateur.close()
        finally:
            arreter_serveur(serveur)

        srt = None
        if args.sous_titres != "aucun":
            srt = video.with_name("sous_titres.srt")
            srt.write_text(sous_titres.srt(), encoding="utf-8")
        print("Conversion en MP4…")
        convertir_mp4(video, sortie, srt, args.sous_titres)
        if srt:
            shutil.copyfile(srt, sortie.with_suffix(".srt"))
    print(f"Vidéo : {sortie}")
    if srt:
        print(f"Sous-titres : {sortie.with_suffix('.srt')}")


if __name__ == "__main__":
    main()
