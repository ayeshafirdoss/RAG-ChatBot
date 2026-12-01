import logging
import json
import threading
from datetime import datetime
from typing import Optional, Dict, Any, List
import pymysql
from pymysql.cursors import DictCursor
from pymysql.connections import Connection
from utils.config import get_config
from utils.datetime_utc import utc_now
from repositories.query_builder import get_query_builder
from services.redis_service import get_redis_service
import asyncio
from decimal import Decimal
logger = logging.getLogger(__name__)


class ClientNotFoundError(Exception):
    """Raised when a client_id is not found in client_details table"""
    pass

_connection_pool = None
_pool_lock = threading.Lock()
_pool_config = None


class ConnectionPool:
    
    def __init__(self, config: Dict[str, Any], min_size: int = 5, max_size: int = 30):
        self.config = config
        self.min_size = min_size
        self.max_size = max_size
        self._pool: List[Connection] = []
        self._in_use: set = set()
        self._lock = threading.Lock()
        self._created = 0
        
        for _ in range(min_size):
            conn = self._create_connection()
            if conn:
                self._pool.append(conn)
                self._created += 1
        
        logger.info(f"Connection pool initialized: {len(self._pool)}/{max_size} connections")
    
    def _create_connection(self) -> Optional[Connection]:
        try:
            conn = pymysql.connect(
                host=self.config.get("host", "localhost"),
                port=self.config.get("port", 3306),
                user=self.config.get("user", "root"),
                password=self.config.get("password", ""),
                database=self.config.get("database", "convoxcces_atp"),
                charset=self.config.get("charset", "utf8mb4"),
                cursorclass=DictCursor,
                autocommit=False,
                connect_timeout=5,
                read_timeout=30,
                write_timeout=30
            )
            return conn
        except Exception as e:
            logger.error(f"Failed to create database connection: {e}")
            return None
    
    def _is_connection_alive(self, conn: Connection) -> bool:
        try:
            conn.ping(reconnect=False)
            return True
        except:
            return False
    
    def get_connection(self, timeout: float = 5.0) -> Optional[Connection]:
        import time
        start_time = time.time()
        
        while time.time() - start_time < timeout:
            with self._lock:
                while self._pool:
                    conn = self._pool.pop()
                    conn_id = id(conn)
                    
                    if conn_id in self._in_use:
                        continue
                    
                    if self._is_connection_alive(conn):
                        self._in_use.add(conn_id)
                        return conn
                    else:
                        try:
                            conn.close()
                        except:
                            pass
                        self._created -= 1
                
                if self._created < self.max_size:
                    conn = self._create_connection()
                    if conn:
                        self._created += 1
                        self._in_use.add(id(conn))
                        return conn
            
            time.sleep(0.1)
        
        logger.error("Failed to get database connection: timeout")
        return None
    
    def return_connection(self, conn: Connection):
        if not conn:
            return
        
        with self._lock:
            conn_id = id(conn)
            if conn_id in self._in_use:
                self._in_use.remove(conn_id)
            
            # Reset transactional state before returning to pool.
            # Prevent stale snapshot reads on reused connections.
            try:
                conn.rollback()
            except Exception:
                pass
            
            if self._is_connection_alive(conn):
                self._pool.append(conn)
            else:
                try:
                    conn.close()
                except:
                    pass
                self._created -= 1
    
    def close_all(self):
        with self._lock:
            for conn in self._pool:
                try:
                    conn.close()
                except:
                    pass
            self._pool.clear()
            self._in_use.clear()
            self._created = 0
            logger.info("Connection pool closed")
    
    def get_pool_metrics(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "min_size": self.min_size,
                "max_size": self.max_size,
                "pool_size": len(self._pool),
                "in_use": len(self._in_use),
                "created": self._created,
                "available": len(self._pool),
                "utilization_percent": round((len(self._in_use) / self.max_size * 100) if self.max_size > 0 else 0, 2)
            }


def get_connection_pool() -> ConnectionPool:
    global _connection_pool, _pool_config
    
    with _pool_lock:
        if _connection_pool is None:
            db_config = get_config().get("database", {})
            _pool_config = db_config
            
            min_size = db_config.get("pool_min_size", 10)
            max_size = db_config.get("pool_max_size", 30)
            
            _connection_pool = ConnectionPool(db_config, min_size, max_size)
        
        return _connection_pool


def close_connection_pool():
    global _connection_pool
    with _pool_lock:
        if _connection_pool:
            _connection_pool.close_all()
            _connection_pool = None
            logger.info("Connection pool closed")


def get_db_connection() -> Optional[Connection]:
    pool = get_connection_pool()
    return pool.get_connection()


def return_db_connection(conn: Connection):
    pool = get_connection_pool()
    pool.return_connection(conn)



def _insert_live_call_sync(
    call_sid: str,
    client_id: str,
    from_number: str,
    to_number: str,
    websocket_url: str,
    campaign_id: Optional[int] = None,
    status_callback_url: Optional[str] = None,
    custom_fields: Optional[Dict[str, Any]] = None,
    call_status: str = "initiated",
    room_name: Optional[str] = None,
    trunk_id: Optional[int] = None,
    server_id: Optional[int] = None,
    tenant_id: Optional[str] = None,
    user_id: Optional[int] = None,
    website_call: bool = False,
) -> bool:
    # Validate client exists before inserting (raises ClientNotFoundError if not found)
    validate_client_exists(client_id)
    
    max_retries = 3
    retry_count = 0
    
    while retry_count < max_retries:
        try:
            qb = get_query_builder()
            custom_fields_json = json.dumps(custom_fields) if custom_fields else None
            
            values = {
                'call_sid': call_sid,
                'client_id': client_id,
                'campaign_id': campaign_id,
                'from_number': from_number,
                'to_number': to_number,
                'websocket_url': websocket_url,
                'status_callback_url': status_callback_url,
                'custom_fields': custom_fields_json,
                'call_status': call_status,
                'room_name': room_name,
                'trunk_id': trunk_id,
                'server_id': server_id,
                'tenant_id': tenant_id,
                'user_id': user_id,
                'website_call': 1 if website_call else 0,
            }
            
            qb.execute_query('insert', 'convoxccs_live_calls', values=values)
            # Update Redis counter for low-latency dashboard metrics.
            try:
                get_redis_service().increment_live_calls_count(1)
            except Exception:
                pass
            logger.debug(f"Inserted live call: {call_sid}")
            return True
            
        except Exception as e:
            logger.error(f"Error inserting live call {call_sid}: {e}")
            retry_count += 1
            if retry_count < max_retries:
                import time
                time.sleep(0.1 * retry_count)
                continue
            return False
    
    logger.error(f"Failed to insert live call {call_sid} after {max_retries} retries")
    return False


def validate_client_exists(client_id: str) -> bool:
    """
    Validate that a client exists in client_details table.
    Raises ClientNotFoundError if client does not exist.
    
    Args:
        client_id: The client ID to validate
        
    Returns:
        True if client exists
        
    Raises:
        ClientNotFoundError: If client does not exist
    """
    try:
        qb = get_query_builder()
        
        # Check if client exists
        result = qb.execute_query(
            'select',
            'convoxccs_client_details',
            columns=['client_id', 'status'],
            where={'client_name': client_id},
            limit=1
        )
        
        if not result:
            raise ClientNotFoundError(f"Client ID '{client_id}' not found in client_details table")
        
        # Check if client is active
        client_status = result[0].get('status')
        if client_status != 'active':
            logger.warning(f"Client '{client_id}' exists but status is '{client_status}'")
        
        return True
        
    except ClientNotFoundError:
        raise
    except Exception as e:
        logger.error(f"Error validating client exists: {e}")
        raise ClientNotFoundError(f"Error validating client '{client_id}': {str(e)}")


def update_live_call(
    call_sid: str,
    call_status: Optional[str] = None,
    hangup_cause: Optional[str] = None,
    call_start: Optional[datetime] = None,
    call_answer: Optional[datetime] = None,
    ringing_duration: Optional[int] = None,
    answer_duration: Optional[int] = None,
    sip_call_id: Optional[str] = None,
    room_name: Optional[str] = None
) -> bool:
    try:
        qb = get_query_builder()
        
        # Build update values dict (only include non-None values)
        values = {}
        if call_status is not None:
            values['call_status'] = call_status
        if hangup_cause is not None:
            values['hangup_cause'] = hangup_cause
        if call_start is not None:
            values['call_start'] = call_start
        if call_answer is not None:
            values['call_answer'] = call_answer
        if ringing_duration is not None:
            values['ringing_duration'] = ringing_duration
        if answer_duration is not None:
            values['answer_duration'] = answer_duration
        if sip_call_id is not None:
            values['sip_call_id'] = sip_call_id
        if room_name is not None:
            values['room_name'] = room_name
        
        if not values:
            return True
        
        # Set modified_datetime to NOW() for updates
        values['__set_modified_datetime__'] = True
        
        rowcount = qb.execute_query(
            'update',
            'convoxccs_live_calls',
            values=values,
            where={'call_sid': call_sid}
        )
        return rowcount >= 0
        
    except Exception as e:
        logger.error(f"Error updating live call {call_sid}: {e}")
        return False


def get_live_call(call_sid: str) -> Optional[Dict[str, Any]]:
    try:
        qb = get_query_builder()
        results = qb.execute_query(
            'select',
            'convoxccs_live_calls',
            columns=['*'],
            where={'call_sid': call_sid},
            limit=1
        )
        return results[0] if results else None
    except Exception as e:
        logger.error(f"Error getting live call {call_sid}: {e}")
        return None

def calculate_bill_amount(
    call_sid: str,
    duration_minutes: int,
    tenant_id: Optional[str] = None,
    custom_fields: Optional[Dict[str, Any]] = None
) -> float:
    """
    Calculate bill for a call.

    NOTE: Callers pass total_duration in SECONDS (despite the historical
    parameter name). CPASS rate is per-minute; we bill proportional seconds:

      bill = (rate_per_minute / 60) * duration_seconds
    """
    try:
        from services.voicebot_pricing import resolve_voicebot_rate, calculate_usage_bill

        duration_seconds = int(duration_minutes or 0)
        if duration_seconds <= 0:
            return 0.0

        rate_per_minute = resolve_voicebot_rate(tenant_id)
        bill = calculate_usage_bill(duration_seconds, rate_per_minute)
        rate_per_second = round(float(rate_per_minute) / 60.0, 6)
        logger.info(
            f"💰 Billing calc call={call_sid} seconds={duration_seconds} "
            f"rate_per_min={rate_per_minute} rate_per_sec={rate_per_second} bill={bill}"
        )
        return bill
    except Exception as e:
        logger.error(f"Billing calculation failed: {e}")
        return 0.0
def move_live_call_to_call_details(
    call_sid: str,
    call_end: Optional[datetime] = None,
    total_duration: Optional[int] = None,
    call_recording: Optional[str] = None,
    auth_header: Optional[str] = None,  # 🆕 For CPASS authentication
) -> bool:
    """
    Move a live call to call_details table for historical storage.
    Also calculates and sends bill to CPASS for deduction.
    
    Args:
        call_sid: Call SID
        call_end: Call end time
        total_duration: Total call duration in seconds/minutes
        call_recording: Recording URL (optional)
        auth_header: Authorization header for CPASS API calls
    
    Returns:
        True if successful, False otherwise
    """
    logger.info(f"Attempting to move call {call_sid} to call_details (call_end={call_end}, total_duration={total_duration})")
    
    try:
        qb = get_query_builder()
        
        # Get live call data
        live_call = qb.execute_query(
            'select',
            'convoxccs_live_calls',
            columns=['*'],
            where={'call_sid': call_sid},
            limit=1
        )
        
        if not live_call:
            logger.warning(f"Live call not found for call_sid {call_sid}, cannot move to call_details")
            return False
        
        live_call = live_call[0]
        logger.debug(f"Found live_call for {call_sid}: client_id={live_call.get('client_id')}, status={live_call.get('call_status')}")
        
        # Parse custom_fields if it's a string
        custom_fields = live_call.get("custom_fields")
        if custom_fields and isinstance(custom_fields, str):
            try:
                custom_fields = json.loads(custom_fields)
            except:
                custom_fields = None
        
        custom_fields_json = json.dumps(custom_fields) if custom_fields else None
        
        # ============================================
        # 🔴 STEP 1: CALCULATE BILL AMOUNT
        # ============================================
        bill_amount = calculate_bill_amount(
            call_sid=call_sid,
            duration_minutes=total_duration or 0,
            tenant_id=live_call.get("tenant_id"),
            custom_fields=custom_fields
        )
        logger.info(f"💰 Bill amount for {call_sid}: ₹{bill_amount}")
        
        # ============================================
        # 🔴 STEP 2: SEND BILL TO CPASS FOR DEDUCTION
        # ============================================
        if not auth_header:
            try:
                from services.voicebot_pricing import get_call_auth
                auth_header = get_call_auth(call_sid)
            except Exception as e:
                logger.warning(f"Could not load billing auth from Redis for {call_sid}: {e}")

        if bill_amount > 0 and auth_header:
            try:
                from api.routes.billing_routes import create_wallet_transaction
                from decimal import Decimal
                import asyncio
                
                # Run the async function synchronously
                result = asyncio.run(
                    create_wallet_transaction(
                        amount=Decimal(str(bill_amount)),
                        authorization=auth_header
                    )
                )
                logger.info(f"📤 Bill ₹{bill_amount} sent to CPASS for deduction for call {call_sid}")
                logger.debug(f"CPASS response: {result}")
                try:
                    from services.voicebot_pricing import clear_call_auth
                    clear_call_auth(call_sid)
                except Exception:
                    pass
                
            except Exception as e:
                logger.error(f"❌ Failed to send bill to CPASS for call {call_sid}: {e}")
                # NEVER block the call - continue with insertion
        elif bill_amount > 0 and not auth_header:
            logger.warning(f"⚠️ No auth_header provided for call {call_sid}, skipping CPASS deduction")
        
        # ============================================
        # 🔴 STEP 3: ENSURE DATETIME FIELDS
        # ============================================
        created_datetime = live_call.get("created_datetime")
        if not created_datetime:
            created_datetime = utc_now()
            logger.warning(f"created_datetime was None for call_sid {call_sid}, using current time")

        modified_datetime = call_end or utc_now()
        
        # ============================================
        # 🔴 STEP 4: PREPARE VALUES FOR INSERT
        # ============================================
        website_call_raw = live_call.get("website_call")
        website_call_flag = 1 if website_call_raw in (1, True, "1", "true", "True") else 0

        values = {
            'call_sid': live_call.get("call_sid"),
            'client_id': live_call.get("client_id"),
            'campaign_id': live_call.get("campaign_id"),
            'from_number': live_call.get("from_number"),
            'to_number': live_call.get("to_number"),
            'websocket_url': live_call.get("websocket_url"),
            'status_callback_url': live_call.get("status_callback_url"),
            'custom_fields': custom_fields_json,
            'call_status': live_call.get("call_status"),
            'hangup_cause': live_call.get("hangup_cause"),
            'created_datetime': created_datetime,
            'modified_datetime': modified_datetime,
            'call_start': live_call.get("call_start"),
            'call_answer': live_call.get("call_answer"),
            'call_end': call_end,
            'ringing_duration': live_call.get("ringing_duration"),
            'answer_duration': live_call.get("answer_duration"),
            'total_duration': total_duration,
            'bill_amount': bill_amount,  # ✅ Calculated bill amount
            'sip_call_id': live_call.get("sip_call_id"),
            'room_name': live_call.get("room_name"),
            'trunk_id': live_call.get("trunk_id"),
            'server_id': live_call.get("server_id"),
            'tenant_id': live_call.get("tenant_id"),
            'user_id': live_call.get("user_id"),
            'website_call': website_call_flag,
        }
        if call_recording is not None:
            values['call_recording'] = call_recording
        
        # ============================================
        # 🔴 STEP 5: INSERT INTO call_details
        # ============================================
        qb.execute_query('insert', 'convoxccs_call_details', values=values)
        logger.info(f"✅ Successfully inserted call_details for call_sid: {call_sid} with bill_amount: {bill_amount}")

        # Optional Mongo mirror (config mongo_db_insertion); does not affect SQL success.
        try:
            from utils.mongo_call_history import is_mongo_db_insertion_enabled, upsert_call_details_doc

            if is_mongo_db_insertion_enabled():
                # values may miss DB defaults; still mirror what we inserted.
                upsert_call_details_doc(dict(values))
        except Exception as mongo_err:
            logger.error(
                f"Mongo call_details mirror failed for {call_sid}: {mongo_err}",
                exc_info=True,
            )
        
        # ============================================
        # 🔴 STEP 6: DELETE FROM live_calls
        # ============================================
        deleted = qb.execute_query('delete', 'convoxccs_live_calls', where={'call_sid': call_sid})
        if deleted:
            try:
                get_redis_service().decrement_live_calls_count(1)
            except Exception:
                pass
            # Idempotent bulk-connect channel release (no-op if call was not bulk-reserved)
            try:
                from services.bulk_call_capacity_service import get_bulk_call_capacity_service
                get_bulk_call_capacity_service().release_by_call_sid(call_sid)
            except Exception as bulk_rel_err:
                logger.debug(
                    "bulk capacity release skipped/failed for %s: %s",
                    call_sid,
                    bulk_rel_err,
                )
        
        return True
        
    except Exception as e:
        logger.error(f"❌ Error moving live call to call_details {call_sid}: {e}", exc_info=True)
        return False

def update_call_details_hangup_cause(call_sid: str, hangup_cause: str) -> bool:
    """Update who ended an already completed call."""
    try:
        if not call_sid or not hangup_cause:
            return False
        qb = get_query_builder()
        rowcount = qb.execute_query(
            'update',
            'convoxccs_call_details',
            values={
                'hangup_cause': hangup_cause,
                '__set_modified_datetime__': True,
            },
            where={'call_sid': call_sid}
        )
        return rowcount > 0
    except Exception as e:
        logger.error(f"Error updating hangup cause for {call_sid}: {e}")
        return False


def update_call_details_recording(call_sid: str, call_recording: str) -> bool:
    """Update call_details.call_recording for an already completed call."""
    try:
        if not call_sid or not call_recording:
            return False
        qb = get_query_builder()
        rowcount = qb.execute_query(
            'update',
            'convoxccs_call_details',
            values={
                'call_recording': call_recording,
                '__set_modified_datetime__': True,
            },
            where={'call_sid': call_sid}
        )
        if rowcount > 0:
            try:
                from utils.mongo_call_history import is_mongo_db_insertion_enabled, upsert_call_details_doc

                if is_mongo_db_insertion_enabled():
                    rows = qb.execute_query(
                        'select',
                        'convoxccs_call_details',
                        columns=['*'],
                        where={'call_sid': call_sid},
                        limit=1,
                    )
                    if rows:
                        upsert_call_details_doc(rows[0] if isinstance(rows[0], dict) else dict(rows[0]))
            except Exception as mongo_err:
                logger.error(
                    f"Mongo call_details recording mirror failed for {call_sid}: {mongo_err}",
                    exc_info=True,
                )
        return rowcount > 0
    except Exception as e:
        logger.error(f"Error updating call_details recording for {call_sid}: {e}", exc_info=True)
        return False


async def update_call_details_recording_async(call_sid: str, call_recording: str) -> bool:
    import asyncio
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, update_call_details_recording, call_sid, call_recording)


def update_call_hangup_disposition(
    call_sid: str,
    hangup_cause: str,
    hangup_reason: Optional[str] = None,
) -> bool:
    """Update hangup cause/reason in both live_calls and call_details (if present)."""
    if not call_sid or not hangup_cause:
        return False

    try:
        qb = get_query_builder()
        values = {
            "hangup_cause": hangup_cause,
            "__set_modified_datetime__": True,
        }
        if hangup_reason:
            values["hangup_reason"] = hangup_reason

        live_updated = qb.execute_query(
            "update",
            "convoxccs_live_calls",
            values=values,
            where={"call_sid": call_sid},
        )
        call_details_updated = qb.execute_query(
            "update",
            "convoxccs_call_details",
            values=values,
            where={"call_sid": call_sid},
        )
        return bool(live_updated or call_details_updated)
    except Exception as e:
        logger.error(f"Error updating hangup disposition for {call_sid}: {e}", exc_info=True)
        return False


def _json_set_call_flags(call_sid: str, fields: Dict[str, Any]) -> bool:
    """Merge transfer / websocket-failure keys into custom_fields on live and history rows."""
    if not call_sid or not fields:
        return False
    assignments = []
    params: List[Any] = []
    for key, value in fields.items():
        if value is None:
            continue
        assignments.append(f"'$.{key}', %s")
        params.append(value)
    if not assignments:
        return False
    set_expr = ", ".join(assignments)
    sql = f"""
        UPDATE {{table}}
           SET custom_fields = JSON_SET(
                 COALESCE(NULLIF(custom_fields, ''), JSON_OBJECT()),
                 {set_expr}
               ),
               modified_datetime = NOW()
         WHERE call_sid = %s
    """
    conn = get_db_connection()
    if not conn:
        return False
    try:
        cursor = conn.cursor()
        updated = 0
        for table in ("convoxccs_live_calls", "convoxccs_call_details"):
            cursor.execute(sql.format(table=table), (*params, call_sid))
            updated += int(cursor.rowcount or 0)
        conn.commit()
        return updated > 0
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.error(f"Error updating call handoff fields for {call_sid}: {e}", exc_info=True)
        return False
    finally:
        return_db_connection(conn)


def update_call_transfer_fields(
    call_sid: str,
    transfer_to: str,
    is_transfer: bool = True,
    transfer_reason: Optional[str] = None,
    ws_failover: Optional[bool] = None,
    ws_failure_reason: Optional[str] = None,
    bot_connected: Optional[bool] = None,
) -> bool:
    fields: Dict[str, Any] = {}
    if is_transfer is not None:
        fields["is_transfer"] = 1 if is_transfer else 0
    dest = str(transfer_to or "").strip()
    if dest:
        fields["transfer_to"] = dest[:255]
    reason = str(transfer_reason or "").strip()
    if reason:
        fields["transfer_reason"] = reason[:255]
    if ws_failover is not None:
        fields["ws_failover"] = 1 if ws_failover else 0
    failure = str(ws_failure_reason or "").strip()
    if failure:
        fields["ws_failure_reason"] = failure[:255]
    if bot_connected is not None:
        fields["bot_connected"] = 1 if bot_connected else 0
    return _json_set_call_flags(call_sid, fields)


async def update_call_transfer_fields_async(
    call_sid: str,
    transfer_to: str,
    is_transfer: bool = True,
    transfer_reason: Optional[str] = None,
    ws_failover: Optional[bool] = None,
    ws_failure_reason: Optional[str] = None,
    bot_connected: Optional[bool] = None,
) -> bool:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        None,
        lambda: update_call_transfer_fields(
            call_sid,
            transfer_to,
            is_transfer,
            transfer_reason,
            ws_failover,
            ws_failure_reason,
            bot_connected,
        ),
    )


async def update_call_hangup_disposition_async(
    call_sid: str,
    hangup_cause: str,
    hangup_reason: Optional[str] = None,
) -> bool:
    import asyncio

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        None,
        update_call_hangup_disposition,
        call_sid,
        hangup_cause,
        hangup_reason,
    )


def _insert_webhook_log_sync(
    call_sid: str,
    webhook_url: str,
    event_type: str,
    call_status: str,
    payload: Dict[str, Any],
    response_code: Optional[int] = None,
    response_body: Optional[str] = None,
    retry_count: int = 0
) -> bool:
    conn = get_db_connection()
    if not conn:
        return False
    try:
        payload_json = json.dumps(payload) if payload else "{}"

        cursor = conn.cursor()
        sql = """
            INSERT INTO convoxccs_webhook_logs
                (call_sid, webhook_url, event_type, call_status, payload, response_code, response_body, retry_count)
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s)
        """
        cursor.execute(
            sql,
            (
                call_sid,
                webhook_url,
                event_type,
                call_status,
                payload_json,
                response_code,
                response_body,
                retry_count,
            ),
        )
        conn.commit()
        return True
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.warning(f"Error inserting webhook log for call_sid={call_sid}: {e}")
        return False
    finally:
        return_db_connection(conn)


def _insert_api_request_log_sync(
    request_id: str,
    call_sid: Optional[str],
    client_id: str,
    endpoint: str,
    method: str,
    request_payload: Dict[str, Any],
    response_code: int,
    response_payload: Optional[Dict[str, Any]] = None
) -> bool:
    try:
        # Validate client exists if client_id is provided
        # Skip logging if client_id is None/empty to avoid foreign key constraint errors
        if not client_id or client_id.strip() == "":
            logger.warning(f"Skipping API request log for request_id {request_id}: client_id is empty")
            return False
        
        # Validate client exists (raises ClientNotFoundError if not found)
        validate_client_exists(client_id)
        
        qb = get_query_builder()
        request_payload_json = json.dumps(request_payload) if request_payload else "{}"
        response_payload_json = json.dumps(response_payload) if response_payload else None
        
        values = {
            'request_id': request_id,
            'call_sid': call_sid,
            'client_id': client_id,
            'endpoint': endpoint,
            'method': method,
            'request_payload': request_payload_json,
            'response_code': response_code,
            'response_payload': response_payload_json
        }
        
        qb.execute_query('insert', 'convoxccs_api_request_logs', values=values)
        logger.debug(f"API request log inserted: {request_id} for {endpoint} - {response_code}")
        return True
    except ClientNotFoundError as e:
        logger.error(f"Client not found for API request log {request_id}: {e}")
        return False
    except Exception as e:
        logger.error(f"Error inserting API request log: {e}", exc_info=True)
        return False


async def insert_webhook_log(
    call_sid: str,
    webhook_url: str,
    event_type: str,
    call_status: str,
    payload: Dict[str, Any],
    response_code: Optional[int] = None,
    response_body: Optional[str] = None,
    retry_count: int = 0
) -> bool:
    import asyncio
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        None,
        _insert_webhook_log_sync,
        call_sid, webhook_url, event_type, call_status,
        payload, response_code, response_body, retry_count
    )


async def update_live_call_async(
    call_sid: str,
    call_status: Optional[str] = None,
    hangup_cause: Optional[str] = None,
    call_start: Optional[datetime] = None,
    call_answer: Optional[datetime] = None,
    ringing_duration: Optional[int] = None,
    answer_duration: Optional[int] = None,
    sip_call_id: Optional[str] = None,
    room_name: Optional[str] = None
) -> bool:
    import asyncio
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        None,
        update_live_call,
        call_sid, call_status, hangup_cause, call_start, call_answer,
        ringing_duration, answer_duration, sip_call_id, room_name
    )
