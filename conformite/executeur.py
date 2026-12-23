"""Exécution des analyses en arrière-plan, par un groupe de workers.

Dans le MVP, les workers sont des fils d'exécution du serveur (ThreadPoolExecutor).
L'interface est la même que celle d'une file Redis : soumettre(analyse_id).
Passer à Redis + arq ne change que ce fichier.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor

from .config import parametres
from .llm import FournisseurLLM
from .pipeline import executer_analyse

_pool: ThreadPoolExecutor | None = None
_en_cours: dict[int, Future] = {}


def _executeur() -> ThreadPoolExecutor:
    global _pool
    if _pool is None:
        _pool = ThreadPoolExecutor(max_workers=parametres().workers, thread_name_prefix="analyse")
    return _pool


def soumettre(analyse_id: int, fournisseur: FournisseurLLM | None, forcer: bool = False) -> Future:
    futur = _executeur().submit(executer_analyse, analyse_id, fournisseur, forcer=forcer)
    _en_cours[analyse_id] = futur
    futur.add_done_callback(lambda _: _en_cours.pop(analyse_id, None))
    return futur


def attendre_tout(timeout: float | None = None) -> None:
    """Attend la fin des analyses en cours (utile pour les tests et les scripts)."""
    for futur in list(_en_cours.values()):
        futur.result(timeout=timeout)


def arreter() -> None:
    global _pool
    if _pool is not None:
        _pool.shutdown(wait=True)
        _pool = None
