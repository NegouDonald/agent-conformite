"""Fournisseur : toute API compatible OpenAI (Ollama en local, vLLM, LM Studio…).

Utile pour un déploiement souverain : aucun document ne quitte le serveur.
"""

from __future__ import annotations

import json
import re

import httpx

from .base import ErreurLLM, ModeleIndisponible


class FournisseurCompatibleOpenAI:
    nom = "openai_compatible"

    def __init__(self, modele: str, base_url: str, cle_api: str = "ollama", max_tokens: int = 16000, timeout: float = 300):
        self.modele = modele
        self.base_url = base_url.rstrip("/")
        self.cle_api = cle_api
        self.max_tokens = max_tokens
        self.timeout = timeout

    @property
    def parametres(self) -> dict:
        """Paramètres de la requête, tracés dans le journal d'audit."""
        return {"temperature": 0, "max_tokens": self.max_tokens, "response_format": "json_object"}

    def generer_json(self, systeme: str, utilisateur: str, schema: dict, nom_outil: str) -> dict:
        consigne = (
            f"{systeme}\n\nRéponds UNIQUEMENT par un objet JSON valide conforme à ce schéma "
            f"(outil « {nom_outil} ») :\n{json.dumps(schema, ensure_ascii=False)}"
        )
        corps = {
            "model": self.modele,
            "temperature": 0,
            "max_tokens": self.max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": consigne}, {"role": "user", "content": utilisateur}],
        }
        try:
            r = httpx.post(
                f"{self.base_url}/chat/completions",
                json=corps,
                headers={"Authorization": f"Bearer {self.cle_api}"},
                timeout=self.timeout,
            )
            r.raise_for_status()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 400:  # requête rejetée telle quelle : propre à cet appel
                raise ErreurLLM(f"Requête rejetée par le modèle ({nom_outil}, 400) : {e.response.text[:300]}") from e
            raise ModeleIndisponible(f"Modèle indisponible ({e.response.status_code}) : {e.response.text[:300]}") from e
        except httpx.HTTPError as e:  # serveur injoignable, délai dépassé
            raise ModeleIndisponible(f"Modèle injoignable ({self.base_url}) : {e}") from e
        try:
            texte = r.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise ErreurLLM(f"Réponse du serveur au format inattendu ({nom_outil}) : {e}") from e
        return extraire_json(texte or "")


def extraire_json(texte: str) -> dict:
    """Récupère le premier objet JSON d'une réponse, même entouré de texte ou de ```json."""
    texte = texte.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", texte, re.S)
    if m:
        texte = m.group(1)
    debut, fin = texte.find("{"), texte.rfind("}")
    if debut < 0 or fin < 0:
        raise ErreurLLM("Réponse du modèle sans JSON.")
    try:
        resultat = json.loads(texte[debut: fin + 1])
    except json.JSONDecodeError as e:
        raise ErreurLLM(f"JSON invalide renvoyé par le modèle : {e}") from e
    if not isinstance(resultat, dict):
        raise ErreurLLM("Résultat inattendu : un objet JSON était attendu.")
    return resultat
