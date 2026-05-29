from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import streamlit as st

from config import (
    APP_TITLE,
    AUTO_SYNC_INTERVAL_SECONDS,
    DEFAULT_DETECT_MAX_PAGE,
    DEFAULT_MATCHES_PER_REQUEST,
    DEFAULT_MAX_REQUESTS,
    DEFAULT_PAGE_SIZE,
    DEFAULT_RATE_LIMIT_COOLDOWN,
    DEFAULT_REQUEST_DELAY,
    DEFAULT_SMART_SYNC_ENABLED,
    MAX_FETCH_PAGES,
    MODES,
)
from env_utils import get_env_value, set_env_value
from stats import aggregate_periods, apply_filters, prepare_matches
from storage import get_players, load_config, load_matches, read_sync_meta, update_settings
from sync import format_seconds, sync_account
from ui import (
    inject_css,
    render_benchmark_table,
    render_charts,
    render_daily_cards,
    render_filter_panel,
    render_header,
    render_overall_metrics,
    render_player_color_settings,
    render_player_manager,
    render_recent_matches,
    render_rank_comparison,
)


def _parse_iso_epoch(value: str | None) -> float | None:
    if not value:
        return None
    try:
        text = str(value).replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


def _queue_due_auto_sync(players: list[Any], excluded_keys: set[str]) -> list[str]:
    now = time.time()
    due: list[str] = []
    for player in players:
        if player.key in excluded_keys:
            continue
        meta = read_sync_meta(player)
        finished_epoch = _parse_iso_epoch(meta.get("finished_at"))
        if finished_epoch is None or now - finished_epoch >= AUTO_SYNC_INTERVAL_SECONDS:
            due.append(player.key)
    return due


def _safe_index(items: list[str], value: str, default: int = 0) -> int:
    try:
        return items.index(value)
    except ValueError:
        return default


st.set_page_config(page_title=APP_TITLE, page_icon="🎯", layout="wide")
inject_css()
render_header()

cfg = load_config()
settings = cfg.get("settings", {})
players = get_players(cfg)
players_by_key = {p.key: p for p in players}

main_tabs = st.tabs(["Dashboard", "Compare", "Same Rank", "Matches", "Guide", "Settings"])
dashboard_tab, compare_tab, same_rank_tab, matches_tab, guide_tab, settings_tab = main_tabs

pending_job: dict[str, Any] | None = None
player_colors = dict(settings.get("player_colors", {}) or {})
chart_colors = dict(settings.get("chart_colors", {}) or {})
timezone_name = str(settings.get("timezone", "Europe/Berlin"))

with settings_tab:
    st.header("Settings")
    profile_tab, sync_tab, appearance_tab = st.tabs(["Profiles", "Sync", "Appearance"])

    with profile_tab:
        managed_player = render_player_manager(players)
        players = get_players(load_config())
        players_by_key = {p.key: p for p in players}

    with sync_tab:
        st.subheader("HenrikDev sync")
        st.markdown(
            '<a href="https://docs.henrikdev.xyz/" target="_blank" rel="noopener noreferrer">Open HenrikDev API website ↗</a>',
            unsafe_allow_html=True,
        )
        saved_api_key = get_env_value("HENRIK_API_KEY", "")
        labels = [p.display for p in players]
        default_sync_labels = labels[:1]
        if players and "players_to_sync_v3_3" not in st.session_state:
            st.session_state["players_to_sync_v3_3"] = default_sync_labels

        with st.form("sync_settings_form"):
            api_key = st.text_input("HenrikDev API key", value=saved_api_key, type="password", key="henrik_api_key_form")
            col_mode, col_tz = st.columns(2)
            with col_mode:
                mode_default = str(settings.get("mode", "all"))
                mode = st.selectbox("Sync mode", MODES, index=_safe_index(MODES, mode_default), key="sync_mode_form")
            with col_tz:
                timezone_name_form = st.text_input("Dashboard timezone", value=timezone_name, key="dashboard_timezone_form")

            st.markdown("#### Safe sync")
            safe_sync_enabled = st.toggle("Safe Sync", value=bool(settings.get("safe_sync_enabled", True)), key="safe_sync_enabled_form")
            col_cap, col_exact = st.columns(2)
            with col_cap:
                quick_cap = st.slider(
                    "Quick cap",
                    min_value=25,
                    max_value=1000,
                    value=min(int(settings.get("max_requests", DEFAULT_MAX_REQUESTS)), 1000),
                    step=25,
                    key="sync_quick_cap_slider_form",
                )
            with col_exact:
                max_requests_exact = st.number_input(
                    "Exact match limit (< 3000)",
                    min_value=1,
                    max_value=min(int(MAX_FETCH_PAGES), 2999),
                    value=int(settings.get("max_requests", DEFAULT_MAX_REQUESTS)),
                    step=25,
                    key="sync_max_requests_exact_form",
                )
            use_quick_cap = st.checkbox("Use quick cap", value=False, key="sync_use_quick_cap_form")
            max_requests = int(quick_cap if use_quick_cap else max_requests_exact)

            matches_per_request = st.number_input(
                "Matches per API request",
                min_value=1,
                max_value=10,
                value=max(1, min(int(settings.get("page_size", DEFAULT_MATCHES_PER_REQUEST)), 10)),
                step=1,
                key="sync_matches_per_request_form",
                help="HenrikDev v4 match history supports size 1-10. Higher values reduce request count.",
            )

            col_delay, col_cooldown, col_pace = st.columns(3)
            with col_delay:
                request_delay = st.number_input(
                    "Delay after each request",
                    min_value=0.25,
                    max_value=60.0,
                    value=float(settings.get("request_delay", DEFAULT_REQUEST_DELAY)),
                    step=0.05,
                    key="sync_request_delay_form",
                )
            with col_cooldown:
                cooldown = st.number_input(
                    "Cooldown on 429",
                    min_value=1,
                    max_value=900,
                    value=int(settings.get("cooldown", DEFAULT_RATE_LIMIT_COOLDOWN)),
                    step=1,
                    key="sync_cooldown_form",
                )
            with col_pace:
                target_rpm = st.number_input("Target req/min helper", min_value=1.0, max_value=60.0, value=10.0, step=0.5)
                st.caption(f"{target_rpm:.1f}/min = {60.0 / target_rpm:.2f}s delay")

            smart_sync = st.toggle(
                "Smart re-sync / skip cached games",
                value=bool(settings.get("smart_sync", DEFAULT_SMART_SYNC_ENABLED)),
                key="smart_sync_enabled_form",
            )
            detect_max_pages = st.toggle(
                "Detect max page before download",
                value=bool(settings.get("detect_max_pages", DEFAULT_DETECT_MAX_PAGE)),
                key="detect_max_pages_enabled_form",
            )

            auto_sync_enabled = False
            excluded_auto_keys: set[str] = set()
            if players:
                st.markdown("#### Auto sync queue")
                auto_sync_enabled = st.toggle(
                    "Auto-check every 15 minutes",
                    value=bool(settings.get("auto_sync_enabled", False)),
                    key="auto_sync_enabled_form",
                    help="Runs while the dashboard is open. It is not a Windows service.",
                )
                label_by_key = {p.key: p.display for p in players}
                saved_excluded = [k for k in settings.get("auto_sync_excluded_keys", []) if k in label_by_key]
                excluded_display = st.multiselect(
                    "Do not auto-sync these profiles",
                    labels,
                    default=[label_by_key[k] for k in saved_excluded],
                    key="auto_sync_excluded_display_form",
                )
                excluded_auto_keys = {p.key for p in players if p.display in excluded_display}

            with st.expander("Manual sync", expanded=True):
                sync_choices = st.multiselect(
                    "Players to sync",
                    labels,
                    default=[label for label in st.session_state.get("players_to_sync_v3_3", default_sync_labels) if label in labels],
                    key="players_to_sync_v3_3_form",
                )
                selected_sync_keys = [p.key for p in players if p.display in sync_choices]
                st.caption(
                    f"Plan: up to {max_requests} matches per selected player, "
                    f"~{max(1, -(-int(max_requests) // max(1, int(matches_per_request))))} API requests at size {int(matches_per_request)}. "
                    f"Full-cap time at this delay: {format_seconds(float(request_delay) * max(1, -(-int(max_requests) // max(1, int(matches_per_request)))))} per player."
                )

            col_save, col_sync = st.columns(2)
            save_clicked = col_save.form_submit_button("Save settings", width="stretch")
            sync_clicked = col_sync.form_submit_button("Save & sync selected", type="primary", width="stretch")

        if save_clicked or sync_clicked:
            if api_key.strip():
                set_env_value("HENRIK_API_KEY", api_key.strip())
            update_settings(
                mode=mode,
                timezone=timezone_name_form,
                page_size=int(matches_per_request),
                max_requests=int(max_requests),
                request_delay=float(request_delay),
                cooldown=int(cooldown),
                safe_sync_enabled=bool(safe_sync_enabled),
                smart_sync=bool(smart_sync),
                detect_max_pages=bool(detect_max_pages),
                auto_sync_enabled=bool(auto_sync_enabled),
                auto_sync_excluded_keys=list(excluded_auto_keys),
                player_colors=player_colors,
                chart_colors=chart_colors,
            )
            settings = load_config().get("settings", {})
            timezone_name = str(settings.get("timezone", timezone_name_form))
            st.success("Settings saved.")
            if sync_clicked:
                pending_job = {
                    "source": "manual",
                    "player_keys": selected_sync_keys,
                    "api_key": api_key,
                    "mode": mode,
                    "max_requests": int(max_requests),
                    "page_size": int(matches_per_request),
                    "request_delay": float(request_delay),
                    "cooldown": int(cooldown),
                    "smart_sync": bool(smart_sync),
                    "detect_max_pages": bool(detect_max_pages),
                }

        st.info("For about 10 requests/minute, use a delay of 6.00 seconds or a little above. With size=10, 300 matches need roughly 30 match-history requests instead of 300.")

    with appearance_tab:
        st.subheader("Display")
        player_colors, chart_colors = render_player_color_settings(players, settings)
        update_settings(player_colors=player_colors, chart_colors=chart_colors)

# Auto-sync is evaluated after settings. Manual sync takes priority.
settings = load_config().get("settings", {})
players = get_players(load_config())
players_by_key = {p.key: p for p in players}
timezone_name = str(settings.get("timezone", timezone_name))
player_colors = dict(settings.get("player_colors", {}) or player_colors)
chart_colors = dict(settings.get("chart_colors", {}) or chart_colors)

if pending_job is None and players and bool(settings.get("auto_sync_enabled", False)):
    api_key_for_auto = get_env_value("HENRIK_API_KEY", "")
    due_keys = _queue_due_auto_sync(players, set(settings.get("auto_sync_excluded_keys", [])))
    if due_keys and api_key_for_auto.strip():
        pending_job = {
            "source": "auto",
            "player_keys": due_keys,
            "api_key": api_key_for_auto,
            "mode": settings.get("mode", "all"),
            "max_requests": int(settings.get("max_requests", DEFAULT_MAX_REQUESTS)),
            "request_delay": float(settings.get("request_delay", DEFAULT_REQUEST_DELAY)),
            "cooldown": int(settings.get("cooldown", DEFAULT_RATE_LIMIT_COOLDOWN)),
            "smart_sync": bool(settings.get("smart_sync", DEFAULT_SMART_SYNC_ENABLED)),
            "detect_max_pages": bool(settings.get("detect_max_pages", DEFAULT_DETECT_MAX_PAGE)),
        }

if pending_job and pending_job.get("player_keys"):
    with settings_tab:
        with st.expander("Sync progress", expanded=True):
            st.session_state["sync_running"] = True
            title = "Manual sync" if pending_job.get("source") == "manual" else "Auto sync queue"
            st.markdown(f"### {title}")
            combined_results: list[dict[str, Any]] = []
            try:
                for key in pending_job["player_keys"]:
                    player = players_by_key.get(key)
                    if player is None:
                        continue
                    try:
                        result = sync_account(
                            str(pending_job["api_key"]),
                            player,
                            str(pending_job["mode"]),
                            int(pending_job["max_requests"]),
                            int(pending_job.get("page_size", DEFAULT_MATCHES_PER_REQUEST)),
                            float(pending_job["request_delay"]),
                            int(pending_job["cooldown"]),
                            smart_sync=bool(pending_job["smart_sync"]),
                            detect_max_pages=bool(pending_job["detect_max_pages"]),
                        )
                        combined_results.append(result)
                    except Exception as exc:
                        st.error(f"{player.display}: {exc}")
            finally:
                st.session_state["sync_running"] = False

            if combined_results:
                total_processed = sum(int(r.get("processed_matches") or 0) for r in combined_results)
                total_new = sum(int(r.get("saved_new") or 0) for r in combined_results)
                total_updated = sum(int(r.get("updated_existing") or 0) for r in combined_results)
                total_requests = sum(int(r.get("requests_attempted") or 0) for r in combined_results)
                total_429 = sum(int(r.get("rate_limits") or 0) for r in combined_results)
                peak_60 = max((int(r.get("requests_last_60s_peak") or 0) for r in combined_results), default=0)
                detected_pages = sum(int(r.get("detected_pages") or 0) for r in combined_results)
                st.success(
                    f"Combined sync summary — detected pages: {detected_pages} | "
                    f"processed: {total_processed} | new: {total_new} | updated: {total_updated} | "
                    f"API requests: {total_requests} | peak 60s window: {peak_60} | 429s: {total_429}"
                )

if not players:
    with dashboard_tab:
        st.info("Add at least one player in Settings → Profiles.")
    with compare_tab:
        st.info("Add profiles first in Settings → Profiles.")
    with same_rank_tab:
        st.info("Add profiles first in Settings → Profiles.")
    with matches_tab:
        st.info("Add profiles first in Settings → Profiles.")
    with guide_tab:
        render_benchmark_table()
    st.stop()

frames = []
for player in players:
    raw = load_matches(player)
    if not raw.empty:
        frames.append(raw)

if not frames:
    with dashboard_tab:
        st.warning("No cached matches yet. Open Settings → Sync and sync one or more players.")
    with guide_tab:
        render_benchmark_table()
    st.stop()

raw_all = pd.concat(frames, ignore_index=True)
all_matches = prepare_matches(raw_all, timezone_name)
if all_matches.empty:
    with dashboard_tab:
        st.warning("Cached matches exist, but none had valid timestamps. Try syncing again in Settings → Sync.")
    with guide_tab:
        render_benchmark_table()
    st.stop()

with dashboard_tab:
    filters = render_filter_panel(
        all_matches,
        default_aggregation=settings.get("aggregation", "Day"),
        default_min_reliable=int(settings.get("min_matches_reliable", 3)),
    )
    update_settings(
        aggregation=filters.aggregation,
        min_matches_reliable=int(filters.min_matches_reliable),
        player_colors=player_colors,
        chart_colors=chart_colors,
    )
    filtered = apply_filters(all_matches, filters)
    agg = aggregate_periods(filtered, filters.aggregation, filters.min_matches_reliable)
    st.caption("Normal match history provides registered head/body/leg hits, not total bullets fired.")
    render_overall_metrics(filtered)
    render_daily_cards(agg)
    render_charts(filtered, agg, key_prefix="dashboard", player_colors=player_colors, chart_colors=chart_colors)

with compare_tab:
    st.subheader("Multi-player comparison")
    st.caption("Uses the same active filters from the Dashboard tab.")
    if filtered["player_label"].nunique() < 2:
        st.info("Select at least two players in the Dashboard → Players filter to compare them.")
    else:
        render_overall_metrics(filtered)
        render_charts(filtered, agg, key_prefix="compare", player_colors=player_colors, chart_colors=chart_colors)

# Reuse the dashboard filter state where possible for the remaining tabs.
try:
    filtered_for_other_tabs = filtered
except NameError:
    fallback_filters = render_filter_panel(all_matches)
    filtered_for_other_tabs = apply_filters(all_matches, fallback_filters)

with same_rank_tab:
    render_rank_comparison(filtered_for_other_tabs, key_prefix="same_rank")

with matches_tab:
    render_recent_matches(filtered_for_other_tabs)

with guide_tab:
    render_benchmark_table()
