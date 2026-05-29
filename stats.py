from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo
from typing import Any
import json
import re

import pandas as pd

from config import (
    ALLOWED_ANALYSIS_MODES,
    ALL_KNOWN_MODE_LABELS,
    HS_BENCHMARKS,
    HS_DIVISION_MINIMUMS,
    RANK_TO_SCORE,
    VALORANT_HS_TIERS,
    WEAPON_ALIASES,
    WEAPON_GROUPS,
    WEAPON_ID_TO_NAME,
    WEAPON_NAME_TO_ID,
)


@dataclass
class FilterSelection:
    players: list[str]
    maps: list[str]
    agents: list[str]
    weapons: list[str]
    modes: list[str]
    start_date: date | None
    end_date: date | None
    aggregation: str
    min_matches_reliable: int
    compact_mode: bool = False
    compact_canvas_mode: bool = False
    table_char_width: int = 14


def _ensure_columns(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    defaults: dict[str, Any] = {
        "player_label": "Player",
        "map": "Unknown",
        "agent": "Unknown",
        "mode": "Unknown",
        "weapons": "Unknown",
        "rank": "Unknown",
        "current_rank": "Unknown",
        "won": 0,
        "kills": 0,
        "deaths": 0,
        "assists": 0,
        "score": 0,
        "damage_dealt": 0,
        "rounds_played": 0,
        "headshots": 0,
        "bodyshots": 0,
        "legshots": 0,
    }
    for column, default in defaults.items():
        if column not in out.columns:
            out[column] = default

    if "local_started_at" not in out.columns:
        if "started_at" in out.columns:
            out["local_started_at"] = pd.to_datetime(out["started_at"], errors="coerce")
        else:
            out["local_started_at"] = pd.NaT

    if "date" not in out.columns:
        out["date"] = pd.to_datetime(out["local_started_at"], errors="coerce").dt.date

    numeric_columns = [
        "won", "kills", "deaths", "assists", "score", "damage_dealt", "rounds_played",
        "headshots", "bodyshots", "legshots",
    ]
    for column in numeric_columns:
        out[column] = pd.to_numeric(out[column], errors="coerce").fillna(0)

    out["hit_total"] = out["headshots"] + out["bodyshots"] + out["legshots"]
    out["kd"] = out["kills"] / out["deaths"].replace(0, 1)
    out["kda"] = (out["kills"] + out["assists"]) / out["deaths"].replace(0, 1)
    out["hs_rate"] = out["headshots"] / out["hit_total"].replace(0, pd.NA)
    out["body_rate"] = out["bodyshots"] / out["hit_total"].replace(0, pd.NA)
    out["leg_rate"] = out["legshots"] / out["hit_total"].replace(0, pd.NA)
    if "mode_raw" not in out.columns:
        out["mode_raw"] = out["mode"]
    out["mode"] = out["mode"].map(normalize_mode_label)

    out["winrate"] = out["won"]
    out["estimated_acs"] = out["score"] / out["rounds_played"].replace(0, pd.NA)
    out["damage_per_round"] = out["damage_dealt"] / out["rounds_played"].replace(0, pd.NA)
    return out


def _clean_unique(series: pd.Series) -> list[str]:
    if series.empty:
        return []
    return sorted(str(x) for x in series.dropna().unique() if str(x).strip())




_WEAPON_SPLIT_RE = re.compile(r"[,;/|]+")


def _weapon_key(value: Any) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


def normalize_weapon_id(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    cleaned = raw.replace("EEquippableCategory::", "").replace("Equippable", "").strip()
    lowered = cleaned.lower()
    compact = _weapon_key(cleaned)

    if lowered in WEAPON_NAME_TO_ID:
        return WEAPON_NAME_TO_ID[lowered]
    if lowered in WEAPON_ALIASES:
        return WEAPON_ALIASES[lowered]
    if compact in WEAPON_ALIASES:
        return WEAPON_ALIASES[compact]
    if compact.startswith("snowballlauncher"):
        return "snowball_launcher"
    if compact.startswith("goldengun"):
        return "golden_gun"

    for weapon_id, display_name in WEAPON_ID_TO_NAME.items():
        if compact == _weapon_key(display_name) or compact == _weapon_key(weapon_id):
            return weapon_id
    return None


def weapon_display_name(weapon_id: str) -> str:
    return WEAPON_ID_TO_NAME.get(weapon_id, str(weapon_id).replace("_", " ").title())


def extract_weapon_ids_from_row(row: Any) -> set[str]:
    ids: set[str] = set()

    def add(value: Any) -> None:
        weapon_id = normalize_weapon_id(value)
        if weapon_id:
            ids.add(weapon_id)

    if isinstance(row, pd.Series):
        weapons_value = row.get("weapons", "")
        weapon_json = row.get("weapon_kills_json", "{}")
    elif isinstance(row, dict):
        weapons_value = row.get("weapons", "")
        weapon_json = row.get("weapon_kills_json", "{}")
    else:
        weapons_value = row
        weapon_json = "{}"

    for part in _WEAPON_SPLIT_RE.split(str(weapons_value or "")):
        add(part)

    try:
        parsed = json.loads(str(weapon_json or "{}"))
        if isinstance(parsed, dict):
            for key in parsed.keys():
                add(key)
        elif isinstance(parsed, list):
            for item in parsed:
                add(item)
    except Exception:
        pass

    return ids


def weapon_filter_options(df: pd.DataFrame | None = None) -> dict[str, list[str]]:
    """Return grouped display names for the weapon filter.

    The full VALORANT weapon list is always shown, then any unknown names found
    in saved payloads are appended to Misc / Mode Items so the UI never hides data.
    """
    groups: dict[str, list[str]] = {
        group: [display for _, display in weapons]
        for group, weapons in WEAPON_GROUPS.items()
    }
    if df is not None and not df.empty:
        found_unknown: set[str] = set()
        for _, row in df.iterrows():
            known_ids = extract_weapon_ids_from_row(row)
            # Known IDs are already in the base groups.
            text = str(row.get("weapons", ""))
            for part in _WEAPON_SPLIT_RE.split(text):
                part = part.strip()
                if part and normalize_weapon_id(part) is None:
                    found_unknown.add(part)
        if found_unknown:
            groups.setdefault("Misc / Mode Items", [])
            groups["Misc / Mode Items"].extend(sorted(found_unknown))
    return groups


def _mode_key(value: Any) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


def normalize_mode_label(value: Any) -> str:
    """Convert raw API queue/mode names into dashboard-friendly labels.

    Henrik/Riot payloads can use values such as ``competitive``, ``unrated``,
    ``swiftplay`` or already formatted labels.  Normalizing them makes the
    default reliability filter stable and keeps Deathmatch/custom games out of
    the main analysis by default.
    """
    raw = str(value or "Unknown").strip()
    if not raw:
        return "Unknown"

    key = _mode_key(raw)

    if key in {"competitive", "ranked", "rank"} or "competitive" in key:
        return "Ranked"
    if key in {"unrated", "unranked", "standard"} or "unrated" in key or "unranked" in key:
        return "Unranked"
    if "swiftplay" in key or key == "swift":
        return "Swift Play"
    if "spikerush" in key:
        return "Spike Rush"
    if "escalation" in key:
        return "Escalation"
    # User-requested spelling variants are accepted too.
    if "skirmish" in key or "ascension" in key or "ascention" in key or "akirmish" in key:
        return "Skirmish Ascension"
    if "replication" in key:
        return "Replication"
    if "premier" in key:
        return "Premier"
    if "snowball" in key:
        return "Snowball Fight"
    if key == "hurm" or "hurm" in key:
        return "HURM"
    if "newmap" in key:
        return "New Map"
    if "onefa" in key or "oneforall" in key:
        return "One For All"
    if "ggteam" in key:
        return "GG Team"
    if "teamdeathmatch" in key or key == "tdm":
        return "Team Deathmatch"
    if "deathmatch" in key or key == "dm":
        return "Deathmatch"
    if "custom" in key or "private" in key:
        return "Custom Game"

    # Keep unknown/new modes visible instead of hiding them silently.
    return " ".join(part.capitalize() for part in raw.replace("_", " ").replace("-", " ").split()) or "Unknown"


def default_reliable_modes(available_modes: list[str]) -> list[str]:
    available = set(available_modes)
    return [mode for mode in ALLOWED_ANALYSIS_MODES if mode in available]


def available_filter_values(df: pd.DataFrame) -> dict[str, list[str]]:
    if df.empty:
        return {"players": [], "maps": [], "agents": [], "weapons": [], "modes": []}
    data = _ensure_columns(df)
    return {
        "players": _clean_unique(data["player_label"]),
        "maps": _clean_unique(data["map"]),
        "agents": _clean_unique(data["agent"]),
        "weapons": sorted(WEAPON_ID_TO_NAME.values()),
        "weapon_groups": list(WEAPON_GROUPS.keys()),
        "modes": sorted(dict.fromkeys([*ALL_KNOWN_MODE_LABELS, *_clean_unique(data["mode"])])),
    }


def apply_filters(df: pd.DataFrame, selection: FilterSelection) -> pd.DataFrame:
    if df.empty:
        return df.copy()

    out = _ensure_columns(df)

    if selection.players:
        out = out[out["player_label"].astype(str).isin(selection.players)]
    if selection.maps:
        out = out[out["map"].astype(str).isin(selection.maps)]
    if selection.agents:
        out = out[out["agent"].astype(str).isin(selection.agents)]
    if selection.modes:
        out = out[out["mode"].astype(str).isin(selection.modes)]
    if selection.weapons:
        # weapons can be a text list; match if any selected weapon appears in the text.
        pattern = "|".join(map(lambda value: str(value).replace("|", "\\|"), selection.weapons))
        out = out[out["weapons"].astype(str).str.contains(pattern, case=False, na=False)]

    if selection.start_date is not None:
        out = out[out["date"] >= selection.start_date]
    if selection.end_date is not None:
        out = out[out["date"] <= selection.end_date]

    return out.copy()


def hs_rate_to_valorant_tier(hs_rate: float | int | None) -> str:
    if hs_rate is None or pd.isna(hs_rate):
        return "No data"
    percent = float(hs_rate) * 100.0
    best = "Below Iron 1"
    for row in HS_DIVISION_MINIMUMS:
        if percent >= float(row["minimum"]):
            best = str(row["rank"])
        else:
            break
    return best


def hs_rate_to_tier_score(hs_rate: float | int | None) -> float | None:
    tier = hs_rate_to_valorant_tier(hs_rate)
    if tier == "No data":
        return None
    if tier == "Below Iron 1":
        return -1.0
    return float(RANK_TO_SCORE.get(tier, 0))


def hs_rate_stage(hs_rate: float | int | None) -> str:
    if hs_rate is None or pd.isna(hs_rate):
        return "No data"
    tier = hs_rate_to_valorant_tier(hs_rate)
    if tier in {"No data", "Below Iron 1"}:
        return tier
    percent = float(hs_rate) * 100.0
    row = next((item for item in HS_BENCHMARKS if str(item["rank"]) == tier), None)
    if row is None:
        return "Minimum"
    if percent >= float(row["excellent"]):
        return "Excellent"
    if percent >= float(row["average"]):
        return "Average"
    return "Minimum"


def tier_axis_labels() -> dict[int, str]:
    keep = {0, 3, 6, 9, 12, 15, 18, 21, 24}
    return {idx: label for idx, label in enumerate(VALORANT_HS_TIERS) if idx in keep}


def _safe_rate(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    return numerator / denominator.replace(0, pd.NA)


def _first_known(values: pd.Series) -> str:
    for value in values.dropna().astype(str):
        cleaned = value.strip()
        if cleaned and cleaned.lower() not in {"unknown", "none", "nan", "no data"}:
            return cleaned
    return "Unknown"


def prepare_matches(df: pd.DataFrame, timezone_name: str = "Europe/Berlin") -> pd.DataFrame:
    """Normalize cached match rows for filtering, cards, and charts.

    The app imports this function before anything is rendered.  It needs to be
    intentionally tolerant because older local databases can miss newer columns.
    """
    if df.empty:
        return pd.DataFrame()

    out = df.copy()

    # Prefer the persisted API timestamp.  If a future/legacy database already
    # has local_started_at, use it as a fallback.
    source = out.get("started_at")
    if source is None and "local_started_at" in out.columns:
        source = out["local_started_at"]
    if source is None:
        return pd.DataFrame()

    started_utc = pd.to_datetime(source, errors="coerce", utc=True)
    valid = started_utc.notna()
    if not valid.any():
        return pd.DataFrame()

    out = out.loc[valid].copy()
    started_utc = started_utc.loc[valid]

    try:
        tz = ZoneInfo(str(timezone_name or "Europe/Berlin"))
    except Exception:
        tz = ZoneInfo("UTC")

    try:
        out["local_started_at"] = started_utc.dt.tz_convert(tz)
    except Exception:
        out["local_started_at"] = started_utc

    out["date"] = pd.to_datetime(out["local_started_at"], errors="coerce").dt.date

    # Keep text columns predictable for filters/table display.
    for column, fallback in {
        "player_label": "Player",
        "map": "Unknown",
        "agent": "Unknown",
        "mode": "Unknown",
        "weapons": "Unknown",
        "rank": "Unknown",
        "current_rank": "Unknown",
    }.items():
        if column not in out.columns:
            out[column] = fallback
        out[column] = out[column].fillna(fallback).astype(str).replace({"": fallback})

    if "mode_raw" not in out.columns:
        out["mode_raw"] = out["mode"]
    out["mode"] = out["mode"].map(normalize_mode_label)

    prepared = _ensure_columns(out)
    return prepared.sort_values("local_started_at", ascending=False).reset_index(drop=True)


def overall_summary(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame()
    data = _ensure_columns(df)
    grouped = (
        data.groupby("player_label", as_index=False)
        .agg(
            Matches=("match_id", "count") if "match_id" in data.columns else ("player_label", "count"),
            Wins=("won", "sum"),
            Kills=("kills", "sum"),
            Deaths=("deaths", "sum"),
            Assists=("assists", "sum"),
            Headshots=("headshots", "sum"),
            Hits=("hit_total", "sum"),
            Score=("score", "sum"),
            Damage=("damage_dealt", "sum"),
            Rounds=("rounds_played", "sum"),
            **({"Current rank": ("current_rank", _first_known)} if "current_rank" in data.columns else {}),
        )
        .rename(columns={"player_label": "Player"})
    )
    grouped["K/D"] = grouped["Kills"] / grouped["Deaths"].replace(0, 1)
    grouped["KDA"] = (grouped["Kills"] + grouped["Assists"]) / grouped["Deaths"].replace(0, 1)
    grouped["HS%"] = _safe_rate(grouped["Headshots"], grouped["Hits"])
    grouped["Winrate"] = _safe_rate(grouped["Wins"], grouped["Matches"])
    grouped["Estimated ACS"] = _safe_rate(grouped["Score"], grouped["Rounds"])
    grouped["Kills / Match"] = _safe_rate(grouped["Kills"], grouped["Matches"])
    grouped["Damage / Round"] = _safe_rate(grouped["Damage"], grouped["Rounds"])
    if "Current rank" not in grouped.columns:
        grouped["Current rank"] = "Unknown"
    grouped["Aim tier"] = grouped["HS%"].map(hs_rate_to_valorant_tier)
    grouped["HS stage"] = grouped["HS%"].map(hs_rate_stage)
    return grouped[
        [
            "Player", "Current rank", "Matches", "K/D", "KDA", "HS%", "Aim tier", "HS stage", "Winrate",
            "Estimated ACS", "Kills / Match", "Damage / Round",
        ]
    ].sort_values(["Matches", "K/D"], ascending=[False, False])


def aggregate_periods(
    df: pd.DataFrame,
    selection_or_aggregation: FilterSelection | str = "Day",
    min_matches_reliable: int = 3,
) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame()
    data = _ensure_columns(df)
    data["local_started_at"] = pd.to_datetime(data["local_started_at"], errors="coerce")
    data = data.dropna(subset=["local_started_at"]).copy()
    if data.empty:
        return pd.DataFrame()

    if isinstance(selection_or_aggregation, FilterSelection):
        aggregation = selection_or_aggregation.aggregation
        reliable_target = int(selection_or_aggregation.min_matches_reliable)
    else:
        aggregation = str(selection_or_aggregation or "Day")
        reliable_target = int(min_matches_reliable)

    aggregation = aggregation.lower()
    if aggregation == "week":
        period = data["local_started_at"].dt.to_period("W").dt.start_time
    elif aggregation == "month":
        period = data["local_started_at"].dt.to_period("M").dt.start_time
    else:
        period = data["local_started_at"].dt.floor("D")
    data = data.assign(period=period)

    grouped = (
        data.groupby(["player_label", "period"], as_index=False)
        .agg(
            matches=("match_id", "count") if "match_id" in data.columns else ("player_label", "count"),
            wins=("won", "sum"),
            kills=("kills", "sum"),
            deaths=("deaths", "sum"),
            assists=("assists", "sum"),
            score=("score", "sum"),
            damage_dealt=("damage_dealt", "sum"),
            rounds_played=("rounds_played", "sum"),
            headshots=("headshots", "sum"),
            bodyshots=("bodyshots", "sum"),
            legshots=("legshots", "sum"),
            rank=("rank", _first_known),
            current_rank=("current_rank", _first_known),
        )
        .sort_values(["player_label", "period"])
    )

    grouped["hit_total"] = grouped["headshots"] + grouped["bodyshots"] + grouped["legshots"]
    grouped["kd"] = grouped["kills"] / grouped["deaths"].replace(0, 1)
    grouped["kda"] = (grouped["kills"] + grouped["assists"]) / grouped["deaths"].replace(0, 1)
    grouped["hs_rate"] = _safe_rate(grouped["headshots"], grouped["hit_total"])
    grouped["body_rate"] = _safe_rate(grouped["bodyshots"], grouped["hit_total"])
    grouped["leg_rate"] = _safe_rate(grouped["legshots"], grouped["hit_total"])
    grouped["winrate"] = _safe_rate(grouped["wins"], grouped["matches"])
    grouped["estimated_acs"] = _safe_rate(grouped["score"], grouped["rounds_played"])
    grouped["kills_per_match"] = _safe_rate(grouped["kills"], grouped["matches"])
    grouped["damage_per_round"] = _safe_rate(grouped["damage_dealt"], grouped["rounds_played"])
    grouped["hs_tier"] = grouped["hs_rate"].map(hs_rate_to_valorant_tier)
    grouped["hs_tier_score"] = grouped["hs_rate"].map(hs_rate_to_tier_score)
    grouped["hs_stage"] = grouped["hs_rate"].map(hs_rate_stage)
    grouped["reliability_target"] = reliable_target
    grouped["reliability_label"] = grouped["matches"].map(
        lambda value: "Reliable" if int(value) >= reliable_target else "Low sample"
    )
    return grouped


def deviation_table(agg: pd.DataFrame, metric: str) -> pd.DataFrame:
    if agg.empty or metric not in agg.columns:
        return pd.DataFrame()
    rows = agg[["player_label", "period", metric]].dropna().copy()
    if rows.empty:
        return pd.DataFrame()
    rows["Average"] = rows.groupby("player_label")[metric].transform("mean")
    rows["Deviation"] = rows[metric] - rows["Average"]
    rows["Deviation %"] = rows["Deviation"] / rows["Average"].replace(0, pd.NA)
    rows = rows.rename(columns={"player_label": "Player", "period": "Period", metric: "Value"})
    return rows.sort_values(["Player", "Period"], ascending=[True, False])
