# /var/www/html/livekit/services/billing_service.py
import json
import logging
from decimal import Decimal
from typing import Dict, Optional
from fastapi import HTTPException
import redis_manager  # Your Redis manager (if exists)
from api.billing_routes import (
    check_wallet_balance,
    create_wallet_transaction,
    get_pricing_response
)

logger = logging.getLogger(__name__)

class VoicebotBillingService:
    """Voicebot billing service using CPASS (SAME pattern as chatbot)"""
    
    def __init__(self, redis_client):
        self.redis_client = redis_client
        from config.settings import get_config
        self.voicebot_module_id = get_config().get("cpass", {}).get("voicebot", {}).get("module_id", 29)
        
    async def check_balance(self, auth_token: str) -> Dict:
        """Check if user has sufficient balance"""
        return await check_wallet_balance(auth_token)
    
    async def get_pricing(self, tenant_id: str) -> Dict:
        """Get voicebot pricing from Redis or CPASS"""
        redis_key = f"voicebot_pricing:{tenant_id}"
        
        # Check Redis first
        cached = self.redis_client.get(redis_key)
        if cached:
            logger.info(f"Voicebot pricing cache hit for tenant: {tenant_id}")
            return json.loads(cached)
        
        # Fetch from CPASS
        logger.info(f"Fetching voicebot pricing from CPASS for tenant: {tenant_id}")
        pricing_data = await get_pricing_response(tenant_id)
        
        # Store in Redis
        self.redis_client.set(redis_key, json.dumps(pricing_data))
        logger.info(f"Voicebot pricing cached in Redis for tenant: {tenant_id}")
        
        return pricing_data
    
    async def track_call_cost(self, call_id: str, cost: float):
        """Track call cost in Redis (SAME as chatbot's chat_cost)"""
        cost_key = f"voicebot_cost:{call_id}"
        current = float(self.redis_client.get(cost_key) or 0.0)
        new_cost = current + cost
        self.redis_client.set(cost_key, str(new_cost))
        logger.info(f"Voicebot cost updated - Call: {call_id}, New: {new_cost}")
        return new_cost
    
    async def get_call_cost(self, call_id: str) -> float:
        """Get total cost from Redis"""
        cost_key = f"voicebot_cost:{call_id}"
        return float(self.redis_client.get(cost_key) or 0.0)
    
    async def deduct_call_cost(self, call_id: str, auth_token: str) -> float:
        """Deduct call cost from wallet and clear Redis (SAME as chatbot)"""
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
            logger.info(f"Voicebot cost deducted: {total_cost}, Redis cleared for: {call_id}")
        
        return total_cost
