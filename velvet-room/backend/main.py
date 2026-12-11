from typing import Literal

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import Error as PostgresError
from pydantic import BaseModel

from backend.accounts.service import Accounts
from backend.accounts.stripe_gateway import StripeGateway
from backend.agent.service import Companion
from backend.api import Services, router
from backend.database import Database, DatabaseUnavailable, GameUnavailable
from backend.engines.repository import GameRepository
from backend.settings import Settings, get_settings


class Health(BaseModel):
    status: Literal["ok"] = "ok"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Velvet Room", version="0.2.0")
    db = Database(settings.database_url)
    games = GameRepository(db)
    accounts = Accounts(db, settings)
    app.state.services = Services(
        settings, games, accounts, Companion(settings, games), StripeGateway(settings, accounts)
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin],
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.include_router(router)

    @app.get("/healthz", response_model=Health, include_in_schema=False)
    def health() -> Health:
        return Health()

    @app.exception_handler(GameUnavailable)
    async def unknown_game(request: Request, exc: GameUnavailable) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": "This game is not available."})

    @app.exception_handler(DatabaseUnavailable)
    @app.exception_handler(PostgresError)
    async def database_error(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "The game catalog is unavailable."})

    return app


app = create_app()
