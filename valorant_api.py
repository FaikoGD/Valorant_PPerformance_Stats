from __future__ import annotations

import ast
import hashlib
import json
import unicodedata
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote
from collections import Counter

import requests

from config import API_BASE, COMPETITIVE_TIER_BY_ID, ACTUAL_RANK_ORDER
from models import Account


def get_nested(data: Any, path: list[str], default: Any = None) -> Any:
    cur = data
    for key in path:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(key)
    return default if cur is None else cur


def int_or_zero(value: Any) -> int:
    try:
        if value is None or value == "":
            return 0
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def normalize_started_at(metadata: dict[str, Any]) -> str | None:
    started = metadata.get("started_at") or metadata.get("startedAt")
    if started:
        return str(started)
    game_start = metadata.get("game_start") or metadata.get("gameStart")
    if game_start:
        try:
            return datetime.fromtimestamp(int(game_start), tz=timezone.utc).isoformat()
        except (TypeError, ValueError, OSError):
            return None
    return None


def get_map_name(metadata: dict[str, Any]) -> str:
    value = metadata.get("map")
    if isinstance(value, dict):
        return str(value.get("name") or value.get("id") or "Unknown")
    return str(value or "Unknown")


def get_mode_name(metadata: dict[str, Any]) -> str:
    queue = metadata.get("queue")
    if isinstance(queue, dict):
        return str(queue.get("name") or queue.get("id") or "Unknown")
    return str(metadata.get("mode") or queue or "Unknown")


def iter_players(match: dict[str, Any]) -> list[dict[str, Any]]:
    players = match.get("players", [])
    if isinstance(players, list):
        return [p for p in players if isinstance(p, dict)]
    if isinstance(players, dict):
        all_players = players.get("all_players")
        if isinstance(all_players, list):
            return [p for p in all_players if isinstance(p, dict)]
        combined: list[dict[str, Any]] = []
        for team_key in ("red", "blue"):
            part = players.get(team_key, [])
            if isinstance(part, list):
                combined.extend(p for p in part if isinstance(p, dict))
        return combined
    return []


def _norm_text(value: Any, *, strip_accents: bool = False) -> str:
    text = str(value or "").strip().casefold()
    if strip_accents:
        text = "".join(
            ch for ch in unicodedata.normalize("NFKD", text)
            if not unicodedata.combining(ch)
        )
    return text


def _first_value(data: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = data.get(key)
        if value not in (None, ""):
            return value
    return ""


def _candidate_player_objects(match: dict[str, Any]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    direct_keys = ("player", "account", "user", "me", "self")
    for key in direct_keys:
        value = match.get(key)
        if isinstance(value, dict):
            candidates.append(value)

    candidates.extend(iter_players(match))

    # Some Henrik payloads wrap the target player in a stats/player card rather
    # than a full 10-player list. If the match object itself looks player-like,
    # keep it as a last direct candidate.
    if isinstance(match.get("stats"), dict) or any(k in match for k in ("kills", "deaths", "assists", "puuid")):
        candidates.append(match)

    # De-duplicate by object id while preserving order.
    seen: set[int] = set()
    out: list[dict[str, Any]] = []
    for candidate in candidates:
        ident = id(candidate)
        if ident not in seen:
            seen.add(ident)
            out.append(candidate)
    return out


def _player_name_tag(player: dict[str, Any]) -> tuple[str, str]:
    nested_account = player.get("account") if isinstance(player.get("account"), dict) else {}
    nested_game_name = player.get("gameName") if isinstance(player.get("gameName"), dict) else {}

    name = _first_value(
        player,
        (
            "name", "game_name", "gameName", "riot_name", "riotName",
            "display_name", "displayName", "username", "nick",
        ),
    )
    tag = _first_value(
        player,
        ("tag", "tag_line", "tagLine", "riot_tag", "riotTag", "tagline"),
    )

    if not name and isinstance(nested_account, dict):
        name = _first_value(nested_account, ("name", "game_name", "gameName", "display_name", "displayName"))
    if not tag and isinstance(nested_account, dict):
        tag = _first_value(nested_account, ("tag", "tag_line", "tagLine", "tagline"))
    if not name and isinstance(nested_game_name, dict):
        name = _first_value(nested_game_name, ("gameName", "name"))
    if not tag and isinstance(nested_game_name, dict):
        tag = _first_value(nested_game_name, ("tagLine", "tag"))

    # Common compact display fields: "Name#TAG".
    if (not tag) and isinstance(name, str) and "#" in name:
        name_part, tag_part = name.rsplit("#", 1)
        return str(name_part), str(tag_part)

    for combined_key in ("riot_id", "riotId", "display", "displayName"):
        combined = player.get(combined_key)
        if isinstance(combined, str) and "#" in combined:
            name_part, tag_part = combined.rsplit("#", 1)
            return str(name_part), str(tag_part)

    return str(name or ""), str(tag or "")


def find_player(match: dict[str, Any], account: Account) -> dict[str, Any] | None:
    target_name = _norm_text(account.name)
    target_tag = _norm_text(account.tag)
    target_name_plain = _norm_text(account.name, strip_accents=True)
    target_tag_plain = _norm_text(account.tag, strip_accents=True)

    candidates = _candidate_player_objects(match)
    for player in candidates:
        player_name, player_tag = _player_name_tag(player)
        if _norm_text(player_name) == target_name and _norm_text(player_tag) == target_tag:
            return player
        if _norm_text(player_name, strip_accents=True) == target_name_plain and _norm_text(player_tag, strip_accents=True) == target_tag_plain:
            return player

    # If the endpoint returns a player-specific payload with exactly one player
    # object, keep it instead of skipping the whole match. Do not do this for a
    # full match lobby, because that could accidentally save an opponent.
    if len(candidates) == 1:
        only = candidates[0]
        if isinstance(only.get("stats"), dict) or any(k in only for k in ("kills", "deaths", "assists", "damage_made")):
            return only

    return None


def get_rounds_played(match: dict[str, Any]) -> int:
    metadata = match.get("metadata", {}) or {}
    rounds = metadata.get("rounds_played") or metadata.get("roundsPlayed")
    if rounds is not None:
        return int_or_zero(rounds)
    teams = match.get("teams")
    if isinstance(teams, list):
        for team in teams:
            if isinstance(team, dict):
                total = int_or_zero(get_nested(team, ["rounds", "won"], team.get("rounds_won"))) + int_or_zero(get_nested(team, ["rounds", "lost"], team.get("rounds_lost")))
                if total:
                    return total
    if isinstance(teams, dict):
        for team in teams.values():
            if isinstance(team, dict):
                total = int_or_zero(team.get("rounds_won", get_nested(team, ["rounds", "won"], 0))) + int_or_zero(team.get("rounds_lost", get_nested(team, ["rounds", "lost"], 0)))
                if total:
                    return total
    return 0


def did_team_win(match: dict[str, Any], team_id: str | None) -> int | None:
    if not team_id:
        return None
    needle = str(team_id).lower()
    teams = match.get("teams")
    if isinstance(teams, list):
        for team in teams:
            if not isinstance(team, dict):
                continue
            team_name = str(team.get("team_id") or team.get("team") or team.get("id") or "").lower()
            if team_name == needle:
                won = team.get("won")
                if won is not None:
                    return int(bool(won))
    if isinstance(teams, dict):
        data = teams.get(needle) or teams.get(needle.capitalize())
        if isinstance(data, dict):
            won = data.get("has_won", data.get("won"))
            if won is not None:
                return int(bool(won))
    return None


def _possible_weapon_name(obj: dict[str, Any]) -> str | None:
    weapon = obj.get("weapon") or obj.get("finishing_damage") or obj.get("finishingDamage")
    if isinstance(weapon, dict):
        for key in ("name", "display_name", "displayName", "weapon", "type"):
            if weapon.get(key):
                return str(weapon[key])
        nested = weapon.get("weapon")
        if isinstance(nested, dict):
            for key in ("name", "display_name", "displayName"):
                if nested.get(key):
                    return str(nested[key])
    if isinstance(weapon, str):
        return weapon
    for key in ("weapon_name", "weaponName", "damage_type", "damageType"):
        if obj.get(key):
            return str(obj[key])
    return None


def _killer_matches(obj: dict[str, Any], player: dict[str, Any], account: Account) -> bool:
    puuid = str(player.get("puuid") or player.get("puuid1") or "").lower()
    name = account.name.strip().lower()
    tag = account.tag.strip().lower()

    for key in ("killer_puuid", "killerPuuid", "killer", "killer_id", "killerId", "killerPUUID"):
        value = obj.get(key)
        if isinstance(value, dict):
            value = value.get("puuid") or value.get("id") or value.get("name")
        value_s = str(value or "").lower()
        if puuid and value_s == puuid:
            return True
        if value_s == name or value_s == f"{name}#{tag}":
            return True

    # Some APIs use displayName style fields.
    for key in ("killer_display_name", "killerDisplayName", "player_display_name", "playerDisplayName"):
        value_s = str(obj.get(key) or "").lower()
        if value_s == f"{name}#{tag}" or value_s.startswith(name + "#"):
            return True
    return False


def extract_weapons(match: dict[str, Any], player: dict[str, Any], account: Account) -> tuple[list[str], dict[str, int]]:
    """Best-effort weapon extraction. If the match payload has no kill-event weapon data, returns empty."""
    counter: Counter[str] = Counter()

    def visit(obj: Any) -> None:
        if isinstance(obj, dict):
            weapon_name = _possible_weapon_name(obj)
            if weapon_name and _killer_matches(obj, player, account):
                cleaned = weapon_name.replace("EEquippableCategory::", "").strip()
                if cleaned and cleaned.lower() not in {"unknown", "none", "null"}:
                    counter[cleaned] += 1
            for value in obj.values():
                if isinstance(value, (dict, list)):
                    visit(value)
        elif isinstance(obj, list):
            for item in obj:
                if isinstance(item, (dict, list)):
                    visit(item)

    # Only recurse through likely event-heavy areas first. If unavailable, the whole object is still okay.
    for key in ("kills", "rounds", "roundResults", "round_results"):
        if key in match:
            visit(match[key])
    if not counter:
        # fallback: shallow full scan, but still only counts entries that match killer fields
        visit(match)

    return sorted(counter.keys()), dict(counter)


def normalize_rank_name(value: Any) -> str | None:
    """Best-effort conversion of Henrik/Riot rank fields into Iron 1..Radiant."""
    if value is None:
        return None

    if isinstance(value, dict):
        for key in ("name", "tier_name", "tierName", "patched_tier", "currenttierpatched", "currentTierPatched"):
            if value.get(key):
                return normalize_rank_name(value.get(key))
        for key in ("id", "tier", "competitiveTier", "currenttier", "currentTier"):
            if value.get(key) is not None:
                return normalize_rank_name(value.get(key))
        return None

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return COMPETITIVE_TIER_BY_ID.get(int(value))

    text = str(value).strip()
    if not text or text.lower() in {"none", "null", "nan", "unknown", "unrated"}:
        return None

    if text.startswith("{") and text.endswith("}"):
        try:
            return normalize_rank_name(ast.literal_eval(text))
        except Exception:
            pass

    normalized = " ".join(text.replace("_", " ").replace("-", " ").split())
    lowered = normalized.lower()

    for rank in ACTUAL_RANK_ORDER:
        if lowered == rank.lower():
            return rank

    replacements = {
        "plat": "platinum",
        "ascendent": "ascendant",
        "ascendend": "ascendant",
        "acendend": "ascendant",
        "acendent": "ascendant",
    }
    parts = lowered.split()
    if parts:
        family = replacements.get(parts[0], parts[0]).capitalize()
        if family == "Radiant":
            return "Radiant"
        if len(parts) >= 2 and parts[1].isdigit():
            candidate = f"{family} {parts[1]}"
            for rank in ACTUAL_RANK_ORDER:
                if candidate.lower() == rank.lower():
                    return rank

    return normalized if normalized else None


def extract_rank_name(player: dict[str, Any]) -> str:
    # Prefer explicit patched strings because they usually include the division, e.g. "Iron 3".
    string_candidates = [
        player.get("currenttier_patched"),
        player.get("currentTierPatched"),
        player.get("current_tier_patched"),
        player.get("rank"),
    ]
    tier = player.get("tier")
    if isinstance(tier, dict):
        string_candidates.extend([tier.get("name"), tier.get("tierName"), tier.get("patched_tier")])
    else:
        string_candidates.append(tier)

    for candidate in string_candidates:
        normalized = normalize_rank_name(candidate)
        if normalized and normalized != "Unrated":
            return normalized

    numeric_candidates = [
        player.get("currenttier"),
        player.get("currentTier"),
        player.get("competitiveTier"),
        player.get("competitive_tier"),
    ]
    if isinstance(tier, dict):
        numeric_candidates.extend([tier.get("id"), tier.get("tier"), tier.get("value")])

    for candidate in numeric_candidates:
        normalized = normalize_rank_name(candidate)
        if normalized and normalized != "Unrated":
            return normalized

    return "Unknown"


def parse_mmr_rank(payload: dict[str, Any]) -> dict[str, str]:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if not isinstance(data, dict):
        return {}

    current = data.get("current_data") or data.get("currentData") or data.get("current") or data
    if not isinstance(current, dict):
        current = data

    rank = None
    for key in ("currenttierpatched", "currenttier_patched", "currentTierPatched", "tier_name", "tierName", "rank"):
        rank = normalize_rank_name(current.get(key))
        if rank:
            break
    if not rank:
        for key in ("currenttier", "currentTier", "tier", "competitiveTier"):
            rank = normalize_rank_name(current.get(key))
            if rank:
                break

    rr = current.get("ranking_in_tier") or current.get("rankingInTier") or current.get("rr") or ""

    peak = ""
    highest = data.get("highest_rank") or data.get("highestRank")
    if isinstance(highest, dict):
        peak = normalize_rank_name(highest.get("patched_tier") or highest.get("tier") or highest.get("name")) or ""

    return {
        "current_rank": rank or "Unknown",
        "current_rr": str(rr) if rr is not None else "",
        "peak_rank": peak or "",
    }


def fetch_current_mmr(api_key: str, account: Account) -> dict[str, str]:
    encoded_name = quote(account.name.strip(), safe="")
    encoded_tag = quote(account.tag.strip(), safe="")
    url = f"{API_BASE}/valorant/v3/mmr/{account.region}/{account.platform}/{encoded_name}/{encoded_tag}"
    headers = {"Authorization": api_key.strip(), "Accept": "application/json"}
    response = requests.get(url, headers=headers, timeout=45)
    if response.status_code == 429:
        raise requests.HTTPError("RATE_LIMIT", response=response)
    if response.status_code in {401, 403, 404}:
        return {"current_rank": "Unknown", "current_rr": "", "peak_rank": ""}
    response.raise_for_status()
    return parse_mmr_rank(response.json())


def extract_row(match: dict[str, Any], account: Account) -> dict[str, Any] | None:
    metadata = match.get("metadata", {}) or {}
    player = find_player(match, account)
    if player is None:
        return None

    stats = player.get("stats", {}) or {}
    damage = stats.get("damage") if isinstance(stats.get("damage"), dict) else {}

    agent = player.get("agent")
    agent_name = agent.get("name") if isinstance(agent, dict) else player.get("character") or agent

    rank_name = extract_rank_name(player)

    team_id = player.get("team_id") or player.get("team")
    match_id = metadata.get("match_id") or metadata.get("matchid") or metadata.get("id") or match.get("match_id")
    if not match_id:
        raw = json.dumps(match, sort_keys=True, default=str).encode("utf-8")
        match_id = "unknown-" + hashlib.sha1(raw).hexdigest()

    weapons, weapon_counts = extract_weapons(match, player, account)

    return {
        "match_id": str(match_id),
        "started_at": normalize_started_at(metadata),
        "map": get_map_name(metadata),
        "mode": get_mode_name(metadata),
        "agent": str(agent_name or "Unknown"),
        "rank": str(rank_name or "Unknown"),
        "team_id": str(team_id or "Unknown"),
        "won": did_team_win(match, str(team_id) if team_id else None),
        "kills": int_or_zero(stats.get("kills")),
        "deaths": int_or_zero(stats.get("deaths")),
        "assists": int_or_zero(stats.get("assists")),
        "score": int_or_zero(stats.get("score")),
        "damage_dealt": int_or_zero(damage.get("dealt") if damage else player.get("damage_made")),
        "damage_received": int_or_zero(damage.get("received") if damage else player.get("damage_received")),
        "headshots": int_or_zero(stats.get("headshots")),
        "bodyshots": int_or_zero(stats.get("bodyshots")),
        "legshots": int_or_zero(stats.get("legshots")),
        "rounds_played": get_rounds_played(match),
        "weapons": ",".join(weapons),
        "weapon_kills_json": json.dumps(weapon_counts, ensure_ascii=False),
        "raw_json": json.dumps(match, ensure_ascii=False),
    }


def _extract_int_from_payload(payload: Any, candidate_names: set[str]) -> int | None:
    """Best-effort extraction for total/count fields in API metadata.

    HenrikDev response metadata can change shape between endpoint versions.  This
    keeps the dashboard tolerant by looking for common total/count keys without
    depending on a single exact field path.
    """
    if isinstance(payload, dict):
        for key, value in payload.items():
            normalized_key = "".join(ch for ch in str(key).lower() if ch.isalnum())
            if normalized_key in candidate_names:
                try:
                    number = int(float(value))
                    if number >= 0:
                        return number
                except (TypeError, ValueError):
                    pass
        for value in payload.values():
            found = _extract_int_from_payload(value, candidate_names)
            if found is not None:
                return found
    elif isinstance(payload, list):
        for item in payload:
            found = _extract_int_from_payload(item, candidate_names)
            if found is not None:
                return found
    return None


def extract_total_matches(payload: dict[str, Any], batch_size: int | None = None) -> int | None:
    candidates = {
        "total",
        "totalmatches",
        "totalitems",
        "totalcount",
        "matchcount",
        "count",
        "results",
        "resultcount",
    }
    total = _extract_int_from_payload(payload, candidates)
    if total is None:
        return None
    # Guard against accidentally treating the current page size as the global
    # total when the API only reports a per-page count.
    if batch_size is not None and total == int(batch_size):
        return None
    return total


def fetch_one_page_with_meta(api_key: str, account: Account, mode: str, page_size: int, start: int) -> dict[str, Any]:
    encoded_name = quote(account.name.strip(), safe="")
    encoded_tag = quote(account.tag.strip(), safe="")
    url = f"{API_BASE}/valorant/v4/matches/{account.region}/{account.platform}/{encoded_name}/{encoded_tag}"
    headers = {"Authorization": api_key.strip(), "Accept": "application/json"}
    params: dict[str, Any] = {"size": int(page_size), "start": int(start)}
    if mode != "all":
        params["mode"] = mode

    response = requests.get(url, headers=headers, params=params, timeout=45)
    if response.status_code == 401:
        raise RuntimeError("API key was rejected. Check your HenrikDev API key.")
    if response.status_code == 403:
        raise RuntimeError("Request was forbidden. Try again later or check your API access.")
    if response.status_code == 404:
        # Henrik can return 404 for out-of-range pagination. Treat later pages
        # as empty so max-page detection can binary-search cleanly, but keep
        # page 1 strict because that usually means account/region/tag mismatch
        # or no match history for the selected mode.
        if int(start) > 0:
            return {
                "data": [],
                "total_matches": None,
                "status_code": response.status_code,
                "headers": dict(response.headers),
                "payload_keys": [],
            }
        raise RuntimeError(f"No matches found for {account.name}#{account.tag}. Check region/name/tag/platform or selected sync mode.")
    if response.status_code == 429:
        raise requests.HTTPError("RATE_LIMIT", response=response)
    response.raise_for_status()
    payload = response.json()
    batch = payload.get("data") or []
    if not isinstance(batch, list):
        batch = []
    total_matches = extract_total_matches(payload, len(batch))
    return {
        "data": batch,
        "total_matches": total_matches,
        "status_code": response.status_code,
        "headers": dict(response.headers),
        "payload_keys": list(payload.keys()) if isinstance(payload, dict) else [],
    }


def fetch_one_page(api_key: str, account: Account, mode: str, page_size: int, start: int) -> list[dict[str, Any]]:
    page = fetch_one_page_with_meta(api_key, account, mode, page_size, start)
    data = page.get("data") or []
    return data if isinstance(data, list) else []
