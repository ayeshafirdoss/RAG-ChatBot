#!/usr/bin/env python3
"""
Daily call_details archival job.

Moves today's rows from source DB table `convoxccs_call_details` to monthly table in
historical DB: `call_details_MMYYYY` (e.g., call_details_022026).

Default schedule target: run daily at 23:55 local server time.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, date
from typing import List, Tuple, Optional

import pymysql

# Ensure project root is importable when executed from cron.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from utils.config import get_config


LOGGER = logging.getLogger("call_details_archive")


def _setup_logging() -> None:
    log_path = os.environ.get(
        "CALL_DETAILS_ARCHIVE_LOG",
        "/var/www/html/livekit/logs/call_details_archive.log",
    )
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(log_path),
        ],
    )


def _db_conf_from_config() -> dict:
    from utils.config import apply_servers_to_environ, get_mysql_host

    apply_servers_to_environ()
    cfg = get_config().get("database", {}) if isinstance(get_config(), dict) else {}
    host = str(cfg.get("host") or get_mysql_host() or "").strip()
    return {
        "host": host or os.environ.get("CALL_DB_HOST") or os.environ.get("MYSQL_HOST") or "127.0.0.1",
        "port": int(cfg.get("port", 3306)),
        "user": str(cfg.get("user", "root")),
        "password": str(cfg.get("password", "")),
        "database": str(cfg.get("database", "convoxcces_atp")),
        "charset": str(cfg.get("charset", "utf8mb4")),
    }


def _source_conf() -> dict:
    base = _db_conf_from_config()
    return {
        "host": os.environ.get("SRC_DB_HOST", base["host"]),
        "port": int(os.environ.get("SRC_DB_PORT", str(base["port"]))),
        "user": os.environ.get("SRC_DB_USER", base["user"]),
        "password": os.environ.get("SRC_DB_PASSWORD", base["password"]),
        "database": os.environ.get("SRC_DB_NAME", base["database"]),
        "charset": os.environ.get("SRC_DB_CHARSET", base["charset"]),
    }


def _target_conf(src: dict) -> dict:
    return {
        "host": os.environ.get("HIST_DB_HOST", src["host"]),
        "port": int(os.environ.get("HIST_DB_PORT", str(src["port"]))),
        "user": os.environ.get("HIST_DB_USER", src["user"]),
        "password": os.environ.get("HIST_DB_PASSWORD", src["password"]),
        "database": os.environ.get("HIST_DB_NAME", "call_management_historical"),
        "charset": os.environ.get("HIST_DB_CHARSET", src["charset"]),
    }


def _connect(conf: dict):
    return pymysql.connect(
        host=conf["host"],
        port=int(conf["port"]),
        user=conf["user"],
        password=conf["password"],
        database=conf["database"],
        charset=conf.get("charset", "utf8mb4"),
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
    )


def _same_endpoint(a: dict, b: dict) -> bool:
    return (
        str(a["host"]).strip().lower() == str(b["host"]).strip().lower()
        and int(a["port"]) == int(b["port"])
        and str(a["user"]) == str(b["user"])
        and str(a["password"]) == str(b["password"])
        and str(a.get("charset", "utf8mb4")).lower() == str(b.get("charset", "utf8mb4")).lower()
    )


def _resolve_run_date(arg_date: Optional[str]) -> date:
    if arg_date:
        return datetime.strptime(arg_date, "%Y-%m-%d").date()
    return datetime.now().date()


def _monthly_table_name(d: date) -> str:
    return f"convoxccs_call_details_{d.strftime('%m%Y')}"


def _get_columns(cur, schema: str, table: str) -> List[str]:
    cur.execute(
        """
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
        ORDER BY ORDINAL_POSITION
        """,
        (schema, table),
    )
    rows = cur.fetchall()
    return [r["COLUMN_NAME"] for r in rows]


def _pick_date_column(columns: List[str]) -> str:
    for c in ("created_datetime", "created_at", "call_start", "modified_datetime"):
        if c in columns:
            return c
    raise RuntimeError("No usable date column found in call_details")


def _ensure_target_table_same_server(cur, src_db: str, hist_db: str, monthly_table: str) -> None:
    cur.execute(f"CREATE DATABASE IF NOT EXISTS `{hist_db}`")
    cur.execute(f"CREATE TABLE IF NOT EXISTS `{hist_db}`.`{monthly_table}` LIKE `{src_db}`.`convoxccs_call_details`")


def _ensure_target_table_cross_server(src_cur, tgt_cur, hist_db: str, monthly_table: str) -> None:
    src_cur.execute("SHOW CREATE TABLE `convoxccs_call_details`")
    row = src_cur.fetchone()
    if not row or "Create Table" not in row:
        raise RuntimeError("Unable to read source call_details DDL")

    create_sql = row["Create Table"]
    create_sql = create_sql.replace(
        "CREATE TABLE `convoxccs_call_details`",
        f"CREATE TABLE IF NOT EXISTS `{hist_db}`.`{monthly_table}`",
    )

    tgt_cur.execute(f"CREATE DATABASE IF NOT EXISTS `{hist_db}`")
    tgt_cur.execute(create_sql)


def _move_same_server(conf_src: dict, conf_tgt: dict, run_date: date, monthly_table: str, dry_run: bool) -> Tuple[int, int]:
    conn = _connect(conf_src)
    moved = 0
    deleted = 0
    src_db = conf_src["database"]
    hist_db = conf_tgt["database"]

    lock_name = "call_details_archive_daily_lock"
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT GET_LOCK(%s, %s) AS got_lock", (lock_name, 30))
            got = cur.fetchone()
            if not got or int(got.get("got_lock") or 0) != 1:
                raise RuntimeError("Could not acquire archive lock")

            _ensure_target_table_same_server(cur, src_db, hist_db, monthly_table)
            columns = _get_columns(cur, src_db, "convoxccs_call_details")
            if not columns:
                raise RuntimeError("Source table call_details has no columns")

            date_col = _pick_date_column(columns)
            cols_sql = ", ".join([f"`{c}`" for c in columns])
            has_call_sid = "call_sid" in columns

            if has_call_sid:
                insert_sql = f"""
                    INSERT INTO `{hist_db}`.`{monthly_table}` ({cols_sql})
                    SELECT {', '.join([f's.`{c}`' for c in columns])}
                    FROM `{src_db}`.`convoxccs_call_details` s
                    LEFT JOIN `{hist_db}`.`{monthly_table}` t ON t.`call_sid` = s.`call_sid`
                    WHERE DATE(s.`{date_col}`) = %s AND t.`call_sid` IS NULL
                """
            else:
                insert_sql = f"""
                    INSERT INTO `{hist_db}`.`{monthly_table}` ({cols_sql})
                    SELECT {', '.join([f's.`{c}`' for c in columns])}
                    FROM `{src_db}`.`convoxccs_call_details` s
                    WHERE DATE(s.`{date_col}`) = %s
                """

            delete_sql = f"""
                DELETE s
                FROM `{src_db}`.`convoxccs_call_details` s
                INNER JOIN `{hist_db}`.`{monthly_table}` t
                    ON {'t.`call_sid` = s.`call_sid`' if has_call_sid else 'DATE(t.`' + date_col + '`) = DATE(s.`' + date_col + '`)' }
                WHERE DATE(s.`{date_col}`) = %s
            """

            if not dry_run:
                cur.execute(insert_sql, (run_date.isoformat(),))
                moved = int(cur.rowcount or 0)
                cur.execute(delete_sql, (run_date.isoformat(),))
                deleted = int(cur.rowcount or 0)
                conn.commit()
            else:
                preview_sql = f"SELECT COUNT(*) AS c FROM `{src_db}`.`convoxccs_call_details` WHERE DATE(`{date_col}`) = %s"
                cur.execute(preview_sql, (run_date.isoformat(),))
                moved = int(cur.fetchone()["c"])
                deleted = 0

            cur.execute("SELECT RELEASE_LOCK(%s)", (lock_name,))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return moved, deleted


def _move_cross_server(conf_src: dict, conf_tgt: dict, run_date: date, monthly_table: str, dry_run: bool) -> Tuple[int, int]:
    src_conn = _connect(conf_src)
    tgt_conn = _connect(conf_tgt)
    moved = 0
    deleted = 0

    try:
        with src_conn.cursor() as src_cur, tgt_conn.cursor() as tgt_cur:
            _ensure_target_table_cross_server(src_cur, tgt_cur, conf_tgt["database"], monthly_table)

            src_columns = _get_columns(src_cur, conf_src["database"], "convoxccs_call_details")
            tgt_columns = _get_columns(tgt_cur, conf_tgt["database"], monthly_table)
            columns = [c for c in src_columns if c in tgt_columns]
            if not columns:
                raise RuntimeError("No common columns between source and target tables")

            date_col = _pick_date_column(columns)
            has_call_sid = "call_sid" in columns

            src_cur.execute(
                f"SELECT {', '.join([f'`{c}`' for c in columns])} FROM `convoxccs_call_details` WHERE DATE(`{date_col}`) = %s",
                (run_date.isoformat(),),
            )
            rows = src_cur.fetchall()
            if dry_run:
                return len(rows), 0
            if not rows:
                src_conn.commit()
                tgt_conn.commit()
                return 0, 0

            if has_call_sid:
                sid_list = [r["call_sid"] for r in rows if r.get("call_sid") is not None]
                if sid_list:
                    placeholders = ", ".join(["%s"] * len(sid_list))
                    tgt_cur.execute(
                        f"SELECT `call_sid` FROM `{conf_tgt['database']}`.`{monthly_table}` WHERE `call_sid` IN ({placeholders})",
                        sid_list,
                    )
                    existing = {r["call_sid"] for r in tgt_cur.fetchall()}
                    rows = [r for r in rows if r.get("call_sid") not in existing]

            if rows:
                placeholders = ", ".join(["%s"] * len(columns))
                insert_sql = (
                    f"INSERT INTO `{conf_tgt['database']}`.`{monthly_table}` "
                    f"({', '.join([f'`{c}`' for c in columns])}) VALUES ({placeholders})"
                )
                values = [tuple(r.get(c) for c in columns) for r in rows]
                tgt_cur.executemany(insert_sql, values)
                moved = int(tgt_cur.rowcount or 0)

                if has_call_sid:
                    sid_list = [r["call_sid"] for r in rows if r.get("call_sid") is not None]
                    if sid_list:
                        placeholders = ", ".join(["%s"] * len(sid_list))
                        src_cur.execute(
                            f"DELETE FROM `convoxccs_call_details` WHERE `call_sid` IN ({placeholders}) AND DATE(`{date_col}`) = %s",
                            tuple(sid_list) + (run_date.isoformat(),),
                        )
                        deleted = int(src_cur.rowcount or 0)

            src_conn.commit()
            tgt_conn.commit()
    except Exception:
        src_conn.rollback()
        tgt_conn.rollback()
        raise
    finally:
        src_conn.close()
        tgt_conn.close()

    return moved, deleted


def main() -> int:
    _setup_logging()

    parser = argparse.ArgumentParser(description="Archive daily call_details rows into monthly historical table")
    parser.add_argument("--date", help="Date to archive in YYYY-MM-DD (default: today local)")
    parser.add_argument("--dry-run", action="store_true", help="Show eligible row count without moving data")
    args = parser.parse_args()

    run_date = _resolve_run_date(args.date)
    monthly_table = _monthly_table_name(run_date)

    src = _source_conf()
    tgt = _target_conf(src)

    LOGGER.info(
        "Starting archive job for date=%s source_db=%s target_db=%s target_table=%s dry_run=%s",
        run_date.isoformat(),
        src["database"],
        tgt["database"],
        monthly_table,
        args.dry_run,
    )

    try:
        if _same_endpoint(src, tgt):
            moved, deleted = _move_same_server(src, tgt, run_date, monthly_table, args.dry_run)
        else:
            moved, deleted = _move_cross_server(src, tgt, run_date, monthly_table, args.dry_run)

        LOGGER.info(
            "Archive job completed date=%s moved=%s deleted=%s table=%s",
            run_date.isoformat(),
            moved,
            deleted,
            monthly_table,
        )
        return 0
    except Exception as e:
        LOGGER.exception("Archive job failed: %s", e)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
