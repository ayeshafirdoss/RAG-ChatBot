"""
Campaign Manager Service
Manages campaign lifecycle (start/stop) and syncs state between DB and Redis
"""

import logging
from typing import Optional, Dict, Any
from repositories.campaign_repository import CampaignRepository
from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)


class CampaignManager:
    """Manages campaign lifecycle and Redis state"""
    
    def __init__(self):
        self.campaign_repo = CampaignRepository()
        self.redis_service = get_redis_service()
    
    async def start_campaign(self, campaign_id: int) -> Dict[str, Any]:
        """
        Start a campaign:
        1. Update DB: is_running = TRUE, status = 'active'
        2. Add to Redis active_campaigns set
        3. Return campaign details
        
        Args:
            campaign_id: Campaign ID to start
            
        Returns:
            Dict with success status and campaign info
        """
        try:
            # Update database
            success = await self.campaign_repo.set_campaign_running(campaign_id, True)
            if not success:
                return {
                    "success": False,
                    "error": "Failed to update campaign in database"
                }
            
            # Add to Redis active campaigns set
            redis_success = self.redis_service.add_active_campaign(campaign_id)
            if not redis_success:
                logger.warning(f"Failed to add campaign {campaign_id} to Redis, but DB updated")
            
            # Get campaign details
            campaign = await self.campaign_repo.get_campaign(campaign_id)
            
            logger.info(f"Campaign {campaign_id} started successfully")
            return {
                "success": True,
                "campaign_id": campaign_id,
                "campaign": campaign
            }
            
        except Exception as e:
            logger.error(f"Error starting campaign {campaign_id}: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }
    
    async def stop_campaign(self, campaign_id: int) -> Dict[str, Any]:
        """
        Stop a campaign:
        1. Update DB: is_running = FALSE
        2. Remove from Redis active_campaigns set
        3. Clear Redis queue (optional - or let it drain)
        
        Args:
            campaign_id: Campaign ID to stop
            
        Returns:
            Dict with success status
        """
        try:
            # Update database
            success = await self.campaign_repo.set_campaign_running(campaign_id, False)
            if not success:
                return {
                    "success": False,
                    "error": "Failed to update campaign in database"
                }
            
            # Remove from Redis active campaigns set
            redis_success = self.redis_service.remove_active_campaign(campaign_id)
            if not redis_success:
                logger.warning(f"Failed to remove campaign {campaign_id} from Redis, but DB updated")
            
            # Optionally clear queue (or let it drain naturally)
            # queue_key = self.redis_service.get_queue_key(campaign_id)
            # self.redis_service.clear_queue(queue_key)
            
            logger.info(f"Campaign {campaign_id} stopped successfully")
            return {
                "success": True,
                "campaign_id": campaign_id
            }
            
        except Exception as e:
            logger.error(f"Error stopping campaign {campaign_id}: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }
    
    async def sync_from_db(self) -> int:
        """
        Sync active campaigns from database to Redis
        Called on startup to restore state
        
        Returns:
            Number of campaigns synced
        """
        try:
            # Get all running campaigns from DB
            running_campaigns = await self.campaign_repo.get_running_campaigns()
            
            # Clear Redis set and rebuild
            active_in_redis = self.redis_service.get_active_campaigns()
            for cid in active_in_redis:
                self.redis_service.remove_active_campaign(cid)
            
            # Add running campaigns to Redis
            synced_count = 0
            for campaign in running_campaigns:
                campaign_id = campaign.get('campaign_id')
                if campaign_id:
                    self.redis_service.add_active_campaign(campaign_id)
                    synced_count += 1
            
            logger.info(f"Synced {synced_count} active campaigns from DB to Redis")
            return synced_count
            
        except Exception as e:
            logger.error(f"Error syncing campaigns from DB: {e}", exc_info=True)
            return 0
    
    async def is_campaign_active(self, campaign_id: int) -> bool:
        """Check if campaign is active (in Redis set)"""
        return self.redis_service.is_campaign_active(campaign_id)
    
    async def get_active_campaigns(self) -> list[int]:
        """Get list of active campaign IDs"""
        return self.redis_service.get_active_campaigns()
