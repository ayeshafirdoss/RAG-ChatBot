#!/usr/bin/env python3
"""
Ingest existing transcript JSON logs into MariaDB.

Requirements implemented:
- Exactly ONE DB record per call, uniquely identified by conversation_id
- transcript column contains ONLY conversational data in chronological order:
  [{ "role": "user|assistant", "timestamp": "<str>", "text": "<str>" }, ...]
- All other info (models, providers, token totals, costs, start/end time) stored as table columns
- No LLM/GPT generation; just parse and insert

Idempotency / no duplicates:
- Default mode is "skip": SELECT first; if conversation_id exists, do not insert again
- Optional "--mode upsert" updates the row if it already exists
"""

import argparse
import dataclasses
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from repositories.db_helper import get_db_connection, return_db_connection


TRANSCRIPT_GLOB = "transcription_*.json"


def _parse_log_datetime(value: Optional[str]) -> Optional[datetime]:
    """
    Parse timestamps like "2025-12-31 14:27:33 IST".
    Stores as naive DATETIME (timezone suffix stripped).
    """
    if not value or not isinstance(value, str):
        return None
    s = value.strip()
    if s.endswith(" IST"):
        s = s[:-4]
    if s.endswith(" UTC"):
        s = s[:-4]
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def _normalize_role(role: Optional[str]) -> Optional[str]:
    if not role:
        return None
    r = str(role).strip().lower()
    if r in ("assistant", "bot"):
        return "assistant"
    if r == "user":
        return "user"
    return None


def _build_minimal_transcript(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for it in items or []:
        role = _normalize_role(it.get("role"))
        text = it.get("transcription")
        ts = it.get("timestamp")
        if not role or not text or not str(text).strip():
            continue
        out.append(
            {
                "role": role,
                "timestamp": ts,
                "text": str(text).strip(),
            }
        )

    # Preserve log order by default. If timestamps are parseable, stable-sort by timestamp.
    def _ts_key(x: Dict[str, Any]) -> Tuple[int, str]:
        dt = _parse_log_datetime(x.get("timestamp"))
        if dt is None:
            return (1, str(x.get("timestamp") or ""))
        return (0, dt.isoformat())

    return sorted(out, key=_ts_key)


@dataclass
class CallTranscriptRow:
    conversation_id: str
    transcript: List[Dict[str, Any]]
    start_time: Optional[datetime]
    end_time: Optional[datetime]
    llm_provider: Optional[str]
    llm_model: Optional[str]
    stt_provider: Optional[str]
    stt_model: Optional[str]
    stt_language: Optional[str]
    audio_input_sample_rate_hz: Optional[int]
    audio_input_channels: Optional[int]
    tts_provider: Optional[str]
    tts_voice: Optional[str]
    input_tokens: Optional[int]
    output_tokens: Optional[int]
    total_tokens: Optional[int]
    input_cost_usd: Optional[float]
    output_cost_usd: Optional[float]
    total_cost_usd: Optional[float]


def _safe_int(v: Any) -> Optional[int]:
    if v is None:
        return None
    try:
        return int(v)
    except Exception:
        return None


def _safe_float(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        return float(v)
    except Exception:
        return None


def parse_transcript_file(path: Path) -> CallTranscriptRow:
    data = json.loads(path.read_text(encoding="utf-8"))
    conversation_id = str(data.get("conversation_id") or "").strip()
    if not conversation_id:
        # fallback to filename: transcription_<id>.json
        name = path.name
        if name.startswith("transcription_") and name.endswith(".json"):
            conversation_id = name[len("transcription_") : -len(".json")]
    if not conversation_id:
        raise ValueError(f"Missing conversation_id in {path}")

    transcript_items = _build_minimal_transcript(data.get("transcriptions") or [])

    start_time = _parse_log_datetime(data.get("start_time"))
    end_time = _parse_log_datetime(data.get("end_time"))

    models = data.get("models") or {}
    llm = models.get("llm") or {}
    stt = models.get("stt") or {}
    tts = models.get("tts") or {}

    summary = data.get("summary") or {}

    return CallTranscriptRow(
        conversation_id=conversation_id,
        transcript=transcript_items,
        start_time=start_time,
        end_time=end_time,
        llm_provider=(llm.get("provider") or None),
        llm_model=(llm.get("model") or None),
        stt_provider=(stt.get("provider") or None),
        stt_model=(stt.get("model") or None),
        stt_language=(stt.get("language") or None),
        audio_input_sample_rate_hz=_safe_int(stt.get("audio_input_sample_rate_hz")),
        audio_input_channels=_safe_int(stt.get("audio_input_channels")),
        tts_provider=(tts.get("provider") or None),
        tts_voice=(tts.get("voice") or None),
        input_tokens=_safe_int(summary.get("input_tokens")),
        output_tokens=_safe_int(summary.get("output_tokens")),
        total_tokens=_safe_int(summary.get("total_tokens")),
        input_cost_usd=_safe_float(summary.get("input_cost_usd")),
        output_cost_usd=_safe_float(summary.get("output_cost_usd")),
        total_cost_usd=_safe_float(summary.get("total_cost_usd")),
    )


def insert_row(conn, row: CallTranscriptRow, mode: str) -> str:
    """
    Returns: "inserted" | "skipped" | "updated"
    """
    payload = json.dumps(row.transcript, ensure_ascii=False)

    insert_sql = """
    INSERT INTO call_transcripts (
      conversation_id, transcript,
      start_time, end_time,
      llm_provider, llm_model,
      stt_provider, stt_model, stt_language, audio_input_sample_rate_hz, audio_input_channels,
      tts_provider, tts_voice,
      input_tokens, output_tokens, total_tokens,
      input_cost_usd, output_cost_usd, total_cost_usd
    ) VALUES (
      %s, %s,
      %s, %s,
      %s, %s,
      %s, %s, %s, %s, %s,
      %s, %s,
      %s, %s, %s,
      %s, %s, %s
    )
    """
    params = (
        row.conversation_id,
        payload,
        row.start_time,
        row.end_time,
        row.llm_provider,
        row.llm_model,
        row.stt_provider,
        row.stt_model,
        row.stt_language,
        row.audio_input_sample_rate_hz,
        row.audio_input_channels,
        row.tts_provider,
        row.tts_voice,
        row.input_tokens,
        row.output_tokens,
        row.total_tokens,
        row.input_cost_usd,
        row.output_cost_usd,
        row.total_cost_usd,
    )

    if mode == "skip":
        # No pre-check. If PK exists, the insert is ignored and rowcount==0.
        with conn.cursor() as cur:
            cur.execute(insert_sql.replace("INSERT INTO", "INSERT IGNORE INTO"), params)
            return "inserted" if cur.rowcount == 1 else "skipped"

    # mode == "upsert": single statement, no SELECT.
    upsert_sql = (
        insert_sql
        + """
        ON DUPLICATE KEY UPDATE
          transcript=VALUES(transcript),
          start_time=VALUES(start_time),
          end_time=VALUES(end_time),
          llm_provider=VALUES(llm_provider),
          llm_model=VALUES(llm_model),
          stt_provider=VALUES(stt_provider),
          stt_model=VALUES(stt_model),
          stt_language=VALUES(stt_language),
          audio_input_sample_rate_hz=VALUES(audio_input_sample_rate_hz),
          audio_input_channels=VALUES(audio_input_channels),
          tts_provider=VALUES(tts_provider),
          tts_voice=VALUES(tts_voice),
          input_tokens=VALUES(input_tokens),
          output_tokens=VALUES(output_tokens),
          total_tokens=VALUES(total_tokens),
          input_cost_usd=VALUES(input_cost_usd),
          output_cost_usd=VALUES(output_cost_usd),
          total_cost_usd=VALUES(total_cost_usd)
        """
    )
    with conn.cursor() as cur:
        cur.execute(upsert_sql, params)
        return "inserted" if cur.rowcount == 1 else "updated"


import pymysql

def _find_duplicate_suffix(conn, call_uuid_base):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT conversation_id FROM call_transcripts WHERE conversation_id LIKE %s", (f"{call_uuid_base}_duplicate_%",)
        )
        existing = {row[0] for row in cur.fetchall()}
        # Try TIMESTAMP for uniqueness
        for i in range(1, 10000):  # artificial cap
            new_id = f"{call_uuid_base}_duplicate_{int(time.time())}" if i == 1 else f"{call_uuid_base}_duplicate_{int(time.time())}_{i}"
            if new_id not in existing:
                return new_id
    # fallback anyway
    return f"{call_uuid_base}_duplicate_{int(time.time())}_x"

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--file",
        default="",
        help="Process only this transcript file (bypasses scanning), e.g. /path/to/transcription_<call_uuid>.json",
    )
    ap.add_argument(
        "--transcript-root",
        default="/var/www/html/livekit/logs/transcript",
        help="Root directory containing per-date transcript logs",
    )
    ap.add_argument(
        "--date",
        default="",
        help="Optional date folder (YYYY-MM-DD) to limit scanning to a single day",
    )
    ap.add_argument(
        "--mode",
        choices=("skip", "upsert"),
        default="skip",
        help="skip: do not insert if conversation_id exists; upsert: update existing row",
    )
    ap.add_argument("--limit", type=int, default=0, help="Max files to process (0 = no limit)")
    ap.add_argument("--dry-run", action="store_true", help="Parse and report, but do not write to DB")
    ap.add_argument("--continuous", action="store_true", help="Run forever; only process new/modified files")
    ap.add_argument("--interval", type=int, default=5, help="Polling interval in seconds for --continuous")
    ap.add_argument(
        "--state-file",
        default="/var/www/html/livekit/logs/transcript_ingest_state.json",
        help="State file to track last processed mtime (used in --continuous)",
    )
    args = ap.parse_args()

    root = Path(args.transcript_root)
    if args.date:
        root = root / args.date
    if not root.exists():
        raise SystemExit(f"Transcript root does not exist: {root}")

    def _load_state() -> Dict[str, Any]:
        try:
            p = Path(args.state_file)
            if not p.exists():
                return {"last_mtime": 0.0}
            return json.loads(p.read_text(encoding="utf-8")) or {"last_mtime": 0.0}
        except Exception:
            return {"last_mtime": 0.0}

    def _save_state(state: Dict[str, Any]) -> None:
        try:
            p = Path(args.state_file)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(state, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _list_candidate_files(last_mtime: float) -> List[Path]:
        # Still scans the directory tree, but only processes files newer than last_mtime.
        out: List[Path] = []
        for p in root.rglob(TRANSCRIPT_GLOB):
            try:
                mtime = p.stat().st_mtime
            except Exception:
                continue
            if mtime > last_mtime:
                out.append(p)
        out.sort(key=lambda x: x.stat().st_mtime)
        return out

    conn = get_db_connection()
    if not conn:
        raise SystemExit("DB connection failed")

    state = _load_state() if args.continuous else {"last_mtime": 0.0}
    last_mtime = float(state.get("last_mtime") or 0.0)

    def _process_batch(files: List[Path]) -> Tuple[int, int, int, int]:
        inserted = skipped = updated = failed = 0
        for p in files:
            try:
                row = parse_transcript_file(p)
                if args.dry_run:
                    # No DB existence check in dry-run; just show what we'd attempt.
                    action = "inserted" if args.mode == "skip" else "upsert"
                    print(f"{action}: {row.conversation_id} ({p})")
                    if action == "inserted":
                        inserted += 1
                    else:
                        updated += 1
                    continue

                action = insert_row(conn, row, args.mode)
                if action == "inserted":
                    inserted += 1
                elif action == "skipped":
                    skipped += 1
                else:
                    updated += 1
            except Exception as e:
                failed += 1
                print(f"FAILED: {p} -> {e}")
        return inserted, updated, skipped, failed

    try:
        if args.file:
            single_file = Path(args.file)
            if not single_file.exists():
                raise SystemExit(f"File does not exist: {single_file}")
            row = parse_transcript_file(single_file)

            base_id = row.conversation_id
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM call_transcripts WHERE conversation_id = %s",
                    (base_id,)
                )
                db_row = cur.fetchone()   # ✅ renamed
                exists = (db_row["cnt"] > 0)

            inserted_id = base_id
            if exists:
                inserted_id = _find_duplicate_suffix(conn, base_id)
                row = dataclasses.replace(row, conversation_id=inserted_id)

            action = insert_row(conn, row, args.mode)

            if not args.dry_run:
                conn.commit()
            print(f"done (file={single_file}), conversation_id={inserted_id}, action={action}")
            return 0

        if not args.continuous:
            files = sorted(root.rglob(TRANSCRIPT_GLOB))
            if args.limit and args.limit > 0:
                files = files[: args.limit]
            inserted, updated, skipped, failed = _process_batch(files)
            if not args.dry_run:
                conn.commit()
            print(f"done inserted={inserted} updated={updated} skipped={skipped} failed={failed} files={len(files)}")
            return 0

        # Continuous mode: only process files with mtime > last_mtime.
        print(f"continuous mode: root={root} interval={args.interval}s state={args.state_file} last_mtime={last_mtime}")
        while True:
            files = _list_candidate_files(last_mtime)
            if args.limit and args.limit > 0:
                files = files[: args.limit]

            if files:
                inserted, updated, skipped, failed = _process_batch(files)
                if not args.dry_run:
                    conn.commit()

                # Advance checkpoint to the newest file we saw (even if skipped/failed, to avoid loops).
                try:
                    last_mtime = max(last_mtime, max(p.stat().st_mtime for p in files))
                except Exception:
                    pass
                state["last_mtime"] = last_mtime
                _save_state(state)

                print(
                    f"batch inserted={inserted} updated={updated} skipped={skipped} failed={failed} files={len(files)} last_mtime={last_mtime}"
                )

            time.sleep(max(1, int(args.interval)))

    except KeyboardInterrupt:
        print("stopped")
        return 0
    except Exception:
        if not args.dry_run:
            conn.rollback()
        raise
    finally:
        return_db_connection(conn)


if __name__ == "__main__":
    raise SystemExit(main())


