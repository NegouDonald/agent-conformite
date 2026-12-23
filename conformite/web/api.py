"""API REST (JSON). Documentation interactive : /docs (Swagger) une fois le serveur lancé."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import rapport, services
from ..journal import entrees, verifier_chaine
from ..llm import ErreurLLM
from ..modeles import Analyse, Constat, Document, Dossier, Utilisateur
from ..referentiel import charger_grille, charger_loi
from ..schemas import DecisionEntree, DossierEntree, TypeDocumentEntree
from .commun import (
    json_analyse,
    json_constat,
    json_document,
    json_dossier,
    obtenir,
    session_db,
    tous_utilisateurs,
    utilisateur_api,
)

routeur = APIRouter(prefix="/api", tags=["API"])


def _metier(fonction, *args, **kwargs):
    """Traduit les erreurs métier en réponses HTTP lisibles."""
    try:
        return fonction(*args, **kwargs)
    except services.AccesRefuse as e:
        raise HTTPException(403, str(e)) from e
    except services.ErreurMetier as e:
        raise HTTPException(400, str(e)) from e
    except ErreurLLM as e:  # ex. clé API manquante
        raise HTTPException(503, str(e)) from e


@routeur.get("/sante")
def sante():
    g = charger_grille()
    return {"statut": "ok", "version_grille": g.version, "controles": len(g.controles)}


@routeur.get("/utilisateurs")
def utilisateurs(s: Session = Depends(session_db)):
    return [{"id": u.id, "nom": u.nom, "role": u.role} for u in tous_utilisateurs(s)]


# --- Référentiels --------------------------------------------------------------------------

@routeur.get("/referentiel/controles")
def controles():
    return [c.model_dump() for c in charger_grille().controles]


@routeur.get("/referentiel/articles/{numero}")
def article(numero: int):
    a = charger_loi().article(numero)
    if a is None:
        raise HTTPException(404, "Article introuvable.")
    return a.model_dump()


# --- Dossiers et documents --------------------------------------------------------------------

@routeur.post("/dossiers", status_code=201)
def creer_dossier(entree: DossierEntree, s: Session = Depends(session_db)):
    return json_dossier(_metier(services.creer_dossier, s, entree.nom, entree.organisation))


@routeur.get("/dossiers")
def lister_dossiers(s: Session = Depends(session_db)):
    return [json_dossier(d) for d in s.scalars(select(Dossier).order_by(Dossier.id.desc()))]


@routeur.get("/dossiers/{dossier_id}")
def lire_dossier(dossier_id: int, s: Session = Depends(session_db)):
    return json_dossier(obtenir(s, Dossier, dossier_id))


@routeur.post("/dossiers/{dossier_id}/documents", status_code=201)
async def deposer_document(
    dossier_id: int,
    fichier: UploadFile = File(...),
    type: str | None = Form(default=None, description="registre | formulaire | politique | annexes (deviné sinon)"),
    s: Session = Depends(session_db),
):
    dossier = obtenir(s, Dossier, dossier_id)
    contenu = await fichier.read()
    return json_document(_metier(services.ajouter_document, s, dossier, fichier.filename or "document", contenu, type or None))


@routeur.post("/documents/{document_id}/type")
def changer_type_document(
    document_id: int, entree: TypeDocumentEntree,
    s: Session = Depends(session_db), u: Utilisateur = Depends(utilisateur_api),
):
    """Corrige le type d'un document déposé (en-tête X-Utilisateur). Relancer ensuite l'analyse."""
    doc = obtenir(s, Document, document_id)
    return json_document(_metier(services.changer_type_document, s, doc, entree.type, u))


@routeur.post("/dossiers/{dossier_id}/analyses", status_code=202)
def lancer_analyse(
    dossier_id: int,
    forcer: bool = Query(False, description="Auditer le dossier même s'il ne semble pas décrire un traitement de données personnelles"),
    s: Session = Depends(session_db),
):
    dossier = obtenir(s, Dossier, dossier_id)
    return json_analyse(_metier(services.lancer_analyse, s, dossier, forcer=forcer))


@routeur.post("/lots", status_code=202)
async def deposer_lot(archive: UploadFile = File(...), s: Session = Depends(session_db)):
    analyses = _metier(services.importer_lot, s, await archive.read())
    return [json_analyse(a) for a in analyses]


@routeur.get("/dossiers/{dossier_id}/journal")
def journal(dossier_id: int, s: Session = Depends(session_db)):
    obtenir(s, Dossier, dossier_id)
    return {
        "verification": verifier_chaine(s, dossier_id),
        "entrees": [
            {"id": e.id, "type": e.type, "analyse_id": e.analyse_id, "horodatage": e.horodatage,
             "hash_precedent": e.hash_precedent, "hash": e.hash, "contenu": e.contenu}
            for e in entrees(s, dossier_id)
        ],
    }


# --- Analyses, constats, décisions ---------------------------------------------------------------

@routeur.get("/analyses/{analyse_id}")
def lire_analyse(analyse_id: int, s: Session = Depends(session_db)):
    return json_analyse(obtenir(s, Analyse, analyse_id), avec_fiche=True)


@routeur.get("/analyses/{analyse_id}/constats")
def lister_constats(
    analyse_id: int,
    gravite: str | None = None,
    categorie: str | None = None,
    statut: str | None = None,
    verdict: str | None = None,
    s: Session = Depends(session_db),
):
    a = obtenir(s, Analyse, analyse_id)
    constats = sorted(a.constats, key=lambda c: (c.priorite, c.controle_id))
    filtres = {"gravite": gravite, "categorie": categorie, "statut": statut, "verdict": verdict}
    for champ, valeur in filtres.items():
        if valeur:
            constats = [c for c in constats if getattr(c, champ) == valeur]
    return [json_constat(c) for c in constats]


@routeur.get("/constats/{constat_id}")
def lire_constat(constat_id: int, s: Session = Depends(session_db)):
    return json_constat(obtenir(s, Constat, constat_id))


@routeur.post("/constats/{constat_id}/decision")
def decider(
    constat_id: int,
    entree: DecisionEntree,
    propager: bool = Query(False, description="Appliquer la même décision aux constats identiques d'autres dossiers"),
    utilisateur: Utilisateur = Depends(utilisateur_api),
    s: Session = Depends(session_db),
):
    constat = obtenir(s, Constat, constat_id)
    utilisateur = s.merge(utilisateur)
    nombre = _metier(services.decider, s, constat, utilisateur, entree, propager)
    s.refresh(constat)
    return {"constats_decides": nombre, "constat": json_constat(constat), "score": constat.analyse.score}


@routeur.post("/analyses/{analyse_id}/pieces-manquantes")
def confirmer_pieces_manquantes(analyse_id: int, utilisateur: Utilisateur = Depends(utilisateur_api), s: Session = Depends(session_db)):
    """Valide en une fois les constats « information manquante » dus à une pièce non fournie."""
    a = obtenir(s, Analyse, analyse_id)
    nombre = _metier(services.confirmer_pieces_manquantes, s, a, s.merge(utilisateur))
    s.refresh(a)
    return {"constats_decides": nombre, "analyse": json_analyse(a)}


@routeur.post("/analyses/{analyse_id}/validation")
def valider_rapport(analyse_id: int, utilisateur: Utilisateur = Depends(utilisateur_api), s: Session = Depends(session_db)):
    a = obtenir(s, Analyse, analyse_id)
    _metier(services.valider_rapport, s, a, s.merge(utilisateur))
    return json_analyse(a)


@routeur.get("/analyses/{analyse_id}/rapport")
def lire_rapport(analyse_id: int, format: str = Query("json", pattern="^(json|html|pdf)$"), s: Session = Depends(session_db)):
    a = obtenir(s, Analyse, analyse_id)
    if a.statut != "terminee":
        raise HTTPException(409, "L'analyse n'est pas terminée.")
    if format == "html":
        return HTMLResponse(rapport.rapport_html(s, a))
    if format == "pdf":
        try:
            contenu = rapport.rapport_pdf(s, a)
        except RuntimeError as e:
            raise HTTPException(501, str(e)) from e
        nom = f"rapport_conformite_analyse_{a.id}.pdf"
        return Response(contenu, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{nom}"'})
    return rapport.rapport_json(s, a)


@routeur.get("/analyses/{analyse_id}/comparaison/{autre_id}")
def comparer(analyse_id: int, autre_id: int, s: Session = Depends(session_db)):
    a, b = obtenir(s, Analyse, analyse_id), obtenir(s, Analyse, autre_id)
    if a.dossier_id != b.dossier_id:
        raise HTTPException(400, "Les deux analyses doivent porter sur le même dossier.")
    return services.comparer(a, b)
