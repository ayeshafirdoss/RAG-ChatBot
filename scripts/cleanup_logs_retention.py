#!/usr/bin/env python3
"""
Delete application logs older than N days (default 30).

Designed to run only at night (around 01:00). Systemd timer
`livekit-logs-retention.timer` schedules it; this script also refuses to
delete outside the night window unless --force is passed.

Does NOT touch call recordings (media under recordings / Incoming/recordings).

Usage:
  python3 scripts/cleanup_logs_retention.py --dry-run
  python3 scripts/cleanup_logs_retention.py --force   # allow daytime test deletes
  python3 scripts/cleanup_logs_retention.py           # normal nightly run
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

DEFAULT_RETENTION_DAYS = 30
# Local-time hours when automatic deletes are allowed (inclusive).
DEFAULT_NIGHT_HOURS = (0, 1, 2)  # midnight .. 02:xx

DEFAULT_LOG_ROOTS: Tuple[str, ...] = (
    "/var/www/html/livekit/logs",
    "/var/www/html/livekit/voicebot_logs",
    "/var/www/html/livekit/voicebot_transcriptions",
    "/var/www/html/livekit/Incoming/logs",
    "/var/www/html/livekit/Incoming/transcripts",
)

# Never delete under these trees even if misconfigured as a root.
PROTECTED_PREFIXES: Tuple[str, ...] = (
    "/var/www/html/livekit/recordings",
    "/var/www/html/livekit/Incoming/recordings",
    "/var/www/html/livekit/Incoming/recordings_staging",
)


def _load_retention_config() -> Dict[str, Any]:
    try:
        from utils.config import get_servers_config

        block = get_servers_config().get("log_retention") or {}
        return block if isinstance(block, dict) else {}
    except Exception:
        return {}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(str(raw).strip())
    except Exception:
        return default


def _is_night_window(now: Optional[datetime] = None, hours: Sequence[int] = DEFAULT_NIGHT_HOURS) -> bool:
    now = now or datetime.now()
    return int(now.hour) in {int(h) for h in hours}


def _is_protected(path: Path) -> bool:
    resolved = str(path.resolve())
    for prefix in PROTECTED_PREFIXES:
        p = str(Path(prefix).resolve())
        if resolved == p or resolved.startswith(p + os.sep):
            return True
    return False


def _iter_log_roots(cfg: Dict[str, Any], cli_roots: Optional[Sequence[str]]) -> List[Path]:
    if cli_roots:
        raw = list(cli_roots)
    else:
        env_roots = (os.environ.get("LOG_RETENTION_ROOTS") or "").strip()
        if env_roots:
            raw = [p.strip() for p in env_roots.split(",") if p.strip()]
        else:
            cfg_roots = cfg.get("roots")
            if isinstance(cfg_roots, (list, tuple)) and cfg_roots:
                raw = [str(p).strip() for p in cfg_roots if str(p).strip()]
            else:
                raw = list(DEFAULT_LOG_ROOTS)
    roots: List[Path] = []
    for item in raw:
        path = Path(item).expanduser()
        if _is_protected(path):
            print(f"[logs-retention] skip protected root: {path}")
            continue
        roots.append(path)
    return roots


def _file_mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return time.time()


def _cleanup_root(
    root: Path,
    *,
    cutoff_ts: float,
    dry_run: bool,
) -> Tuple[int, int, int]:
    """
    Delete files with mtime older than cutoff_ts under root.
    Then remove empty directories (bottom-up).
    Returns (files_deleted, dirs_removed, errors).
    """
    files_deleted = 0
    dirs_removed = 0
    errors = 0

    if not root.exists():
        print(f"[logs-retention] skip (missing): {root}")
        return files_deleted, dirs_removed, errors
    if not root.is_dir():
        print(f"[logs-retention] skip (not dir): {root}")
        return files_deleted, dirs_removed, errors
    if _is_protected(root):
        print(f"[logs-retention] skip protected: {root}")
        return files_deleted, dirs_removed, errors

    # Collect files first so we can delete safely while walking.
    old_files: List[Path] = []
    try:
        for dirpath, _dirnames, filenames in os.walk(root):
            base = Path(dirpath)
            if _is_protected(base):
                continue
            for name in filenames:
                path = base / name
                try:
                    if _file_mtime(path) < cutoff_ts:
                        old_files.append(path)
                except OSError:
                    errors += 1
    except OSError as exc:
        print(f"[logs-retention] walk error {root}: {exc}")
        return files_deleted, dirs_removed, errors + 1

    for path in old_files:
        print(f"[logs-retention] delete file: {path}")
        files_deleted += 1
        if dry_run:
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            errors += 1
            print(f"[logs-retention] ERROR unlink {path}: {exc}")

    # Remove empty directories bottom-up (never remove the root itself).
    try:
        for dirpath, dirnames, filenames in os.walk(root, topdown=False):
            base = Path(dirpath)
            if base == root.resolve() or base == root:
                continue
            if _is_protected(base):
                continue
            try:
                if any(base.iterdir()):
                    continue
            except OSError:
                continue
            print(f"[logs-retention] remove empty dir: {base}")
            dirs_removed += 1
            if dry_run:
                continue
            try:
                base.rmdir()
            except OSError as exc:
                errors += 1
                print(f"[logs-retention] ERROR rmdir {base}: {exc}")
    except OSError as exc:
        print(f"[logs-retention] empty-dir walk error {root}: {exc}")
        errors += 1

    return files_deleted, dirs_removed, errors


def main(argv: Optional[Sequence[str]] = None) -> int:
    cfg = _load_retention_config()
    default_days = int(cfg.get("days") or _env_int("LOG_RETENTION_DAYS", DEFAULT_RETENTION_DAYS))
    night_hours_cfg = cfg.get("night_hours")
    if isinstance(night_hours_cfg, (list, tuple)) and night_hours_cfg:
        night_hours = tuple(int(h) for h in night_hours_cfg)
    else:
        night_hours = DEFAULT_NIGHT_HOURS

    ap = argparse.ArgumentParser(description="Delete LiveKit stack logs older than N days (nightly).")
    ap.add_argument("--dry-run", action="store_true", help="Print actions only; do not delete")
    ap.add_argument(
        "--force",
        action="store_true",
        help="Allow deletes outside the night window (for manual/testing runs)",
    )
    ap.add_argument(
        "--retention-days",
        type=int,
        default=default_days,
        help=f"Keep logs this many days (default: servers.yaml log_retention.days or {DEFAULT_RETENTION_DAYS})",
    )
    ap.add_argument(
        "--root",
        action="append",
        dest="roots",
        help="Log root to clean (repeatable). Default: servers.yaml log_retention.roots",
    )
    args = ap.parse_args(list(argv) if argv is not None else None)

    if cfg.get("enabled") is False and not args.force:
        print("[logs-retention] disabled in servers.yaml → log_retention.enabled=false")
        return 0

    now = datetime.now()
    if not args.dry_run and not args.force and not _is_night_window(now, night_hours):
        print(
            f"[logs-retention] REFUSING delete outside night window "
            f"(local hour={now.hour}, allowed={list(night_hours)}). "
            f"Use --force to override, or wait for the 01:00 timer."
        )
        return 2

    retention_days = max(1, int(args.retention_days))
    cutoff_ts = time.time() - (retention_days * 86400)
    cutoff_iso = datetime.fromtimestamp(cutoff_ts).isoformat(timespec="seconds")
    roots = _iter_log_roots(cfg, args.roots)

    print(
        f"[logs-retention] start now={now.isoformat(timespec='seconds')} "
        f"retention_days={retention_days} cutoff={cutoff_iso} "
        f"dry_run={args.dry_run} force={args.force} roots={len(roots)}"
    )

    total_files = 0
    total_dirs = 0
    total_errors = 0
    for root in roots:
        print(f"[logs-retention] scanning: {root}")
        files_deleted, dirs_removed, errors = _cleanup_root(
            root, cutoff_ts=cutoff_ts, dry_run=args.dry_run
        )
        total_files += files_deleted
        total_dirs += dirs_removed
        total_errors += errors
        print(
            f"[logs-retention] root done {root}: "
            f"files={files_deleted} empty_dirs={dirs_removed} errors={errors}"
        )

    print(
        f"[logs-retention] done: files={total_files} empty_dirs={total_dirs} "
        f"errors={total_errors} dry_run={args.dry_run}"
    )
    return 1 if total_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
