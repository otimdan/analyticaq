import hmac
import hashlib
import json
from fastapi import APIRouter, Depends, HTTPException, Request
from app.database import supabase
from app.config import settings
from app.routers.auth import get_current_user
from app.models.schemas import BillingCheckoutRequest

router = APIRouter(prefix="/billing", tags=["billing"])

PADDLE_PRO_PRICE_ID = "pri_your_paddle_price_id"  # Replace with your Paddle price ID


@router.get("/usage")
async def get_usage(user=Depends(get_current_user)):
    """Return current month usage vs plan limits."""
    plan = user.get("plan", "free")
    used = user.get("analyses_used_this_month", 0)
    return {
        "plan": plan,
        "analyses_used": used,
        "analyses_limit": 10 if plan == "free" else None,  # None = unlimited
        "projects_limit": 2 if plan == "free" else None,
        "file_size_limit_mb": 5 if plan == "free" else 50,
    }


@router.post("/checkout")
async def create_checkout(body: BillingCheckoutRequest, user=Depends(get_current_user)):
    """
    Returns a Paddle checkout URL.
    Install Paddle.js on the frontend and open this URL in an overlay.
    Docs: https://developer.paddle.com/build/checkout/build-overlay-checkout
    """
    # In production: call Paddle API to create a checkout session
    # For now, return the direct Paddle checkout link
    checkout_url = (
        f"https://buy.paddle.com/product/{PADDLE_PRO_PRICE_ID}"
        f"?email={user['email']}"
        f"&passthrough={user['id']}"
    )
    return {"checkout_url": checkout_url}


@router.post("/webhook")
async def paddle_webhook(request: Request):
    """
    Paddle webhook handler.
    Verifies signature and updates user plan on successful payment.
    Set this URL in your Paddle dashboard → Notifications.
    """
    body = await request.body()
    signature = request.headers.get("Paddle-Signature", "")

    # Verify webhook signature
    if settings.paddle_webhook_secret:
        ts, h1 = "", ""
        for part in signature.split(";"):
            if part.startswith("ts="):
                ts = part[3:]
            elif part.startswith("h1="):
                h1 = part[3:]

        signed_payload = f"{ts}:{body.decode()}"
        expected = hmac.new(
            settings.paddle_webhook_secret.encode(),
            signed_payload.encode(),
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(expected, h1):
            raise HTTPException(400, "Invalid webhook signature")

    data = json.loads(body)
    event_type = data.get("event_type", "")

    if event_type == "subscription.activated":
        user_id = data.get("data", {}).get("custom_data", {}).get("user_id")
        subscription_id = data.get("data", {}).get("id")
        if user_id:
            supabase.table("users").update({
                "plan": "pro",
                "paddle_subscription_id": subscription_id,
            }).eq("id", user_id).execute()

    elif event_type in ("subscription.canceled", "subscription.paused"):
        subscription_id = data.get("data", {}).get("id")
        if subscription_id:
            supabase.table("users").update({"plan": "free"}).eq(
                "paddle_subscription_id", subscription_id
            ).execute()

    return {"ok": True}


@router.delete("/subscription", status_code=200)
async def cancel_subscription(user=Depends(get_current_user)):
    """Cancel subscription via Paddle API (placeholder — implement with Paddle SDK)."""
    return {"message": "Cancellation request received. Your Pro access continues until the end of the billing period."}
