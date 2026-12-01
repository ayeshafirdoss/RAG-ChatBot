"""Per-session chatbot token cost. Prices are USD per 1 million tokens."""
from __future__ import annotations

import json
from typing import Any, Dict

# Groq public list prices. Unknown models are recorded without a charge.
MODEL_USD_PER_MILLION = {
    "openai/gpt-oss-20b": {"input": 0.075, "output": 0.30},
    "openai/gpt-oss-120b": {"input": 0.15, "output": 0.60},
}


def build_session_billing(session: Dict[str, Any]) -> Dict[str, Any]:
    metrics = session.get("aggregate_metrics") or {}
    prompt_tokens = _as_int(metrics.get("prompt_tokens"))
    completion_tokens = _as_int(metrics.get("completion_tokens"))
    total_tokens = prompt_tokens + completion_tokens
    if total_tokens <= 0:
        total_tokens = _as_int(session.get("total_tokens"))

    model = str(session.get("llm_model") or metrics.get("model") or "").strip()
    rates = MODEL_USD_PER_MILLION.get(model)
    input_cost = 0.0
    output_cost = 0.0
    priced = bool(rates) and (prompt_tokens or completion_tokens)
    if rates and priced:
        input_cost = (prompt_tokens / 1_000_000) * float(rates["input"])
        output_cost = (completion_tokens / 1_000_000) * float(rates["output"])

    return {
        "model": model,
        "currency": "USD",
        "priced": priced,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "input_usd_per_million": float(rates["input"]) if rates else None,
        "output_usd_per_million": float(rates["output"]) if rates else None,
        "input_cost_usd": round(input_cost, 8),
        "output_cost_usd": round(output_cost, 8),
        "total_cost_usd": round(input_cost + output_cost, 8),
        "channel": "website" if str(session.get("embed_key") or "").strip() else "portal",
    }


def attach_session_billing(session: Dict[str, Any]) -> Dict[str, Any]:
    billing = build_session_billing(session)
    metrics = dict(session.get("aggregate_metrics") or {})
    metrics["billing"] = billing
    metrics["prompt_tokens"] = billing["prompt_tokens"]
    metrics["completion_tokens"] = billing["completion_tokens"]
    session["aggregate_metrics"] = metrics
    session["billing"] = billing
    if billing["model"]:
        session["llm_model"] = billing["model"]
    return billing


def _as_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def ai_query_rate_from_pricing(payload: Any) -> float | None:
    """Read CPASS Redis pricing:{tenant_id} and return the AI query final_price."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return None
    if not isinstance(payload, dict):
        return None
    data = payload.get("pricing_response") or payload
    if isinstance(data, dict) and isinstance(data.get("data"), dict):
        data = data["data"]
    rows = data.get("pricing") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return None

    matches: list[tuple[str, float]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        country = str(row.get("country_code") or "").upper()
        services = row.get("services") or []
        if not isinstance(services, list):
            continue
        for service in services:
            if not isinstance(service, dict):
                continue
            name = str(service.get("service_type") or "").strip().lower()
            type_id = service.get("service_type_id")
            if name != "ai query" and type_id != 44:
                continue
            try:
                price = float(service.get("final_price"))
            except (TypeError, ValueError):
                continue
            matches.append((country, price))
    if not matches:
        return None
    for country, price in matches:
        if country == "IN":
            return price
    return matches[0][1]


def apply_ai_query_price(session: Dict[str, Any], cached_pricing: Any) -> Dict[str, Any]:
    """query hits are already counted on the session. Price is hits times the cached AI query rate."""
    count = _as_int(session.get("query_count"))
    if count <= 0:
        count = len(session.get("turns") or [])
    rate = ai_query_rate_from_pricing(cached_pricing)
    amount = round(count * rate, 4) if rate is not None else None
    session["query_count"] = count
    session["query_rate"] = rate
    session["query_amount"] = amount
    metrics = dict(session.get("aggregate_metrics") or {})
    metrics["query_count"] = count
    metrics["query_rate"] = rate
    metrics["query_amount"] = amount
    session["aggregate_metrics"] = metrics
    return {
        "query_count": count,
        "rate": rate,
        "amount": amount,
    }
