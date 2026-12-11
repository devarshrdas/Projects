import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

from backend.accounts.stripe_gateway import StripeGateway
from backend.engines.models import GameScope
from backend.settings import Settings


def test_checkout_uses_server_price_and_replays_idempotency_key(monkeypatch) -> None:
    user_id, request_id = uuid4(), uuid4()
    settings = Settings(stripe_price="price_configured", frontend_origin="https://velvet.example")
    requests = []

    def create(params, options):
        requests.append((params, options))
        return SimpleNamespace(url="https://checkout.stripe.com/c/pay/test")

    client = SimpleNamespace(
        v1=SimpleNamespace(checkout=SimpleNamespace(sessions=SimpleNamespace(create=create)))
    )
    accounts = SimpleNamespace(allowance=lambda *_: SimpleNamespace(tier="free"))
    gateway = StripeGateway(settings, accounts)
    monkeypatch.setattr(gateway, "_client", lambda: client)
    for _ in range(2):
        assert gateway.checkout(GameScope(game_id="p4g"), user_id, request_id).startswith(
            "https://"
        )
    assert requests[0] == requests[1]
    body, options = requests[0]
    assert body["line_items"] == [{"price": "price_configured", "quantity": 1}]
    assert body["subscription_data"]["metadata"] == {
        "app": "velvet_room",
        "game_id": "p4g",
        "user_id": str(user_id),
    }
    assert body["success_url"] == "https://velvet.example/?checkout=success"
    assert options["idempotency_key"]


def test_signed_webhook_reconciles_current_state_and_price(monkeypatch) -> None:
    secret = "whsec_test"
    user = uuid4()
    metadata = {"app": "velvet_room", "game_id": "p3r", "user_id": str(user)}
    event = {
        "id": "evt_testing",
        "object": "event",
        "type": "customer.subscription.updated",
        "data": {"object": {"id": "sub_testing", "object": "subscription", "metadata": metadata}},
    }
    payload = json.dumps(event).encode()
    timestamp = int(time.time())
    signed = str(timestamp).encode() + b"." + payload
    signature = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    settings = Settings(stripe_webhook_secret=secret, stripe_price="price_approved")

    class Accounts:
        def sync_subscription(self, scope, user_id, event_id, subscription_id, fetch):
            assert scope == GameScope(game_id="p3r")
            assert user_id == UUID(metadata["user_id"])
            assert (event_id, subscription_id) == ("evt_testing", "sub_testing")
            subscription = fetch()
            assert subscription.status == "active"
            assert subscription.access_until is not None
            assert int(subscription.access_until.timestamp()) == timestamp + 3600

    class StripeResponse(dict):
        def to_dict(self):
            return dict(self)

    current = StripeResponse(
        status="active",
        metadata=metadata,
        items={
            "data": [
                {"price": {"id": "price_wrong"}, "current_period_end": timestamp + 7200},
                {"price": {"id": "price_approved"}, "current_period_end": timestamp + 3600},
            ]
        },
    )
    client = SimpleNamespace(
        v1=SimpleNamespace(subscriptions=SimpleNamespace(retrieve=lambda _: current))
    )
    gateway = StripeGateway(settings, Accounts())
    monkeypatch.setattr(gateway, "_client", lambda: client)
    gateway.webhook(payload, f"t={timestamp},v1={signature}")
    with pytest.raises(HTTPException, match="Invalid webhook signature") as exc:
        gateway.webhook(payload + b" ", f"t={timestamp},v1={signature}")
    assert exc.value.status_code == 400
