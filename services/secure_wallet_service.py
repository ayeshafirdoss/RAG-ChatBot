# /var/www/html/livekit/services/secure_wallet_service.py
import json
import base64
import time
import logging
import requests
from pathlib import Path
from typing import Dict
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import padding
from fastapi import HTTPException
from utils.config import load_config

logger = logging.getLogger(__name__)

DEFAULT_CPASS_BASE_URL = "https://cpaas.deepijatel.in/api/v2"


class SecureWalletService:
    """Secure wallet service with PEM encryption"""
    
    def __init__(self):
        config = load_config()
        cpass_base = config.get("cpass", {}).get("base_url", DEFAULT_CPASS_BASE_URL).rstrip("/")
        self.base_url = f"{cpass_base}/billing"
        self.public_key = self._load_public_key()
        logger.info(f"✅ SecureWalletService initialized (base_url={self.base_url})")
    
    def _load_public_key(self):
        """Load CPASS public key from PEM file"""
        try:
            # Get the keys directory
            base_dir = Path(__file__).resolve().parent.parent
            key_path = base_dir / "keys" / "cpass_b2b_public.pem"
            
            logger.info(f"🔑 Loading public key from: {key_path}")
            
            with open(key_path, "rb") as f:
                public_key = serialization.load_pem_public_key(f.read())
            
            logger.info("✅ Public key loaded successfully")
            return public_key
            
        except FileNotFoundError:
            logger.error("❌ PEM key file not found")
            raise ValueError("PUBLIC_KEY_FILE_NOT_FOUND")
        except Exception as e:
            logger.error(f"❌ Failed to load public key: {e}")
            raise ValueError("PUBLIC_KEY_LOAD_FAILED")
    
    def _encrypt_tenant_id(self, tenant_id: str) -> str:
        """Encrypt tenant_id using CPASS public key"""
        try:
            # Build payload with timestamp
            payload = {
                "tenant_id": tenant_id,
                "iat": int(time.time())
            }
            
            # Encrypt using RSA-OAEP
            encrypted = self.public_key.encrypt(
                json.dumps(payload).encode(),
                padding.OAEP(
                    mgf=padding.MGF1(algorithm=hashes.SHA256()),
                    algorithm=hashes.SHA256(),
                    label=None
                )
            )
            
            # Encode as URL-safe base64
            token = base64.urlsafe_b64encode(encrypted).decode()
            logger.debug("✅ Tenant ID encrypted successfully")
            return token
            
        except Exception as e:
            logger.error(f"❌ Encryption failed: {e}")
            raise ValueError("ENCRYPTION_FAILED")
    
    async def get_wallet_balance(self, tenant_id: str) -> Dict:
        """Get wallet balance using secure encrypted payload"""
        try:
            # 1. Encrypt tenant_id
            encrypted_token = self._encrypt_tenant_id(tenant_id)
            
            # 2. Call CPASS secure API
            response = requests.post(
                f"{self.base_url}/secure_wallet_balance",
                json={"token": encrypted_token},
                timeout=20
            )
            
            if response.status_code != 200:
                raise HTTPException(
                    status_code=response.status_code,
                    detail=f"Wallet balance request failed: {response.text}"
                )
            
            return response.json()
            
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"❌ Error getting wallet balance: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to get balance: {str(e)}")
