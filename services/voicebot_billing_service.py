# /var/www/html/livekit/services/voicebot_billing_service.py
import json
import logging
from decimal import Decimal
from typing import Dict, Optional
from api.routes.billing_routes import (
    check_wallet_balance,
    create_wallet_transaction,
)

logger = logging.getLogger(__name__)


class VoicebotBillingService:
    """Voicebot billing service using CPASS with Redis caching"""
    
    def __init__(self, redis_client):
        self.redis_client = redis_client
    
    async def check_balance(self, auth_token: str) -> Dict:
        """Check if user has sufficient balance"""
        return await check_wallet_balance(auth_token)
    
    async def get_pricing(self, tenant_id: str) -> Dict:
        """Get voicebot pricing from Redis or CPASS"""
        redis_key = f"voicebot_pricing:{tenant_id}"
        
        # Check Redis first
        cached = self.redis_client.get(redis_key)
        if cached:
            logger.info(f"✅ Pricing cache hit for tenant: {tenant_id}")
            return json.loads(cached)
        
        # Fetch from CPASS pricing-response and cache rate
        logger.info(f"🔄 Fetching pricing from CPASS for tenant: {tenant_id}")
        from services.voicebot_pricing import fetch_pricing_from_cpass, cache_voicebot_rate, extract_rate_from_pricing

        pricing_data = fetch_pricing_from_cpass(tenant_id)
        if not pricing_data:
            raise ValueError(f"Failed to fetch pricing for tenant {tenant_id}")

        rate = extract_rate_from_pricing(pricing_data)
        if rate is not None:
            cache_voicebot_rate(tenant_id, rate, pricing_data)
        else:
            self.redis_client.set(redis_key, json.dumps(pricing_data))

        logger.info(f"✅ Pricing cached for tenant: {tenant_id}")
        return pricing_data
    
    async def track_call_cost(self, call_id: str, cost: float) -> float:
        """Track call cost in Redis (similar to chatbot's chat_cost)"""
        cost_key = f"voicebot_cost:{call_id}"
        current = float(self.redis_client.get(cost_key) or 0.0)
        new_cost = current + cost
        self.redis_client.set(cost_key, str(new_cost))
        logger.info(f"📊 Call {call_id} cost updated: {new_cost}")
        return new_cost
    
    async def get_call_cost(self, call_id: str) -> float:
        """Get total cost from Redis"""
        cost_key = f"voicebot_cost:{call_id}"
        return float(self.redis_client.get(cost_key) or 0.0)
    
    async def deduct_call_cost(self, call_id: str, auth_token: str) -> float:
        """Deduct call cost from wallet and clear Redis"""
        cost_key = f"voicebot_cost:{call_id}"
        total_cost = float(self.redis_client.get(cost_key) or 0.0)
        
        if total_cost > 0:
            # Deduct from CPASS wallet
            await create_wallet_transaction(
                amount=Decimal(str(total_cost)),
                authorization=auth_token
            )
            
            # Clear Redis
            self.redis_client.delete(cost_key)
            logger.info(f"💰 Deducted {total_cost} for call {call_id}")
        
        return total_cost
    
    def clear_pricing_cache(self, tenant_id: str) -> None:
        """Clear pricing cache for a tenant"""
        redis_key = f"voicebot_pricing:{tenant_id}"
        self.redis_client.delete(redis_key)
        logger.info(f"🗑️ Pricing cache cleared for tenant: {tenant_id}")
