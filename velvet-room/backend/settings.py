import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    database_url: str | None = None
    frontend_origin: str = "http://localhost:3000"
    llm_models: tuple[str, ...] = ()
    ollama_url: str | None = None
    embedding_model: str | None = None
    embedding_index: str | None = None
    auth_url: str | None = None
    auth_key: str | None = None
    stripe_key: str | None = None
    stripe_webhook_secret: str | None = None
    stripe_price: str | None = None
    free_daily_limit: int = 12
    pro_daily_limit: int = 120


@lru_cache
def get_settings() -> Settings:
    return Settings(
        database_url=os.getenv("VELVET_DATABASE_URL"),
        frontend_origin=os.getenv("VELVET_FRONTEND_ORIGIN", "http://localhost:3000").rstrip("/"),
        llm_models=tuple(
            model.strip()
            for model in os.getenv("VELVET_LLM_MODELS", "").split(",")
            if model.strip()
        )[:3],
        ollama_url=os.getenv("VELVET_OLLAMA_URL"),
        embedding_model=os.getenv("VELVET_EMBEDDING_MODEL"),
        embedding_index=os.getenv("VELVET_EMBEDDING_INDEX"),
        auth_url=os.getenv("VELVET_SUPABASE_URL"),
        auth_key=os.getenv("VELVET_SUPABASE_PUBLISHABLE_KEY"),
        stripe_key=os.getenv("VELVET_STRIPE_SECRET_KEY"),
        stripe_webhook_secret=os.getenv("VELVET_STRIPE_WEBHOOK_SECRET"),
        stripe_price=os.getenv("VELVET_STRIPE_PRICE_ID"),
        free_daily_limit=max(1, int(os.getenv("VELVET_FREE_DAILY_LIMIT", "12"))),
        pro_daily_limit=max(1, int(os.getenv("VELVET_PRO_DAILY_LIMIT", "120"))),
    )
