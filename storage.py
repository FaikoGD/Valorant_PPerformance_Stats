from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from config import APP_VERSION, CONFIG_PATH, DATA_DIR, PLAYER_DB_DIR
from models import Account, safe_player_filename


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PLAYER_DB_DIR.mkdir(parents=True, exist_ok=True)


def default_config() -> dict[str, Any]:
    return {
        "players": [],
        "settings": {
            "app_version": APP_VERSION,
            "timezone": "Europe/Berlin",
            "mode": "all",
            "aggregation": "Day",
            "min_matches_reliable": 3,
            "max_requests": 300,
            "page_size": 10,
            "request_delay": 6.25,
            "cooldown": 15,
            "safe_sync_enabled": True,
            "smart_sync": True,
            "detect_max_pages": True,
            "auto_sync_enabled": False,
            "auto_sync_excluded_keys": [],
            "last_filters": {},
            "api_key_env_hint": "HENRIK_API_KEY",
            "player_colors": {},
            "chart_colors": {},
        },
    }


def load_config() -> dict[str, Any]:
    ensure_dirs()
    if not CONFIG_PATH.exists():
        cfg = default_config()
        save_config(cfg)
        return cfg
    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as f:
            cfg = json.load(f)
        if not isinstance(cfg, dict):
            raise ValueError("config is not an object")
    except Exception:
        backup = CONFIG_PATH.with_suffix(f".broken_{int(time.time())}.json")
        CONFIG_PATH.rename(backup)
        cfg = default_config()
        save_config(cfg)
    cfg.setdefault("players", [])
    settings = cfg.setdefault("settings", {})
    # One-time migration from older hotfix defaults to current safe sync.
    if settings.get("app_version") != APP_VERSION:
        try:
            if int(settings.get("max_requests", 100)) <= 100:
                settings["max_requests"] = 300
        except Exception:
            settings["max_requests"] = 300
        try:
            current_delay = float(settings.get("request_delay", 2.1))
            if abs(current_delay - 2.1) < 0.01 or abs(current_delay - 4.35) < 0.01 or abs(current_delay - 6.05) < 0.01:
                settings["request_delay"] = 6.25
        except Exception:
            settings["request_delay"] = 6.25
        try:
            if int(settings.get("cooldown", 65)) >= 60:
                settings["cooldown"] = 15
        except Exception:
            settings["cooldown"] = 15
        settings.setdefault("page_size", 10)
        settings.setdefault("mode", "all")
        settings.setdefault("safe_sync_enabled", True)
        settings.setdefault("smart_sync", True)
        settings.setdefault("detect_max_pages", True)
        settings.setdefault("auto_sync_enabled", False)
        settings.setdefault("auto_sync_excluded_keys", [])
        settings["app_version"] = APP_VERSION
        save_config(cfg)
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    ensure_dirs()
    tmp = CONFIG_PATH.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    tmp.replace(CONFIG_PATH)


def get_players(cfg: dict[str, Any]) -> list[Account]:
    players = []
    seen = set()
    for item in cfg.get("players", []):
        try:
            acc = Account.from_dict(item)
            if not acc.name.strip() or not acc.tag.strip():
                continue
            if acc.key in seen:
                continue
            seen.add(acc.key)
            players.append(acc)
        except Exception:
            continue
    return players


def upsert_player_config(account: Account) -> None:
    cfg = load_config()
    players = get_players(cfg)
    updated = False
    result = []
    for existing in players:
        if existing.key == account.key:
            result.append(account.to_dict())
            updated = True
        else:
            result.append(existing.to_dict())
    if not updated:
        result.append(account.to_dict())
    cfg["players"] = result
    save_config(cfg)


def remove_player_config(account_key: str) -> None:
    cfg = load_config()
    cfg["players"] = [p.to_dict() for p in get_players(cfg) if p.key != account_key]
    save_config(cfg)


def update_settings(**kwargs: Any) -> None:
    cfg = load_config()
    cfg.setdefault("settings", {})
    cfg["settings"].update(kwargs)
    save_config(cfg)


def player_db_path(account: Account) -> Path:
    ensure_dirs()
    return PLAYER_DB_DIR / f"{safe_player_filename(account)}.sqlite3"


def connect_player_db(account: Account) -> sqlite3.Connection:
    path = player_db_path(account)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_player_db(account: Account) -> None:
    ensure_dirs()
    with connect_player_db(account) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS matches (
                match_id TEXT PRIMARY KEY,
                started_at TEXT,
                map TEXT,
                mode TEXT,
                agent TEXT,
                rank TEXT,
                team_id TEXT,
                won INTEGER,
                kills INTEGER,
                deaths INTEGER,
                assists INTEGER,
                score INTEGER,
                damage_dealt INTEGER,
                damage_received INTEGER,
                headshots INTEGER,
                bodyshots INTEGER,
                legshots INTEGER,
                rounds_played INTEGER,
                weapons TEXT,
                weapon_kills_json TEXT,
                raw_json TEXT
            )
            """
        )
        now = datetime.now(timezone.utc).isoformat()
        meta = {
            "account_key": account.key,
            "label": account.label,
            "name": account.name,
            "tag": account.tag,
            "region": account.region,
            "platform": account.platform,
            "updated_at": now,
        }
        for key, value in meta.items():
            conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                (key, str(value)),
            )
        conn.commit()


def load_player_meta(account: Account) -> dict[str, str]:
    init_player_db(account)
    with connect_player_db(account) as conn:
        rows = conn.execute("SELECT key, value FROM meta").fetchall()
    return {str(row["key"]): str(row["value"]) for row in rows}


def set_player_meta(account: Account, **values: Any) -> None:
    init_player_db(account)
    with connect_player_db(account) as conn:
        for key, value in values.items():
            conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                (str(key), "" if value is None else str(value)),
            )
        conn.commit()


def save_match(account: Account, row: dict[str, Any]) -> bool:
    init_player_db(account)
    with connect_player_db(account) as conn:
        existed = conn.execute("SELECT 1 FROM matches WHERE match_id = ?", (row["match_id"],)).fetchone() is not None
        conn.execute(
            """
            INSERT OR REPLACE INTO matches (
                match_id, started_at, map, mode, agent, rank, team_id, won,
                kills, deaths, assists, score, damage_dealt, damage_received,
                headshots, bodyshots, legshots, rounds_played, weapons, weapon_kills_json, raw_json
            ) VALUES (
                :match_id, :started_at, :map, :mode, :agent, :rank, :team_id, :won,
                :kills, :deaths, :assists, :score, :damage_dealt, :damage_received,
                :headshots, :bodyshots, :legshots, :rounds_played, :weapons, :weapon_kills_json, :raw_json
            )
            """,
            row,
        )
        conn.commit()
        return not existed


def load_matches(account: Account) -> pd.DataFrame:
    init_player_db(account)
    with connect_player_db(account) as conn:
        df = pd.read_sql_query("SELECT * FROM matches ORDER BY started_at DESC", conn)
    meta = load_player_meta(account)
    if not df.empty:
        df["player_key"] = account.key
        df["player_label"] = account.label or f"{account.name}#{account.tag}"
        df["riot_id"] = f"{account.name}#{account.tag}"
        df["db_file"] = str(player_db_path(account))
        df["current_rank"] = meta.get("current_rank", "Unknown")
        df["current_rr"] = meta.get("current_rr", "")
        df["peak_rank"] = meta.get("peak_rank", "")
    return df


def count_matches(account: Account) -> int:
    init_player_db(account)
    with connect_player_db(account) as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM matches").fetchone()
    return int(row["n"] if row else 0)


def export_player_csv(account: Account) -> Path:
    df = load_matches(account)
    out = DATA_DIR / f"{safe_player_filename(account)}_matches.csv"
    df.to_csv(out, index=False)
    return out


def parse_account_key(account_key: str) -> Account | None:
    try:
        left, region, platform = account_key.rsplit(":", 2)
        name, tag = left.rsplit("#", 1)
        return Account(label=f"{name}#{tag}", name=name, tag=tag, region=region, platform=platform)
    except ValueError:
        return None


def migrate_legacy_database(legacy_path: Path | str = "valorant_matches.sqlite3") -> dict[str, int]:
    """Import the older single-file database into per-player databases.

    The old app stored all players together in valorant_matches.sqlite3 using account_key.
    This function copies rows into data/players/<username>.sqlite3 and keeps originals untouched.
    """
    path = Path(legacy_path)
    if not path.exists():
        return {"players": 0, "rows": 0, "imported_new": 0, "updated_existing": 0, "skipped": 0}

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "matches" not in tables:
            return {"players": 0, "rows": 0, "imported_new": 0, "updated_existing": 0, "skipped": 0}
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(matches)").fetchall()}
        if "account_key" not in cols:
            return {"players": 0, "rows": 0, "imported_new": 0, "updated_existing": 0, "skipped": 0}

        account_map: dict[str, Account] = {}
        if "accounts" in tables:
            for r in conn.execute("SELECT * FROM accounts").fetchall():
                key = r["account_key"]
                account_map[key] = Account(
                    label=r["label"] or f"{r['name']}#{r['tag']}",
                    name=r["name"], tag=r["tag"], region=r["region"], platform=r["platform"],
                )

        rows = conn.execute("SELECT * FROM matches").fetchall()
    finally:
        conn.close()

    imported_new = 0
    updated_existing = 0
    skipped = 0
    players_seen = set()

    for r in rows:
        key = r["account_key"]
        account = account_map.get(key) or parse_account_key(key)
        if not account:
            skipped += 1
            continue
        upsert_player_config(account)
        players_seen.add(account.key)
        row_dict = dict(r)
        row_dict.pop("account_key", None)
        # Add new metadata columns if the old DB does not have them.
        row_dict.setdefault("weapons", "")
        row_dict.setdefault("weapon_kills_json", "{}")
        required_defaults = {
            "match_id": "",
            "started_at": None,
            "map": "Unknown",
            "mode": "Unknown",
            "agent": "Unknown",
            "rank": "Unknown",
            "team_id": "Unknown",
            "won": None,
            "kills": 0,
            "deaths": 0,
            "assists": 0,
            "score": 0,
            "damage_dealt": 0,
            "damage_received": 0,
            "headshots": 0,
            "bodyshots": 0,
            "legshots": 0,
            "rounds_played": 0,
            "raw_json": "{}",
        }
        for col, default in required_defaults.items():
            row_dict.setdefault(col, default)
        if not row_dict.get("match_id"):
            skipped += 1
            continue
        is_new = save_match(account, row_dict)
        if is_new:
            imported_new += 1
        else:
            updated_existing += 1

    return {
        "players": len(players_seen),
        "rows": len(rows),
        "imported_new": imported_new,
        "updated_existing": updated_existing,
        "skipped": skipped,
    }


def get_existing_match_index(account: Account) -> dict[str, Any]:
    """Return saved match ids and timestamp bounds for smart re-sync."""
    init_player_db(account)
    with connect_player_db(account) as conn:
        rows = conn.execute(
            "SELECT match_id, started_at FROM matches ORDER BY started_at DESC"
        ).fetchall()
    ids: set[str] = set()
    started_values: list[str] = []
    for row in rows:
        match_id = str(row["match_id"] or "")
        if match_id:
            ids.add(match_id)
        started = row["started_at"]
        if started:
            started_values.append(str(started))
    return {
        "ids": ids,
        "count": len(rows),
        "newest_started_at": max(started_values) if started_values else None,
        "oldest_started_at": min(started_values) if started_values else None,
    }


def update_sync_meta(account: Account, **values: Any) -> None:
    """Persist sync state in the player's meta table."""
    prefixed = {f"sync_{key}": value for key, value in values.items()}
    set_player_meta(account, **prefixed)


def read_sync_meta(account: Account) -> dict[str, str]:
    meta = load_player_meta(account)
    return {k.removeprefix("sync_"): v for k, v in meta.items() if k.startswith("sync_")}
