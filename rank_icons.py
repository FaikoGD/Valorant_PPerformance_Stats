from __future__ import annotations

import shutil
from pathlib import Path
from urllib.parse import quote

import requests

from config import ASSET_DIR, VALORANT_TIER_ORDER


def rank_icon_filename(tier: str) -> str | None:
    tier = str(tier or "").strip()
    if not tier or tier == "No data" or tier == "Unknown":
        return None
    if tier == "Radiant":
        return "Radiant Rank.png"
    return f"{tier} Rank.png"


def _safe_icon_path(tier: str) -> Path | None:
    filename = rank_icon_filename(tier)
    if not filename:
        return None
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    return ASSET_DIR / filename.replace(" ", "_")



def _candidate_icon_paths(tier: str) -> list[Path]:
    filename = rank_icon_filename(tier)
    if not filename:
        return []
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    candidates = [
        ASSET_DIR / filename,
        ASSET_DIR / filename.replace(" ", "_"),
        ASSET_DIR / filename.lower().replace(" ", "_"),
        ASSET_DIR / filename.lower(),
    ]
    # Include any close existing file, e.g. user-provided assets with different
    # spacing/casing. This fixes local rank badge integration without forcing a
    # redownload.
    stem_key = "".join(ch for ch in Path(filename).stem.lower() if ch.isalnum())
    if ASSET_DIR.exists():
        for path in ASSET_DIR.iterdir():
            if not path.is_file():
                continue
            path_key = "".join(ch for ch in path.stem.lower() if ch.isalnum())
            if path_key == stem_key:
                candidates.append(path)
    unique: list[Path] = []
    seen = set()
    for candidate in candidates:
        key = str(candidate).lower()
        if key not in seen:
            unique.append(candidate)
            seen.add(key)
    return unique


def _looks_like_image(path: Path) -> bool:
    if not path.exists() or path.stat().st_size <= 0:
        return False
    try:
        head = path.read_bytes()[:32]
    except OSError:
        return False
    return head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8") or head.startswith(b"RIFF") or head.startswith(b"GIF")


def _download_file(url: str, target: Path) -> bool:
    try:
        response = requests.get(
            url,
            timeout=25,
            headers={"User-Agent": "Mozilla/5.0 VALORANT local dashboard"},
            allow_redirects=True,
        )
        content_type = response.headers.get("content-type", "").lower()
        if response.status_code == 200 and response.content and "image" in content_type:
            target.write_bytes(response.content)
            return _looks_like_image(target)
    except Exception:
        return False
    return False


def _download_from_fandom(tier: str, target: Path) -> bool:
    filename = rank_icon_filename(tier)
    if not filename:
        return False
    fandom_name = filename.replace(" ", "_")
    url = f"https://valorant.fandom.com/wiki/Special:FilePath/{quote(fandom_name)}"
    return _download_file(url, target)


def _download_from_valorant_api(tier: str, target: Path) -> bool:
    """Fallback downloader using Valorant-API competitive tier assets."""
    try:
        response = requests.get("https://valorant-api.com/v1/competitivetiers", timeout=25)
        response.raise_for_status()
        payload = response.json()
        sets = payload.get("data") or []
        if not sets:
            return False

        # Usually the last item is the newest competitive-tier asset set.
        for tier_set in reversed(sets):
            tiers = tier_set.get("tiers") or []
            for item in tiers:
                tier_name = str(item.get("tierName") or "").strip()
                if tier_name.lower() != tier.lower():
                    continue
                icon_url = item.get("largeIcon") or item.get("smallIcon")
                if icon_url and _download_file(icon_url, target):
                    return True
    except Exception:
        return False
    return False


def get_rank_icon_path(tier: str, force_refresh: bool = False) -> str | None:
    """Return a local file path for a rank icon.

    Important: this is intentionally NOT st.cache_data cached. If a previous icon
    failed or got saved as an HTML error page, the dashboard can retry later.
    """
    target = _safe_icon_path(tier)
    if target is None:
        return None

    if force_refresh:
        for candidate in _candidate_icon_paths(tier):
            if candidate.exists():
                try:
                    candidate.unlink()
                except OSError:
                    pass

    for candidate in _candidate_icon_paths(tier):
        if _looks_like_image(candidate):
            return str(candidate)

    # Delete invalid old files, like HTML error pages saved as .png.
    for candidate in _candidate_icon_paths(tier):
        if candidate.exists() and not _looks_like_image(candidate):
            try:
                candidate.unlink()
            except OSError:
                pass

    if _download_from_fandom(tier, target):
        return str(target)

    if _download_from_valorant_api(tier, target):
        return str(target)

    return None


def refresh_rank_icon_cache() -> dict[str, int]:
    """Clear and re-download all rank icons. Returns a small result summary."""
    if ASSET_DIR.exists():
        shutil.rmtree(ASSET_DIR, ignore_errors=True)
    ASSET_DIR.mkdir(parents=True, exist_ok=True)

    ok = 0
    failed = 0
    for tier in VALORANT_TIER_ORDER:
        if get_rank_icon_path(tier, force_refresh=True):
            ok += 1
        else:
            failed += 1
    return {"downloaded": ok, "failed": failed}
