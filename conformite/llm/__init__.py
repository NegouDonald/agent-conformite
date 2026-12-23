"""Accès aux modèles de langage, avec cache en base de données."""

from __future__ import annotations

from ..config import Parametres, parametres
from .base import AppelLLM, ClientLLM, ErreurLLM, FournisseurLLM, ModeleIndisponible


def creer_fournisseur(p: Parametres | None = None) -> FournisseurLLM | None:
    """Renvoie le fournisseur configuré, ou None en mode hors ligne (règles et heuristiques seules)."""
    p = p or parametres()
    if p.fournisseur_llm == "hors_ligne":
        return None
    if p.fournisseur_llm == "anthropic":
        from .anthropic_fournisseur import FournisseurAnthropic

        return FournisseurAnthropic(p.modele_llm, p.anthropic_api_key, p.max_tokens, repli_serveur=p.repli_serveur)
    if p.fournisseur_llm == "openai_compatible":
        from .compatible_openai import FournisseurCompatibleOpenAI

        return FournisseurCompatibleOpenAI(p.modele_llm, p.openai_base_url, p.openai_api_key, p.max_tokens)
    raise ErreurLLM(f"Fournisseur inconnu : {p.fournisseur_llm} (hors_ligne | anthropic | openai_compatible)")


def creer_client(fournisseur: FournisseurLLM | None, session_factory=None) -> ClientLLM | None:
    """Enveloppe le fournisseur avec le cache par empreinte (table cache_llm)."""
    if fournisseur is None:
        return None
    if session_factory is None:
        return ClientLLM(fournisseur)

    from ..modeles import CacheLLM

    def lire(cle: str):
        with session_factory() as s:
            ligne = s.get(CacheLLM, cle)
            return ligne.reponse if ligne else None

    def ecrire(cle: str, modele: str, reponse: dict):
        with session_factory() as s:
            if s.get(CacheLLM, cle) is None:
                s.add(CacheLLM(cle=cle, modele=modele, reponse=reponse))
                s.commit()

    return ClientLLM(fournisseur, lire, ecrire)


__all__ = ["AppelLLM", "ClientLLM", "ErreurLLM", "FournisseurLLM", "ModeleIndisponible", "creer_client", "creer_fournisseur"]
