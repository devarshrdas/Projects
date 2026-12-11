import hashlib
import re
from datetime import UTC, datetime
from uuid import UUID

import stripe
from fastapi import HTTPException
from pydantic import ValidationError

from backend.accounts.service import Accounts, Subscription
from backend.engines.models import GameScope
from backend.settings import Settings

SUBSCRIPTION_EVENTS = {
    "customer.subscription.created",
    "customer.subscription.updated",
    "customer.subscription.deleted",
}
APPLICATION = "velvet_room"


class StripeGateway:
    def __init__(self, settings: Settings, accounts: Accounts):
        self.settings = settings
        self.accounts = accounts

    def _client(self) -> stripe.StripeClient:
        key = self.settings.stripe_key
        if not key or not self.settings.stripe_price:
            raise HTTPException(503, "Billing is not configured.")
        return stripe.StripeClient(
            key, http_client=stripe.RequestsClient(timeout=6), max_network_retries=0
        )

    def checkout(self, scope: GameScope, user_id: UUID, request_id: UUID) -> str:
        client = self._client()
        if self.accounts.allowance(scope, user_id).tier == "pro":
            raise HTTPException(409, "Your account already has Pro access.")
        origin = self.settings.frontend_origin
        metadata = {"app": APPLICATION, "game_id": scope.game_id, "user_id": str(user_id)}
        idempotency_key = hashlib.sha256(
            f"{APPLICATION}:{scope.game_id}:{user_id}:{request_id}".encode()
        ).hexdigest()
        try:
            session = client.v1.checkout.sessions.create(
                {
                    "mode": "subscription",
                    "line_items": [{"price": self.settings.stripe_price, "quantity": 1}],
                    "success_url": f"{origin}/?checkout=success",
                    "cancel_url": f"{origin}/?checkout=cancelled",
                    "client_reference_id": str(user_id),
                    "subscription_data": {"metadata": metadata},
                },
                options={"idempotency_key": idempotency_key},
            )
        except stripe.StripeError as exc:
            raise HTTPException(503, "Checkout is temporarily unavailable. Try again.") from exc
        if not session.url or not session.url.startswith("https://"):
            raise HTTPException(503, "Checkout did not return a payment link.")
        return session.url

    def webhook(self, payload: bytes, signature: str) -> None:
        secret = self.settings.stripe_webhook_secret
        if not secret:
            raise HTTPException(503, "Billing webhooks are not configured.")
        try:
            event = stripe.Webhook.construct_event(payload, signature, secret)
        except (ValueError, stripe.SignatureVerificationError) as exc:
            raise HTTPException(400, "Invalid webhook signature or payload.") from exc
        if event.type not in SUBSCRIPTION_EVENTS:
            return

        initial = event.data.object.to_dict()
        metadata = initial.get("metadata") or {}
        if metadata.get("app") != APPLICATION:
            return
        try:
            scope = GameScope(game_id=metadata.get("game_id"))
            user_id = UUID(metadata.get("user_id", ""))
            event_id, subscription_id = event.id, initial.get("id")
            if not (
                re.fullmatch(r"evt_[A-Za-z0-9_]+", event_id)
                and re.fullmatch(r"sub_[A-Za-z0-9_]+", subscription_id)
            ):
                raise ValueError("Unexpected Stripe IDs")
        except (ValueError, TypeError, ValidationError) as exc:
            raise HTTPException(400, "Invalid subscription metadata.") from exc

        client = self._client()

        def fetch_current() -> Subscription:
            try:
                current = client.v1.subscriptions.retrieve(subscription_id).to_dict()
            except stripe.StripeError as exc:
                raise HTTPException(503, "Subscription lookup is temporarily unavailable.") from exc
            current_metadata = current.get("metadata") or {}
            if any(
                current_metadata.get(key) != metadata[key] for key in ("app", "game_id", "user_id")
            ):
                raise HTTPException(409, "Subscription ownership could not be verified.")
            periods = [
                item.get("current_period_end") or current.get("current_period_end")
                for item in current["items"]["data"]
                if item.get("price", {}).get("id") == self.settings.stripe_price
            ]
            end = max((period for period in periods if isinstance(period, int)), default=0)
            return Subscription(
                current["status"], datetime.fromtimestamp(end, UTC) if end else None
            )

        self.accounts.sync_subscription(scope, user_id, event_id, subscription_id, fetch_current)
