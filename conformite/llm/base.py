"""Interface commune aux modèles de langage.

Le pipeline ne connaît qu'une méthode : generer_json(). Changer de fournisseur
(API Claude, modèle local via Ollama…) ne touche donc aucune autre partie du code.

Deux sortes d'erreurs remontent des fournisseurs :
- ErreurLLM : cette réponse-là est inutilisable (tronquée, refusée, JSON invalide, requête rejetée).
  L'appelant peut réessayer autrement, puis se replier sur les règles.
- ModeleIndisponible : le service ne répond pas (réseau, clé, droits, quota, panne), après
  les relances du SDK. Inutile d'insister : ClientLLM n'appelle plus le modèle pour le reste
  de l'analyse, qui se poursuit avec les règles.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol

# Au-delà de ce nombre d'échecs d'affilée, on considère le modèle indisponible pour l'analyse.
ECHECS_CONSECUTIFS_MAX = 3


class ErreurLLM(RuntimeError):
    """Réponse du modèle inutilisable pour cet appel."""


class ModeleIndisponible(ErreurLLM):
    """Le modèle ne peut pas être joint : le reste de l'analyse passe aux règles."""


@dataclass
class AppelLLM:
    """Trace d'un appel, versée au journal d'audit."""

    fournisseur: str
    modele: str
    nom_outil: str
    empreinte_prompt: str
    parametres: dict
    reponse: dict
    depuis_cache: bool = False
    duree_secondes: float = 0.0
    erreur: str | None = None  # renseigné si l'appel a échoué


class FournisseurLLM(Protocol):
    nom: str
    modele: str

    def generer_json(self, systeme: str, utilisateur: str, schema: dict, nom_outil: str) -> dict: ...


def empreinte(*parties: str) -> str:
    h = hashlib.sha256()
    for p in parties:
        h.update(p.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


@dataclass
class ClientLLM:
    """Enveloppe un fournisseur : cache par empreinte, mesure du temps, trace des appels,
    et arrêt des appels dès que le modèle est indisponible."""

    fournisseur: FournisseurLLM
    lire_cache: Callable[[str], dict | None] | None = None
    ecrire_cache: Callable[[str, str, dict], None] | None = None
    appels: list[AppelLLM] = field(default_factory=list)
    indisponible: str | None = None  # motif, dès que le modèle est jugé indisponible
    _echecs_consecutifs: int = 0

    @property
    def nom(self) -> str:
        return self.fournisseur.nom

    @property
    def modele(self) -> str:
        return self.fournisseur.modele

    @property
    def parametres(self) -> dict:
        return dict(getattr(self.fournisseur, "parametres", {}))

    def generer_json(self, systeme: str, utilisateur: str, schema: dict, nom_outil: str) -> dict:
        cle = empreinte(self.nom, self.modele, systeme, utilisateur, json.dumps(schema, sort_keys=True), nom_outil)
        debut = time.perf_counter()
        if self.lire_cache:
            en_cache = self.lire_cache(cle)
            if en_cache is not None:
                self.appels.append(AppelLLM(self.nom, self.modele, nom_outil, cle, self.parametres, en_cache, True, 0.0))
                return en_cache
        if self.indisponible:
            raise ModeleIndisponible(self.indisponible)
        try:
            reponse = self.fournisseur.generer_json(systeme, utilisateur, schema, nom_outil)
        except ErreurLLM as e:
            self._echecs_consecutifs += 1
            if isinstance(e, ModeleIndisponible):
                self.indisponible = str(e)
            elif self._echecs_consecutifs >= ECHECS_CONSECUTIFS_MAX:
                self.indisponible = f"{self._echecs_consecutifs} échecs consécutifs ; dernier : {e}"
            self.appels.append(AppelLLM(
                self.nom, self.modele, nom_outil, cle, self.parametres, {}, False, time.perf_counter() - debut, str(e)
            ))
            raise
        self._echecs_consecutifs = 0
        duree = time.perf_counter() - debut
        if self.ecrire_cache:
            self.ecrire_cache(cle, self.modele, reponse)
        self.appels.append(AppelLLM(self.nom, self.modele, nom_outil, cle, self.parametres, reponse, False, duree))
        return reponse
