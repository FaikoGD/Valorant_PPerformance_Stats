from __future__ import annotations

import base64
import html
import mimetypes
from pathlib import Path
from datetime import timedelta
from typing import Any

import pandas as pd
import streamlit as st

from charts import (
    deviation_chart,
    hit_distribution_chart,
    metric_comparison_chart,
    player_color,
    reliability_chart,
    tier_chart,
    top_category_chart,
)
from config import (
    ALL_KNOWN_MODE_LABELS,
    ALLOWED_ANALYSIS_MODES,
    DEFAULT_TABLE_CHAR_WIDTH,
    HOT_STATS,
    HS_BENCHMARKS,
    MIN_TABLE_CHAR_WIDTH,
    PLOTLY_CONFIG,
    APP_VERSION,
)
from models import Account
from rank_icons import get_rank_icon_path
from stats import (
    FilterSelection,
    available_filter_values,
    default_reliable_modes,
    deviation_table,
    overall_summary,
    weapon_filter_options,
)
from storage import (
    count_matches,
    export_player_csv,
    migrate_legacy_database,
    player_db_path,
    remove_player_config,
    upsert_player_config,
)


def inject_css() -> None:
    st.markdown(
        """
        <style>
        [data-testid="stAppViewContainer"] {
            background:
                radial-gradient(circle at top left, rgba(126,87,255,0.20), transparent 34%),
                radial-gradient(circle at top right, rgba(255,70,85,0.16), transparent 30%),
                linear-gradient(135deg, #070911 0%, #101421 45%, #07080D 100%);
        }
        [data-testid="stSidebar"] {
            background: rgba(9, 12, 21, 0.96);
            border-right: 1px solid rgba(255,255,255,0.08);
        }
        .block-container { padding-top: 2rem; padding-bottom: 3rem; }
        .section-card {
            border: 1px solid rgba(255,255,255,0.10);
            background: linear-gradient(145deg, rgba(255,255,255,0.060), rgba(255,255,255,0.025));
            border-radius: 22px;
            padding: 16px 18px;
            margin: 14px 0 18px 0;
            box-shadow: 0 14px 34px rgba(0,0,0,0.23);
        }
        .section-title {
            font-size: 1.05rem;
            font-weight: 800;
            letter-spacing: 0.01em;
            margin-bottom: 8px;
            color: rgba(255,255,255,0.95);
        }
        .muted { color: rgba(255,255,255,0.58); }
        .player-chip {
            display: inline-flex;
            align-items: center;
            gap: 7px;
            border: 1px solid rgba(255,255,255,0.12);
            border-radius: 999px;
            padding: 3px 9px;
            background: rgba(255,255,255,0.04);
            font-size: 0.84rem;
            white-space: normal;
        }
        .player-dot {
            width: 9px;
            height: 9px;
            border-radius: 999px;
            display: inline-block;
            flex: 0 0 auto;
        }
        .rank-badge {
            display: inline-flex;
            align-items: center;
            gap: 7px;
            min-width: 0;
            font-weight: 750;
        }
        .rank-badge img {
            width: 24px;
            height: 24px;
            object-fit: contain;
            filter: drop-shadow(0 3px 8px rgba(0,0,0,.45));
            flex: 0 0 auto;
        }
        .profile-card {
            border: 1px solid rgba(255,255,255,.10);
            border-radius: 18px;
            padding: 14px;
            background: rgba(255,255,255,.04);
            margin-bottom: 10px;
        }
        .settings-hint {
            color: rgba(255,255,255,.62);
            font-size: .88rem;
        }
        .stat-table-wrap {
            width: 100%;
            overflow-x: auto;
            padding-bottom: 4px;
        }
        table.stat-table {
            min-width: max-content;
            border-collapse: separate;
            border-spacing: 0 8px;
            width: 100%;
        }
        table.stat-table th {
            text-align: left;
            font-size: 0.74rem;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: rgba(255,255,255,0.45);
            padding: 0 10px;
            white-space: nowrap;
        }
        table.stat-table td {
            background: rgba(255,255,255,0.045);
            border-top: 1px solid rgba(255,255,255,0.07);
            border-bottom: 1px solid rgba(255,255,255,0.07);
            padding: 10px;
            white-space: nowrap;
        }
        table.stat-table td:first-child {
            border-left: 1px solid rgba(255,255,255,0.07);
            border-top-left-radius: 12px;
            border-bottom-left-radius: 12px;
            font-weight: 700;
        }
        table.stat-table td:last-child {
            border-right: 1px solid rgba(255,255,255,0.07);
            border-top-right-radius: 12px;
            border-bottom-right-radius: 12px;
        }
        .compact-hot-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(112px, 1fr));
            gap: 10px;
        }
        .compact-hot-card {
            border: 1px solid rgba(255,255,255,0.10);
            border-radius: 14px;
            background: rgba(255,255,255,0.045);
            padding: 10px 11px;
        }
        .compact-hot-label {
            color: rgba(255,255,255,0.50);
            font-size: 0.72rem;
            text-transform: uppercase;
            letter-spacing: 0.06em;
        }
        .compact-hot-value {
            color: rgba(255,255,255,0.94);
            font-weight: 800;
            font-size: 1.08rem;
            margin-top: 2px;
        }
        .performance-player-row {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            border-top: 1px solid rgba(255,255,255,0.08);
            padding: 8px 0;
        }
        .performance-stats {
            text-align: right;
            color: rgba(255,255,255,0.84);
            font-size: 0.86rem;
            white-space: normal;
        }
        div[data-testid="stMetric"] {
            border: 1px solid rgba(255,255,255,0.12);
            background: linear-gradient(145deg, rgba(255,255,255,0.08), rgba(255,255,255,0.035));
            border-radius: 22px;
            padding: 16px;
            box-shadow: 0 12px 32px rgba(0,0,0,0.22);
        }
        div[data-testid="stVerticalBlockBorderWrapper"] {
            border-color: rgba(255,255,255,0.12) !important;
            background: linear-gradient(145deg, rgba(255,255,255,0.065), rgba(255,255,255,0.025));
            border-radius: 22px;
        }
        div[data-testid="stDataFrame"] { border-radius: 18px; overflow: hidden; }

        * { box-sizing: border-box; }
        .stMarkdown, .stText, p, span, div { overflow-wrap: anywhere; }
        .sync-panel {
            border: 1px solid rgba(255,70,85,0.28);
            background: linear-gradient(135deg, rgba(255,70,85,0.10), rgba(15,23,42,0.70));
            border-radius: 18px;
            padding: 14px 16px;
            margin: 8px 0 12px 0;
            box-shadow: 0 14px 34px rgba(0,0,0,0.22);
        }
        .sync-title {
            font-size: 1.02rem;
            font-weight: 900;
            letter-spacing: .02em;
            color: rgba(255,255,255,0.96);
        }
        .sync-status {
            color: rgba(255,255,255,0.72);
            margin: 3px 0 10px 0;
        }
        .sync-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(135px, 1fr));
            gap: 8px;
        }
        .sync-grid > div {
            min-width: 0;
            border: 1px solid rgba(255,255,255,0.08);
            background: rgba(255,255,255,0.045);
            border-radius: 12px;
            padding: 8px 10px;
        }
        .sync-grid span {
            display: block;
            color: rgba(255,255,255,0.50);
            font-size: .70rem;
            text-transform: uppercase;
            letter-spacing: .055em;
        }
        .sync-grid b {
            display: block;
            color: rgba(255,255,255,0.94);
            font-size: clamp(.86rem, 1.3vw, .98rem);
            line-height: 1.18;
            overflow-wrap: anywhere;
        }
        .js-plotly-plot .xtick text, .js-plotly-plot .ytick text {
            font-size: 12px !important;
        }
        @media (max-width: 900px) {
            .block-container { padding-left: .85rem; padding-right: .85rem; }
            .section-card { padding: 13px 12px; border-radius: 18px; }
            .performance-player-row { align-items: flex-start; flex-direction: column; }
            .performance-stats { text-align: left !important; white-space: normal !important; }
            .player-chip { white-space: normal !important; }
            table.stat-table th, table.stat-table td { padding: 8px; }
        }

        </style>
        """,
        unsafe_allow_html=True,
    )


def _plot(fig, key: str) -> None:
    st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG, key=key)


def _dataframe(df: pd.DataFrame, **kwargs: Any) -> None:
    st.dataframe(df, width="stretch", **kwargs)


def render_header() -> None:
    st.title(f"🎯 VALORANT Performance Dashboard {APP_VERSION}")


def format_percent(x: Any) -> str:
    try:
        if pd.isna(x):
            return "—"
        return f"{float(x) * 100:.1f}%"
    except Exception:
        return "—"


def format_number(x: Any, digits: int = 2) -> str:
    try:
        if pd.isna(x):
            return "—"
        return f"{float(x):.{digits}f}"
    except Exception:
        return "—"


def _fmt_metric(column: str, value: Any) -> str:
    if column in {"HS%", "Winrate", "hs_rate", "winrate", "Deviation %"}:
        return format_percent(value)
    if column in {"Matches", "matches"}:
        try:
            return str(int(value))
        except Exception:
            return "—"
    return format_number(value, 2)


def _player_chip(name: str, color: str) -> str:
    return (
        '<span class="player-chip">'
        f'<span class="player-dot" style="background:{html.escape(color)}"></span>'
        f'{html.escape(name)}'
        '</span>'
    )


def _image_data_uri(path: str | None) -> str | None:
    if not path:
        return None
    try:
        file_path = Path(path)
        if not file_path.exists() or file_path.stat().st_size <= 0:
            return None
        mime = mimetypes.guess_type(str(file_path))[0] or "image/png"
        payload = base64.b64encode(file_path.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{payload}"
    except Exception:
        return None


def _rank_badge_html(rank: Any, *, show_text: bool = True) -> str:
    rank_text = str(rank or "Unknown").strip()
    if not rank_text or rank_text.lower() in {"unknown", "none", "nan", "no data"}:
        return '<span class="muted">Unknown</span>' if show_text else ""
    uri = _image_data_uri(get_rank_icon_path(rank_text))
    img = f'<img src="{uri}" alt="{html.escape(rank_text)}" />' if uri else ""
    text = html.escape(rank_text) if show_text else ""
    return f'<span class="rank-badge">{img}<span>{text}</span></span>'


def _section_start(title: str, subtitle: str | None = None) -> None:
    sub = f'<div class="muted">{html.escape(subtitle)}</div>' if subtitle else ""
    st.markdown(f'<div class="section-card"><div class="section-title">{html.escape(title)}</div>{sub}', unsafe_allow_html=True)


def _section_end() -> None:
    st.markdown("</div>", unsafe_allow_html=True)


def render_player_color_settings(players: list[Account], settings: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """Sidebar color controls kept compatible with app.py.

    The current charts still use the stable default palette, but returning these
    dictionaries keeps settings persistence working and lets the UI expose the
    requested player/color ownership more clearly.
    """
    saved_player_colors = dict(settings.get("player_colors", {}) or {})
    saved_chart_colors = dict(settings.get("chart_colors", {}) or {})

    player_colors: dict[str, str] = {}
    chart_colors: dict[str, str] = {}

    with st.expander("Display colors", expanded=False):
        st.caption("These colors are saved in data/dashboard_config.json.")
        for idx, player in enumerate(players):
            key = player.display
            default = str(saved_player_colors.get(key) or saved_player_colors.get(player.label) or player_color(idx))
            player_colors[key] = st.color_picker(
                f"{player.label or player.name} color",
                value=default,
                key=f"player_color_{idx}_{abs(hash(key))}",
            )

        chart_defaults = {
            "head": saved_chart_colors.get("head", "#1f66ff"),
            "body": saved_chart_colors.get("body", "#ff3040"),
            "leg": saved_chart_colors.get("leg", "#f59e0b"),
        }
        cols = st.columns(3)
        chart_colors["head"] = cols[0].color_picker("Head hits", value=chart_defaults["head"], key="chart_color_head")
        chart_colors["body"] = cols[1].color_picker("Body hits", value=chart_defaults["body"], key="chart_color_body")
        chart_colors["leg"] = cols[2].color_picker("Leg hits", value=chart_defaults["leg"], key="chart_color_leg")

    return player_colors, chart_colors


def render_player_manager(players: list[Account]) -> Account:
    st.subheader("Player profiles")
    st.markdown('<div class="settings-hint">Add, edit, export, or forget local profiles. Match databases stay in <code>data/player_dbs/</code>.</div>', unsafe_allow_html=True)

    selected = players[0] if players else Account("Me", "", "", "eu", "pc")
    if players:
        labels = [f"{p.display} — {count_matches(p)} matches" for p in players]
        idx = st.selectbox("Edit existing profile", range(len(players)), format_func=lambda i: labels[i], key="manage_existing_player_main")
        selected = players[idx]
        st.markdown(
            '<div class="profile-card">'
            f'<b>{html.escape(selected.display)}</b><br>'
            f'<span class="muted">DB: {html.escape(str(player_db_path(selected)))}</span>'
            '</div>',
            unsafe_allow_html=True,
        )

    edit_tabs = st.tabs(["Add / edit", "Actions"])
    with edit_tabs[0]:
        form_key = f"player_profile_form_{abs(hash(selected.key)) if players else 'new'}"
        with st.form(form_key, clear_on_submit=False):
            label = st.text_input("Label", value=selected.label or "Me", key=f"edit_label_{form_key}")
            name = st.text_input("Riot name", value=selected.name, key=f"edit_name_{form_key}")
            tag = st.text_input("Tag", value=selected.tag, key=f"edit_tag_{form_key}")
            col_region, col_platform = st.columns(2)
            with col_region:
                regions = ["eu", "na", "ap", "kr", "latam", "br"]
                region = st.selectbox("Region", regions, index=regions.index(selected.region) if selected.region in regions else 0, key=f"edit_region_{form_key}")
            with col_platform:
                platforms = ["pc", "console"]
                platform = st.selectbox("Platform", platforms, index=platforms.index(selected.platform) if selected.platform in platforms else 0, key=f"edit_platform_{form_key}")
            save_profile = st.form_submit_button("Save profile", type="primary", width="stretch")
            if save_profile:
                acc = Account(label=label.strip() or f"{name}#{tag}", name=name.strip(), tag=tag.strip(), region=region, platform=platform)
                if acc.name and acc.tag:
                    upsert_player_config(acc)
                    st.success(f"Saved {acc.display}")
                    st.rerun()
                else:
                    st.error("Riot name and tag are required.")

    with edit_tabs[1]:
        col_a, col_b, col_c = st.columns(3)
        if players and col_a.button("Export selected CSV", width="stretch", key="export_selected_csv_main"):
            out = export_player_csv(selected)
            st.success(f"Exported: {out}")
        if col_b.button("Import old database", width="stretch", key="import_legacy_db_main"):
            result = migrate_legacy_database()
            st.success(
                f"Imported {result['imported_new']} new rows, updated {result['updated_existing']} existing rows, "
                f"players found: {result['players']}, skipped: {result['skipped']}."
            )
            st.rerun()
        if players and col_c.button("Forget selected", width="stretch", key="forget_selected_profile_main"):
            remove_player_config(selected.key)
            st.warning("Profile removed from config. The player database file was not deleted.")
            st.rerun()
    return selected


def render_filter_panel(df: pd.DataFrame, default_aggregation: str = "Day", default_min_reliable: int = 3) -> FilterSelection:
    values = available_filter_values(df)
    with st.expander("Selective filters", expanded=True):
        col1, col2, col3 = st.columns(3)
        with col1:
            players = st.multiselect("Players", values["players"], default=values["players"], key="filter_players")
            maps = st.multiselect("Maps", values["maps"], default=[], key="filter_maps")
        with col2:
            agents = st.multiselect("Agents", values["agents"], default=[], key="filter_agents")
            reliable_modes = default_reliable_modes(values["modes"])
            unreliable_modes = [mode for mode in values["modes"] if mode not in ALLOWED_ANALYSIS_MODES]
            show_unreliable_modes = st.toggle(
                "Show unreliable modes",
                value=False,
                key="filter_show_unreliable_modes_v3_3",
                help="Off by default: Deathmatch, Team Deathmatch, custom games, and unknown modes are excluded from analysis.",
            )
            mode_options = values["modes"] if show_unreliable_modes else reliable_modes
            mode_default = mode_options if mode_options else []
            mode_key = "filter_modes_all_v3_3" if show_unreliable_modes else "filter_modes_reliable_only_v3_3"
            modes = st.multiselect(
                "Modes",
                mode_options,
                default=mode_default,
                key=mode_key,
                help="Default analysis modes: Unranked, Ranked, Swift Play, Spike Rush, Escalation, and Skirmish Ascension.",
            )
            if unreliable_modes and not show_unreliable_modes:
                st.caption(f"Auto-excluding unreliable modes: {', '.join(unreliable_modes)}")
            if not mode_options and values["modes"]:
                st.warning("None of the cached match modes match the reliable-mode whitelist. Enable 'Show unreliable modes' to inspect them.")
        with col3:
            weapon_groups = weapon_filter_options(df)
            group_names = list(weapon_groups.keys())
            selected_weapon_groups = st.multiselect(
                "Weapon groups",
                group_names,
                default=[],
                key="filter_weapon_groups",
                help="Leave empty to allow all weapon groups. Weapon data depends on what the API payload contains.",
            )
            active_groups = selected_weapon_groups or group_names
            grouped_weapon_options: list[str] = []
            for group in active_groups:
                grouped_weapon_options.extend(weapon_groups.get(group, []))
            # Preserve group order while removing duplicates.
            grouped_weapon_options = list(dict.fromkeys(grouped_weapon_options))
            weapons = st.multiselect(
                "Weapons",
                grouped_weapon_options,
                default=[],
                key="filter_weapons",
                help="Grouped by weapon kind. Leave empty to include all weapons.",
            )
            aggregation_options = ["Day", "Week", "Month"]
            aggregation = st.selectbox(
                "Group by",
                aggregation_options,
                index=aggregation_options.index(default_aggregation) if default_aggregation in aggregation_options else 0,
                key="filter_aggregation",
            )
            min_matches = st.number_input("Reliable if at least N matches", min_value=1, max_value=50, value=int(default_min_reliable), key="filter_min_matches")

        ui1, ui2, ui3 = st.columns(3)
        with ui1:
            compact_mode = st.toggle("General compact mode", value=False, key="compact_mode_toggle")
        with ui2:
            compact_canvas_mode = st.toggle("Compact canvas mode", value=False, key="compact_canvas_toggle")
        with ui3:
            # Use a widget-only key here. Streamlit does not allow assigning to
            # st.session_state["table_char_width"] after a widget with that same
            # key has been created in the same run. The rest of the dashboard reads
            # the plain "table_char_width" state value, so we mirror the slider
            # value below after using this separate widget key.
            current_table_width = int(st.session_state.get("table_char_width", DEFAULT_TABLE_CHAR_WIDTH))
            current_table_width = max(1, min(22, current_table_width))
            table_char_width = st.slider(
                "Tabelle width",
                min_value=1,
                max_value=22,
                value=current_table_width,
                key="table_char_width_control",
            )

        if compact_canvas_mode and table_char_width < MIN_TABLE_CHAR_WIDTH:
            st.error(f"Tabelle too small to display information. Minimum is {MIN_TABLE_CHAR_WIDTH} characters per value.")

        if df.empty:
            start_date = end_date = None
        else:
            min_date = min(df["date"])
            max_date = max(df["date"])
            preset = st.radio("Time preset", ["All", "Last 7 days", "Last 30 days", "Last 90 days", "Custom"], horizontal=True, key="filter_time_preset")
            if preset == "All":
                start_date, end_date = min_date, max_date
            elif preset == "Last 7 days":
                end_date = max_date
                start_date = max_date - timedelta(days=7)
            elif preset == "Last 30 days":
                end_date = max_date
                start_date = max_date - timedelta(days=30)
            elif preset == "Last 90 days":
                end_date = max_date
                start_date = max_date - timedelta(days=90)
            else:
                left, right = st.columns(2)
                start_date = left.date_input("Start date", value=min_date, min_value=min_date, max_value=max_date, key="filter_start_date")
                end_date = right.date_input("End date", value=max_date, min_value=min_date, max_value=max_date, key="filter_end_date")

    st.session_state["compact_mode"] = bool(compact_mode)
    st.session_state["compact_canvas_mode"] = bool(compact_canvas_mode)
    st.session_state["table_char_width"] = int(table_char_width)

    return FilterSelection(
        players=players,
        maps=maps,
        agents=agents,
        weapons=weapons,
        modes=modes,
        start_date=start_date,
        end_date=end_date,
        aggregation=aggregation,
        min_matches_reliable=int(min_matches),
        compact_mode=bool(compact_mode),
        compact_canvas_mode=bool(compact_canvas_mode),
        table_char_width=int(table_char_width),
    )


def _render_compact_hot_stats(summary: pd.DataFrame) -> None:
    cards: list[str] = []
    for player_idx, (_, row) in enumerate(summary.iterrows()):
        color = player_color(player_idx)
        for label, column in HOT_STATS:
            source_column = {
                "kd": "K/D",
                "kda": "KDA",
                "hs_rate": "HS%",
                "estimated_acs": "Estimated ACS",
                "damage_per_round": "Damage / Round",
                "winrate": "Winrate",
            }.get(column, column)
            if source_column not in row:
                continue
            value = _fmt_metric(source_column, row[source_column])
            cards.append(
                '<div class="compact-hot-card">'
                f'<div>{_player_chip(str(row["Player"]), color)}</div>'
                f'<div class="compact-hot-label">{html.escape(label)}</div>'
                f'<div class="compact-hot-value">{html.escape(value)}</div>'
                '</div>'
            )
    st.markdown('<div class="compact-hot-grid">' + "".join(cards) + '</div>', unsafe_allow_html=True)


def _render_stat_table(summary: pd.DataFrame) -> None:
    compact_canvas = bool(st.session_state.get("compact_canvas_mode", False))
    width = int(st.session_state.get("table_char_width", DEFAULT_TABLE_CHAR_WIDTH))
    if compact_canvas and width < MIN_TABLE_CHAR_WIDTH:
        st.error(f"Tabelle too small to display information. Minimum is {MIN_TABLE_CHAR_WIDTH} characters per value.")
        return

    columns = ["Player", "Current rank", "Matches", "K/D", "KDA", "HS%", "Aim tier", "HS stage", "Winrate", "Estimated ACS", "Damage / Round"]
    columns = [c for c in columns if c in summary.columns]
    rows_html = []
    for idx, (_, row) in enumerate(summary.iterrows()):
        color = player_color(idx)
        cells: list[str] = []
        for column in columns:
            if column == "Player":
                value = _player_chip(str(row[column]), color)
            elif column == "Current rank":
                value = _rank_badge_html(row[column])
            elif column in {"Aim tier", "HS stage"}:
                value = html.escape(str(row[column]))
            else:
                value = html.escape(_fmt_metric(column, row[column]))
            if compact_canvas and column not in {"Player", "Current rank"}:
                value = value[:width]
            cells.append(f"<td>{value}</td>")
        rows_html.append("<tr>" + "".join(cells) + "</tr>")
    header = "".join(f"<th>{html.escape(c)}</th>" for c in columns)
    table = '<div class="stat-table-wrap"><table class="stat-table"><thead><tr>' + header + "</tr></thead><tbody>" + "".join(rows_html) + "</tbody></table></div>"
    st.markdown(table, unsafe_allow_html=True)


def render_overall_metrics(filtered: pd.DataFrame) -> None:
    summary = overall_summary(filtered)
    if summary.empty:
        st.warning("No matches match the active filters.")
        return
    _section_start("Hot stats", "Direct player-colored summary. Use compact mode for quick reading.")
    if bool(st.session_state.get("compact_mode", False)):
        _render_compact_hot_stats(summary)
    else:
        _render_stat_table(summary)

    display = summary.copy()
    for col in ["K/D", "KDA", "Estimated ACS", "Kills / Match", "Damage / Round"]:
        if col in display.columns:
            display[col] = display[col].map(lambda x: format_number(x, 2))
    for col in ["HS%", "Winrate"]:
        if col in display.columns:
            display[col] = display[col].map(format_percent)
    with st.expander("Open dataframe view"):
        _dataframe(display, hide_index=True)
    _section_end()


def render_daily_cards(agg: pd.DataFrame) -> None:
    if agg.empty:
        return
    _section_start("Latest performance", "One period per card; compared players stay aligned inside the same card.")
    latest_periods = sorted(pd.to_datetime(agg["period"], errors="coerce").dropna().unique())[-6:]
    data = agg[pd.to_datetime(agg["period"], errors="coerce").isin(latest_periods)].copy()
    data = data.sort_values(["period", "player_label"], ascending=[False, True])

    period_groups = list(data.groupby("period", sort=False))
    for start in range(0, len(period_groups), 3):
        cols = st.columns(3)
        for col, (period, group) in zip(cols, period_groups[start:start + 3]):
            with col.container(border=True):
                period_dt = pd.to_datetime(period)
                st.markdown(f"**{period_dt.strftime('%d %b %Y')}**")
                for idx, (_, row) in enumerate(group.iterrows()):
                    player_name = str(row["player_label"])
                    color = player_color(idx)
                    rank_value = row.get("rank", row.get("current_rank", row.get("hs_tier", "Unknown")))
                    icon_html = _rank_badge_html(rank_value)
                    stat_text = (
                        f"HS {format_percent(row.get('hs_rate'))} · "
                        f"KD {format_number(row.get('kd'))} · "
                        f"ACS {format_number(row.get('estimated_acs'), 0)} · "
                        f"{int(row.get('matches', 0))} games"
                    )
                    st.markdown(
                        '<div class="performance-player-row">'
                        f'<div>{_player_chip(player_name, color)}<br>{icon_html}<br><span class="muted">Aim {html.escape(str(row.get("hs_tier", "No data")))} · {html.escape(str(row.get("hs_stage", "")))}</span></div>'
                        f'<div class="performance-stats">{html.escape(stat_text)}<br><span class="muted">{html.escape(str(row.get("reliability_label", "")))}</span></div>'
                        '</div>',
                        unsafe_allow_html=True,
                    )
    _section_end()


def render_charts(filtered: pd.DataFrame, agg: pd.DataFrame, key_prefix: str = "main", player_colors: dict[str, str] | None = None, chart_colors: dict[str, str] | None = None) -> None:
    _section_start("Performance graphs")
    if agg.empty:
        st.warning("No aggregated data to chart.")
        _section_end()
        return

    show_trends = False
    compact = bool(st.session_state.get("compact_mode", False))
    if compact:
        left, right = st.columns(2)
        with left:
            _plot(metric_comparison_chart(agg, "hs_rate", "HS% by selected period", y_percent=True, show_trend=show_trends), key=f"{key_prefix}_compact_hs_rate")
        with right:
            _plot(metric_comparison_chart(agg, "kd", "K/D by selected period", show_trend=show_trends), key=f"{key_prefix}_compact_kd")
        _plot(metric_comparison_chart(agg, "estimated_acs", "Estimated ACS by selected period", show_trend=show_trends), key=f"{key_prefix}_compact_estimated_acs")
        _section_end()
        return

    left, right = st.columns(2)
    with left:
        _plot(metric_comparison_chart(agg, "kd", "K/D by selected period", show_trend=show_trends), key=f"{key_prefix}_chart_period_kd")
    with right:
        _plot(metric_comparison_chart(agg, "hs_rate", "HS% by selected period", y_percent=True, show_trend=show_trends), key=f"{key_prefix}_chart_period_hs_rate")

    left, right = st.columns(2)
    with left:
        _plot(metric_comparison_chart(agg, "kda", "KDA by selected period", show_trend=show_trends), key=f"{key_prefix}_chart_period_kda")
    with right:
        _plot(metric_comparison_chart(agg, "winrate", "Winrate by selected period", y_percent=True, show_trend=show_trends), key=f"{key_prefix}_chart_period_winrate")

    left, right = st.columns(2)
    with left:
        _plot(metric_comparison_chart(agg, "estimated_acs", "Estimated ACS by selected period", show_trend=show_trends), key=f"{key_prefix}_chart_period_estimated_acs")
    with right:
        _plot(metric_comparison_chart(agg, "damage_per_round", "Damage per round by selected period", show_trend=show_trends), key=f"{key_prefix}_chart_period_damage_per_round")

    _plot(tier_chart(agg, show_trend=show_trends), key=f"{key_prefix}_chart_tier")

    left, right = st.columns(2)
    with left:
        _plot(hit_distribution_chart(agg), key=f"{key_prefix}_chart_hit_distribution")
    with right:
        _plot(reliability_chart(agg), key=f"{key_prefix}_chart_reliability")

    st.markdown("### Day / period deviation")
    metric = st.selectbox(
        "Deviation metric",
        ["kd", "kda", "hs_rate", "winrate", "estimated_acs", "kills_per_match", "damage_per_round"],
        key=f"{key_prefix}_deviation_metric",
    )
    _plot(deviation_chart(agg, metric, f"Deviation from filtered average: {metric}"), key=f"{key_prefix}_chart_deviation_{metric}")
    dev = deviation_table(agg, metric)
    if not dev.empty:
        with st.expander("Deviation Tabelle", expanded=False):
            display = dev.copy()
            for col in ["Value", "Average", "Deviation"]:
                display[col] = display[col].map(lambda x: format_number(x, 3))
            display["Deviation %"] = display["Deviation %"].map(format_percent)
            _dataframe(display, hide_index=True)

    st.markdown("### Breakdowns")
    left, right = st.columns(2)
    with left:
        _plot(top_category_chart(filtered, "agent", "kd", "Agent K/D"), key=f"{key_prefix}_chart_agent_kd")
    with right:
        _plot(top_category_chart(filtered, "map", "winrate", "Map winrate"), key=f"{key_prefix}_chart_map_winrate")
    _section_end()


def render_rank_comparison(filtered: pd.DataFrame, key_prefix: str = "same_rank") -> None:
    _section_start("Same-rank comparison", "Compare players only inside one selected stored match rank.")
    if filtered.empty or "rank" not in filtered.columns:
        st.warning("No rank data is available for the active filters.")
        _section_end()
        return

    data = filtered.copy()
    data["rank"] = data["rank"].fillna("Unknown").astype(str)
    ranks = sorted(r for r in data["rank"].unique().tolist() if r and r not in {"Unknown", "No data", "None", "nan"})
    if not ranks:
        st.info("No known rank values are available for the active filters.")
        _section_end()
        return

    selected_rank = st.selectbox("Rank", ranks, key=f"{key_prefix}_rank_select")
    subset = data[data["rank"] == selected_rank].copy()
    summary = overall_summary(subset)
    st.caption(f"Showing {len(subset)} matches at {selected_rank}.")
    if summary.empty:
        st.warning("No matches found for this rank.")
        _section_end()
        return

    display = summary.copy()
    for col in ["K/D", "KDA", "Estimated ACS", "Kills / Match", "Damage / Round"]:
        if col in display.columns:
            display[col] = display[col].map(lambda x: format_number(x, 2))
    for col in ["HS%", "Winrate"]:
        if col in display.columns:
            display[col] = display[col].map(format_percent)
    _dataframe(display, hide_index=True)
    _section_end()


def render_recent_matches(filtered: pd.DataFrame) -> None:
    _section_start("Filtered match table")
    if filtered.empty:
        st.warning("No matches to show.")
        _section_end()
        return
    show = filtered.sort_values("local_started_at", ascending=False).copy()
    show["date"] = pd.to_datetime(show["local_started_at"], errors="coerce").dt.strftime("%Y-%m-%d %H:%M")
    show["result"] = show["won"].map({1: "Win", 0: "Loss"}).fillna("Unknown")
    for col in ["hs_rate", "winrate"]:
        if col in show.columns:
            show[col] = show[col].map(format_percent)
    for col in ["kd", "kda", "estimated_acs"]:
        if col in show.columns:
            show[col] = show[col].map(lambda x: format_number(x, 2))
    cols = ["player_label", "date", "result", "map", "agent", "rank", "kills", "deaths", "assists", "kd", "kda", "hs_rate", "hs_tier", "weapons"]
    _dataframe(show[[c for c in cols if c in show.columns]], hide_index=True)
    _section_end()


def render_benchmark_table() -> None:
    _section_start("Guide: HS benchmark table", "Division-level approximate minimum, average, and excellent HS% bands.")
    table = pd.DataFrame(HS_BENCHMARKS).rename(
        columns={
            "rank": "Division",
            "description": "Meaning",
            "minimum": "Minimum %",
            "average": "Average %",
            "excellent": "Excellent %",
        }
    )
    for col in ["Minimum %", "Average %", "Excellent %"]:
        table[col] = table[col].map(lambda x: f"{float(x):.1f}%")
    _dataframe(table, hide_index=True)
    st.caption("These are dashboard guide thresholds only. Each division is treated as the minimum for that division.")
    _section_end()
