"""Application FastAPI : API REST sous /api, pages web à la racine, documentation sous /docs.

Lancement : uvicorn conformite.web.app:app --reload
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .. import __version__, executeur
from ..db import initialiser_base
from . import api, pages


@asynccontextmanager
async def cycle_de_vie(_: FastAPI):
    initialiser_base()
    yield
    executeur.arreter()


def creer_application() -> FastAPI:
    application = FastAPI(
        title="Agent de conformité — loi camerounaise n° 2024/017",
        description=(
            "Audit des traitements de données personnelles : l'agent lit le registre, le formulaire et la "
            "politique de confidentialité, repère les écarts, cite ses sources et propose des corrections. "
            "Un humain valide chaque constat."
        ),
        version=__version__,
        lifespan=cycle_de_vie,
    )
    application.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
    application.include_router(api.routeur)
    application.include_router(pages.routeur)
    return application


app = creer_application()
