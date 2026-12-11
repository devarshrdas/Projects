from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from backend.accounts.auth import verified_user
from backend.accounts.service import Accounts, Allowance
from backend.accounts.stripe_gateway import StripeGateway
from backend.agent.service import ChatRequest, ChatResponse, Companion
from backend.agent.tools import ToolRequest, ToolResult, run_tool, validate_call
from backend.data_loaders.models import Identifier, Theme
from backend.engines.models import EngineModel, GameScope, Progress
from backend.engines.repository import GameRepository
from backend.settings import Settings

router = APIRouter(prefix="/api")
GameID = Annotated[Identifier, Path()]
Authorization = Annotated[str | None, Header()]


@dataclass(frozen=True)
class Services:
    settings: Settings
    games: GameRepository
    accounts: Accounts
    companion: Companion
    stripe: StripeGateway


def services(request: Request) -> Services:
    return request.app.state.services


Dependencies = Annotated[Services, Depends(services)]


class GameSummary(EngineModel):
    game_id: Identifier
    display_name: str
    is_active: bool
    has_pack: bool
    theme: Theme


class ScopedToolRequest(ToolRequest, Progress):
    pass


class CheckoutRequest(EngineModel):
    request_id: UUID


class CheckoutResponse(EngineModel):
    url: str


@router.get("/games", response_model=list[GameSummary])
def game_catalog(app: Dependencies) -> list[dict]:
    return app.games.catalog()


@router.post("/games/{game_id}/tools", response_model=ToolResult)
def use_tool(game_id: GameID, body: ScopedToolRequest, app: Dependencies) -> ToolResult:
    scope = GameScope(
        game_id=game_id, spoiler_level=body.spoiler_level, in_game_month=body.in_game_month
    )
    try:
        validate_call(body)
    except ValidationError as exc:
        raise HTTPException(422, "Enter valid arguments for this tool.") from exc
    return run_tool(app.games, scope, body)


@router.post("/games/{game_id}/chat", response_model=ChatResponse)
async def chat(
    game_id: GameID, body: ChatRequest, app: Dependencies, authorization: Authorization = None
) -> ChatResponse:
    scope = GameScope(
        game_id=game_id, spoiler_level=body.spoiler_level, in_game_month=body.in_game_month
    )
    await run_in_threadpool(app.games.require_active, scope)
    if (
        app.settings.auth_url
        or app.settings.auth_key
        or app.settings.llm_models
        or app.settings.embedding_model
    ):
        user_id = await verified_user(app.settings, authorization)
        allowance = await run_in_threadpool(app.accounts.allowance, scope, user_id, reserve=True)
        if not allowance.allowed:
            now = datetime.now(UTC)
            tomorrow = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=UTC)
            wait = int((tomorrow - now).total_seconds()) + 1
            raise HTTPException(
                429,
                "Your daily chat allowance is used. It resets at midnight UTC.",
                headers={"Retry-After": str(wait)},
            )
    return await app.companion.answer(scope, body.message)


@router.get("/games/{game_id}/account", response_model=Allowance)
async def allowance(
    game_id: GameID, app: Dependencies, authorization: Authorization = None
) -> Allowance:
    user_id = await verified_user(app.settings, authorization)
    return await run_in_threadpool(app.accounts.allowance, GameScope(game_id=game_id), user_id)


@router.post("/games/{game_id}/billing/checkout", response_model=CheckoutResponse)
async def checkout(
    game_id: GameID, body: CheckoutRequest, app: Dependencies, authorization: Authorization = None
) -> CheckoutResponse:
    user_id = await verified_user(app.settings, authorization)
    url = await run_in_threadpool(
        app.stripe.checkout, GameScope(game_id=game_id), user_id, body.request_id
    )
    return CheckoutResponse(url=url)


@router.post("/billing/webhook", include_in_schema=False)
async def stripe_webhook(
    request: Request, app: Dependencies, stripe_signature: Annotated[str | None, Header()] = None
) -> dict[str, bool]:
    if not stripe_signature:
        raise HTTPException(400, "Missing Stripe signature.")
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > 1_048_576:
            raise HTTPException(413, "Webhook payload is too large.")
        payload.extend(chunk)
    await run_in_threadpool(app.stripe.webhook, bytes(payload), stripe_signature)
    return {"received": True}
