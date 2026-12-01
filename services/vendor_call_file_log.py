"""Per-call live logs under /var/www/html/logs/vendor/{incoming|outgoing}/...

Mirrors the same logger lines shown in journalctl (livekit-agent / adapter)
into a file for each call:

  /var/www/html/logs/vendor/{incoming|outgoing}/{YYYY}/{MM}/{DD}/{caller}/{call_sid}.log
"""
from __future__ import annotations

import contextvars
import logging
import os
import re
import shutil
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

VENDOR_LOGS_ROOT = Path(
    os.getenv("VENDOR_CALL_LOGS_ROOT", "/var/www/html/livekit/logs/vendor")
)


def _vendor_call_log_enabled() -> bool:
    """Prefer config/config.yaml → logs.vendor.enabled; env is optional override."""
    try:
        from utils.config import is_vendor_call_log_enabled

        return bool(is_vendor_call_log_enabled())
    except Exception:
        return str(os.getenv("VENDOR_CALL_LOG_ENABLED", "0")).strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }


def _vendor_logs_root() -> Path:
    try:
        from utils.config import get_vendor_call_logs_root

        return Path(get_vendor_call_logs_root())
    except Exception:
        return Path(
            os.getenv("VENDOR_CALL_LOGS_ROOT", "/var/www/html/livekit/logs/vendor")
        )

_CALL_SID: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "vendor_call_log_sid", default=None
)
_HANDLE: contextvars.ContextVar[Optional["VendorCallLogHandle"]] = contextvars.ContextVar(
    "vendor_call_log_handle", default=None
)

_PHONE_RE = re.compile(r"\D+")


def _normalize_caller(number: Optional[str]) -> str:
    digits = _PHONE_RE.sub("", str(number or ""))
    return digits or "unknown"


def vendor_call_log_path(
    *,
    direction: str,
    caller_number: Optional[str],
    call_sid: str,
    when: Optional[datetime] = None,
    tenant_id: Optional[str] = None,
    did_number: Optional[str] = None,
) -> Path:
    now = when or datetime.now(IST)
    side = "outgoing" if str(direction or "").strip().lower() in {
        "outgoing",
        "outbound",
        "out",
    } else "incoming"
    caller = _normalize_caller(caller_number)
    # Avoid root-owned logs/vendor/unknown (agent runs as dtel and cannot write there).
    tenant = str(tenant_id or "").strip() or "_pending"
    if tenant.lower() in {"unknown", "none", "null"}:
        tenant = "_pending"
    did = _normalize_caller(did_number) if did_number else caller
    if not did or did.lower() == "unknown":
        did = "_pending"
    try:
        from utils.config import build_vendor_log_dir

        directory = Path(
            build_vendor_log_dir(
                tenant_id=tenant,
                direction=side,
                did=did,
                phone=caller if caller and caller.lower() != "unknown" else "_pending",
                when=now,
            )
        )
        return directory / f"{call_sid}.log"
    except Exception:
        root = _vendor_logs_root()
        return (
            root
            / tenant
            / side
            / did
            / f"{now.year:04d}"
            / f"{now.month:02d}"
            / f"{now.day:02d}"
            / (caller if caller and caller.lower() != "unknown" else "_pending")
            / f"{call_sid}.log"
        )


class _CallSidFilter(logging.Filter):
    def __init__(self, call_sid: str) -> None:
        super().__init__()
        self.call_sid = str(call_sid or "")

    def filter(self, record: logging.LogRecord) -> bool:
        if not self.call_sid:
            return False
        ctx_sid = _CALL_SID.get()
        if ctx_sid and ctx_sid == self.call_sid:
            return True
        extra = getattr(record, "call_sid", None)
        if extra and str(extra) == self.call_sid:
            return True
        try:
            msg = record.getMessage()
        except Exception:
            msg = str(getattr(record, "msg", "") or "")
        return self.call_sid in msg


class _RehomeFileHandler(logging.Handler):
    """File handler whose path can be moved once the caller number is known."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = Path(path)
        self._fh = None
        self._io_lock = threading.Lock()
        self._open_unlocked()

    def _open_unlocked(self) -> None:
        parent = self.path.parent
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            # Fall back to a world-writable pending folder under vendor root.
            root = _vendor_logs_root()
            pending_dir = root / "_pending"
            pending_dir.mkdir(parents=True, exist_ok=True)
            try:
                pending_dir.chmod(0o777)
            except OSError:
                pass
            self.path = pending_dir / self.path.name
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "a", encoding="utf-8")

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
            with self._io_lock:
                if self._fh is None:
                    self._open_unlocked()
                self._fh.write(line + "\n")
                self._fh.flush()
        except Exception:
            self.handleError(record)

    def rehome(self, new_path: Path) -> Path:
        new_path = Path(new_path)
        with self._io_lock:
            if self._fh is not None:
                try:
                    self._fh.flush()
                    self._fh.close()
                except Exception:
                    pass
                self._fh = None
            new_path.parent.mkdir(parents=True, exist_ok=True)
            if self.path != new_path and self.path.exists():
                if not new_path.exists():
                    shutil.move(str(self.path), str(new_path))
                else:
                    with self.path.open("r", encoding="utf-8") as src, new_path.open(
                        "a", encoding="utf-8"
                    ) as dst:
                        shutil.copyfileobj(src, dst)
                    try:
                        self.path.unlink()
                    except OSError:
                        pass
            self.path = new_path
            self._open_unlocked()
        return self.path

    def close(self) -> None:
        with self._io_lock:
            if self._fh is not None:
                try:
                    self._fh.flush()
                    self._fh.close()
                except Exception:
                    pass
                self._fh = None
        super().close()


@dataclass
class VendorCallLogHandle:
    call_sid: str
    direction: str
    caller: str
    path: Path
    handler: _RehomeFileHandler
    tokens: list = field(default_factory=list)
    tenant_id: str = "unknown"
    did_number: str = "unknown"


def start_vendor_call_log(
    *,
    direction: str,
    call_sid: str,
    caller_number: Optional[str] = None,
    tenant_id: Optional[str] = None,
    did_number: Optional[str] = None,
) -> Optional[VendorCallLogHandle]:
    # Source of truth: config/config.yaml → logs.vendor.enabled
    if not _vendor_call_log_enabled():
        return None
    sid = str(call_sid or "").strip()
    if not sid:
        return None
    global VENDOR_LOGS_ROOT
    VENDOR_LOGS_ROOT = _vendor_logs_root()
    path = vendor_call_log_path(
        direction=direction,
        caller_number=caller_number,
        call_sid=sid,
        tenant_id=tenant_id,
        did_number=did_number,
    )
    try:
        handler = _RehomeFileHandler(path)
    except OSError as exc:
        fallback_root = Path("/var/www/html/livekit/logs/vendor")
        logging.getLogger("vendor_call_log").warning(
            "Cannot write %s (%s); falling back to %s", path, exc, fallback_root
        )
        VENDOR_LOGS_ROOT = fallback_root
        path = vendor_call_log_path(
            direction=direction,
            caller_number=caller_number,
            call_sid=sid,
            tenant_id=tenant_id,
            did_number=did_number,
        )
        try:
            handler = _RehomeFileHandler(path)
        except OSError as exc2:
            logging.getLogger("vendor_call_log").warning(
                "Vendor call log disabled for %s: %s", sid, exc2
            )
            return None
    handler.setLevel(logging.DEBUG)
    handler.addFilter(_CallSidFilter(sid))
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s:%(name)s:%(message)s")
    )
    logging.getLogger().addHandler(handler)

    handle = VendorCallLogHandle(
        call_sid=sid,
        direction="outgoing"
        if str(direction or "").strip().lower()
        in {"outgoing", "outbound", "out"}
        else "incoming",
        caller=_normalize_caller(caller_number),
        path=path,
        handler=handler,
        tenant_id=str(tenant_id or "_pending"),
        did_number=(
            _normalize_caller(did_number)
            if did_number
            else "_pending"
        ),
    )
    handle.tokens = [
        _CALL_SID.set(sid),
        _HANDLE.set(handle),
    ]
    logging.getLogger("vendor_call_log").info(
        "[%s] Vendor call log → %s", sid, path
    )
    return handle


def update_vendor_call_caller(
    handle: Optional[VendorCallLogHandle],
    caller_number: Optional[str],
) -> Optional[Path]:
    target = handle or _HANDLE.get()
    if target is None or target.handler is None:
        return None
    caller = _normalize_caller(caller_number)
    if not caller or caller == target.caller:
        return target.path
    new_path = vendor_call_log_path(
        direction=target.direction,
        caller_number=caller,
        call_sid=target.call_sid,
        tenant_id=getattr(target, "tenant_id", None),
        did_number=getattr(target, "did_number", None),
    )
    target.path = target.handler.rehome(new_path)
    target.caller = caller
    logging.getLogger("vendor_call_log").info(
        "[%s] Vendor call log moved → %s", target.call_sid, target.path
    )
    return target.path


def update_vendor_call_scope(
    handle: Optional[VendorCallLogHandle],
    *,
    caller_number: Optional[str] = None,
    tenant_id: Optional[str] = None,
    did_number: Optional[str] = None,
) -> Optional[Path]:
    """Rehome the per-call log once tenant / DID / phone are known."""
    target = handle or _HANDLE.get()
    if target is None or target.handler is None:
        return None
    caller = _normalize_caller(caller_number) if caller_number is not None else target.caller
    tenant = str(tenant_id or target.tenant_id or "unknown").strip() or "unknown"
    did = (
        _normalize_caller(did_number)
        if did_number is not None
        else (target.did_number or "unknown")
    )
    if (
        caller == target.caller
        and tenant == target.tenant_id
        and did == target.did_number
    ):
        return target.path
    new_path = vendor_call_log_path(
        direction=target.direction,
        caller_number=caller,
        call_sid=target.call_sid,
        tenant_id=tenant,
        did_number=did,
    )
    target.path = target.handler.rehome(new_path)
    target.caller = caller
    target.tenant_id = tenant
    target.did_number = did
    logging.getLogger("vendor_call_log").info(
        "[%s] Vendor call log scoped → %s", target.call_sid, target.path
    )
    return target.path


def stop_vendor_call_log(handle: Optional[VendorCallLogHandle] = None) -> None:
    target = handle or _HANDLE.get()
    if target is None:
        return
    root = logging.getLogger()
    try:
        root.removeHandler(target.handler)
    except Exception:
        pass
    try:
        target.handler.close()
    except Exception:
        pass
    if handle is None or _HANDLE.get() is target:
        try:
            _CALL_SID.set(None)
            _HANDLE.set(None)
        except Exception:
            pass
