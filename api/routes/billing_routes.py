# /var/www/html/livekit/api/routes/billing_routes.py
import jwt
import logging
from decimal import Decimal
from fastapi import APIRouter, HTTPException, Header, Query
import requests
from typing import Dict
from utils.config import load_config
from services.secure_wallet_service import SecureWalletService
router = APIRouter(tags=["Billing"])
logger = logging.getLogger(__name__)
secure_wallet = SecureWalletService()

# Load config from config.yaml
config = load_config()
cpass_config = config.get('cpass', {})
voicebot_config = cpass_config.get('voicebot', {})

# CPASS Configuration from config.yaml
CPASS_BASE_URL = cpass_config.get('base_url', 'https://cpaas.deepijatel.in/api/v2')
CPASS_WALLET_BALANCE_URL = f"{CPASS_BASE_URL}/billing/wallet_balance"
CPASS_WALLET_TRANSACTION_URL = f"{CPASS_BASE_URL}/billing/wallet_transaction"
CPASS_PRICING_RESPONSE_URL = f"{CPASS_BASE_URL}/billing/pricing-response"

# Voicebot module ID from config.yaml
VOICEBOT_MODULE_ID = voicebot_config.get('module_id', 29)
MIN_WALLET_BALANCE = voicebot_config.get('min_balance', 10)

@router.get("/voicebot/wallet-balance")
async def get_wallet_balance(
    authorization: str = Header(...),
) -> Dict:
    """Get wallet balance using secure encrypted payload"""
    try:
        # 1. Extract token from header
        auth_value = (authorization or "").strip()
        if not auth_value:
            raise HTTPException(status_code=401, detail="Missing authorization header")
        
        if auth_value.lower().startswith("bearer "):
            access_token = auth_value.split(" ", 1)[1].strip()
        else:
            access_token = auth_value
        
        if not access_token:
            raise HTTPException(status_code=401, detail="Invalid authorization token")
        
        # 2. 🔑 Decode JWT token to get tenant_id
        try:
            # Decode without verification to get payload
            # (The token is already verified by CPASS)
            decoded = jwt.decode(access_token, options={"verify_signature": False})
            tenant_id = decoded.get("tenant_id")
            
            if not tenant_id:
                raise HTTPException(status_code=400, detail="tenant_id not found in token")
            
            logger.info(f"✅ Extracted tenant_id from token: {tenant_id}")
            
        except Exception as e:
            logger.error(f"Failed to decode token: {e}")
            raise HTTPException(status_code=401, detail="Invalid token format")
        
        # 3. 🔐 Get balance using secure wallet service
        balance_data = await secure_wallet.get_wallet_balance(tenant_id)
        
        return balance_data
        
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Unexpected wallet balance error: {exc}")
        raise HTTPException(status_code=500, detail=f"Unexpected error: {str(exc)}")
@router.get("/voicebot/wallet-balance/check")
async def check_wallet_balance(
    authorization: str = Header(...),
) -> Dict:
    """Check if wallet balance is sufficient"""
    try:
        wallet_data = await get_wallet_balance(authorization)
        current_balance = Decimal(str(wallet_data.get("balance", "0")))
        is_sufficient = current_balance >= MIN_WALLET_BALANCE
        
        return {
            "is_balance_sufficient": is_sufficient,
            "current_balance": str(current_balance),
            "minimum_amount": str(MIN_WALLET_BALANCE),
            "currency": wallet_data.get("currency"),
            "tenant_id": wallet_data.get("tenant_id")
        }
        
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Unexpected wallet balance check error: {exc}")
        raise HTTPException(status_code=500, detail=f"Unexpected error: {str(exc)}")

@router.post("/voicebot/wallet-transaction")
async def create_wallet_transaction(
    amount: Decimal = Query(..., gt=0, description="Transaction amount"),
    authorization: str = Header(...),
) -> Dict:
    """Deduct money from wallet using secure encrypted payload"""
    try:
        # 1. Extract token
        auth_value = (authorization or "").strip()
        if not auth_value:
            raise HTTPException(status_code=401, detail="Missing authorization header")
        
        if auth_value.lower().startswith("bearer "):
            access_token = auth_value.split(" ", 1)[1].strip()
        else:
            access_token = auth_value
        
        if not access_token:
            raise HTTPException(status_code=401, detail="Invalid authorization token")
        
        # 2. 🔑 Decode JWT to get tenant_id
        try:
            decoded = jwt.decode(access_token, options={"verify_signature": False})
            tenant_id = decoded.get("tenant_id")
            
            if not tenant_id:
                raise HTTPException(status_code=400, detail="tenant_id not found in token")
            
            logger.info(f"✅ Extracted tenant_id from token: {tenant_id}")
            
        except Exception as e:
            logger.error(f"Failed to decode token: {e}")
            raise HTTPException(status_code=401, detail="Invalid token format")
        
        # 3. Build secure transaction payload
        payload = {
            "amount": float(amount),
            "module_id": VOICEBOT_MODULE_ID,
            "service_type_id": voicebot_config.get('service_type_id', 1),
            "txn_type": "debit",
            "tenant_id": tenant_id,
            "reference_id": ""
        }
        
        # 4. 🔐 Call secure wallet transaction API
        txn_response = requests.post(
            CPASS_WALLET_TRANSACTION_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=20
        )
        
        if txn_response.status_code != 200:
            raise HTTPException(
                status_code=txn_response.status_code,
                detail=f"Wallet transaction failed: {txn_response.text}"
            )
        
        return txn_response.json()
        
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Unexpected wallet transaction error: {exc}")
        raise HTTPException(status_code=500, detail=f"Unexpected error: {str(exc)}")
@router.post("/voicebot/pricing-response")
async def get_pricing_response(
    authorization: str = Header(...),
) -> Dict:
    """Get pricing for voicebot module"""
    try:
        auth_value = (authorization or "").strip()
        if not auth_value:
            raise HTTPException(status_code=401, detail="Missing authorization header")

        if auth_value.lower().startswith("bearer "):
            access_token = auth_value.split(" ", 1)[1].strip()
        else:
            access_token = auth_value

        if not access_token:
            raise HTTPException(status_code=401, detail="Invalid authorization token")

        try:
            decoded = jwt.decode(access_token, options={"verify_signature": False})
            tenant_id = decoded.get("tenant_id")
            if not tenant_id:
                raise HTTPException(status_code=400, detail="tenant_id not found in token")
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Failed to decode token: {e}")
            raise HTTPException(status_code=401, detail="Invalid token format")

        response = requests.post(
            CPASS_PRICING_RESPONSE_URL,
            headers={"Content-Type": "application/json"},
            json={
                "tenant_id": tenant_id,
                "module_id": str(VOICEBOT_MODULE_ID)
            },
            timeout=20
        )
        
        if response.status_code != 200:
            raise HTTPException(
                status_code=response.status_code,
                detail=response.text
            )
        
        return response.json()
        
    except HTTPException:
        raise
    except requests.RequestException as exc:
        logger.error(f"CPASS API request failed: {exc}")
        raise HTTPException(status_code=502, detail=f"CPASS API request failed: {str(exc)}")
    except Exception as exc:
        logger.error(f"Unexpected pricing-response error: {exc}")
        raise HTTPException(status_code=500, detail=f"Unexpected error: {str(exc)}")

