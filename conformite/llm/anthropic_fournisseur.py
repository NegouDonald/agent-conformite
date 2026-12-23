"""Fournisseur : API Claude (Anthropic), réponse JSON par sortie structurée.

La réponse est contrainte par `output_config.format` (JSON Schema) : elle est garantie
conforme au schéma, sauf si elle est tronquée (max_tokens) ou refusée — deux cas traités ici.
Les modèles récents refusent l'appel d'outil forcé (`tool_choice` « tool ») et les paramètres
d'échantillonnage (`temperature`) : on n'utilise ni l'un ni l'autre. La reproductibilité
d'une ré-analyse vient du cache par empreinte (llm/base.py).
"""

from __future__ import annotations

import copy
import json

from .base import ErreurLLM, ModeleIndisponible

# Repli serveur en cas de refus par les classifieurs de sécurité : l'API rejoue la requête
# sur le modèle recommandé pour la catégorie du refus. Seulement pour les modèles qui l'acceptent.
BETA_REPLI_SERVEUR = "server-side-fallback-2026-07-01"
MODELES_AVEC_REPLI_SERVEUR = ("claude-sonnet-5-5", "claude-opus-5", "claude-fable-5", "claude-mythos-5")

# Mots-clés JSON Schema que la sortie structurée n'accepte pas : retirés du schéma envoyé
# (Pydantic revalide ensuite côté code, par exemple 0 ≤ confiance ≤ 1).
_NON_SUPPORTES = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minLength", "maxLength")


def schema_sortie_structuree(schema: dict) -> dict:
    """Adapte un JSON Schema aux règles de la sortie structurée de l'API Claude :
    additionalProperties à false sur chaque objet, types multiples écrits en anyOf,
    contraintes numériques et de longueur retirées (et rappelées dans la description)."""

    def adapter(noeud):
        if isinstance(noeud, list):
            return [adapter(x) for x in noeud]
        if not isinstance(noeud, dict):
            return noeud
        n = {k: adapter(v) for k, v in noeud.items() if k not in _NON_SUPPORTES}
        bornes = [f"{k} {noeud[k]}" for k in ("minimum", "maximum") if k in noeud]
        if bornes:
            n["description"] = (n.get("description", "") + f" ({', '.join(bornes)})").strip()
        if isinstance(n.get("type"), list):  # {"type": ["string", "null"]} → anyOf
            types, valeurs = n.pop("type"), n.pop("enum", None)
            branches = []
            for t in types:
                branche = {"type": t}
                if valeurs is not None and t != "null":
                    branche["enum"] = [v for v in valeurs if v is not None]
                branches.append(branche)
            n["anyOf"] = branches
        if n.get("type") == "object":
            n["additionalProperties"] = False
        return n

    return adapter(copy.deepcopy(schema))


class FournisseurAnthropic:
    nom = "anthropic"

    def __init__(self, modele: str, cle_api: str | None, max_tokens: int = 16000, client=None, repli_serveur: bool = True):
        self.modele = modele
        self.max_tokens = max_tokens
        self.repli_serveur = repli_serveur and modele.startswith(MODELES_AVEC_REPLI_SERVEUR)
        if client is not None:  # injection d'un faux client dans les tests
            self._client = client
        else:
            if not cle_api:
                raise ErreurLLM("Clé API manquante : définissez ANTHROPIC_API_KEY ou CONFORMITE_ANTHROPIC_API_KEY.")
            import anthropic

            self._client = anthropic.Anthropic(api_key=cle_api)

    @property
    def parametres(self) -> dict:
        """Paramètres de la requête, tracés dans le journal d'audit."""
        return {"sortie": "json_schema", "max_tokens": self.max_tokens, "repli_serveur": self.repli_serveur}

    def generer_json(self, systeme: str, utilisateur: str, schema: dict, nom_outil: str) -> dict:
        import anthropic

        requete = {
            "model": self.modele,
            "max_tokens": self.max_tokens,
            "system": systeme,
            "messages": [{"role": "user", "content": utilisateur}],
            "output_config": {"format": {"type": "json_schema", "schema": schema_sortie_structuree(schema)}},
        }
        try:
            if self.repli_serveur:
                reponse = self._client.beta.messages.create(
                    **requete, betas=[BETA_REPLI_SERVEUR], extra_body={"fallbacks": "default"}
                )
            else:
                reponse = self._client.messages.create(**requete)
        # Le SDK a déjà relancé les erreurs passagères (2 fois par défaut).
        except anthropic.BadRequestError as e:  # requête rejetée telle quelle : propre à cet appel
            raise ErreurLLM(f"Requête rejetée par l'API Claude ({nom_outil}, 400) : {e.message}") from e
        except anthropic.APIStatusError as e:  # clé, droits, modèle inconnu, quota, panne
            raise ModeleIndisponible(f"API Claude indisponible ({e.status_code}) : {e.message}") from e
        except anthropic.APIConnectionError as e:  # réseau ou délai dépassé
            raise ModeleIndisponible(f"API Claude injoignable : {e}") from e
        except anthropic.APIError as e:
            raise ErreurLLM(f"Réponse inattendue de l'API Claude : {e}") from e

        if reponse.stop_reason == "refusal":
            details = getattr(reponse, "stop_details", None)
            categorie = getattr(details, "category", None) if details else None
            raise ErreurLLM(f"Le modèle a refusé de répondre ({nom_outil}, catégorie : {categorie or 'non précisée'}).")
        if reponse.stop_reason == "max_tokens":
            raise ErreurLLM(f"Réponse tronquée ({nom_outil}) : limite de {self.max_tokens} jetons atteinte (CONFORMITE_MAX_TOKENS).")
        textes = [b.text for b in reponse.content if getattr(b, "type", None) == "text"]
        if not textes:
            raise ErreurLLM(f"Le modèle n'a pas renvoyé de résultat structuré ({nom_outil}).")
        try:
            resultat = json.loads(textes[-1])
        except json.JSONDecodeError as e:
            raise ErreurLLM(f"JSON invalide renvoyé par le modèle ({nom_outil}) : {e}") from e
        if not isinstance(resultat, dict):
            raise ErreurLLM(f"Résultat structuré inattendu ({nom_outil}) : un objet JSON était attendu.")
        return resultat
