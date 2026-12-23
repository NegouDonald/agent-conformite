"""Pages HTML : tableau de bord, dossiers, analyses, écran de revue, journal, lots."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import rapport, services
from ..config import parametres
from ..journal import entrees, verifier_chaine
from ..modeles import Analyse, Constat, Dossier, Utilisateur
from ..referentiel import charger_grille, charger_loi
from ..schemas import MOTIFS_REJET, DecisionEntree
from ..score import pieces_a_fournir, verdict_effectif
from .commun import libelles, obtenir, session_db, tous_utilisateurs, utilisateur_page

GABARITS = Jinja2Templates(directory=str(rapport.GABARITS))
routeur = APIRouter(include_in_schema=False)

# Ordre de gravité d'une case du tableau de bord (la pire situation l'emporte)
NIVEAUX = ["critique", "majeure", "verifier", "mineure", "manquant", "conforme", "na"]


def _rendu(request: Request, gabarit: str, s: Session, utilisateur: Utilisateur, **contexte) -> HTMLResponse:
    p = parametres()
    return GABARITS.TemplateResponse(
        request,
        gabarit,
        {
            "utilisateur": utilisateur, "utilisateurs": tous_utilisateurs(s), "message": request.query_params.get("message"),
            "erreur": request.query_params.get("erreur"), "mode_llm": p.fournisseur_llm, "modele_llm": p.modele_llm,
            "grille": charger_grille(), **libelles(), **contexte,
        },
    )


def _retour(url: str, message: str | None = None, erreur: str | None = None) -> RedirectResponse:
    sep = "&" if "?" in url else "?"
    if message:
        url += f"{sep}message={quote(message)}"
    elif erreur:
        url += f"{sep}erreur={quote(erreur)}"
    return RedirectResponse(url, status_code=303)


def _niveau(c: Constat) -> str:
    v = verdict_effectif(c.statut, c.verdict, c.verdict_final)
    if v == "ecart":
        return "critique" if c.gravite == "critique" else ("majeure" if c.gravite == "majeure" else "mineure")
    return {"a_verifier_humain": "verifier", "information_manquante": "manquant", "conforme": "conforme"}.get(v, "na")


@routeur.get("/", response_class=HTMLResponse)
def accueil(request: Request, s: Session = Depends(session_db), u: Utilisateur = Depends(utilisateur_page)):
    grille = charger_grille()
    lignes = []
    for d in s.scalars(select(Dossier).order_by(Dossier.id.desc())):
        derniere = d.analyses[-1] if d.analyses else None
        cases = {}
        if derniere and derniere.statut == "terminee":
            for code in grille.categories:
                niveaux = [_niveau(c) for c in derniere.constats if c.categorie == code]
                pire = min(niveaux, key=NIVEAUX.index) if niveaux else "na"
                ecarts = sum(1 for n in niveaux if n not in ("conforme", "na"))
                cases[code] = (pire, ecarts)
        terminee = derniere is not None and derniere.statut == "terminee"
        a_revoir = len(services.file_de_revue(derniere)) if terminee else 0
        pieces = len(pieces_a_fournir(grille, derniere).en_attente) if terminee else 0
        lignes.append({"dossier": d, "analyse": derniere, "cases": cases, "a_revoir": a_revoir, "pieces": pieces})
    return _rendu(request, "accueil.html", s, u, lignes=lignes)


@routeur.post("/utilisateur")
def changer_utilisateur(utilisateur_id: int = Form(...), retour: str = Form("/")):
    reponse = RedirectResponse(retour if retour.startswith("/") else "/", status_code=303)
    reponse.set_cookie("utilisateur", str(utilisateur_id), httponly=True, samesite="lax")
    return reponse


@routeur.get("/dossiers/nouveau", response_class=HTMLResponse)
def nouveau_dossier(request: Request, s: Session = Depends(session_db), u: Utilisateur = Depends(utilisateur_page)):
    return _rendu(request, "dossier_nouveau.html", s, u)


@routeur.post("/dossiers/nouveau")
async def creer_dossier(
    nom: str = Form(...),
    organisation: str = Form(""),
    fichiers: list[UploadFile] = File(default=[]),
    lancer: str | None = Form(default=None),
    s: Session = Depends(session_db),
):
    try:
        dossier = services.creer_dossier(s, nom, organisation)
        for f in fichiers:
            if f.filename:
                services.ajouter_document(s, dossier, f.filename, await f.read())
        if lancer and dossier.documents:
            analyse = services.lancer_analyse(s, dossier)
            return _retour(f"/analyses/{analyse.id}", "Analyse lancée.")
    except services.ErreurMetier as e:
        return _retour("/dossiers/nouveau", erreur=str(e))
    return _retour(f"/dossiers/{dossier.id}", "Dossier créé.")


@routeur.get("/dossiers/{dossier_id}", response_class=HTMLResponse)
def page_dossier(dossier_id: int, request: Request, s: Session = Depends(session_db), u: Utilisateur = Depends(utilisateur_page)):
    d = obtenir(s, Dossier, dossier_id)
    comparaison = None
    terminees = [a for a in d.analyses if a.statut == "terminee"]
    if len(terminees) >= 2:
        comparaison = services.comparer(terminees[-2], terminees[-1])
    return _rendu(request, "dossier.html", s, u, dossier=d, comparaison=comparaison)


@routeur.post("/dossiers/{dossier_id}/documents")
async def deposer(dossier_id: int, fichier: UploadFile = File(...), type: str = Form(""), s: Session = Depends(session_db)):
    d = obtenir(s, Dossier, dossier_id)
    try:
        doc = services.ajouter_document(s, d, fichier.filename or "document", await fichier.read(), type or None)
    except services.ErreurMetier as e:
        return _retour(f"/dossiers/{dossier_id}", erreur=str(e))
    return _retour(f"/dossiers/{dossier_id}", f"Document ajouté ({doc.type}, {len(doc.segments)} segments).")


@routeur.post("/dossiers/{dossier_id}/analyses")
def analyser(dossier_id: int, forcer: str = Form(""), s: Session = Depends(session_db)):
    d = obtenir(s, Dossier, dossier_id)
    try:
        a = services.lancer_analyse(s, d, forcer=bool(forcer))
    except services.ErreurMetier as e:
        return _retour(f"/dossiers/{dossier_id}", erreur=str(e))
    except Exception as e:  # ex. clé API manquante
        return _retour(f"/dossiers/{dossier_id}", erreur=f"Impossible de lancer l'analyse : {e}")
    return _retour(f"/analyses/{a.id}")


@routeur.get("/analyses/{analyse_id}", response_class=HTMLResponse)
def page_analyse(
    analyse_id: int, request: Request, filtre: str = "a_revoir",
    s: Session = Depends(session_db), u: Utilisateur = Depends(utilisateur_page),
):
    a = obtenir(s, Analyse, analyse_id)
    tous = sorted(a.constats, key=lambda c: (c.priorite, c.controle_id))
    pieces = pieces_a_fournir(charger_grille(), a)
    file = services.file_de_revue(a)
    dans_file, en_pieces = {c.id for c in file}, pieces.ids
    filtres = {
        "a_revoir": lambda c: c.id in dans_file,
        "pieces": lambda c: c.id in en_pieces,
        "ecarts": lambda c: c.id not in en_pieces
        and verdict_effectif(c.statut, c.verdict, c.verdict_final) in ("ecart", "a_verifier_humain", "information_manquante"),
        "decides": lambda c: c.statut != "en_attente",
        "conformes": lambda c: c.verdict == "conforme",
        "non_applicables": lambda c: c.verdict == "non_applicable",
        "tous": lambda c: True,
    }
    choisis = [c for c in tous if filtres.get(filtre, filtres["tous"])(c)]
    compte = {k: sum(1 for c in tous if f(c)) for k, f in filtres.items()}
    pieces_par_constat = {c.id: docs for c, docs in pieces.constats}
    return _rendu(request, "analyse.html", s, u, analyse=a, constats=choisis, filtre=filtre, compte=compte,
                  a_revoir=services.constats_a_revoir(a), file=file, pieces=pieces, pieces_par_constat=pieces_par_constat)


@routeur.get("/constats/{constat_id}", response_class=HTMLResponse)
def page_constat(constat_id: int, request: Request, s: Session = Depends(session_db), u: Utilisateur = Depends(utilisateur_page)):
    c = obtenir(s, Constat, constat_id)
    grille, loi = charger_grille(), charger_loi()
    ctl = grille.controle(c.controle_id)
    # Contexte de l'extrait : le segment cité et ses voisins
    voisins, document = [], None
    if c.ancre:
        for doc in c.analyse.dossier.documents:
            for i, seg in enumerate(doc.segments):
                if seg.ancre == c.ancre:
                    document = doc
                    voisins = doc.segments[max(0, i - 2): i + 3]
                    break
    suivant = next((x for x in services.file_de_revue(c.analyse) if x.id != c.id), None)
    articles = [{"ref": r, "texte": loi.texte(r)} for r in c.articles]
    return _rendu(request, "constat.html", s, u, c=c, ctl=ctl, voisins=voisins, document=document, articles=articles,
                  suivant=suivant, motifs=MOTIFS_REJET)


@routeur.post("/constats/{constat_id}/decision")
def decider(
    constat_id: int,
    action: str = Form(...),
    verdict: str = Form(""),
    gravite: str = Form(""),
    correction: str = Form(""),
    motif: str = Form(""),
    commentaire: str = Form(""),
    propager: str | None = Form(default=None),
    s: Session = Depends(session_db),
    u: Utilisateur = Depends(utilisateur_page),
):
    c = obtenir(s, Constat, constat_id)
    try:
        entree = DecisionEntree(
            action=action, verdict=verdict or None, gravite=gravite or None,
            correction=correction if (action == "modifier" and correction.strip() and correction != (c.correction or "")) else None,
            motif=motif or None, commentaire=commentaire or None,
        )
        nombre = services.decider(s, c, u, entree, propager=bool(propager))
    except (services.ErreurMetier, services.AccesRefuse) as e:
        return _retour(f"/constats/{constat_id}", erreur=str(e))
    except ValueError as e:
        return _retour(f"/constats/{constat_id}", erreur=f"Décision invalide : {e}")
    restants = services.file_de_revue(c.analyse)
    message = f"Décision enregistrée ({nombre} constat(s))."
    if restants:
        return _retour(f"/constats/{restants[0].id}" if restants[0].id != c.id else f"/analyses/{c.analyse_id}", message)
    pieces = len(pieces_a_fournir(charger_grille(), c.analyse).en_attente)
    if pieces:
        return _retour(f"/analyses/{c.analyse_id}?filtre=pieces", message + f" Il reste {pieces} pièce(s) manquante(s) à confirmer.")
    return _retour(f"/analyses/{c.analyse_id}", message + " Tous les constats sont revus.")


@routeur.post("/analyses/{analyse_id}/pieces-manquantes")
def confirmer_pieces(analyse_id: int, s: Session = Depends(session_db), u: Utilisateur = Depends(utilisateur_page)):
    a = obtenir(s, Analyse, analyse_id)
    try:
        nombre = services.confirmer_pieces_manquantes(s, a, u)
    except (services.ErreurMetier, services.AccesRefuse) as e:
        return _retour(f"/analyses/{analyse_id}", erreur=str(e))
    return _retour(f"/analyses/{analyse_id}", f"{nombre} pièce(s) manquante(s) confirmée(s).")


@routeur.post("/analyses/{analyse_id}/validation")
def valider(analyse_id: int, s: Session = Depends(session_db), u: Utilisateur = Depends(utilisateur_page)):
    a = obtenir(s, Analyse, analyse_id)
    try:
        services.valider_rapport(s, a, u)
    except (services.ErreurMetier, services.AccesRefuse) as e:
        return _retour(f"/analyses/{analyse_id}", erreur=str(e))
    return _retour(f"/analyses/{analyse_id}", "Rapport validé.")


@routeur.get("/analyses/{analyse_id}/rapport", response_class=HTMLResponse)
def page_rapport(analyse_id: int, format: str = "html", s: Session = Depends(session_db)):
    a = obtenir(s, Analyse, analyse_id)
    if format == "pdf":
        try:
            return Response(rapport.rapport_pdf(s, a), media_type="application/pdf",
                            headers={"Content-Disposition": f'attachment; filename="rapport_conformite_analyse_{a.id}.pdf"'})
        except RuntimeError as e:
            return _retour(f"/analyses/{analyse_id}", erreur=str(e))
    return HTMLResponse(rapport.rapport_html(s, a))


@routeur.get("/dossiers/{dossier_id}/journal", response_class=HTMLResponse)
def page_journal(dossier_id: int, request: Request, s: Session = Depends(session_db), u: Utilisateur = Depends(utilisateur_page)):
    d = obtenir(s, Dossier, dossier_id)
    return _rendu(request, "journal.html", s, u, dossier=d, entrees=entrees(s, dossier_id), verification=verifier_chaine(s, dossier_id))


@routeur.get("/lots", response_class=HTMLResponse)
def page_lots(request: Request, s: Session = Depends(session_db), u: Utilisateur = Depends(utilisateur_page)):
    return _rendu(request, "lots.html", s, u)


@routeur.post("/lots")
async def deposer_lot(archive: UploadFile = File(...), s: Session = Depends(session_db)):
    try:
        analyses = services.importer_lot(s, await archive.read())
    except services.ErreurMetier as e:
        return _retour("/lots", erreur=str(e))
    return _retour("/", f"{len(analyses)} dossier(s) importé(s), analyses lancées.")


@routeur.get("/controles", response_class=HTMLResponse)
def page_controles(request: Request, s: Session = Depends(session_db), u: Utilisateur = Depends(utilisateur_page)):
    return _rendu(request, "controles.html", s, u, loi=charger_loi())
