"""
Redis Service for Queue Operations and Token Bucket
Handles Redis connections, queue operations, and CPS rate limiting
"""

import json
import logging
import time
import urllib.parse
from typing import Optional, Dict, Any, List

import redis
from redis.connection import ConnectionPool

from utils.config import get_redis_config

logger = logging.getLogger(__name__)


class RedisService:
    """Redis service for queue operations and token bucket rate limiting"""
    
    def __init__(
        self,
        host: str = "localhost",
        port: int = 6379,
        db: int = 0,
        username: Optional[str] = None,
        password: Optional[str] = None,
    ):
        """Initialize Redis connection pool"""
        self.host = host
        self.port = port
        self.db = db
        self.username = username
        self.password = password
        self.pool = ConnectionPool(
            host=host,
            port=port,
            db=db,
            username=username,
            password=password,
            decode_responses=True,
            max_connections=50,
            retry_on_timeout=True,
            socket_connect_timeout=5,
            socket_timeout=5
        )
        self._client = None
        logger.info(f"Redis service initialized: {host}:{port}/{db}")
    
    @property
    def client(self) -> redis.Redis:
        """
        Get Redis client (lazy initialization with retry)
        Production-ready: Handles connection failures gracefully
        """
        if self._client is None:
            self._client = redis.Redis(connection_pool=self.pool)
        
        # Health check with retry
        max_retries = 3
        for attempt in range(max_retries):
            try:
                self._client.ping()
                return self._client
            except (redis.ConnectionError, redis.TimeoutError) as e:
                if attempt < max_retries - 1:
                    import time
                    wait_time = 0.5 * (2 ** attempt)  # Exponential backoff
                    logger.warning(f"Redis ping failed (attempt {attempt + 1}/{max_retries}), retrying in {wait_time}s...")
                    time.sleep(wait_time)
                    # Try to reconnect
                    try:
                        self._client.close()
                    except:
                        pass
                    self._client = redis.Redis(connection_pool=self.pool)
                else:
                    logger.error(f"Failed to connect to Redis after {max_retries} attempts: {e}")
                    raise
        
        return self._client
    
    # ==================== Queue Operations ====================
    
    def push_to_queue(self, queue_key: str, data: Dict[str, Any]) -> bool:
        """
        Push data to Redis queue (LPUSH) with retry
        Production-ready: Handles connection failures
        """
        max_retries = 3
        for attempt in range(max_retries):
            try:
                serialized = json.dumps(data)
                self.client.lpush(queue_key, serialized)
                return True
            except (redis.ConnectionError, redis.TimeoutError) as e:
                if attempt < max_retries - 1:
                    logger.warning(f"Redis push failed (attempt {attempt + 1}/{max_retries}), retrying...")
                    import time
                    time.sleep(0.1 * (attempt + 1))
                    # Reset client to force reconnection
                    self._client = None
                else:
                    logger.error(f"Error pushing to queue {queue_key} after {max_retries} attempts: {e}")
                    return False
            except Exception as e:
                logger.error(f"Error pushing to queue {queue_key}: {e}")
                return False
        return False
    
    def push_batch_to_queue(self, queue_key: str, data_list: List[Dict[str, Any]]) -> int:
        """
        Push multiple items to queue in batch.

        Returns:
            int: number of items pushed (len(data_list)) on success, 0 on failure.
        """
        try:
            if not data_list:
                return 0
            serialized_list = [json.dumps(data) for data in data_list]
            # LPUSH returns the new length, not the count pushed. We want pushed count.
            self.client.lpush(queue_key, *serialized_list)
            return len(data_list)
        except Exception as e:
            logger.error(f"Error batch pushing to queue {queue_key}: {e}")
            return 0
    
    def pop_from_queue(self, queue_key: str, timeout: int = 0) -> Optional[Dict[str, Any]]:
        """
        Pop data from Redis queue (RPOP - non-blocking) with retry
        Production-ready: Handles connection failures gracefully
        """
        max_retries = 2  # Fewer retries for pop (non-critical path)
        for attempt in range(max_retries):
            try:
                serialized = self.client.rpop(queue_key)
                if serialized:
                    return json.loads(serialized)
                return None
            except (redis.ConnectionError, redis.TimeoutError) as e:
                if attempt < max_retries - 1:
                    logger.warning(f"Redis pop failed (attempt {attempt + 1}/{max_retries}), retrying...")
                    import time
                    time.sleep(0.1)
                    self._client = None  # Force reconnection
                else:
                    logger.error(f"Error popping from queue {queue_key} after {max_retries} attempts: {e}")
                    return None
            except Exception as e:
                logger.error(f"Error popping from queue {queue_key}: {e}")
                return None
        return None
    
    def pop_from_queue_blocking(self, queue_key: str, timeout: int = 1) -> Optional[Dict[str, Any]]:
        """Pop data from Redis queue (BRPOP with timeout) - blocking version"""
        try:
            result = self.client.brpop(queue_key, timeout=timeout)
            if result:
                _, serialized = result
                return json.loads(serialized)
            return None
        except redis.TimeoutError:
            return None
        except Exception as e:
            logger.error(f"Error popping from queue {queue_key}: {e}")
            return None

    def brpoplpush_raw(self, source_key: str, dest_key: str, timeout: int = 1) -> Optional[str]:
        """
        Atomically pop from the right of source list and push to the left of dest list.
        Returns the raw serialized payload (string) so callers can ACK via LREM.
        """
        try:
            return self.client.brpoplpush(source_key, dest_key, timeout=timeout)
        except redis.TimeoutError:
            return None
        except Exception as e:
            logger.error(f"Error BRPOPLPUSH {source_key} -> {dest_key}: {e}")
            return None

    def rpoplpush_raw(self, source_key: str, dest_key: str) -> Optional[str]:
        """Non-blocking RPOPLPUSH. Returns raw serialized payload or None."""
        try:
            return self.client.rpoplpush(source_key, dest_key)
        except Exception as e:
            logger.error(f"Error RPOPLPUSH {source_key} -> {dest_key}: {e}")
            return None

    def lrem(self, list_key: str, value: str, count: int = 1) -> int:
        """Remove occurrences of value from a list. Returns number removed."""
        try:
            return int(self.client.lrem(list_key, count, value) or 0)
        except Exception as e:
            logger.error(f"Error LREM on {list_key}: {e}")
            return 0

    def rpush_raw(self, list_key: str, value: str) -> bool:
        """Append a raw (already-serialized) string to the right of a list."""
        try:
            self.client.rpush(list_key, value)
            return True
        except Exception as e:
            logger.error(f"Error RPUSH on {list_key}: {e}")
            return False

    def lpush_raw(self, list_key: str, value: str) -> bool:
        """Prepend a raw (already-serialized) string to the left of a list."""
        try:
            self.client.lpush(list_key, value)
            return True
        except Exception as e:
            logger.error(f"Error LPUSH on {list_key}: {e}")
            return False

    def get_processing_queue_key(self, campaign_id) -> str:
        """Get Redis processing queue key for campaign (handles None/null)."""
        if campaign_id is None or campaign_id == "null":
            return "campaign:null:processing"
        return f"campaign:{campaign_id}:processing"

    def get_retry_queue_key(self, campaign_id) -> str:
        """High-priority retry queue for DID Management campaigns."""
        if campaign_id is None or campaign_id == "null":
            return "campaign:null:retry_queue"
        return f"campaign:{campaign_id}:retry_queue"

    def get_retry_processing_queue_key(self, campaign_id) -> str:
        """Processing list for DID Management retry dials."""
        if campaign_id is None or campaign_id == "null":
            return "campaign:null:retry_processing"
        return f"campaign:{campaign_id}:retry_processing"

    def get_dead_letter_queue_key(self, campaign_id) -> str:
        """Get Redis dead-letter queue key for campaign (handles None/null)."""
        if campaign_id is None or campaign_id == "null":
            return "campaign:null:dlq"
        return f"campaign:{campaign_id}:dlq"
    
    def get_queue_length(self, queue_key: str) -> int:
        """
        Get current queue length with retry
        Production-ready: Returns 0 on failure (safe default)
        """
        try:
            return self.client.llen(queue_key)
        except (redis.ConnectionError, redis.TimeoutError) as e:
            logger.warning(f"Redis connection error getting queue length for {queue_key}: {e}")
            self._client = None  # Force reconnection on next access
            return 0  # Safe default - won't trigger unnecessary reloads
        except Exception as e:
            logger.error(f"Error getting queue length for {queue_key}: {e}")
            return 0
    
    def clear_queue(self, queue_key: str) -> bool:
        """Clear all items from queue"""
        try:
            self.client.delete(queue_key)
            return True
        except Exception as e:
            logger.error(f"Error clearing queue {queue_key}: {e}")
            return False

    def purge_list_items_from_queue(self, queue_key: str, list_id: int) -> int:
        """
        Remove queued items whose JSON payload contains matching list_id.
        Returns number of removed items.
        """
        try:
            list_id = int(list_id)
        except Exception:
            return 0
        try:
            items = self.client.lrange(queue_key, 0, -1) or []
            if not items:
                return 0
            keep: list[str] = []
            removed = 0
            for raw in items:
                try:
                    obj = json.loads(raw)
                    if obj.get("list_id") is not None and int(obj.get("list_id")) == list_id:
                        removed += 1
                        continue
                except Exception:
                    # Non-JSON or unexpected payloads are kept.
                    pass
                keep.append(raw)

            if removed <= 0:
                return 0

            pipe = self.client.pipeline()
            pipe.delete(queue_key)
            if keep:
                pipe.rpush(queue_key, *keep)
            pipe.execute()
            return removed
        except Exception as e:
            logger.error("Error purging list_id=%s from queue %s: %s", list_id, queue_key, e)
            return 0

    def purge_list_from_campaign_queues(self, campaign_id, list_id: int) -> Dict[str, int]:
        """
        Purge queued + processing items for a list from campaign Redis lists.
        """
        try:
            keys = {
                "queue": self.get_queue_key(campaign_id),
                "processing": self.get_processing_queue_key(campaign_id),
                "retry_queue": self.get_retry_queue_key(campaign_id),
                "retry_processing": self.get_retry_processing_queue_key(campaign_id),
            }
            removed_by_key: Dict[str, int] = {}
            for name, key in keys.items():
                removed_by_key[name] = self.purge_list_items_from_queue(key, int(list_id))
            removed_by_key["total_removed"] = sum(v for k, v in removed_by_key.items() if k != "total_removed")
            return removed_by_key
        except Exception:
            return {"total_removed": 0}

    
    # ==================== Campaign Management ====================
    
    def add_active_campaign(self, campaign_id: int) -> bool:
        """Add campaign to active campaigns set"""
        try:
            self.client.sadd("active_campaigns", str(campaign_id))
            return True
        except Exception as e:
            logger.error(f"Error adding active campaign {campaign_id}: {e}")
            return False
    
    def remove_active_campaign(self, campaign_id: int) -> bool:
        """Remove campaign from active campaigns set"""
        try:
            self.client.srem("active_campaigns", str(campaign_id))
            return True
        except Exception as e:
            logger.error(f"Error removing active campaign {campaign_id}: {e}")
            return False
    
    def get_active_campaigns(self) -> List[int]:
        """Get all active campaign IDs"""
        try:
            members = self.client.smembers("active_campaigns")
            return [int(cid) for cid in members if cid.isdigit()]
        except Exception as e:
            logger.error(f"Error getting active campaigns: {e}")
            return []
    
    def is_campaign_active(self, campaign_id: int) -> bool:
        """Check if campaign is active"""
        try:
            return self.client.sismember("active_campaigns", str(campaign_id))
        except Exception as e:
            logger.error(f"Error checking campaign {campaign_id} status: {e}")
            return False
    
    # ==================== Token Bucket for CPS Limiting ====================
    
    def acquire_cps_token(self, max_cps: int = 4, bucket_key: str = "cps_token_bucket") -> bool:
        """
        Acquire a token from the token bucket (CPS rate limiting)
        Uses Redis atomic operations for thread-safe token bucket
        Production-ready: Handles Redis failures gracefully
        
        Args:
            max_cps: Maximum calls per second
            bucket_key: Redis key for token bucket
            
        Returns:
            True if token acquired, False if rate limit exceeded or Redis error
        """
        max_retries = 2
        for attempt in range(max_retries):
            try:
                now = time.time()
                # Token bucket parameters
                capacity = max_cps  # Maximum tokens (burst capacity)
                refill_rate = max_cps  # Tokens per second
                
                # Lua script for atomic token bucket operation
                lua_script = """
                local bucket_key = KEYS[1]
                local now = tonumber(ARGV[1])
                local capacity = tonumber(ARGV[2])
                local refill_rate = tonumber(ARGV[3])
                
                -- Get current bucket state
                local bucket_data = redis.call('HMGET', bucket_key, 'tokens', 'last_refill')
                local tokens = tonumber(bucket_data[1]) or capacity
                local last_refill = tonumber(bucket_data[2]) or now
                
                -- Calculate time elapsed and refill tokens
                local elapsed = now - last_refill
                local tokens_to_add = elapsed * refill_rate
                tokens = math.min(capacity, tokens + tokens_to_add)
                
                -- Try to consume a token
                if tokens >= 1.0 then
                    tokens = tokens - 1.0
                    redis.call('HMSET', bucket_key, 'tokens', tokens, 'last_refill', now)
                    redis.call('EXPIRE', bucket_key, 2)  -- Auto-cleanup if unused
                    return 1
                else
                    -- Update last_refill even if no token available
                    redis.call('HMSET', bucket_key, 'tokens', tokens, 'last_refill', now)
                    redis.call('EXPIRE', bucket_key, 2)
                    return 0
                end
                """
                
                script = self.client.register_script(lua_script)
                result = script(
                    keys=[bucket_key],
                    args=[now, capacity, refill_rate]
                )
                
                return bool(result)
            except (redis.ConnectionError, redis.TimeoutError) as e:
                if attempt < max_retries - 1:
                    logger.warning(f"Redis connection error acquiring token (attempt {attempt + 1}/{max_retries})")
                    time.sleep(0.1)
                    self._client = None  # Force reconnection
                else:
                    logger.error(f"Error acquiring CPS token after {max_retries} attempts: {e}")
                    return False  # Fail closed - don't allow calls if Redis is down
            except Exception as e:
                logger.error(f"Error acquiring CPS token: {e}")
                return False
        return False

    def try_acquire_cps_token(
        self, max_cps: int = 4, bucket_key: str = "cps_token_bucket"
    ) -> str:
        """
        Acquire a CPS token with explicit outcome for fail-closed callers.

        Returns:
            "acquired" | "rate_limited" | "redis_unavailable"
        """
        max_retries = 2
        for attempt in range(max_retries):
            try:
                now = time.time()
                capacity = max_cps
                refill_rate = max_cps
                lua_script = """
                local bucket_key = KEYS[1]
                local now = tonumber(ARGV[1])
                local capacity = tonumber(ARGV[2])
                local refill_rate = tonumber(ARGV[3])

                local bucket_data = redis.call('HMGET', bucket_key, 'tokens', 'last_refill')
                local tokens = tonumber(bucket_data[1]) or capacity
                local last_refill = tonumber(bucket_data[2]) or now

                local elapsed = now - last_refill
                local tokens_to_add = elapsed * refill_rate
                tokens = math.min(capacity, tokens + tokens_to_add)

                if tokens >= 1.0 then
                    tokens = tokens - 1.0
                    redis.call('HMSET', bucket_key, 'tokens', tokens, 'last_refill', now)
                    redis.call('EXPIRE', bucket_key, 2)
                    return 1
                else
                    redis.call('HMSET', bucket_key, 'tokens', tokens, 'last_refill', now)
                    redis.call('EXPIRE', bucket_key, 2)
                    return 0
                end
                """
                script = self.client.register_script(lua_script)
                result = script(keys=[bucket_key], args=[now, capacity, refill_rate])
                return "acquired" if result else "rate_limited"
            except (redis.ConnectionError, redis.TimeoutError) as e:
                if attempt < max_retries - 1:
                    logger.warning(
                        "Redis connection error acquiring token (attempt %s/%s)",
                        attempt + 1,
                        max_retries,
                    )
                    time.sleep(0.1)
                    self._client = None
                else:
                    logger.error(
                        "Error acquiring CPS token after %s attempts: %s",
                        max_retries,
                        e,
                    )
                    return "redis_unavailable"
            except Exception as e:
                logger.error("Error acquiring CPS token: %s", e)
                return "redis_unavailable"
        return "redis_unavailable"
    
    def get_token_bucket_status(self, bucket_key: str = "cps_token_bucket") -> Dict[str, Any]:
        """Get current token bucket status"""
        try:
            data = self.client.hgetall(bucket_key)
            if data:
                return {
                    "tokens": float(data.get("tokens", 0)),
                    "last_refill": float(data.get("last_refill", 0))
                }
            return {"tokens": 0, "last_refill": 0}
        except Exception as e:
            logger.error(f"Error getting token bucket status: {e}")
            return {"tokens": 0, "last_refill": 0}

    def _access_token_key(self, token: str) -> str:
        return f"auth:token:{token}"

    def set_access_token(self, token: str, payload: Dict[str, Any], ttl: int) -> None:
        """Persist access token metadata with TTL"""
        try:
            self.client.setex(self._access_token_key(token), ttl, json.dumps(payload))
        except Exception as e:
            logger.error("Error setting access token in Redis: %s", e)
            raise

    def get_access_token_payload(self, token: str) -> Optional[Dict[str, Any]]:
        """Read stored access token metadata"""
        try:
            raw = self.client.get(self._access_token_key(token))
            if not raw:
                return None
            return json.loads(raw)
        except Exception as e:
            logger.error("Error reading access token from Redis: %s", e)
            return None

    def delete_access_token(self, token: str) -> None:
        """Remove stored access token"""
        try:
            self.client.delete(self._access_token_key(token))
        except Exception as e:
            logger.error("Error deleting access token from Redis: %s", e)
    
    # ==================== Utility Methods ====================
    
    def ping(self) -> bool:
        """Test Redis connection"""
        try:
            return self.client.ping()
        except Exception as e:
            logger.error(f"Redis ping failed: {e}")
            return False
    
    def get_queue_key(self, campaign_id) -> str:
        """Get Redis queue key for campaign (handles None/null)"""
        if campaign_id is None or campaign_id == "null":
            return "campaign:null:queue"
        return f"campaign:{campaign_id}:queue"
    
    def close(self):
        """Close Redis connections"""
        try:
            if self._client:
                self._client.close()
            self.pool.disconnect()
            logger.info("Redis connections closed")
        except Exception as e:
            logger.error(f"Error closing Redis connections: {e}")

    # ==================== Live Calls Counter ====================

    def get_live_calls_counter_key(self) -> str:
        return "metrics:live_calls_count"

    def get_live_calls_count(self) -> Optional[int]:
        """
        Get live calls count from Redis.
        Returns None when key is missing or on error.
        """
        try:
            key = self.get_live_calls_counter_key()
            value = self.client.get(key)
            if value is None:
                return None
            return max(0, int(value))
        except Exception as e:
            logger.error(f"Error getting live calls count from Redis: {e}")
            return None

    def set_live_calls_count(self, count: int) -> bool:
        try:
            key = self.get_live_calls_counter_key()
            self.client.set(key, max(0, int(count)))
            return True
        except Exception as e:
            logger.error(f"Error setting live calls count in Redis: {e}")
            return False

    def increment_live_calls_count(self, delta: int = 1) -> Optional[int]:
        try:
            key = self.get_live_calls_counter_key()
            return int(self.client.incrby(key, int(delta)))
        except Exception as e:
            logger.error(f"Error incrementing live calls count in Redis: {e}")
            return None

    def decrement_live_calls_count(self, delta: int = 1) -> Optional[int]:
        """
        Decrement with floor at 0 to avoid negative counters.
        """
        try:
            key = self.get_live_calls_counter_key()
            with self.client.pipeline() as pipe:
                pipe.decrby(key, int(delta))
                pipe.get(key)
                result = pipe.execute()
            current = int(result[-1] or 0)
            if current < 0:
                self.client.set(key, 0)
                return 0
            return current
        except Exception as e:
            logger.error(f"Error decrementing live calls count in Redis: {e}")
            return None

    def cleanup_egress(self, room_name: str) -> bool:
        """
        Remove any temporary egress state stored per room.
        """
        if not room_name:
            return False
        key = f"egress:room:{room_name}"
        try:
            self.client.delete(key)
            logger.debug("Removed egress cache for room %s", room_name)
            return True
        except Exception as e:
            logger.error("Error deleting egress key %s: %s", key, e)
            return False

    # ==================== connect-by-name test-call limit ====================

    @staticmethod
    def normalize_phone_digits(phone_number: str) -> str:
        return "".join(ch for ch in str(phone_number or "") if ch.isdigit())

    def get_connect_by_name_test_call_key(self, phone_number: str, from_number: str) -> str:
        digits = self.normalize_phone_digits(phone_number)
        return f"connect_by_name:test_calls:{digits}:{from_number}"

    def reserve_connect_by_name_test_call(
        self,
        phone_number: str,
        from_number: str,
        max_calls: int = 5,
    ) -> tuple[bool, int]:
        """
        Atomically reserve one test-call slot for a phone number.

        Returns:
            (allowed, count_after_reserve)
            If not allowed, the reservation is rolled back and count is the
            current usage (already at/over the limit).
        """
        digits = self.normalize_phone_digits(phone_number)
        if not digits:
            return False, 0
        limit = max(1, int(max_calls))
        key = self.get_connect_by_name_test_call_key(digits, from_number)
        try:
            count = int(self.client.incr(key))
            ##shruthi start####
            if count == 1:
                self.client.expire(key, 24 * 60 * 60)  # 24 hours
            ###shruthi end####

            if count > limit:
                try:
                    self.client.decr(key)
                except Exception:
                    pass
                return False, limit
            return True, count
        except Exception as e:
            logger.error(
                "Error reserving connect-by-name test-call slot for %s: %s",
                digits,
                e,
            )
            # Fail open on Redis errors so dials are not blocked by infra
            return True, 0

    def release_connect_by_name_test_call(self, phone_number: str, from_number: str) -> None:
        """Release a previously reserved test-call slot (e.g. dial failed)."""
        digits = self.normalize_phone_digits(phone_number)
        if not digits:
            return
        key = self.get_connect_by_name_test_call_key(digits, from_number)
        try:
            with self.client.pipeline() as pipe:
                pipe.decr(key)
                pipe.get(key)
                result = pipe.execute()
            current = int(result[-1] or 0)
            if current < 0:
                self.client.set(key, 0)
        except Exception as e:
            logger.error(
                "Error releasing connect-by-name test-call slot for %s: %s",
                digits,
                e,
            )
    ########## otp verification start ##########
    # ==================== connect-by-name SMS OTP ====================

    def get_connect_by_name_otp_key(self, phone_number: str) -> str:
        digits = self.normalize_phone_digits(phone_number)
        return f"connect_by_name:otp:{digits}"

    def get_connect_by_name_otp_cooldown_key(self, phone_number: str) -> str:
        digits = self.normalize_phone_digits(phone_number)
        return f"connect_by_name:otp_cooldown:{digits}"

    def store_connect_by_name_otp(
        self,
        phone_number: str,
        otp_hash: str,
        ttl_seconds: int = 300,
    ) -> bool:
        digits = self.normalize_phone_digits(phone_number)
        if not digits or not otp_hash:
            return False
        key = self.get_connect_by_name_otp_key(digits)
        try:
            payload = json.dumps({"hash": otp_hash, "attempts": 0})
            self.client.setex(key, max(60, int(ttl_seconds)), payload)
            return True
        except Exception as e:
            logger.error("Error storing connect-by-name OTP for %s: %s", digits, e)
            return False

    def set_connect_by_name_otp_cooldown(
        self,
        phone_number: str,
        cooldown_seconds: int = 60,
    ) -> None:
        digits = self.normalize_phone_digits(phone_number)
        if not digits:
            return
        try:
            self.client.setex(
                self.get_connect_by_name_otp_cooldown_key(digits),
                max(1, int(cooldown_seconds)),
                "1",
            )
        except Exception as e:
            logger.error("Error setting OTP cooldown for %s: %s", digits, e)

    def is_connect_by_name_otp_cooling_down(self, phone_number: str) -> bool:
        digits = self.normalize_phone_digits(phone_number)
        if not digits:
            return False
        try:
            return bool(self.client.exists(self.get_connect_by_name_otp_cooldown_key(digits)))
        except Exception as e:
            logger.error("Error checking OTP cooldown for %s: %s", digits, e)
            return False

    def verify_connect_by_name_otp(
        self,
        phone_number: str,
        otp_code: str,
        max_attempts: int = 5,
    ) -> tuple[bool, str]:
        """
        Returns (ok, reason).
        reason: ok | missing | invalid | expired | too_many_attempts
        """
        import hashlib

        digits = self.normalize_phone_digits(phone_number)
        code = str(otp_code or "").strip()
        if not digits or not code:
            return False, "missing"

        key = self.get_connect_by_name_otp_key(digits)
        try:
            raw = self.client.get(key)
            if not raw:
                return False, "expired"
            data = json.loads(raw if isinstance(raw, str) else raw.decode("utf-8"))
            attempts = int(data.get("attempts") or 0)
            if attempts >= max(1, int(max_attempts)):
                return False, "too_many_attempts"

            expected = str(data.get("hash") or "")
            got = hashlib.sha256(code.encode("utf-8")).hexdigest()
            if got != expected:
                data["attempts"] = attempts + 1
                ttl = self.client.ttl(key)
                if ttl and ttl > 0:
                    self.client.setex(key, ttl, json.dumps(data))
                return False, "invalid"

            self.client.delete(key)
            return True, "ok"
        except Exception as e:
            logger.error("Error verifying connect-by-name OTP for %s: %s", digits, e)
            return False, "invalid"

    def get_connect_by_name_otp_verified_key(self, phone_number: str) -> str:
        digits = self.normalize_phone_digits(phone_number)
        return f"connect_by_name:otp_verified:{digits}"

    def is_connect_by_name_otp_verified(self, phone_number: str) -> bool:
        digits = self.normalize_phone_digits(phone_number)
        if not digits:
            return False
        try:
            return bool(self.client.exists(self.get_connect_by_name_otp_verified_key(digits)))
        except Exception as e:
            logger.error("Error checking OTP verified flag for %s: %s", digits, e)
            return False

    def mark_connect_by_name_otp_verified(
        self,
        phone_number: str,
        ttl_seconds: int = 86400,
    ) -> None:
        """Mark phone as OTP-verified; dials skip OTP until TTL expires."""
        digits = self.normalize_phone_digits(phone_number)
        if not digits:
            return
        try:
            self.client.setex(
                self.get_connect_by_name_otp_verified_key(digits),
                max(60, int(ttl_seconds)),
                "1",
            )
        except Exception as e:
            logger.error("Error marking OTP verified for %s: %s", digits, e)

    ########## otp verification end ##########

# Global Redis service instance
_redis_service: Optional[RedisService] = None


def get_redis_service() -> RedisService:
    """Get or create global Redis service instance"""
    global _redis_service
    if _redis_service is None:
        from utils.config import get_redis_host, get_redis_port

        cfg = get_redis_config() or {}
        address = str(cfg.get("address") or "").strip()
        host = str(cfg.get("host") or "").strip() or get_redis_host()
        port = int(cfg.get("port") or get_redis_port() or 6379)

        if address.startswith("redis://") or address.startswith("rediss://"):
            parsed = urllib.parse.urlparse(address)
            host = parsed.hostname or host
            port = parsed.port or port
        elif address:
            host_part, _, port_part = address.partition(":")
            if host_part:
                host = host_part
            if port_part.isdigit():
                port = int(port_part)

        db = int(cfg.get("db", 0) or 0)
        username = cfg.get("username")
        password = cfg.get("password")

        _redis_service = RedisService(
            host=host,
            port=port,
            db=db,
            username=username,
            password=password,
        )
    return _redis_service
