"""Ligne de commande.

    python -m conformite serveur              # lance l'interface web et l'API (http://localhost:8000)
    python -m conformite analyser DOSSIER     # analyse un répertoire de documents, écrit le rapport
    python -m conformite evaluer              # mesure la qualité sur les dossiers d'exemple
    python -m conformite lot REPERTOIRE -o lot.zip   # prépare une archive pour l'import par lot
    python -m conformite init                 # crée la base de données
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

from .config import RACINE


def cmd_init(_):
    from .db import initialiser_base

    initialiser_base()
    print("Base de données prête.")


def cmd_serveur(args):
    import uvicorn

    uvicorn.run("conformite.web.app:app", host=args.hote, port=args.port, reload=args.recharger)


def cmd_analyser(args):
    from .db import initialiser_base, nouvelle_session
    from .modeles import Analyse
    from .rapport import rapport_html
    from . import services

    repertoire = Path(args.dossier)
    if not repertoire.is_dir():
        sys.exit(f"Répertoire introuvable : {repertoire}")
    initialiser_base()
    s = nouvelle_session()
    dossier = services.creer_dossier(s, args.nom or repertoire.name)
    for f in sorted(repertoire.iterdir()):
        if f.is_file() and not f.name.startswith("."):
            doc = services.ajouter_document(s, dossier, f.name, f.read_bytes())
            print(f"  + {f.name:45} → {doc.type:10} {len(doc.segments)} segments")
    analyse = services.lancer_analyse(s, dossier, synchrone=True)
    s.expire_all()
    analyse = s.get(Analyse, analyse.id)
    if analyse.statut != "terminee":
        sys.exit(f"Échec de l'analyse : {analyse.erreur}")
    score = analyse.score if analyse.score is not None else "—"
    print(f"\nAnalyse n° {analyse.id} — score {score} — {analyse.classement} ({analyse.duree_secondes} s)\n")
    for c in sorted(analyse.constats, key=lambda x: (x.priorite, x.controle_id)):
        if c.verdict in ("ecart", "a_verifier_humain", "information_manquante"):
            print(f"  {c.controle_id:7} {c.verdict:22} {c.gravite:9} {c.constat[:90]}")
    sortie = Path(args.sortie or f"rapport_analyse_{analyse.id}.html")
    sortie.write_text(rapport_html(s, analyse), encoding="utf-8")
    print(f"\nRapport (brouillon) : {sortie.resolve()}")
    s.close()


def cmd_evaluer(args):
    from .db import initialiser_base
    from .qualite import charger_attendus, evaluer_dossiers

    initialiser_base()
    bilan = evaluer_dossiers(Path(args.dossiers), charger_attendus(Path(args.attendus)))
    print(bilan.tableau())
    for r in bilan.dossiers:
        statut = "OK" if not r.erreurs else f"{len(r.erreurs)} écart(s) avec l'attendu"
        print(f"\n{r.nom} — score {r.score if r.score is not None else '— (hors champ)'} — {statut}")
        for e in r.erreurs:
            print(f"   ✘ {e}")


def cmd_lot(args):
    source = Path(args.repertoire)
    sortie = Path(args.sortie)
    with zipfile.ZipFile(sortie, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(source.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(source))
    print(f"Archive créée : {sortie}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m conformite", description="Agent de conformité — loi n° 2024/017")
    sp = p.add_subparsers(dest="commande", required=True)
    sp.add_parser("init", help="crée la base de données").set_defaults(f=cmd_init)
    s = sp.add_parser("serveur", help="lance l'interface web et l'API")
    s.add_argument("--hote", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--recharger", action="store_true", help="rechargement automatique (développement)")
    s.set_defaults(f=cmd_serveur)
    a = sp.add_parser("analyser", help="analyse un répertoire de documents")
    a.add_argument("dossier")
    a.add_argument("--nom")
    a.add_argument("--sortie", help="fichier HTML du rapport")
    a.set_defaults(f=cmd_analyser)
    e = sp.add_parser("evaluer", help="mesure la qualité sur les dossiers d'exemple")
    e.add_argument("--dossiers", default=str(RACINE / "exemples" / "dossiers"))
    e.add_argument("--attendus", default=str(RACINE / "exemples" / "attendus.json"))
    e.set_defaults(f=cmd_evaluer)
    l = sp.add_parser("lot", help="prépare une archive ZIP pour l'import par lot")
    l.add_argument("repertoire")
    l.add_argument("-o", "--sortie", default="lot.zip")
    l.set_defaults(f=cmd_lot)
    args = p.parse_args(argv)
    args.f(args)


if __name__ == "__main__":
    main()
