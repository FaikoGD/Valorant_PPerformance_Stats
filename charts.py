from __future__ import annotations

import colorsys
from typing import Iterable

import pandas as pd
import plotly.graph_objects as go

from config import HS_DIVISION_MINIMUMS, PLAYER_COLORS, PLOT_TEMPLATE, VALORANT_HS_TIERS


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    if len(color) == 3:
        color = "".join(ch * 2 for ch in color)
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def _rgba(color: str, alpha: float = 1.0) -> str:
    r, g, b = _hex_to_rgb(color)
    return f"rgba({r},{g},{b},{alpha:.3f})"


def hue_shifted_rgba(color: str, degrees: float = 15.0, alpha: float = 0.55) -> str:
    r, g, b = _hex_to_rgb(color)
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    h = (h + degrees / 360.0) % 1.0
    rr, gg, bb = colorsys.hls_to_rgb(h, l, s)
    return f"rgba({int(rr * 255)},{int(gg * 255)},{int(bb * 255)},{alpha:.3f})"


def player_color(index: int) -> str:
    return PLAYER_COLORS[index % len(PLAYER_COLORS)]


def style_plot(fig: go.Figure, *, height: int = 420) -> go.Figure:
    fig.update_layout(
        template=PLOT_TEMPLATE,
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"color": "rgba(255,255,255,0.88)", "size": 14},
        hovermode="x unified",
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "right",
            "x": 1,
            "bgcolor": "rgba(0,0,0,0)",
        },
        margin={"l": 16, "r": 16, "t": 70, "b": 28},
        uirevision="keep",
    )
    fig.update_xaxes(
        showgrid=False,
        zeroline=False,
        rangeslider={"visible": False},
        fixedrange=False,
    )
    fig.update_yaxes(
        gridcolor="rgba(255,255,255,0.08)",
        zerolinecolor="rgba(255,255,255,0.16)",
        fixedrange=False,
    )
    return fig


def _sorted_valid_points(df: pd.DataFrame, metric: str) -> pd.DataFrame:
    if df.empty or metric not in df.columns:
        return pd.DataFrame()
    out = df[["period", metric, "player_label", "matches", "reliability_label"]].copy()
    out["period"] = pd.to_datetime(out["period"], errors="coerce")
    out[metric] = pd.to_numeric(out[metric], errors="coerce")
    out = out.dropna(subset=["period", metric]).sort_values("period")
    return out


def _add_trend(fig: go.Figure, points: pd.DataFrame, metric: str, color: str, name: str) -> None:
    if len(points) < 2:
        return
    trend = points[["period", metric]].copy()
    trend[metric] = trend[metric].rolling(window=3, min_periods=1).mean()
    fig.add_trace(
        go.Scatter(
            x=trend["period"],
            y=trend[metric],
            mode="lines",
            name=f"{name} trend",
            line={"color": hue_shifted_rgba(color, 15, 0.55), "width": 3, "dash": "dot", "shape": "spline", "smoothing": 0.75},
            hovertemplate="%{y}<extra>%{fullData.name}</extra>",
            connectgaps=False,
        )
    )


def _format_minimum_label(rank: str, minimum: float) -> str:
    return f"{rank} · {minimum:.1f}%"


def _hs_rank_minimum(rank: str) -> float | None:
    for row in HS_DIVISION_MINIMUMS:
        if str(row["rank"]) == str(rank):
            return float(row["minimum"])
    return None




def _tier_family(rank: str) -> str:
    return str(rank).split()[0]


def _tier_group_ticks() -> tuple[list[float], list[str]]:
    groups: list[tuple[str, list[int]]] = []
    for idx, rank in enumerate(VALORANT_HS_TIERS):
        family = _tier_family(rank)
        if not groups or groups[-1][0] != family:
            groups.append((family, []))
        groups[-1][1].append(idx)
    tickvals: list[float] = []
    ticktext: list[str] = []
    for family, indices in groups:
        tickvals.append(sum(indices) / len(indices))
        if len(indices) == 1:
            ticktext.append(family)
        else:
            divisions = "/".join(str(int(VALORANT_HS_TIERS[i].split()[1])) for i in indices if len(VALORANT_HS_TIERS[i].split()) > 1)
            ticktext.append(f"{family} {divisions}")
    return tickvals, ticktext


def _add_hs_division_guides(fig: go.Figure) -> None:
    # Add every division as a subtle guide line and label the right side with
    # the minimum HS% for that division. This keeps the HS% chart readable
    # while still making the threshold meaning obvious.
    for row in HS_DIVISION_MINIMUMS:
        rank = str(row["rank"])
        minimum = float(row["minimum"])
        y = minimum / 100.0
        fig.add_hline(
            y=y,
            line_width=1,
            line_dash="dot",
            line_color="rgba(255,255,255,0.13)",
            annotation_text=_format_minimum_label(rank, minimum),
            annotation_position="right",
            annotation_font_size=11,
            annotation_font_color="rgba(255,255,255,0.56)",
        )


def metric_comparison_chart(agg: pd.DataFrame, metric: str, title: str, y_percent: bool = False, show_trend: bool = False) -> go.Figure:
    fig = go.Figure()
    if agg.empty or metric not in agg.columns:
        return style_plot(fig.update_layout(title=title))

    players = list(dict.fromkeys(agg["player_label"].astype(str).tolist()))
    for idx, player in enumerate(players):
        color = player_color(idx)
        points = _sorted_valid_points(agg[agg["player_label"].astype(str) == player], metric)
        if points.empty:
            continue
        mode = "lines+markers" if len(points) >= 2 else "markers"
        fig.add_trace(
            go.Scatter(
                x=points["period"],
                y=points[metric],
                mode=mode,
                name=player,
                line={"color": color, "width": 3, "shape": "spline", "smoothing": 0.75},
                marker={"color": color, "size": 8, "line": {"width": 0}},
                customdata=points[["matches", "reliability_label"]],
                hovertemplate=(
                    f"<b>{player}</b><br>"
                    "%{x|%d %b %Y}<br>"
                    f"{metric}: %{{y:.3f}}<br>"
                    "Matches: %{customdata[0]}<br>"
                    "Reliability: %{customdata[1]}<extra></extra>"
                ),
                connectgaps=False,
            )
        )
        if show_trend:
            _add_trend(fig, points, metric, color, player)

    fig.update_layout(title=title)
    if y_percent:
        fig.update_yaxes(tickformat=".0%")
    if metric == "hs_rate":
        _add_hs_division_guides(fig)
        values = pd.to_numeric(agg.get(metric), errors="coerce").dropna()
        max_value = float(values.max()) if not values.empty else 0.35
        top = max(0.32, min(max(max_value + 0.04, 0.32), 0.65))
        fig.update_yaxes(range=[0, top], tickformat=".0%")
    return style_plot(fig)


def tier_chart(agg: pd.DataFrame, show_trend: bool = False) -> go.Figure:
    fig = go.Figure()
    if agg.empty or "hs_tier_score" not in agg.columns:
        return style_plot(fig.update_layout(title="HS% aim division by selected period"))

    # Tier-family background bands: light division separators, stronger family
    # bars.  This is much more readable than 25 tiny rank labels.
    tier_count = len(VALORANT_HS_TIERS)
    family_starts: dict[str, int] = {}
    for idx, rank in enumerate(VALORANT_HS_TIERS):
        family = _tier_family(rank)
        family_starts.setdefault(family, idx)
    for idx in range(tier_count + 1):
        if idx in family_starts.values() or idx == tier_count:
            fig.add_hline(y=idx - 0.5, line_width=1.4, line_color="rgba(255,255,255,0.50)")
        else:
            fig.add_hline(y=idx - 0.5, line_width=1, line_color="rgba(255,255,255,0.20)")

    for family, start_idx in family_starts.items():
        indices = [i for i, rank in enumerate(VALORANT_HS_TIERS) if _tier_family(rank) == family]
        end_idx = max(indices)
        fill = "rgba(255,255,255,0.035)" if (start_idx // 3) % 2 == 0 else "rgba(255,255,255,0.015)"
        fig.add_hrect(y0=start_idx - 0.5, y1=end_idx + 0.5, line_width=0, fillcolor=fill, layer="below")

    players = list(dict.fromkeys(agg["player_label"].astype(str).tolist()))
    for idx, player in enumerate(players):
        color = player_color(idx)
        points = _sorted_valid_points(agg[agg["player_label"].astype(str) == player], "hs_tier_score")
        if points.empty:
            continue
        # Clamp below-Iron values slightly inside the plot so <10% does not draw
        # outside the chart area.
        points = points.copy()
        points["hs_tier_score"] = pd.to_numeric(points["hs_tier_score"], errors="coerce").clip(lower=-0.35, upper=tier_count - 1)
        fig.add_trace(
            go.Scatter(
                x=points["period"],
                y=points["hs_tier_score"],
                mode="lines+markers" if len(points) >= 2 else "markers",
                name=player,
                line={"color": color, "width": 3, "shape": "spline", "smoothing": 0.65},
                marker={"color": color, "size": 8, "line": {"width": 0}},
                customdata=points[["matches", "reliability_label"]],
                hovertemplate=(
                    f"<b>{player}</b><br>"
                    "%{x|%d %b %Y}<br>"
                    "Division score: %{y:.2f}<br>"
                    "Matches: %{customdata[0]}<br>"
                    "Reliability: %{customdata[1]}<extra></extra>"
                ),
                connectgaps=False,
            )
        )
        if show_trend:
            _add_trend(fig, points, "hs_tier_score", color, player)

    tickvals, ticktext = _tier_group_ticks()
    fig.update_layout(
        title="HS% aim division by selected period",
        margin={"l": 24, "r": 120, "t": 72, "b": 36},
    )
    fig.update_yaxes(
        tickmode="array",
        tickvals=[-0.35, *tickvals],
        ticktext=["< Iron 1", *ticktext],
        range=[-0.55, tier_count - 0.35],
        side="right",
        automargin=True,
        tickfont={"size": 15},
    )
    fig.update_xaxes(tickfont={"size": 12})
    fig = style_plot(fig, height=820)
    fig.update_layout(margin={"l": 24, "r": 120, "t": 72, "b": 36})
    fig.update_yaxes(tickfont={"size": 15})
    return fig

def hit_distribution_chart(agg: pd.DataFrame) -> go.Figure:
    fig = go.Figure()
    if agg.empty:
        return style_plot(fig.update_layout(title="Hit distribution"))

    data = agg.copy().sort_values(["period", "player_label"])
    data["period_label"] = pd.to_datetime(data["period"], errors="coerce").dt.strftime("%d %b") + " · " + data["player_label"].astype(str)
    parts = [
        ("Head", "headshots", "#1f66ff"),
        ("Body", "bodyshots", "#ff3040"),
        ("Leg", "legshots", "#f59e0b"),
    ]
    for label, column, color in parts:
        if column not in data.columns:
            continue
        fig.add_trace(
            go.Bar(
                x=data["period_label"],
                y=data[column],
                name=label,
                marker={"color": color, "line": {"width": 0}},
                hovertemplate=f"{label}: %{{y}}<extra></extra>",
                width=0.96,
            )
        )
    fig.update_layout(
        title="Hit distribution",
        barmode="stack",
        bargap=0,
        bargroupgap=0,
    )
    fig.update_xaxes(type="category", tickangle=-35)
    return style_plot(fig, height=460)


def reliability_chart(agg: pd.DataFrame) -> go.Figure:
    fig = go.Figure()
    if agg.empty:
        return style_plot(fig.update_layout(title="Reliability by sample size"))

    data = agg.copy().sort_values(["player_label", "period"])
    data["period"] = pd.to_datetime(data["period"], errors="coerce")
    data["matches"] = pd.to_numeric(data.get("matches"), errors="coerce")
    data = data.dropna(subset=["period", "matches"])
    if data.empty:
        return style_plot(fig.update_layout(title="Reliability by sample size"))

    for idx, player in enumerate(list(dict.fromkeys(data["player_label"].astype(str).tolist()))):
        color = player_color(idx)
        player_data = data[data["player_label"].astype(str) == player].sort_values("period")
        if player_data.empty:
            continue
        fig.add_trace(
            go.Scatter(
                x=player_data["period"],
                y=player_data["matches"],
                mode="lines+markers" if len(player_data) >= 2 else "markers",
                name=player,
                line={"color": color, "width": 3, "shape": "spline", "smoothing": 0.75},
                marker={"color": color, "size": 9, "line": {"width": 0}},
                hovertemplate="%{x|%d %b %Y}<br>Sample size: %{y}<extra>%{fullData.name}</extra>",
                connectgaps=False,
            )
        )

    if "reliability_target" in data.columns and not data.empty:
        target_values = pd.to_numeric(data["reliability_target"], errors="coerce").dropna()
        if not target_values.empty:
            target = int(target_values.max())
            fig.add_hline(
                y=target,
                line_dash="dot",
                line_color="rgba(255,255,255,0.45)",
                annotation_text=f"Reliable target: {target} matches",
                annotation_position="right",
            )

    fig.update_layout(title="Reliability by sample size")
    fig.update_yaxes(title="Matches in sample")
    return style_plot(fig, height=380)


def deviation_chart(agg: pd.DataFrame, metric: str, title: str) -> go.Figure:
    fig = go.Figure()
    if agg.empty or metric not in agg.columns:
        return style_plot(fig.update_layout(title=title))
    data = agg[["player_label", "period", metric]].dropna().copy()
    if data.empty:
        return style_plot(fig.update_layout(title=title))
    data["avg"] = data.groupby("player_label")[metric].transform("mean")
    data["deviation"] = data[metric] - data["avg"]
    for idx, player in enumerate(list(dict.fromkeys(data["player_label"].astype(str).tolist()))):
        color = player_color(idx)
        player_data = data[data["player_label"].astype(str) == player].sort_values("period")
        fig.add_trace(
            go.Bar(
                x=player_data["period"],
                y=player_data["deviation"],
                name=player,
                marker={"color": _rgba(color, 0.75), "line": {"width": 0}},
                hovertemplate="%{x|%d %b %Y}<br>Deviation: %{y:.3f}<extra>%{fullData.name}</extra>",
            )
        )
    fig.add_hline(y=0, line_color="rgba(255,255,255,0.36)", line_width=1)
    fig.update_layout(title=title, barmode="group", bargap=0.08, bargroupgap=0.04)
    return style_plot(fig, height=380)


def top_category_chart(df: pd.DataFrame, category: str, metric: str, title: str) -> go.Figure:
    fig = go.Figure()
    if df.empty or category not in df.columns:
        return style_plot(fig.update_layout(title=title))
    data = df.copy()
    grouped = (
        data.groupby(category, as_index=False)
        .agg(
            matches=("match_id", "count") if "match_id" in data.columns else (category, "count"),
            wins=("won", "sum") if "won" in data.columns else (category, "count"),
            kills=("kills", "sum") if "kills" in data.columns else (category, "count"),
            deaths=("deaths", "sum") if "deaths" in data.columns else (category, "count"),
            headshots=("headshots", "sum") if "headshots" in data.columns else (category, "count"),
            hit_total=("hit_total", "sum") if "hit_total" in data.columns else (category, "count"),
            damage_dealt=("damage_dealt", "sum") if "damage_dealt" in data.columns else (category, "count"),
            rounds_played=("rounds_played", "sum") if "rounds_played" in data.columns else (category, "count"),
        )
    )
    grouped["kd"] = grouped["kills"] / grouped["deaths"].replace(0, 1)
    grouped["winrate"] = grouped["wins"] / grouped["matches"].replace(0, pd.NA)
    grouped["hs_rate"] = grouped["headshots"] / grouped["hit_total"].replace(0, pd.NA)
    grouped["damage_per_round"] = grouped["damage_dealt"] / grouped["rounds_played"].replace(0, pd.NA)
    if metric not in grouped.columns:
        metric = "matches"
    grouped = grouped.dropna(subset=[metric]).sort_values(metric, ascending=False).head(12)
    fig.add_trace(
        go.Bar(
            x=grouped[category].astype(str),
            y=grouped[metric],
            marker={"color": "rgba(31,102,255,0.78)", "line": {"width": 0}},
            customdata=grouped[["matches"]],
            hovertemplate="%{x}<br>Value: %{y:.3f}<br>Matches: %{customdata[0]}<extra></extra>",
        )
    )
    fig.update_layout(title=title, bargap=0.08)
    fig.update_xaxes(tickangle=-25)
    return style_plot(fig, height=380)
