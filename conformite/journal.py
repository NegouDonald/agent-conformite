"""Journal d'audit en ajout seul, chaîné par empreintes.

Chaque entrée contient l'empreinte de la précédente :
    h_n = SHA256(h_{n-1} || type || analyse || horodatage || contenu)
Modifier ou supprimer une entrée a posteriori casse la chaîne à partir de cette entrée :
verifier_chaine() le détecte et indique la première entrée altérée.

Il y a une chaîne par dossier. Un verrou par dossier garantit l'ordre des écritures
dans un même processus (en production multi-processus : verrou PostgreSQL).
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .modeles import JournalEntree

GENESE = "0" * 64
_verrous: dict[int, threading.Lock] = defaultdict(threading.Lock)


def _empreinte(hash_precedent: str, type_: str, analyse_id: int | None, horodatage: str, contenu: dict) -> str:
    charge = json.dumps(
        {"p": hash_precedent, "t": type_, "a": analyse_id, "h": horodatage, "c": contenu},
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(charge.encode("utf-8")).hexdigest()


def journaliser(session: Session, dossier_id: int, type_: str, contenu: dict, analyse_id: int | None = None) -> JournalEntree:
    """Ajoute une entrée et la valide immédiatement (commit), pour que la chaîne reste continue."""
    contenu = json.loads(json.dumps(contenu, ensure_ascii=False, default=str))  # forme JSON stable
    with _verrous[dossier_id]:
        dernier = session.scalars(
            select(JournalEntree).where(JournalEntree.dossier_id == dossier_id).order_by(JournalEntree.id.desc()).limit(1)
        ).first()
        precedent = dernier.hash if dernier else GENESE
        horodatage = datetime.now(timezone.utc).isoformat()
        entree = JournalEntree(
            dossier_id=dossier_id,
            analyse_id=analyse_id,
            type=type_,
            contenu=contenu,
            horodatage=horodatage,
            hash_precedent=precedent,
            hash=_empreinte(precedent, type_, analyse_id, horodatage, contenu),
        )
        session.add(entree)
        session.commit()
    return entree


def entrees(session: Session, dossier_id: int) -> list[JournalEntree]:
    return list(session.scalars(select(JournalEntree).where(JournalEntree.dossier_id == dossier_id).order_by(JournalEntree.id)))


def verifier_chaine(session: Session, dossier_id: int) -> dict:
    """Recalcule toute la chaîne. Renvoie {valide, nb_entrees, premiere_alteree, tete}."""
    precedent = GENESE
    liste = entrees(session, dossier_id)
    for e in liste:
        attendu = _empreinte(precedent, e.type, e.analyse_id, e.horodatage, e.contenu)
        if e.hash_precedent != precedent or e.hash != attendu:
            return {"valide": False, "nb_entrees": len(liste), "premiere_alteree": e.id, "tete": liste[-1].hash}
        precedent = e.hash
    return {"valide": True, "nb_entrees": len(liste), "premiere_alteree": None, "tete": precedent}


def tete(session: Session, dossier_id: int) -> str:
    dernier = session.scalars(
        select(JournalEntree).where(JournalEntree.dossier_id == dossier_id).order_by(JournalEntree.id.desc()).limit(1)
    ).first()
    return dernier.hash if dernier else GENESE
