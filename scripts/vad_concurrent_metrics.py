#!/usr/bin/env python3
"""
Concurrent G.711 bulk-connect load test + health/CPU metrics.

Fires N parallel POSTs to /Calls/bulk-connect (unique To numbers), samples
CPU/load while calls run, then reports invite/answer/end, audio quality,
recordings, DB status, and CPU summary.

Examples:
  # 700 concurrent to VAD Mediant (auto-login)
  ./venv/bin/python scripts/vad_concurrent_metrics.py --n 700 \\
      --mediant 192.168.75.118 --from-did 6747197693

  # Reuse an existing token; skip dial, only analyze prior report
  BULK_TOKEN='...' ./venv/bin/python scripts/vad_concurrent_metrics.py \\
      --report /tmp/vad_700_concurrent_report.json --analyze-only

  # Custom To prefix (unique numbers: {prefix}00001 .. {prefix}00N)
  ./venv/bin/python scripts/vad_concurrent_metrics.py --n 50 --to-prefix 99912
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse, urlunparse

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_API = "http://convoxbots.deepijatel.in/api/v1/Accounts/convox/Calls/bulk-connect"
DEFAULT_LOGIN = "http://convoxbots.deepijatel.in/api/v1/auth/external/login"
DEFAULT_WS = "wss://convoxbots.deepijatel.in/dummy-ws/ws"
DEFAULT_BRIDGE_LOG = str(ROOT / "logs" / "g711_bridge.log")
DEFAULT_REC_ROOT = str(ROOT / "Incoming" / "recordings")
DEFAULT_BRIDGE_HEALTH = "http://127.0.0.1:5091/health"
UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
)


# ---------------------------------------------------------------------------
# Auth / HTTP
# ---------------------------------------------------------------------------

def _login_url(api_url: str, explicit: str) -> str:
    if explicit.strip():
        return explicit.strip()
    try:
        p = urlparse(api_url)
        return urlunparse((p.scheme, p.netloc, "/api/v1/auth/external/login", "", "", ""))
    except Exception:
        return DEFAULT_LOGIN


def fetch_token(api_url: str, login_url: str, user: str, password: str, timeout: float) -> str:
    env = (os.environ.get("BULK_TOKEN") or "").strip()
    if env.lower().startswith("bearer "):
        env = env[7:].strip()
    if env:
        return env

    url = _login_url(api_url, login_url)
    basic = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
    body = json.dumps({"username": user, "password": password}).encode()
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    print(f"login {url} user={user} ...")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    token = str(payload.get("access_token") or payload.get("token") or "").strip()
    if not token:
        raise SystemExit(f"no access_token in login response: {payload}")
    print(f"login ok token_len={len(token)} expires={payload.get('token_expires_at')}")
    return token


def dial_one(
    *,
    api: str,
    token: str,
    client_id: str,
    from_did: str,
    to: str,
    mode: str,
    mediant: str,
    ws: str,
    bot_id: str,
    seq: int,
    batch_ts: int,
    timeout: float,
    test_tag: str,
) -> Dict[str, Any]:
    body: Dict[str, Any] = {
        "ClientId": client_id,
        "From": from_did,
        "To": to,
        "Mode": mode,
        "WebsocketUrl": ws,
        "custom_field": {"bot_id": bot_id, "test": test_tag, "seq": seq},
    }
    if mediant:
        body["MediantHost"] = mediant
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        api,
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Idempotency-Key": f"{test_tag}-{batch_ts}-{seq}-{to}",
        },
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
            ms = (time.perf_counter() - t0) * 1000
            sid = (payload.get("Calls") or {}).get("Sid")
            return {
                "ok": 200 <= resp.status < 300,
                "i": seq,
                "to": to,
                "http": resp.status,
                "status": payload.get("status") or payload.get("reason"),
                "sid": sid,
                "ms": round(ms, 1),
                "active": payload.get("active_calls"),
                "available": payload.get("available_channels"),
                "queue_depth": payload.get("queue_depth"),
                "reason": payload.get("reason"),
            }
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        ms = (time.perf_counter() - t0) * 1000
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw[:400]}
        return {
            "ok": False,
            "i": seq,
            "to": to,
            "http": e.code,
            "status": payload.get("status") or payload.get("reason") or "http_error",
            "sid": None,
            "ms": round(ms, 1),
            "body": payload,
            "reason": payload.get("reason"),
            "active": payload.get("active_calls"),
            "available": payload.get("available_channels"),
        }
    except Exception as e:
        return {
            "ok": False,
            "i": seq,
            "to": to,
            "http": 0,
            "status": "error",
            "sid": None,
            "ms": round((time.perf_counter() - t0) * 1000, 1),
            "body": {"error": str(e)},
        }


# ---------------------------------------------------------------------------
# CPU sampler
# ---------------------------------------------------------------------------

def _pgrep_pids(pattern: str) -> List[int]:
    try:
        out = subprocess.check_output(["pgrep", "-f", pattern], text=True)
        return [int(x) for x in out.split() if x.strip().isdigit()]
    except Exception:
        return []


def _ps_cpu_rss(pids: List[int]) -> Tuple[float, float]:
    if not pids:
        return 0.0, 0.0
    try:
        out = subprocess.check_output(
            ["ps", "-o", "pcpu=", "rss=", "-p", ",".join(str(p) for p in pids)],
            text=True,
        )
    except Exception:
        return 0.0, 0.0
    cpu = rss = 0.0
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            try:
                cpu += float(parts[0])
                rss += float(parts[1])
            except ValueError:
                pass
    return cpu, rss / 1024.0  # MB


def _top_cpu_used() -> float:
    try:
        out = subprocess.check_output(["top", "-bn1"], text=True, stderr=subprocess.DEVNULL)
        for line in out.splitlines():
            if line.startswith("%Cpu"):
                # "%Cpu(s):  3.2 us,  1.1 sy, ..."
                nums = re.findall(r"([\d.]+)", line)
                if len(nums) >= 2:
                    return float(nums[0]) + float(nums[1])  # us + sy
    except Exception:
        pass
    return 0.0


def _mem_avail_mb() -> int:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except Exception:
        pass
    return 0


def _nproc() -> int:
    try:
        return int(subprocess.check_output(["nproc"], text=True).strip())
    except Exception:
        return os.cpu_count() or 1


class CpuSampler:
    def __init__(self, out_path: Path, interval: float = 2.0) -> None:
        self.out_path = out_path
        self.interval = interval
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.bridge_pids = _pgrep_pids("Incoming/g711_ws_bridge.py")
        self.api_pids = _pgrep_pids("/var/www/html/livekit/main.py") or _pgrep_pids("livekit/main.py")
        self.worker_pids = _pgrep_pids("bulk_dial_worker_service")
        self.sngrep_pids = _pgrep_pids("^sngrep$|[/ ]sngrep$")

    def start(self) -> None:
        self.out_path.write_text("")
        self._thread = threading.Thread(target=self._run, name="cpu-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _sample(self, i: int) -> Dict[str, Any]:
        load = " ".join(Path("/proc/loadavg").read_text().split()[:3])
        bcpu, brss = _ps_cpu_rss(self.bridge_pids)
        acpu, arss = _ps_cpu_rss(self.api_pids)
        wcpu, wrss = _ps_cpu_rss(self.worker_pids)
        scpu, _ = _ps_cpu_rss(self.sngrep_pids)
        row = {
            "t": datetime.now().isoformat(timespec="seconds"),
            "i": i,
            "load": load,
            "cpu_used_approx": round(_top_cpu_used(), 1),
            "mem_avail_mb": _mem_avail_mb(),
            "bridge_cpu": round(bcpu, 1),
            "bridge_rss_mb": round(brss, 1),
            "api_cpu": round(acpu, 1),
            "api_rss_mb": round(arss, 1),
            "worker_cpu": round(wcpu, 1),
            "worker_rss_mb": round(wrss, 1),
            "sngrep_cpu": round(scpu, 1),
            "bridge_pids": self.bridge_pids,
            "api_pids": self.api_pids,
            "worker_pids": self.worker_pids,
        }
        with self.out_path.open("a") as f:
            f.write(json.dumps(row) + "\n")
        return row

    def _run(self) -> None:
        i = 0
        while not self._stop.is_set():
            i += 1
            try:
                self._sample(i)
            except Exception as e:
                with self.out_path.open("a") as f:
                    f.write(json.dumps({"t": datetime.now().isoformat(), "error": str(e)}) + "\n")
            self._stop.wait(self.interval)


def _pct(vals: List[float]) -> Optional[Dict[str, float]]:
    if not vals:
        return None
    vals = sorted(vals)
    def q(p: float) -> float:
        return vals[int(round((len(vals) - 1) * p))]
    return {
        "min": round(vals[0], 2),
        "p50": round(q(0.5), 2),
        "p95": round(q(0.95), 2),
        "max": round(vals[-1], 2),
        "avg": round(sum(vals) / len(vals), 2),
    }


def summarize_cpu(samples_path: Path) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    if samples_path.exists():
        for line in samples_path.read_text().splitlines():
            try:
                o = json.loads(line)
            except Exception:
                continue
            if "i" in o:
                rows.append(o)
    loads = [float(str(r["load"]).split()[0]) for r in rows if r.get("load")]
    return {
        "cores": _nproc(),
        "samples": len(rows),
        "load1": _pct(loads),
        "system_cpu_used_pct": _pct([float(r.get("cpu_used_approx") or 0) for r in rows]),
        "bridge_pcpu_lifetime": _pct([float(r.get("bridge_cpu") or 0) for r in rows]),
        "api_pcpu_lifetime": _pct([float(r.get("api_cpu") or 0) for r in rows]),
        "worker_pcpu_lifetime": _pct([float(r.get("worker_cpu") or 0) for r in rows]),
        "bridge_rss_mb": _pct([float(r.get("bridge_rss_mb") or 0) for r in rows]),
        "sngrep_pcpu_lifetime": _pct([float(r.get("sngrep_cpu") or 0) for r in rows]),
        "mem_avail_mb": _pct([float(r.get("mem_avail_mb") or 0) for r in rows]),
        "note": (
            "ps %CPU is process lifetime average (diluted for long-lived procs). "
            "system_cpu_used_pct from top is a better instantaneous signal. "
            "sngrep can inflate loadavg if left running."
        ),
    }


# ---------------------------------------------------------------------------
# Bridge log / recordings / DB analysis
# ---------------------------------------------------------------------------

def parse_bridge_log(
    log_path: Path,
    sidset: Set[str],
    mediant: str = "",
) -> Dict[str, Any]:
    if not log_path.exists():
        return {"error": f"missing log {log_path}"}

    try:
        proc = subprocess.run(
            [
                "rg",
                "-N",
                r"outbound INVITE call_sid=|outbound answered call_sid=|call end call_sid=|WAV saved .*[0-9a-f-]{36}\.wav",
                str(log_path),
            ],
            capture_output=True,
            text=True,
        )
        lines = proc.stdout.splitlines()
    except FileNotFoundError:
        # fallback: scan file (slower)
        lines = [
            ln
            for ln in log_path.read_text(errors="replace").splitlines()
            if ("outbound INVITE" in ln or "outbound answered" in ln or "call end" in ln or "WAV saved" in ln)
        ]

    seen_inv: Set[str] = set()
    seen_ans: Set[str] = set()
    seen_end: Set[str] = set()
    seen_wav: Set[str] = set()
    vad_inv = 0
    reasons: Counter = Counter()
    quality: Counter = Counter()
    bot_chunks: List[int] = []
    caller_rtp: List[int] = []
    peer = (mediant or "").strip()

    for line in lines:
        m = UUID_RE.search(line)
        if not m:
            continue
        s = m.group(0)
        if s not in sidset:
            continue
        if "outbound INVITE" in line:
            if s not in seen_inv:
                seen_inv.add(s)
                if peer and peer in line:
                    vad_inv += 1
        elif "outbound answered" in line:
            seen_ans.add(s)
        elif "call end" in line:
            if s not in seen_end:
                seen_end.add(s)
                m2 = re.search(
                    r"reason=(\S+) audio_quality=(\S+) \(([^)]*)\) bot_chunks=(\d+) caller_rtp=(\d+)",
                    line,
                )
                if m2:
                    reasons[m2.group(1)] += 1
                    quality[m2.group(2)] += 1
                    bot_chunks.append(int(m2.group(4)))
                    caller_rtp.append(int(m2.group(5)))
        elif "WAV saved" in line:
            seen_wav.add(s)

    return {
        "invite": len(seen_inv),
        "invite_to_mediant": vad_inv,
        "answered": len(seen_ans),
        "ended": len(seen_end),
        "wav_log": len(seen_wav),
        "end_reasons": dict(reasons),
        "audio_quality": dict(quality),
        "bot_chunks_avg": round(sum(bot_chunks) / len(bot_chunks), 1) if bot_chunks else None,
        "caller_rtp_avg": round(sum(caller_rtp) / len(caller_rtp), 1) if caller_rtp else None,
        "caller_rtp_zero": sum(1 for x in caller_rtp if x == 0),
        "missing_invite": sorted(sidset - seen_inv)[:10],
        "missing_answer": sorted(seen_inv - seen_ans)[:10],
        "missing_end": sorted(seen_ans - seen_end)[:10],
        "seen_end": seen_end,
        "seen_ans": seen_ans,
        "seen_inv": seen_inv,
    }


def count_recordings(rec_root: Path, from_did: str, to_prefix: str, sids: List[str]) -> int:
    """Count WAVs under .../outbound/{from}/YYYY/MM/DD/{to_prefix}*/{sid}.wav"""
    sidset = set(sids)
    found = 0
    # Prefer date-scoped glob
    today = datetime.now().strftime("%Y/%m/%d")
    patterns = [
        f"*/outbound/{from_did}/{today}/{to_prefix}*/**/*.wav",
        f"*/outbound/{from_did}/*/*/*/{to_prefix}*/**/*.wav",
    ]
    seen_files: Set[str] = set()
    for pat in patterns:
        for p in rec_root.glob(pat):
            if p.stem in sidset and p.stem not in seen_files:
                seen_files.add(p.stem)
                found += 1
        if found:
            break
    if found < len(sids):
        # fallback: rglob by sid (slower, only missing)
        missing = sidset - seen_files
        for s in list(missing)[:]:
            matches = list(rec_root.rglob(f"{s}.wav"))
            if matches:
                found += 1
                seen_files.add(s)
    return found


def query_db(sids: List[str]) -> Dict[str, Any]:
    try:
        sys.path.insert(0, str(ROOT))
        from utils.config import get_database_config  # type: ignore
        import pymysql  # type: ignore
    except Exception as e:
        return {"error": f"db unavailable: {e}"}

    try:
        cfg = get_database_config()
        conn = pymysql.connect(
            host=cfg["host"],
            port=int(cfg.get("port") or 3306),
            user=cfg["user"],
            password=cfg["password"],
            database=cfg["database"],
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=True,
        )
    except Exception as e:
        return {"error": f"db connect failed: {e}"}

    db_status: Counter = Counter()
    db_hangup: Counter = Counter()
    db_rec = 0
    talks: List[int] = []
    try:
        with conn.cursor() as cur:
            for i in range(0, len(sids), 100):
                chunk = sids[i : i + 100]
                fmt = ",".join(["%s"] * len(chunk))
                cur.execute(
                    f"""
                    SELECT call_sid, call_status, hangup_cause, answer_duration,
                           (call_recording IS NOT NULL AND call_recording != '') AS has_rec
                    FROM convoxccs_call_details
                    WHERE call_sid IN ({fmt})
                    """,
                    chunk,
                )
                for r in cur.fetchall():
                    db_status[r["call_status"] or ""] += 1
                    db_hangup[r["hangup_cause"] or ""] += 1
                    if r["has_rec"]:
                        db_rec += 1
                    if r["answer_duration"] is not None:
                        talks.append(int(r["answer_duration"]))
    finally:
        conn.close()

    found = sum(db_status.values())
    return {
        "db_rows": f"{found}/{len(sids)}",
        "db_status": dict(db_status),
        "db_hangup": dict(db_hangup),
        "db_with_recording": f"{db_rec}/{found}" if found else f"0/{len(sids)}",
        "talk_sec_avg": round(sum(talks) / len(talks), 1) if talks else None,
    }


def bridge_health(url: str) -> str:
    try:
        return subprocess.run(
            ["curl", "-s", "-m", "2", url],
            capture_output=True,
            text=True,
        ).stdout.strip()
    except Exception as e:
        return str(e)


def wait_for_ends(
    log_path: Path,
    sidset: Set[str],
    timeout_s: float,
    poll_s: float,
    mediant: str = "",
) -> Dict[str, Any]:
    deadline = time.time() + timeout_s
    last: Dict[str, Any] = {}
    while time.time() < deadline:
        last = parse_bridge_log(log_path, sidset, mediant=mediant)
        ended = int(last.get("ended") or 0)
        answered = int(last.get("answered") or 0)
        invite = int(last.get("invite") or 0)
        print(
            f"  wait invite={invite} answered={answered} ended={ended}/{len(sidset)}",
            flush=True,
        )
        if ended >= len(sidset) and invite >= len(sidset):
            break
        time.sleep(poll_s)
    return last


# ---------------------------------------------------------------------------
# Dial phase
# ---------------------------------------------------------------------------

def run_dial(args: argparse.Namespace) -> Dict[str, Any]:
    token = fetch_token(
        args.api,
        args.login_url,
        args.user,
        args.password,
        args.http_timeout,
    )
    numbers = [f"{args.to_prefix}{i:05d}" for i in range(1, args.n + 1)]
    batch_ts = int(time.time())
    test_tag = args.test_tag or f"vad_{args.n}_concurrent"

    print(
        f"start N={args.n} from={args.from_did} mediant={args.mediant or '-'} "
        f"to={numbers[0]}..{numbers[-1]} workers={args.workers}",
        flush=True,
    )
    t0 = time.perf_counter()
    results: List[Dict[str, Any]] = []
    done = ok = fail = 0

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = [
            pool.submit(
                dial_one,
                api=args.api,
                token=token,
                client_id=args.client_id,
                from_did=args.from_did,
                to=to,
                mode=args.mode,
                mediant=args.mediant,
                ws=args.ws,
                bot_id=args.bot_id,
                seq=i,
                batch_ts=batch_ts,
                timeout=args.http_timeout,
                test_tag=test_tag,
            )
            for i, to in enumerate(numbers, 1)
        ]
        for fut in as_completed(futs):
            r = fut.result()
            results.append(r)
            done += 1
            if r["ok"]:
                ok += 1
            else:
                fail += 1
            if done % max(1, args.n // 14) == 0 or not r["ok"] or done <= 3 or done == args.n:
                flag = "OK" if r["ok"] else "FAIL"
                print(
                    f"[{done:03d}/{args.n}] {flag} http={r['http']} status={r.get('status')} "
                    f"to={r['to']} sid={r.get('sid')} {r['ms']}ms "
                    f"active={r.get('active')} avail={r.get('available')}",
                    flush=True,
                )

    results.sort(key=lambda x: x["i"])
    elapsed = time.perf_counter() - t0
    sids = [r["sid"] for r in results if r.get("sid")]
    actives = [r["active"] for r in results if r.get("active") is not None]
    avails = [r["available"] for r in results if r.get("available") is not None]
    report = {
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "n": args.n,
        "ok_http": ok,
        "fail_http": fail,
        "elapsed_s": round(elapsed, 2),
        "effective_cps": round(args.n / elapsed, 2) if elapsed else None,
        "status_counts": dict(Counter(r.get("status") for r in results)),
        "http_counts": {str(k): v for k, v in Counter(r.get("http") for r in results).items()},
        "max_active": max(actives) if actives else None,
        "min_available": min(avails) if avails else None,
        "mediant": args.mediant,
        "from": args.from_did,
        "to_prefix": args.to_prefix,
        "sids": sids,
        "results": results,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report))
    print(
        f"\nAPI phase done ok={ok}/{args.n} fail={fail} elapsed={elapsed:.1f}s "
        f"cps={args.n / elapsed:.1f} sids={len(sids)} -> {args.report}",
        flush=True,
    )
    return report


def _infer_to_prefix(report: Dict[str, Any], fallback: str) -> str:
    if report.get("to_prefix"):
        return str(report["to_prefix"])
    for r in report.get("results") or []:
        to = str(r.get("to") or "")
        if len(to) >= 5 and to.isdigit():
            return to[:-5]  # strip 5-digit suffix
    return fallback


def build_summary(
    report: Dict[str, Any],
    args: argparse.Namespace,
    cpu: Dict[str, Any],
    bridge: Dict[str, Any],
) -> Dict[str, Any]:
    sids: List[str] = report.get("sids") or []
    n = len(sids) or int(report.get("n") or 0)
    to_prefix = _infer_to_prefix(report, args.to_prefix)
    from_did = report.get("from") or args.from_did
    rec = count_recordings(Path(args.rec_root), from_did, to_prefix, sids)
    db = query_db(sids) if not args.skip_db else {"skipped": True}
    # drop large sets from bridge blob before writing summary
    bridge_public = {k: v for k, v in bridge.items() if k not in ("seen_end", "seen_ans", "seen_inv")}
    summary = {
        "api_queue": (
            f"{report.get('ok_http')}/{report.get('n')} in {report.get('elapsed_s')}s "
            f"(cps~{report.get('effective_cps')})"
        ),
        "max_active_reported": report.get("max_active"),
        "min_available_reported": report.get("min_available"),
        "bridge_health": bridge_health(args.bridge_health),
        "invite": f"{bridge_public.get('invite')}/{n}",
        "invite_to_mediant": f"{bridge_public.get('invite_to_mediant')}/{n}",
        "answered": f"{bridge_public.get('answered')}/{n}",
        "ended": f"{bridge_public.get('ended')}/{n}",
        "answered_not_ended_yet": len(bridge_public.get("missing_end") or []),
        "end_reasons": bridge_public.get("end_reasons"),
        "audio_quality": bridge_public.get("audio_quality"),
        "bot_chunks_avg": bridge_public.get("bot_chunks_avg"),
        "caller_rtp_avg": bridge_public.get("caller_rtp_avg"),
        "caller_rtp_zero": bridge_public.get("caller_rtp_zero"),
        "wav_log": f"{bridge_public.get('wav_log')}/{n}",
        "recordings_on_disk": f"{rec}/{n}",
        "sample_missing_invite": bridge_public.get("missing_invite"),
        "sample_missing_answer": bridge_public.get("missing_answer"),
        "sample_not_ended": bridge_public.get("missing_end"),
        "cpu": cpu,
        **db,
    }
    return summary


def print_table(summary: Dict[str, Any]) -> None:
    keys = [
        "api_queue",
        "max_active_reported",
        "min_available_reported",
        "bridge_health",
        "invite",
        "invite_to_mediant",
        "answered",
        "ended",
        "answered_not_ended_yet",
        "end_reasons",
        "audio_quality",
        "bot_chunks_avg",
        "caller_rtp_avg",
        "caller_rtp_zero",
        "wav_log",
        "recordings_on_disk",
        "db_rows",
        "db_status",
        "db_hangup",
        "db_with_recording",
        "talk_sec_avg",
    ]
    print("\n=== METRICS ===")
    for k in keys:
        if k in summary:
            print(f"{k:28s} {summary[k]}")
    cpu = summary.get("cpu") or {}
    print("\n=== CPU / LOAD ===")
    print(f"{'cores':28s} {cpu.get('cores')}")
    print(f"{'samples':28s} {cpu.get('samples')}")
    for k in ("load1", "system_cpu_used_pct", "bridge_rss_mb", "sngrep_pcpu_lifetime", "mem_avail_mb"):
        print(f"{k:28s} {cpu.get(k)}")
    if cpu.get("note"):
        print(f"note: {cpu['note']}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv: List[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Concurrent bulk-connect load test with health + CPU metrics",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("--n", type=int, default=int(os.environ.get("VAD_N", "50")), help="number of concurrent calls")
    p.add_argument("--to-prefix", default=os.environ.get("VAD_TO_PREFIX", "99912"), help="To numbers = {prefix}00001..")
    p.add_argument("--from-did", default=os.environ.get("FROM_DID", "6747197693"))
    p.add_argument("--mediant", default=os.environ.get("MEDIANT_HOST", "192.168.75.118"), help="MediantHost override (empty to disable)")
    p.add_argument("--mode", default=os.environ.get("CALL_MODE", "g711"))
    p.add_argument("--ws", default=os.environ.get("WEBSOCKET_URL", DEFAULT_WS))
    p.add_argument("--bot-id", default=os.environ.get("BOT_ID", "28"))
    p.add_argument("--client-id", default=os.environ.get("CLIENT_ID", "convox"))
    p.add_argument("--api", default=os.environ.get("BULK_URL", DEFAULT_API))
    p.add_argument("--login-url", default=os.environ.get("BULK_LOGIN_URL", DEFAULT_LOGIN))
    p.add_argument("--user", default=os.environ.get("BULK_USER", "kapture"))
    p.add_argument("--password", default=os.environ.get("BULK_PASS", "Kapture@123"))
    p.add_argument("--http-timeout", type=float, default=float(os.environ.get("BULK_HTTP_TIMEOUT", "90")))
    p.add_argument("--workers", type=int, default=int(os.environ.get("VAD_WORKERS", "250")), help="HTTP thread pool size")
    p.add_argument("--test-tag", default="", help="custom_field.test + idempotency prefix")

    p.add_argument("--report", type=Path, default=None, help="dial report JSON path")
    p.add_argument("--summary", type=Path, default=None, help="metrics summary JSON path")
    p.add_argument("--cpu-samples", type=Path, default=None, help="CPU sample JSONL path")
    p.add_argument("--bridge-log", type=Path, default=Path(os.environ.get("G711_BRIDGE_LOG", DEFAULT_BRIDGE_LOG)))
    p.add_argument("--rec-root", type=Path, default=Path(os.environ.get("G711_REC_ROOT", DEFAULT_REC_ROOT)))
    p.add_argument("--bridge-health", default=os.environ.get("G711_HEALTH_URL", DEFAULT_BRIDGE_HEALTH))

    p.add_argument("--wait-timeout", type=float, default=float(os.environ.get("VAD_WAIT_TIMEOUT", "300")), help="seconds to wait for call ends")
    p.add_argument("--wait-poll", type=float, default=10.0, help="seconds between end-progress polls")
    p.add_argument("--cpu-interval", type=float, default=2.0)
    p.add_argument("--analyze-only", action="store_true", help="skip dial; analyze --report only")
    p.add_argument("--skip-db", action="store_true")
    p.add_argument("--no-wait", action="store_true", help="do not wait for call ends after dial")

    args = p.parse_args(argv)
    tag = args.test_tag or f"vad_{args.n}"
    if args.report is None:
        args.report = Path(f"/tmp/{tag}_concurrent_report.json")
    if args.summary is None:
        args.summary = Path(f"/tmp/{tag}_health_summary.json")
    if args.cpu_samples is None:
        args.cpu_samples = Path(f"/tmp/{tag}_cpu_samples.jsonl")
    if args.mediant == "":
        args.mediant = ""
    return args


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    sampler: Optional[CpuSampler] = None

    def _stop_sampler(*_a: Any) -> None:
        if sampler:
            sampler.stop()

    signal.signal(signal.SIGINT, _stop_sampler)
    signal.signal(signal.SIGTERM, _stop_sampler)

    if not args.analyze_only:
        sampler = CpuSampler(args.cpu_samples, interval=args.cpu_interval)
        sampler.start()
        try:
            report = run_dial(args)
        finally:
            # keep sampling through wait phase
            pass
    else:
        if not args.report.exists():
            print(f"ERROR: report not found: {args.report}", file=sys.stderr)
            return 1
        report = json.loads(args.report.read_text())
        print(f"analyze-only report={args.report} sids={len(report.get('sids') or [])}")

    sids = report.get("sids") or []
    sidset = set(sids)
    if not sidset:
        print("ERROR: no SIDs to analyze", file=sys.stderr)
        if sampler:
            sampler.stop()
        return 2

    mediant = str(report.get("mediant") or args.mediant or "")
    if not args.analyze_only and not args.no_wait:
        print(f"\nwaiting up to {args.wait_timeout:.0f}s for call ends...", flush=True)
        bridge = wait_for_ends(
            args.bridge_log, sidset, args.wait_timeout, args.wait_poll, mediant=mediant
        )
    else:
        bridge = parse_bridge_log(args.bridge_log, sidset, mediant=mediant)

    if sampler:
        sampler.stop()

    cpu = summarize_cpu(args.cpu_samples) if args.cpu_samples.exists() else {"samples": 0}
    # final re-parse for freshest numbers
    bridge = parse_bridge_log(args.bridge_log, sidset, mediant=mediant)
    summary = build_summary(report, args, cpu, bridge)
    args.summary.write_text(json.dumps(summary, indent=2))
    print_table(summary)
    print(f"\nreport  -> {args.report}")
    print(f"summary -> {args.summary}")
    print(f"cpu     -> {args.cpu_samples}")

    # non-zero if API failures or incomplete ends
    api_fail = int(report.get("fail_http") or 0)
    ended = int((bridge.get("ended") or 0))
    if api_fail or ended < len(sidset):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
