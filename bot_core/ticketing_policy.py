"""When to call the Deepija HelpDesk ticketing / customer-identification API.

This server is multi-tenant. The ticketing API must run only for inbound routes
explicitly tied to a Deepija client — not for every call or every panel bot.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

# Trunk `client_id` values allowed to use the Deepija HelpDesk API.
DEEPija_TICKETING_CLIENT_IDS = frozenset(
    {
        "deepija",
        "deepijatelecom",
        "deepija-telecom",
        "convox",
        "vindhya",
    }
)


def is_deepija_ticketing_client(client_id: Optional[str]) -> bool:
    return (client_id or "").strip().lower() in DEEPija_TICKETING_CLIENT_IDS


def route_requires_ticketing_api(
    route: Optional[Dict[str, Any]],
    bot_id: Optional[str] = None,
) -> bool:
    """Return True only when this DID/route should use the Deepija ticketing API.

    Rules:
    - Panel bot assigned on the route (``bot_id``) → never use ticketing API.
    - Route ``client_id`` must be a Deepija ticketing tenant.
    - Optional route flag ``enable_ticketing_api`` / ``ticketing_api_enabled`` can
      force-disable even for Deepija clients.
    """
    if bot_id:
        return False
    if not route:
        return False

    client_id = route.get("client_id") or route.get("clientId")
    if not is_deepija_ticketing_client(str(client_id) if client_id else None):
        return False

    for key in ("enable_ticketing_api", "ticketing_api_enabled", "ticketing_enabled"):
        if key in route:
            return _as_bool(route.get(key), default=True)

    return True


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}
