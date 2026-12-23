"""Opérations métier appelées par l'API et par l'interface web.

Dossiers, dépôt de documents, lots, lancement d'analyse, décisions humaines
(une par une, ou groupée pour les pièces manquantes), validation du rapport,
comparaison de deux analyses.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from pathlib import PurePosixPath

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import executeur
from .config import parametres
from .extraction import deviner_type_contenu
from .ingestion import lire_document, type_d_apres_nom
from .journal import journaliser, tete
from .llm import creer_fournisseur
from .llm.prompts import VERSION_PROMPTS
from .modeles import Analyse, Constat, Decision, Document, Dossier, Segment, Utilisateur
from .pipeline import executer_analyse
from .referentiel import charger_grille
from .schemas import CODES_DOCUMENT, LIBELLES_DOCUMENT, MOTIFS_REJET, TYPES_DOCUMENT, DecisionEntree
from .score import pieces_a_fournir, score_analyse, verdict_effectif

TAILLE_MAX_FICHIER = 20 * 1024 * 1024
FICHIERS_MAX_PAR_LOT = 500


class ErreurMetier(ValueError):
    """Erreur due à une demande invalide (affichée telle quelle à l'utilisateur)."""


class AccesRefuse(PermissionError):
    pass


# --- Dossiers et documents --------------------------------------------------------------

def creer_dossier(s: Session, nom: str, organisation: str | None = None) -> Dossier:
    if not nom.strip():
        raise ErreurMetier("Le nom du dossier est obligatoire.")
    dossier = Dossier(nom=nom.strip(), organisation=(organisation or "").strip() or None)
    s.add(dossier)
    s.commit()
    journaliser(s, dossier.id, "dossier_cree", {"nom": dossier.nom, "organisation": dossier.organisation})
    return dossier


def _nom_sur(nom: str) -> str:
    nom = PurePosixPath(nom.replace("\\", "/")).name
    return re.sub(r"[^\w.\- ]", "_", nom)[:120] or "document"


def _choisir_type(nom_fichier: str, choisi: str | None, segments: list[tuple], champs: list[dict]) -> tuple[str, str]:
    """Type du document et son origine : choisi par l'utilisateur, d'après le nom, d'après le contenu, ou par défaut."""
    if choisi:
        return choisi, "choisi"
    par_nom = type_d_apres_nom(nom_fichier)
    if par_nom:
        return par_nom, "nom"
    par_contenu = deviner_type_contenu([(genre, texte) for _, genre, texte in segments], champs)
    if par_contenu:
        return par_contenu, "contenu"
    return "annexes", "defaut"


def avertissements_document(doc: Document) -> list[str]:
    """Avertissements de lecture, et ceux qui portent sur le type du document.

    Calculés à l'affichage, pour valoir aussi pour les documents déposés avant leur ajout.
    """
    meta = doc.meta or {}
    avertissements = list(meta.get("avertissements", []))
    origine, champs = meta.get("type_origine"), meta.get("champs", [])
    if origine == "contenu":
        avertissements.append(
            f"Type deviné d'après le contenu : {LIBELLES_DOCUMENT[doc.type]}. S'il est faux, changez-le sur la page "
            "du dossier (« Changer le type »), puis relancez l'analyse."
        )
    elif origine == "defaut":
        avertissements.append(
            "Type non reconnu, ni d'après le nom du fichier ni d'après son contenu : classé en annexe. Si c'est "
            "un registre, un formulaire ou une politique, changez son type sur la page du dossier (« Changer le "
            "type »), puis relancez l'analyse."
        )
    if doc.type == "formulaire" and not champs:
        message = (
            "Aucun champ de saisie trouvé dans ce formulaire : les contrôles qui portent sur les champs (données "
            "demandées, champs obligatoires, cases pré-cochées) ne pourront pas être faits."
        )
        if doc.nom_fichier.lower().endswith((".html", ".htm")):
            message += " Si le formulaire est affiché par JavaScript, il manque au fichier enregistré."
        if deviner_type_contenu([(sg.genre, sg.texte) for sg in doc.segments], champs) == "politique":
            message += (
                " Ce document ressemble plutôt à une politique de confidentialité : changez son type sur la page "
                "du dossier (« Changer le type »), puis relancez l'analyse."
            )
        avertissements.append(message)
    return avertissements


def _code_document(doc: Document) -> str | None:
    """Préfixe des ancres du document (POL, FOR2…)."""
    meta = doc.meta or {}
    if meta.get("code"):
        return meta["code"]
    return doc.segments[0].ancre.split("-", 1)[0] if doc.segments else None


def _code_libre(dossier: Dossier, type_document: str, sauf: Document | None = None) -> str:
    """Premier code libre pour ce type dans le dossier : POL, puis POL2, POL3…

    Un code qu'un autre document a porté avant un changement de type reste pris : les constats
    des analyses déjà faites le citent, et doivent continuer à désigner ce document-là.
    """
    pris: set[str] = set()
    for d in dossier.documents:
        if d is sauf:
            continue
        pris.update((d.meta or {}).get("codes_precedents", []))
        code = _code_document(d)
        if code:
            pris.add(code)
    base, n = CODES_DOCUMENT[type_document], 1
    while (base if n == 1 else f"{base}{n}") in pris:
        n += 1
    return base if n == 1 else f"{base}{n}"


def retrouver_segment(dossier: Dossier, ancre: str) -> tuple[Document, int] | None:
    """Document et position du segment désigné par une ancre, y compris une ancre d'avant un
    changement de type (les constats des analyses déjà faites gardent l'ancre d'origine)."""
    for doc in dossier.documents:
        for i, seg in enumerate(doc.segments):
            if seg.ancre == ancre:
                return doc, i
    code, _, reste = ancre.partition("-")
    position = re.fullmatch(r"p(\d+)-§(\d+)", reste)
    if position:
        page, ordre = int(position[1]), int(position[2])
        for doc in dossier.documents:
            if code in (doc.meta or {}).get("codes_precedents", []):
                for i, seg in enumerate(doc.segments):
                    if seg.page == page and seg.ordre == ordre:
                        return doc, i
    return None


def ajouter_document(s: Session, dossier: Dossier, nom_fichier: str, contenu: bytes, type_document: str | None = None) -> Document:
    if len(contenu) > TAILLE_MAX_FICHIER:
        raise ErreurMetier(f"Fichier trop volumineux (max {TAILLE_MAX_FICHIER // 1024 // 1024} Mo).")
    if type_document and type_document not in TYPES_DOCUMENT:
        raise ErreurMetier(f"Type de document inconnu : {type_document}.")
    sha = hashlib.sha256(contenu).hexdigest()

    # Cache par empreinte : un document déjà lu ailleurs n'est pas relu.
    deja = s.scalars(select(Document).where(Document.sha256 == sha).limit(1)).first()
    if deja is not None:
        segments = [(sg.page, sg.genre, sg.texte) for sg in deja.segments]
        meta = dict(deja.meta or {})
        meta["relu_depuis_cache"] = True
    else:
        try:
            lecture = lire_document(nom_fichier, contenu)
        except ValueError as e:
            raise ErreurMetier(str(e)) from e
        segments = [(sb.page, sb.genre, sb.texte) for sb in lecture.segments]
        meta = lecture.meta()
    type_document, meta["type_origine"] = _choisir_type(nom_fichier, type_document, segments, meta.get("champs", []))

    nom = _nom_sur(nom_fichier)
    repertoire = parametres().dossier_fichiers / str(dossier.id)
    repertoire.mkdir(parents=True, exist_ok=True)
    chemin = repertoire / f"{sha[:12]}_{nom}"
    chemin.write_bytes(contenu)

    code = _code_libre(dossier, type_document)
    meta["code"] = code
    meta.pop("codes_precedents", None)  # relu depuis le cache : l'historique de l'autre document ne vaut pas ici
    doc = Document(dossier_id=dossier.id, type=type_document, nom_fichier=nom, chemin=str(chemin), sha256=sha, taille=len(contenu), meta=meta)
    for i, (page, genre, texte) in enumerate(segments, start=1):
        doc.segments.append(Segment(ancre=f"{code}-p{page}-§{i}", page=page, ordre=i, genre=genre, texte=texte))
    s.add(doc)
    s.commit()
    s.refresh(dossier)
    journaliser(s, dossier.id, "document_depose", {
        "nom": nom, "type": type_document, "type_origine": meta["type_origine"], "sha256": sha, "taille": len(contenu),
        "segments": len(segments), "avertissements": avertissements_document(doc),
    })
    return doc


def changer_type_document(s: Session, doc: Document, nouveau_type: str, utilisateur: Utilisateur) -> Document:
    """Corrige le type d'un document déposé. Ses ancres changent de préfixe (FOR-p1-§8 devient
    POL-p1-§8) ; l'ancien préfixe est gardé dans `codes_precedents` pour que les constats des
    analyses déjà faites, qui ne changent pas, retrouvent leur passage. Il faut relancer
    l'analyse pour tenir compte du nouveau type."""
    if nouveau_type not in TYPES_DOCUMENT:
        raise ErreurMetier(f"Type de document inconnu : {nouveau_type}.")
    if nouveau_type == doc.type:
        raise ErreurMetier(f"Le document est déjà classé {LIBELLES_DOCUMENT[doc.type]}.")
    dossier = doc.dossier
    if any(a.statut in ("en_attente", "en_cours") for a in dossier.analyses):
        raise ErreurMetier("Une analyse de ce dossier est en cours : attendez qu'elle se termine pour changer le type d'un document.")
    ancien_type, ancien_code = doc.type, _code_document(doc)
    code = _code_libre(dossier, nouveau_type, sauf=doc)
    for seg in doc.segments:
        seg.ancre = f"{code}-p{seg.page}-§{seg.ordre}"
    meta = dict(doc.meta or {})
    precedents = [c for c in [*meta.get("codes_precedents", []), ancien_code] if c and c != code]
    meta.update(code=code, codes_precedents=list(dict.fromkeys(precedents)), type_origine="choisi")
    doc.meta, doc.type = meta, nouveau_type
    s.commit()
    journaliser(s, dossier.id, "document_type_modifie", {
        "document": doc.id, "nom": doc.nom_fichier, "avant": ancien_type, "apres": nouveau_type,
        "code_avant": ancien_code, "code_apres": code,
        "utilisateur": {"id": utilisateur.id, "nom": utilisateur.nom, "role": utilisateur.role},
    })
    return doc


# --- Analyses ----------------------------------------------------------------------------

def lancer_analyse(s: Session, dossier: Dossier, synchrone: bool = False, fournisseur=None, forcer: bool = False) -> Analyse:
    """forcer : auditer le dossier même s'il semble hors champ (décision humaine)."""
    if not dossier.documents:
        raise ErreurMetier("Déposez au moins un document avant de lancer l'analyse.")
    fournisseur = fournisseur if fournisseur is not None else creer_fournisseur()
    analyse = Analyse(
        dossier_id=dossier.id,
        version_grille=charger_grille().version,
        version_prompts=VERSION_PROMPTS,
        fournisseur=fournisseur.nom if fournisseur else "hors_ligne",
        modele=fournisseur.modele if fournisseur else None,
    )
    s.add(analyse)
    s.commit()
    if synchrone:
        executer_analyse(analyse.id, fournisseur, forcer=forcer)
        s.refresh(analyse)
    else:
        executeur.soumettre(analyse.id, fournisseur, forcer=forcer)
    return analyse


def importer_lot(s: Session, contenu_zip: bytes, synchrone: bool = False) -> list[Analyse]:
    """Un dossier par répertoire de premier niveau de l'archive ; le type de chaque document
    est deviné d'après son nom (registre…, formulaire…, politique…, sinon annexe)."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(contenu_zip))
    except zipfile.BadZipFile as e:
        raise ErreurMetier("Archive ZIP illisible.") from e
    groupes: dict[str, list[zipfile.ZipInfo]] = {}
    for info in archive.infolist():
        chemin = PurePosixPath(info.filename)
        if info.is_dir() or any(p.startswith((".", "__MACOSX")) for p in chemin.parts):
            continue
        groupe = chemin.parts[0] if len(chemin.parts) > 1 else "Lot sans dossier"
        groupes.setdefault(groupe, []).append(info)
    if not groupes:
        raise ErreurMetier("L'archive ne contient aucun document.")
    if sum(len(v) for v in groupes.values()) > FICHIERS_MAX_PAR_LOT:
        raise ErreurMetier(f"Trop de fichiers (max {FICHIERS_MAX_PAR_LOT}).")
    analyses = []
    for nom_groupe, infos in sorted(groupes.items()):
        dossier = creer_dossier(s, nom_groupe.replace("-", " ").replace("_", " ").strip().capitalize(), None)
        for info in infos:
            if info.file_size > TAILLE_MAX_FICHIER:
                raise ErreurMetier(f"{info.filename} : fichier trop volumineux.")
            ajouter_document(s, dossier, PurePosixPath(info.filename).name, archive.read(info))
        analyses.append(lancer_analyse(s, dossier, synchrone=synchrone))
    return analyses


def recalculer_score(s: Session, analyse: Analyse) -> None:
    score = score_analyse(charger_grille(), analyse)
    analyse.score, analyse.classement = score.valeur, score.classement
    s.commit()


# --- Revue humaine ------------------------------------------------------------------------

def _etat(c: Constat) -> dict:
    return {
        "statut": c.statut, "verdict": c.verdict, "verdict_final": c.verdict_final,
        "gravite_finale": c.gravite_finale, "correction_finale": c.correction_finale,
    }


def decider(s: Session, constat: Constat, utilisateur: Utilisateur, entree: DecisionEntree, propager: bool = False) -> int:
    """Applique la décision d'un humain. Renvoie le nombre de constats décidés (propagation comprise)."""
    if constat.verdict == "a_verifier_humain" and utilisateur.role not in ("referent", "admin"):
        raise AccesRefuse("Seul un référent juridique peut trancher un point « à vérifier ».")
    if constat.verdict == "non_applicable":
        raise ErreurMetier("Un contrôle non applicable n'appelle pas de décision.")
    if entree.action in ("modifier", "rejeter"):
        if not entree.motif:
            raise ErreurMetier("Un motif est obligatoire pour modifier ou rejeter un constat.")
    if entree.motif and entree.motif not in MOTIFS_REJET:
        raise ErreurMetier(f"Motif inconnu. Motifs possibles : {', '.join(MOTIFS_REJET)}.")
    if entree.motif == "autre" and not (entree.commentaire or "").strip():
        raise ErreurMetier("Le motif « autre » demande un commentaire.")
    if entree.verdict == "a_verifier_humain":
        raise ErreurMetier("La décision humaine doit trancher : choisissez un verdict définitif.")

    avant = _etat(constat)
    if entree.action == "valider":
        constat.statut = "valide"
        # Valider un point « à vérifier » revient à confirmer l'écart suspecté.
        constat.verdict_final = "ecart" if constat.verdict == "a_verifier_humain" else constat.verdict
        constat.gravite_finale = constat.gravite
        constat.correction_finale = constat.correction
    elif entree.action == "modifier":
        if not (entree.verdict or entree.gravite or entree.correction):
            raise ErreurMetier("Indiquez ce qui change : verdict, gravité ou correction.")
        constat.statut = "modifie"
        constat.verdict_final = entree.verdict or ("ecart" if constat.verdict == "a_verifier_humain" else constat.verdict)
        constat.gravite_finale = entree.gravite or constat.gravite
        constat.correction_finale = entree.correction if entree.correction is not None else constat.correction
    else:
        constat.statut = "rejete"
        constat.verdict_final = "conforme"
        constat.gravite_finale = constat.gravite
        constat.correction_finale = None
    apres = _etat(constat)
    s.add(Decision(constat_id=constat.id, utilisateur_id=utilisateur.id, action=entree.action, avant=avant, apres=apres,
                   motif=entree.motif, commentaire=entree.commentaire))
    analyse = constat.analyse
    retour_brouillon = analyse.statut_rapport == "valide"
    if retour_brouillon:
        analyse.statut_rapport = "brouillon"
    s.commit()
    journaliser(s, analyse.dossier_id, "decision_humaine", {
        "constat_id": constat.id, "controle": constat.controle_id, "action": entree.action,
        "avant": avant, "apres": apres, "motif": entree.motif, "commentaire": entree.commentaire,
        "utilisateur": {"id": utilisateur.id, "nom": utilisateur.nom, "role": utilisateur.role},
        "rapport_repasse_en_brouillon": retour_brouillon,
    }, analyse.id)
    recalculer_score(s, analyse)

    nombre = 1
    if propager and constat.passage:
        # Revue groupée : même contrôle, même passage, dans d'autres dossiers encore en attente.
        similaires = s.scalars(
            select(Constat).where(
                Constat.id != constat.id,
                Constat.controle_id == constat.controle_id,
                Constat.passage == constat.passage,
                Constat.statut == "en_attente",
            )
        ).all()
        for autre in similaires:
            try:
                nombre += decider(s, autre, utilisateur, entree, propager=False)
            except (ErreurMetier, AccesRefuse):
                continue
    return nombre


def constats_a_revoir(analyse: Analyse) -> list[Constat]:
    """Constats qui attendent une décision avant le rapport final (pièces manquantes comprises)."""
    return [
        c for c in analyse.constats
        if c.statut == "en_attente" and c.verdict in ("ecart", "a_verifier_humain", "information_manquante")
    ]


def file_de_revue(analyse: Analyse) -> list[Constat]:
    """Constats à examiner un par un, dans l'ordre de priorité. Les « pièces manquantes »
    n'y sont pas : elles se confirment en une fois (confirmer_pieces_manquantes)."""
    exclus = pieces_a_fournir(charger_grille(), analyse).ids
    return sorted((c for c in constats_a_revoir(analyse) if c.id not in exclus), key=lambda c: (c.priorite, c.controle_id))


def confirmer_pieces_manquantes(s: Session, analyse: Analyse, utilisateur: Utilisateur) -> int:
    """Valide d'un coup les constats « information manquante » dus à une pièce non fournie.
    Chaque constat reçoit sa propre décision, tracée au journal comme une décision unitaire."""
    pieces = pieces_a_fournir(charger_grille(), analyse)
    en_attente = pieces.en_attente
    if not en_attente:
        raise ErreurMetier("Aucune pièce manquante à confirmer.")
    entree = DecisionEntree(
        action="valider",
        commentaire=f"Confirmation groupée : pièce(s) non fournie(s) ({', '.join(pieces.documents)}).",
    )
    return sum(decider(s, c, utilisateur, entree) for c in en_attente)


def valider_rapport(s: Session, analyse: Analyse, utilisateur: Utilisateur) -> None:
    if utilisateur.role not in ("referent", "admin"):
        raise AccesRefuse("Seul un référent juridique valide le rapport final.")
    if analyse.statut != "terminee":
        raise ErreurMetier("L'analyse n'est pas terminée.")
    restants = constats_a_revoir(analyse)
    if restants:
        pieces = len(pieces_a_fournir(charger_grille(), analyse).en_attente)
        detail = f", dont {pieces} pièce(s) manquante(s) à confirmer" if pieces else ""
        raise ErreurMetier(f"{len(restants)} constat(s) attendent encore une décision{detail}.")
    analyse.statut_rapport = "valide"
    analyse.rapport_valide_par = utilisateur.id
    s.commit()
    journaliser(s, analyse.dossier_id, "rapport_valide", {
        "utilisateur": {"id": utilisateur.id, "nom": utilisateur.nom}, "score": analyse.score,
        "classement": analyse.classement, "tete_journal_avant": tete(s, analyse.dossier_id),
    }, analyse.id)


def comparer(ancienne: Analyse, nouvelle: Analyse) -> dict:
    """Différentiel entre deux analyses d'un même dossier (ex. après une nouvelle version de la grille)."""
    def etat(a: Analyse) -> dict[str, str]:
        return {c.controle_id: verdict_effectif(c.statut, c.verdict, c.verdict_final) for c in a.constats}

    avant, apres = etat(ancienne), etat(nouvelle)
    est_ecart = lambda v: v in ("ecart", "a_verifier_humain", "information_manquante")
    return {
        "nouveaux_ecarts": sorted(k for k, v in apres.items() if est_ecart(v) and not est_ecart(avant.get(k, ""))),
        "ecarts_disparus": sorted(k for k, v in avant.items() if est_ecart(v) and not est_ecart(apres.get(k, ""))),
        "inchanges": sorted(k for k in apres if avant.get(k) == apres[k]),
        "versions": {"avant": ancienne.version_grille, "apres": nouvelle.version_grille},
    }


def utilisateur_par_defaut(s: Session) -> Utilisateur:
    return s.scalars(select(Utilisateur).where(Utilisateur.role == "analyste").order_by(Utilisateur.id)).first()
