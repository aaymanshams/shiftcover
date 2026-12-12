"""Optional Twilio WhatsApp sandbox. Off unless TWILIO_ENABLED=true.

Only one simulated caregiver (DEMO_WHATSAPP_CAREGIVER_ID) is mirrored to a real phone, and that
phone number lives only in the environment. It is never stored in the database.
"""

import base64
import hashlib
import hmac
import logging

import httpx

from ..config import get_settings

log = logging.getLogger(__name__)


def maybe_send_whatsapp(caregiver_id: int, body: str) -> bool:
    s = get_settings()
    if not (s.twilio_enabled and s.demo_whatsapp_to and s.twilio_account_sid):
        return False
    if caregiver_id != s.demo_whatsapp_caregiver_id:
        return False
    url = f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_account_sid}/Messages.json"
    try:
        resp = httpx.post(
            url,
            data={"From": s.twilio_whatsapp_from, "To": s.demo_whatsapp_to, "Body": body},
            auth=(s.twilio_account_sid, s.twilio_auth_token or ""),
            timeout=10,
        )
        resp.raise_for_status()
        return True
    except httpx.HTTPError as exc:
        log.warning("whatsapp send failed: %s", exc)
        return False


def valid_signature(url: str, params: dict[str, str], signature: str) -> bool:
    """Twilio request signature: HMAC-SHA1 over the URL plus sorted POST params."""
    token = get_settings().twilio_auth_token
    if not token:
        return False
    payload = url + "".join(k + params[k] for k in sorted(params))
    digest = hmac.new(token.encode(), payload.encode(), hashlib.sha1).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), signature)
