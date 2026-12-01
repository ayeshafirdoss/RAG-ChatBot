"""
Campaign Queue Refiller (Redis runtime queue)

Responsibilities:
- Read active campaign IDs from Redis (fast state)
- Keep Redis queue filled per campaign:
  - If queue is empty/low, claim numbers FROM convoxccs_mobile_numbers where to_be_dialed=1
  - On claim: mark mobile_numbers.to_be_dialed=0 and status='queued'
  - Push claimed rows into Redis queue

Target behavior (per campaign):
- If queue has <= 0 rows: claim up to 100
- If queue has <= 50 rows: claim up to 50 more

This is a long-running process meant to be managed by systemd.
"""

import asyncio
import logging
import os
import signal
from typing import Optional

from repositories.mobile_repository import MobileRepository
from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)


def _raise_nofile_limit() -> None:
    """Best-effort increase of RLIMIT_NOFILE for long-running queue workers."""
    try:
        import resource

        target = int(os.environ.get("NOFILE_SOFT_LIMIT", "65535") or "65535")
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        new_soft = min(max(soft, target), hard)
        if new_soft != soft:
            resource.setrlimit(resource.RLIMIT_NOFILE, (new_soft, hard))
        logger.info("RLIMIT_NOFILE soft=%s hard=%s (target=%s)", new_soft, hard, target)
    except Exception as e:
        logger.warning("Unable to adjust RLIMIT_NOFILE: %s", e)


class CampaignQueueRefiller:
    def __init__(
        self,
        poll_interval_sec: float = 1.0,
        initial_fill: int = 500,
        refill_threshold: int = 200,
        refill_amount: int = 300,
    ):
        self.redis = get_redis_service()
        self.mobile_repo = MobileRepository()

        self.poll_interval_sec = float(poll_interval_sec)
        self.initial_fill = int(initial_fill)
        self.refill_threshold = int(refill_threshold)
        self.refill_amount = int(refill_amount)

        self._running = False

    async def run(self):
        self._running = True
        last_heartbeat = 0.0
        logger.info(
            "CampaignQueueRefiller started "
            f"(poll={self.poll_interval_sec}s, initial_fill={self.initial_fill}, "
            f"threshold={self.refill_threshold}, refill_amount={self.refill_amount})"
        )

        while self._running:
            try:
                active_campaigns = self.redis.get_active_campaigns()
                # Always consider NULL campaign as well (optional)
                if os.environ.get("DIALER_INCLUDE_NULL_CAMPAIGN", "0") == "1":
                    active_campaigns = list(set(active_campaigns + [None]))  # type: ignore[list-item]

                if not active_campaigns:
                    await asyncio.sleep(self.poll_interval_sec)
                    continue

                now = asyncio.get_event_loop().time()
                if now - last_heartbeat >= 5.0:
                    logger.info(f"heartbeat active_campaigns={active_campaigns}")
                    last_heartbeat = now

                for cid in active_campaigns:
                    queue_key = self.redis.get_queue_key(cid)
                    qlen = int(self.redis.get_queue_length(queue_key) or 0)
                    claim_n = 0
                    if qlen <= 0:
                        claim_n = self.initial_fill
                    elif qlen <= self.refill_threshold:
                        desired = self.initial_fill
                        claim_n = max(0, desired - qlen)
                        if claim_n == 0:
                            claim_n = self.refill_amount

                    if claim_n <= 0:
                        continue

                    claimed = await self.mobile_repo.claim_numbers_for_dial_queue(cid, claim_n)  # type: ignore[arg-type]
                    if not claimed:
                        logger.info(f"campaign={cid} queue_len={qlen} claim_n={claim_n} claimed=0")
                        continue

                    items = [
                        {
                            "campaign_id": r.get("campaign_id"),
                            "mobile_number_id": r["id"],
                            "mobile_number": r["mobile_number"],
                            "custom_fields": r.get("custom_fields"),
                            "list_id": r.get("list_id"),
                            "queued_at": asyncio.get_event_loop().time(),
                        }
                        for r in claimed
                    ]
                    pushed = self.redis.push_batch_to_queue(queue_key, items)
                    if pushed != len(items):
                        ids = [r["id"] for r in claimed]
                        await self.mobile_repo.reset_numbers_to_pending(ids)
                        logger.error(
                            f"campaign={cid} queue_len={qlen} claimed={len(items)} pushed={pushed} -> reverted"
                        )
                        continue

                    logger.info(f"campaign={cid} queue_len={qlen} claimed={len(claimed)} pushed={pushed}")

            except Exception as e:
                logger.error(f"Refiller loop error: {e}", exc_info=True)

            await asyncio.sleep(self.poll_interval_sec)

        logger.info("CampaignQueueRefiller stopped")

    def stop(self):
        self._running = False


def _setup_logging():
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    log_file = os.environ.get("LOG_FILE")
    handlers = []
    if log_file:
        try:
            from pathlib import Path
            Path(log_file).parent.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.FileHandler(log_file))
        except Exception:
            handlers = []
    handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=handlers,
    )


async def _main():
    _setup_logging()
    _raise_nofile_limit()
    refiller = CampaignQueueRefiller(
        poll_interval_sec=float(os.environ.get("QUEUE_REFILL_POLL_SEC", "1.0") or "1.0"),
        initial_fill=int(os.environ.get("QUEUE_INITIAL_FILL", "500") or "500"),
        refill_threshold=int(os.environ.get("QUEUE_REFILL_THRESHOLD", "200") or "200"),
        refill_amount=int(os.environ.get("QUEUE_REFILL_AMOUNT", "300") or "300"),
    )

    loop = asyncio.get_running_loop()

    def _handle_signal(sig):
        logger.info(f"Received signal {sig}, stopping...")
        refiller.stop()

    for s in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(s, lambda s=s: _handle_signal(s))
        except NotImplementedError:
            pass

    await refiller.run()


if __name__ == "__main__":
    asyncio.run(_main())
