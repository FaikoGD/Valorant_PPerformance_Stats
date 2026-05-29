from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

# Version format: vX.Y.Z_State
# X = major, Y = minor, Z = hotfix, State = Beta / Stable / Perview
APP_VERSION_MAJOR = 3
APP_VERSION_MINOR = 4
APP_VERSION_HOTFIX = 1
APP_VERSION_STATE = "Beta"
APP_VERSION = f"v{APP_VERSION_MAJOR}.{APP_VERSION_MINOR}.{APP_VERSION_HOTFIX}_{APP_VERSION_STATE}"
APP_TITLE = f"VALORANT Performance Dashboard {APP_VERSION}"

# -----------------------------------------------------------------------------
# App/API compatibility constants
# -----------------------------------------------------------------------------
# These names are imported by the existing app.py/api/storage modules in the
# split-file dashboard. They are kept here so replacing config.py does not break
# older or newer project layouts.
DB_PATH = Path("valorant_matches.sqlite3")
DATA_DIR = Path("data")
CONFIG_PATH = DATA_DIR / "dashboard_config.json"
PLAYER_CONFIG_PATH = DATA_DIR / "players.json"
PLAYER_DB_DIR = DATA_DIR / "player_dbs"
ENV_PATH = Path(".env")
ASSET_DIR = Path("assets") / "rank_icons"
LEGACY_DB_PATH = DB_PATH

API_BASE = "https://api.henrikdev.xyz"

# Safe sync defaults: up to 10 matches per request, 300-match cap,
# 6.25s delay, and adaptive 429 cooldown tuned for reliable local syncing.
DEFAULT_MATCHES_PER_REQUEST = 10
PAGE_SIZE = DEFAULT_MATCHES_PER_REQUEST
DEFAULT_PAGE_SIZE = PAGE_SIZE
MAX_FETCH_PAGES = 2999
DEFAULT_MAX_REQUESTS = 300
MAX_REQUESTS = DEFAULT_MAX_REQUESTS
REQUEST_DELAY_SECONDS = 6.25
DEFAULT_REQUEST_DELAY_SECONDS = REQUEST_DELAY_SECONDS
# Backwards-compatible alias used by app.py.
DEFAULT_REQUEST_DELAY = REQUEST_DELAY_SECONDS
REQUEST_DELAY = REQUEST_DELAY_SECONDS
RATE_LIMIT_BACKOFF_SECONDS = 15
# Backwards-compatible aliases used by older app.py versions.
RATE_LIMIT_COOLDOWN = RATE_LIMIT_BACKOFF_SECONDS
RATE_LIMIT_COOLDOWN_SECONDS = RATE_LIMIT_BACKOFF_SECONDS
DEFAULT_RATE_LIMIT_COOLDOWN = RATE_LIMIT_BACKOFF_SECONDS
DEFAULT_RATE_LIMIT_BACKOFF_SECONDS = RATE_LIMIT_BACKOFF_SECONDS
RETRY_AFTER_SECONDS = RATE_LIMIT_BACKOFF_SECONDS
MAX_429_RETRIES = 3
MAX_RETRIES = MAX_429_RETRIES
DEFAULT_MAX_RETRIES = MAX_429_RETRIES

REGIONS = ["eu", "na", "ap", "kr", "latam", "br"]
PLATFORMS = ["pc", "console"]
MODES = [
    "competitive", "unrated", "swiftplay", "spikerush", "escalation",
    "deathmatch", "teamdeathmatch", "replication", "snowballfight",
    "hurm", "newmap", "onefa", "ggteam", "custom", "premier", "all",
]
DEFAULT_REGION = "eu"
DEFAULT_PLATFORM = "pc"
DEFAULT_MODE = "all"
DEFAULT_TIMEZONE = "Europe/Berlin"
DEFAULT_FETCH_PAGES = 10

# Streamlit/Plotly config. Keep graph interaction lightweight and page scrolling predictable.
PLOTLY_CONFIG: dict = {
    "displaylogo": False,
    "scrollZoom": False,
    "responsive": True,
    "modeBarButtonsToRemove": [
        "autoScale2d",
        "lasso2d",
        "select2d",
    ],
}

PLOT_TEMPLATE = "plotly_dark"

PLAYER_COLORS = [
    "#1f66ff",  # blue
    "#ff3040",  # red
    "#22c55e",  # green
    "#f59e0b",  # amber
    "#a855f7",  # purple
    "#06b6d4",  # cyan
    "#f97316",  # orange
    "#ec4899",  # pink
]

VALORANT_HS_TIERS = [
    "Iron 1", "Iron 2", "Iron 3",
    "Bronze 1", "Bronze 2", "Bronze 3",
    "Silver 1", "Silver 2", "Silver 3",
    "Gold 1", "Gold 2", "Gold 3",
    "Platinum 1", "Platinum 2", "Platinum 3",
    "Diamond 1", "Diamond 2", "Diamond 3",
    "Ascendant 1", "Ascendant 2", "Ascendant 3",
    "Immortal 1", "Immortal 2", "Immortal 3",
    "Radiant",
]

# Division-level HS% minimums. These are dashboard guide thresholds, not Riot rank.
# User-requested anchors are preserved:
# Iron 1 = 10.0%, Iron 2 = 11.5%, Iron 3 = 13.5%, Bronze 1 = 15.0%.
HS_DIVISION_MINIMUMS: list[dict[str, float | str]] = [
    {"rank": "Iron 1", "minimum": 10.0},
    {"rank": "Iron 2", "minimum": 11.5},
    {"rank": "Iron 3", "minimum": 13.5},
    {"rank": "Bronze 1", "minimum": 15.0},
    {"rank": "Bronze 2", "minimum": 16.2},
    {"rank": "Bronze 3", "minimum": 17.3},
    {"rank": "Silver 1", "minimum": 18.3},
    {"rank": "Silver 2", "minimum": 19.3},
    {"rank": "Silver 3", "minimum": 20.2},
    {"rank": "Gold 1", "minimum": 21.0},
    {"rank": "Gold 2", "minimum": 21.8},
    {"rank": "Gold 3", "minimum": 22.5},
    {"rank": "Platinum 1", "minimum": 23.2},
    {"rank": "Platinum 2", "minimum": 23.9},
    {"rank": "Platinum 3", "minimum": 24.6},
    {"rank": "Diamond 1", "minimum": 25.3},
    {"rank": "Diamond 2", "minimum": 26.0},
    {"rank": "Diamond 3", "minimum": 26.7},
    {"rank": "Ascendant 1", "minimum": 27.3},
    {"rank": "Ascendant 2", "minimum": 27.9},
    {"rank": "Ascendant 3", "minimum": 28.4},
    {"rank": "Immortal 1", "minimum": 28.9},
    {"rank": "Immortal 2", "minimum": 29.3},
    {"rank": "Immortal 3", "minimum": 29.7},
    {"rank": "Radiant", "minimum": 30.0},
]


def _build_hs_benchmarks() -> list[dict[str, float | str]]:
    rows: list[dict[str, float | str]] = []
    for idx, row in enumerate(HS_DIVISION_MINIMUMS):
        minimum = float(row["minimum"])
        next_minimum = (
            float(HS_DIVISION_MINIMUMS[idx + 1]["minimum"])
            if idx + 1 < len(HS_DIVISION_MINIMUMS)
            else 32.0
        )
        average = minimum + ((next_minimum - minimum) * 0.50)
        excellent = minimum + ((next_minimum - minimum) * 0.85)
        rows.append(
            {
                "rank": str(row["rank"]),
                "minimum": round(minimum, 1),
                "average": round(average, 1),
                "excellent": round(excellent, 1),
                "description": "Approximate HS% guide threshold for this division.",
            }
        )
    return rows


HS_BENCHMARKS = _build_hs_benchmarks()
RANK_TO_HS_MINIMUM = {str(row["rank"]): float(row["minimum"]) for row in HS_DIVISION_MINIMUMS}
RANK_TO_SCORE = {rank: i for i, rank in enumerate(VALORANT_HS_TIERS)}
ACTUAL_RANK_ORDER = VALORANT_HS_TIERS
VALORANT_TIER_ORDER = VALORANT_HS_TIERS
COMPETITIVE_TIER_BY_ID = {
    3: "Iron 1", 4: "Iron 2", 5: "Iron 3",
    6: "Bronze 1", 7: "Bronze 2", 8: "Bronze 3",
    9: "Silver 1", 10: "Silver 2", 11: "Silver 3",
    12: "Gold 1", 13: "Gold 2", 14: "Gold 3",
    15: "Platinum 1", 16: "Platinum 2", 17: "Platinum 3",
    18: "Diamond 1", 19: "Diamond 2", 20: "Diamond 3",
    21: "Ascendant 1", 22: "Ascendant 2", 23: "Ascendant 3",
    24: "Immortal 1", 25: "Immortal 2", 26: "Immortal 3",
    27: "Radiant",
}


# Modes that should be used for normal performance analysis by default.
# The UI normalizes API queue names into these display labels and auto-selects
# only these modes, so Deathmatch/Team Deathmatch/custom games do not distort
# averages unless the user explicitly enables all modes.
ALLOWED_ANALYSIS_MODES = [
    "Unranked",
    "Ranked",
    "Swift Play",
    "Spike Rush",
    "Escalation",
    "Skirmish Ascension",
]
DEFAULT_ANALYSIS_MODES = ALLOWED_ANALYSIS_MODES

# Full display-mode list used by the filter UI.  Values can appear normalized
# from API queues or as future/unknown modes loaded from saved data.
ALL_KNOWN_MODE_LABELS = [
    "Ranked",
    "Unranked",
    "Swift Play",
    "Spike Rush",
    "Escalation",
    "Skirmish Ascension",
    "Replication",
    "Premier",
    "Custom Game",
    "Deathmatch",
    "Team Deathmatch",
    "Snowball Fight",
    "HURM",
    "New Map",
    "One For All",
    "GG Team",
    "Unknown",
]
AUTO_SYNC_INTERVAL_SECONDS = 15 * 60
SMART_SYNC_DUPLICATE_STOP_STREAK = 3
DEFAULT_SMART_SYNC_ENABLED = True
DEFAULT_DETECT_MAX_PAGE = True
SYNC_REQUEST_WINDOW_SECONDS = 60

HOT_STATS = [
    ("K/D", "kd"),
    ("KDA", "kda"),
    ("HS%", "hs_rate"),
    ("ACS", "estimated_acs"),
    ("ADR", "damage_per_round"),
    ("Winrate", "winrate"),
]

MIN_TABLE_CHAR_WIDTH = 8
DEFAULT_TABLE_CHAR_WIDTH = 14


# Stable internal weapon IDs used by the filter UI. These are intentionally
# dashboard-local IDs because Riot/Henrik payload naming can vary between modes
# and patches. The display names remain familiar VALORANT names.
WEAPON_GROUPS: dict[str, list[tuple[str, str]]] = {
    "Sidearms": [
        ("classic", "Classic"),
        ("shorty", "Shorty"),
        ("frenzy", "Frenzy"),
        ("ghost", "Ghost"),
        ("bandit", "Bandit"),
        ("sheriff", "Sheriff"),
    ],
    "SMGs": [
        ("stinger", "Stinger"),
        ("spectre", "Spectre"),
    ],
    "Shotguns": [
        ("bucky", "Bucky"),
        ("judge", "Judge"),
    ],
    "Rifles": [
        ("bulldog", "Bulldog"),
        ("guardian", "Guardian"),
        ("phantom", "Phantom"),
        ("vandal", "Vandal"),
    ],
    "Sniper Rifles": [
        ("marshal", "Marshal"),
        ("outlaw", "Outlaw"),
        ("operator", "Operator"),
    ],
    "Machine Guns": [
        ("ares", "Ares"),
        ("odin", "Odin"),
    ],
    "Melee": [
        ("melee", "Melee"),
    ],
    "Misc / Mode Items": [
        ("golden_gun", "Golden Gun"),
        ("snowball_launcher", "Snowball Launcher"),
        ("ability", "Ability / Utility"),
        ("fall_damage", "Fall Damage"),
        ("unknown_weapon", "Unknown / Other"),
    ],
}

WEAPON_ID_TO_NAME: dict[str, str] = {
    weapon_id: weapon_name
    for weapons in WEAPON_GROUPS.values()
    for weapon_id, weapon_name in weapons
}
WEAPON_NAME_TO_ID: dict[str, str] = {
    weapon_name.lower(): weapon_id
    for weapon_id, weapon_name in WEAPON_ID_TO_NAME.items()
}
WEAPON_ALIASES: dict[str, str] = {
    "goldengun": "golden_gun",
    "golden gun": "golden_gun",
    "snowballlauncher": "snowball_launcher",
    "snowball launcher": "snowball_launcher",
    "equeslotmelee": "melee",
    "equippablemelee": "melee",
    "knife": "melee",
    "melee": "melee",
    "grenadeability": "ability",
    "ability": "ability",
    "abilities": "ability",
    "ultimate": "ability",
}
