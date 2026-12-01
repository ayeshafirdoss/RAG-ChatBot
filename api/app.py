import logging
import asyncio
import os
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from api.routes.call_routes import router as call_router
from api.routes.mobile_routes import router as mobile_router
from api.routes.campaign_routes import router as campaign_router
from api.routes.crm_routes import router as crm_router
from api.routes.health_routes import router as health_router
from api.routes.auth_routes import router as auth_router
from api.routes.system_routes import router as system_router
from api.routes.trunk_routes import router as trunk_router
from api.routes.bot_routes import router as bot_router
from api.routes.vendor_routes import router as vendor_router, public_router as vendor_public_router
from api.routes.vendor_sequential_call_routes import router as vendor_sequential_call_router
from api.routes.tenant_provider_routes import router as tenant_provider_router
from api.routes.chatbot_routes import router as chatbot_router
from api.routes.chatbot_embed_routes import router as chatbot_embed_router
from api.routes.chatbot_public_routes import router as chatbot_public_router
from api.routes.sip_integration_routes import router as sip_integration_router
from api.routes.mall_routes import router as mall_router
from api.routes.sms_routes import router as sms_router
from api.routes.ws_health_routes import router as ws_health_router
from api.routes.vendor_ws_talk_routes import router as vendor_ws_talk_router
from api.routes.ws_talk_embed_routes import (
    admin_router as ws_talk_embed_admin_router,
    public_router as ws_talk_embed_public_router,
)
from Incoming.routes.incoming_calls import router as incoming_router
from Incoming.routes.flag_routes import router as incoming_flag_router

from api.middleware.error_handler import validation_exception_handler, general_exception_handler

from repositories.db_helper import get_connection_pool, close_connection_pool
from repositories.mobile_job_repository import MobileJobRepository
from services.mobile_import_service import MobileImportService
from services.live_call_reconciler import LiveCallReconciler
from services.system_load_service import SystemLoadService, get_system_load_service
from utils.config import (
    apply_servers_to_environ,
    get_calls_logs_dir,
    get_sip_logs_dir,
    get_base_logs_dir,
)
from api.routes.billing_routes import router as billing_router
from services.voicebot_price_listener import VoicebotPriceListener

# Central server IPs (MySQL / Redis / Mongo / recording) from config/servers.yaml.
apply_servers_to_environ()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

app = FastAPI(title="LiveKit Call API", version="1.0.0")

@app.middleware("http")
async def attach_new_access_token(request, call_next):
    response = await call_next(request)
    new_token = getattr(request.state, "new_access_token", None)
    if new_token:
        response.headers["x-new-access-token"] = new_token
    return response


app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, general_exception_handler)

cors_origins = os.getenv("CORS_ALLOW_ORIGINS", "*")
allowed_origins = [origin.strip() for origin in cors_origins.split(",") if origin.strip()] if cors_origins else ["*"]
allow_all = "*" in allowed_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if allow_all else allowed_origins,
    allow_credentials=not allow_all,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(call_router)
app.include_router(mobile_router)
app.include_router(campaign_router)
app.include_router(crm_router)
app.include_router(auth_router)
app.include_router(incoming_router)
app.include_router(incoming_flag_router)
app.include_router(system_router)
app.include_router(trunk_router)
app.include_router(bot_router)
# Must mount before vendor_router so static paths are not swallowed by /vendors/{vendor_id}
app.include_router(vendor_sequential_call_router)
app.include_router(vendor_router)
app.include_router(vendor_public_router)
app.include_router(tenant_provider_router)
app.include_router(chatbot_router)
app.include_router(chatbot_embed_router)
app.include_router(chatbot_public_router)
app.include_router(sip_integration_router)
app.include_router(mall_router)
app.include_router(sms_router)
app.include_router(ws_health_router)
app.include_router(vendor_ws_talk_router)
app.include_router(ws_talk_embed_admin_router)
app.include_router(ws_talk_embed_public_router)
# app.include_router(billing_router)
app.include_router(
    billing_router,
    prefix="/api/v2",
    tags=["Billing"]
)


LOGS_DIR = Path(get_base_logs_dir())
CALLS_LOGS_DIR = Path(get_calls_logs_dir())
SIP_LOGS_DIR = Path(get_sip_logs_dir())
_live_call_reconciler: LiveCallReconciler | None = None
_system_load_service: SystemLoadService | None = None
_chatbot_session_sweeper_task: asyncio.Task | None = None
_website_rag_sweeper_task: asyncio.Task | None = None


async def _run_chatbot_session_sweeper() -> None:
    from services.chatbot_session_store import get_chatbot_session_store

    store = get_chatbot_session_store()
    interval = max(60, store.sweep_interval_seconds)
    logger.info(
        "Chatbot session sweeper started (interval=%ss, redis_ttl=%ss)",
        interval,
        store.session_ttl_seconds,
    )
    while True:
        try:
            await asyncio.to_thread(store.flush_expired_sessions)
        except Exception as exc:
            logger.warning("Chatbot session sweeper iteration failed: %s", exc)
        await asyncio.sleep(interval)


async def _run_website_rag_sweeper() -> None:
    from services.bot_service import get_bot_service

    logger.info("Website knowledge sweeper started (interval=600s)")
    while True:
        try:
            await asyncio.to_thread(get_bot_service().refresh_due_websites)
        except Exception as exc:
            logger.warning("Website knowledge sweeper iteration failed: %s", exc)
        await asyncio.sleep(600)


async def initialize_dialer_system(call_service):
    """
    Dialer is now run via systemd as standalone services:
    - services/campaign_queue_refiller.py
    - services/dialer_tick_service.py

    API server should not start/own dialer loops.
    This function is kept for backwards compatibility but is a no-op.
    """
    return


async def recover_interrupted_import_jobs():
    """
    Recover mobile import jobs that were interrupted due to server restart/crash.
    Jobs in 'processing' status are re-processed if the file still exists.
    """
    try:
        job_repo = MobileJobRepository()
        processing_jobs = await job_repo.get_jobs_by_status("processing")
        
        if not processing_jobs:
            logger.info("No interrupted import jobs found to recover")
            return
        
        logger.info(f"Found {len(processing_jobs)} interrupted import job(s) to recover")
        
        recovered_count = 0
        failed_count = 0
        
        for job in processing_jobs:
            job_id = job.get('job_id')
            file_path_str = job.get('file_path')
            campaign_id = job.get('campaign_id')
            duplicate_check = job.get('duplicate_check', False)
            
            if not file_path_str:
                logger.warning(f"Job {job_id}: No file path found, marking as failed")
                await job_repo.update_job_status(
                    job_id=job_id,
                    status="failed",
                    error_message="File path not found in job record"
                )
                failed_count += 1
                continue
            
            file_path = Path(file_path_str)
            
            if not file_path.exists():
                logger.warning(f"Job {job_id}: File not found at {file_path}, marking as failed")
                await job_repo.update_job_status(
                    job_id=job_id,
                    status="failed",
                    error_message=f"File not found: {file_path}"
                )
                failed_count += 1
                continue
            
            # Determine file extension
            file_extension = file_path.suffix.lower()
            if file_extension not in ['.csv', '.txt']:
                logger.warning(f"Job {job_id}: Invalid file extension {file_extension}, marking as failed")
                await job_repo.update_job_status(
                    job_id=job_id,
                    status="failed",
                    error_message=f"Invalid file extension: {file_extension}"
                )
                failed_count += 1
                continue
            
            # Re-process the file in background
            logger.info(f"Recovering job {job_id}: Re-processing file {file_path}")
            try:
                mobile_service = MobileImportService()
                
                # Use asyncio.create_task to run in background without blocking startup
                async def recover_job():
                    try:
                        if file_extension == '.csv':
                            await mobile_service.process_csv_file(
                                file_path=file_path,
                                job_id=job_id,
                                campaign_id=campaign_id,
                                mobile_column=None,  # Will auto-detect
                                duplicate_check=duplicate_check
                            )
                        else:
                            await mobile_service.process_txt_file(
                                file_path=file_path,
                                job_id=job_id,
                                campaign_id=campaign_id,
                                duplicate_check=duplicate_check
                            )
                    except Exception as e:
                        logger.error(f"Error recovering job {job_id}: {e}", exc_info=True)
                        await job_repo.update_job_status(
                            job_id=job_id,
                            status="failed",
                            error_message=f"Recovery failed: {str(e)}"
                        )
                
                asyncio.create_task(recover_job())
                recovered_count += 1
            except Exception as e:
                logger.error(f"Error setting up recovery for job {job_id}: {e}", exc_info=True)
                await job_repo.update_job_status(
                    job_id=job_id,
                    status="failed",
                    error_message=f"Recovery setup failed: {str(e)}"
                )
                failed_count += 1
        
        logger.info(f"Import job recovery completed: {recovered_count} recovered, {failed_count} failed")
        
    except Exception as e:
        logger.error(f"Error during import job recovery: {e}", exc_info=True)


@app.on_event("startup")
async def startup_event():
    global _live_call_reconciler
    global _system_load_service
    global _chatbot_session_sweeper_task
    global _website_rag_sweeper_task
    try:
        pool = get_connection_pool()
        pool_metrics = pool.get_pool_metrics()
        logger.info(f"Database connection pool initialized: {pool_metrics['pool_size']}/{pool_metrics['max_size']} connections (min: {pool_metrics['min_size']})")
        logger.info(f"Pool capacity: {pool_metrics['max_size']} max connections for {pool_metrics['max_size']} concurrent calls")
    except Exception as e:
        logger.error(f"Failed to initialize database connection pool: {e}", exc_info=True)
    
    logs_dir_abs = LOGS_DIR.resolve()
    logs_dir_abs.mkdir(exist_ok=True)
    calls_logs_dir_abs = CALLS_LOGS_DIR.resolve()
    calls_logs_dir_abs.mkdir(parents=True, exist_ok=True)
    sip_logs_dir_abs = SIP_LOGS_DIR.resolve()
    sip_logs_dir_abs.mkdir(parents=True, exist_ok=True)
    
    logger.info("=" * 70)
    logger.info(f"LOGS DIRECTORY INITIALIZED")
    logger.info(f"   Base Logs Directory: {logs_dir_abs}")
    logger.info(f"   Call Logs Directory: {calls_logs_dir_abs}")
    logger.info(f"   SIP Logs Directory: {sip_logs_dir_abs}")
    logger.info("=" * 70)
    
    from api.dependencies.service_dependencies import get_call_service
    from repositories.tenant_scope import ensure_tenant_schema

    try:
        ensure_tenant_schema()
        logger.info("Tenant schema columns verified")
    except Exception as e:
        logger.warning("Tenant schema ensure failed: %s", e)

    try:
        from repositories.vendor_repository import ensure_vendor_api_schema

        ensure_vendor_api_schema()
        logger.info("Vendor call-end API schema columns verified")
    except Exception as e:
        logger.warning("Vendor call-end API schema ensure failed: %s", e)

    try:
        from repositories.august_schema import ensure_august_schema

        ensure_august_schema()
        logger.info("August dump schema columns verified")
    except Exception as e:
        logger.warning("August schema ensure failed: %s", e)

    call_service = get_call_service()
    call_service._ensure_queue_processor_running()
    logger.info(f"Call queue processor status: running={call_service.call_queue_processor_running}")
    
    # Recover interrupted mobile import jobs
    await recover_interrupted_import_jobs()
    
    # Initialize dialer system
    await initialize_dialer_system(call_service)

    # Keep live_calls synced with actual SIP participant presence with low overhead.
    try:
        _live_call_reconciler = LiveCallReconciler()
        _live_call_reconciler.start()
    except Exception as e:
        logger.error(f"Failed to start live call reconciler: {e}", exc_info=True)

    try:
        svc = get_system_load_service()
        _system_load_service = svc
        await svc.start()
    except Exception as e:
        logger.error(f"Failed to start system load service: {e}", exc_info=True)

    try:
        # from services.redis_service import redis_service
        from services.redis_service import get_redis_service
        redis_service = get_redis_service()

        _chatbot_session_sweeper_task = asyncio.create_task(_run_chatbot_session_sweeper())
        _website_rag_sweeper_task = asyncio.create_task(_run_website_rag_sweeper())
        voicebot_listener = VoicebotPriceListener(redis_service.client)
        voicebot_listener.start()
        app.state.voicebot_listener = voicebot_listener
        logger.info("✅ Voicebot RabbitMQ listener started")
    except Exception as e:
        logger.error(f"Failed to start chatbot session sweeper / voicebot listener: {e}", exc_info=True)


@app.on_event("shutdown")
async def shutdown_event():
    global _live_call_reconciler
    global _system_load_service
    global _chatbot_session_sweeper_task
    global _website_rag_sweeper_task
    try:
        # Dialer services run independently via systemd; nothing to stop here.
        pass
    except Exception as e:
        logger.error(f"Error stopping dialer worker: {e}", exc_info=True)

    try:
        if _live_call_reconciler:
            await _live_call_reconciler.stop()
            _live_call_reconciler = None
    except Exception as e:
        logger.error(f"Error stopping live call reconciler: {e}", exc_info=True)
    try:
        if _system_load_service:
            await _system_load_service.stop()
            _system_load_service = None
    except Exception as e:
        logger.error(f"Error stopping system load service: {e}", exc_info=True)
    
    try:
        if _chatbot_session_sweeper_task:
            _chatbot_session_sweeper_task.cancel()
            try:
                await _chatbot_session_sweeper_task
            except asyncio.CancelledError:
                pass
            _chatbot_session_sweeper_task = None
        if _website_rag_sweeper_task:
            _website_rag_sweeper_task.cancel()
            try:
                await _website_rag_sweeper_task
            except asyncio.CancelledError:
                pass
            _website_rag_sweeper_task = None
    except Exception as e:
        logger.error(f"Error stopping chatbot session sweeper: {e}", exc_info=True)

    try:
        from services.chatbot_session_store import get_chatbot_session_store

        await asyncio.to_thread(get_chatbot_session_store().flush_all_sessions, status="expired")
    except Exception as e:
        logger.error(f"Error flushing chatbot sessions on shutdown: {e}", exc_info=True)

    try:
        close_connection_pool()
        if hasattr(app.state, 'voicebot_listener'):
            app.state.voicebot_listener.stop()
            logger.info("✅ Voicebot RabbitMQ listener stopped")
        logger.info("Database connection pool closed")
    except Exception as e:
        logger.error(f"Error closing database connection pool: {e}", exc_info=True)
    
    from clients.livekit_client import LiveKitClient
