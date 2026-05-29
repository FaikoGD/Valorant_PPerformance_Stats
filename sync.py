from __future__ import annotations

import time
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import requests
import streamlit as st

from config import (
    SMART_SYNC_DUPLICATE_STOP_STREAK,
    SYNC_REQUEST_WINDOW_SECONDS,
    DEFAULT_MATCHES_PER_REQUEST,
)
from models import Account
from storage import (
    get_existing_match_index,
    init_player_db,
    load_config,
    read_sync_meta,
    save_match,
    set_player_meta,
    update_sync_meta,
    upsert_player_config,
)
from valorant_api import extract_row, fetch_current_mmr, fetch_one_page_with_meta


# Henrik v4 match history supports batching up to 10 matches per request.
# One dashboard page = one API request, and start is the match offset.
HENRIK_MATCHES_PER_REQUEST = DEFAULT_MATCHES_PER_REQUEST


@dataclass
class RequestTracker:
    window_seconds: int = SYNC_REQUEST_WINDOW_SECONDS
    timestamps: list[float] = field(default_factory=list)
    total: int = 0
    peak_window: int = 0

    def mark(self) -> int:
        now = time.time()
        self.timestamps.append(now)
        self.total += 1
        rolling = self.rolling(now)
        self.peak_window = max(self.peak_window, rolling)
        return rolling

    def rolling(self, now: float | None = None) -> int:
        now = time.time() if now is None else float(now)
        cutoff = now - float(self.window_seconds)
        return sum(1 for ts in self.timestamps if ts >= cutoff)


def format_seconds(seconds: int | float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m}m {s}s"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"


def _configured_rpm(request_delay: float) -> float:
    return float("inf") if request_delay <= 0 else 60.0 / float(request_delay)


def _retry_after_seconds(exc: requests.HTTPError, fallback: int) -> int:
    response = getattr(exc, "response", None)
    retry_after = response.headers.get("Retry-After") if response is not None else None
    try:
        return max(1, int(float(retry_after))) if retry_after else max(1, int(fallback))
    except (TypeError, ValueError):
        return max(1, int(fallback))


def _render_summary(
    placeholder: Any,
    *,
    account: Account,
    status_text: str,
    current_page: int,
    max_pages: int,
    detected_pages: int | None,
    downloaded_matches: int,
    new_matches: int,
    updated_matches: int,
    skipped: int,
    tracker: RequestTracker,
    rate_limits: int,
    elapsed: float,
    eta_seconds: int | float | str,
    request_delay: float,
) -> None:
    rpm = _configured_rpm(request_delay)
    rpm_text = "∞" if rpm == float("inf") else f"{rpm:.1f}"
    detected_text = "checking…" if detected_pages is None else str(detected_pages)
    eta_text = str(eta_seconds) if isinstance(eta_seconds, str) else format_seconds(eta_seconds)
    html = f"""
    <div class="sync-panel">
      <div class="sync-title">{account.label} · Sync status</div>
      <div class="sync-status">{status_text}</div>
      <div class="sync-grid">
        <div><span>Page</span><b>{current_page}/{max_pages}</b></div>
        <div><span>Detected pages</span><b>{detected_text}</b></div>
        <div><span>Downloaded games</span><b>{downloaded_matches}</b></div>
        <div><span>New / updated</span><b>{new_matches} / {updated_matches}</b></div>
        <div><span>Requests 60s</span><b>{tracker.rolling()} · peak {tracker.peak_window}</b></div>
        <div><span>Total requests</span><b>{tracker.total}</b></div>
        <div><span>429 cooldowns</span><b>{rate_limits}</b></div>
        <div><span>Pace</span><b>~{rpm_text}/min</b></div>
        <div><span>Elapsed</span><b>{format_seconds(elapsed)}</b></div>
        <div><span>ETA</span><b>{eta_text}</b></div>
        <div><span>Skipped</span><b>{skipped}</b></div>
      </div>
    </div>
    """
    placeholder.markdown(html, unsafe_allow_html=True)


def _append_detail(lines: list[str], placeholder: Any, message: str) -> None:
    timestamp = datetime.now().strftime("%H:%M:%S")
    lines.append(f"[{timestamp}] {message}")
    del lines[:-80]
    placeholder.code("\n".join(lines[-80:]), language="text")


def sync_account(
    api_key: str,
    account: Account,
    mode: str,
    max_requests: int,
    page_size: int,
    request_delay: float,
    rate_limit_cooldown: int,
    *,
    smart_sync: bool = True,
    detect_max_pages: bool = True,
) -> dict[str, int | None | str]:
    if not api_key.strip():
        raise ValueError("Missing HenrikDev API key.")
    if not account.name.strip() or not account.tag.strip():
        raise ValueError("Missing Riot name or tag.")

    upsert_player_config(account)
    init_player_db(account)

    # max_requests is treated as a match cap for compatibility with the old UI.
    # page_size controls Henrik's ``size`` query parameter and is clamped to the
    # documented 1..10 range. One progress page = one API request.
    page_size = max(1, min(int(page_size or HENRIK_MATCHES_PER_REQUEST), 10))
    planned_match_cap = max(1, min(int(max_requests), 2999))
    planned_cap = max(1, math.ceil(planned_match_cap / page_size))
    request_delay = max(0.0, float(request_delay))

    existing = get_existing_match_index(account)
    existing_ids: set[str] = set(existing.get("ids") or set())
    existing_count = int(existing.get("count") or 0)
    sync_meta = read_sync_meta(account)

    wrapper = st.container(border=True)
    with wrapper:
        st.markdown(f"### Syncing {account.display}")
        st.caption(
            f"Mode: `{mode}` · size={page_size}/request · saved before sync: {existing_count} games · "
            f"last sync: {sync_meta.get('finished_at', 'never')}"
        )
        progress = st.progress(0.0, text="Preparing sync…")
        summary_box = st.empty()
        with st.expander("Detailed sync view", expanded=False):
            detail_box = st.empty()

    tracker = RequestTracker()
    page_cache: dict[int, dict[str, Any]] = {}
    detail_lines: list[str] = []
    started = time.time()
    rate_limits = 0
    saved_new = 0
    updated_existing = 0
    skipped = 0
    processed_matches = 0
    downloaded_matches = 0
    stop_reason = "Reached the configured match/page cap."
    detected_pages: int | None = None

    def render(status_text: str, current_page: int, max_pages: int, eta_seconds: int | float | str = 0) -> None:
        elapsed = time.time() - started
        eta_text = str(eta_seconds) if isinstance(eta_seconds, str) else format_seconds(eta_seconds)
        progress.progress(
            min(current_page / max(max_pages, 1), 1.0),
            text=f"Page {current_page}/{max_pages} · {downloaded_matches} downloaded · ETA {eta_text}",
        )
        _render_summary(
            summary_box,
            account=account,
            status_text=status_text,
            current_page=current_page,
            max_pages=max_pages,
            detected_pages=detected_pages,
            downloaded_matches=downloaded_matches,
            new_matches=saved_new,
            updated_matches=updated_existing,
            skipped=skipped,
            tracker=tracker,
            rate_limits=rate_limits,
            elapsed=elapsed,
            eta_seconds=eta_seconds,
            request_delay=request_delay,
        )

    last_request_at: float | None = None
    consecutive_rate_limits = 0

    def _live_delay() -> float:
        nonlocal request_delay
        try:
            live_settings = load_config().get("settings", {})
            request_delay = max(0.0, float(live_settings.get("request_delay", request_delay)))
        except Exception:
            pass
        return float(request_delay)

    def _target_requests_per_window(delay: float) -> int:
        if delay <= 0:
            return 30
        # 6.25s yields a target of 10 requests/60s, not 14+ bursts.  Keep a
        # hard local ceiling of 30 because that is the current native key limit
        # the user reported, while the delay setting can choose a lower target.
        return max(1, min(30, int(math.ceil(60.0 / delay))))

    def _wait_until_paced(status_text: str, display_page: int, display_max: int) -> None:
        """Throttle every Henrik request, including probes, rank checks and retries.

        Previous versions only slept during the download loop. Max-page probes
        and retries could therefore send many requests in a few seconds, which
        explains 429s even when the configured pace looked safe.
        """
        nonlocal last_request_at
        while True:
            delay = _live_delay()
            now = time.time()
            waits: list[float] = []
            if last_request_at is not None and delay > 0:
                waits.append(last_request_at + delay - now)

            target_count = _target_requests_per_window(delay)
            cutoff = now - float(SYNC_REQUEST_WINDOW_SECONDS)
            recent = [ts for ts in tracker.timestamps if ts >= cutoff]
            if len(recent) >= target_count:
                waits.append(min(recent) + float(SYNC_REQUEST_WINDOW_SECONDS) - now + 0.35)

            wait_for = max([w for w in waits if w > 0], default=0.0)
            if wait_for <= 0:
                last_request_at = time.time()
                return
            render(status_text, display_page, display_max, f"⏳ {math.ceil(wait_for)}s")
            time.sleep(min(1.0, wait_for))

    def _window_clear_wait() -> int:
        delay = _live_delay()
        target_count = _target_requests_per_window(delay)
        now = time.time()
        cutoff = now - float(SYNC_REQUEST_WINDOW_SECONDS)
        recent = [ts for ts in tracker.timestamps if ts >= cutoff]
        if len(recent) < target_count:
            return 0
        return max(0, int(math.ceil(min(recent) + float(SYNC_REQUEST_WINDOW_SECONDS) - now + 0.5)))

    def _cooldown_for_rate_limit(exc: requests.HTTPError, base_cooldown: int) -> int:
        header_or_base = _retry_after_seconds(exc, base_cooldown)
        # Repeated 429s usually mean the remote bucket still contains requests
        # made before this sync or by another open tab/process. Escalate instead
        # of retrying every 15s forever.
        escalated = int(base_cooldown * (2 ** max(consecutive_rate_limits - 1, 0)))
        escalated = min(max(escalated, base_cooldown), 120)
        return max(header_or_base, escalated, _window_clear_wait())

    def _pause_countdown(status_text: str, seconds: int, display_page: int, display_max: int) -> None:
        for seconds_left in range(max(1, int(seconds)), 0, -1):
            render(status_text, display_page, display_max, f"⏸ {seconds_left}s")
            time.sleep(1)

    def fetch_offset(
        page_index: int,
        purpose: str,
        *,
        progress_page: int | None = None,
        progress_max: int | None = None,
    ) -> dict[str, Any]:
        nonlocal rate_limits, consecutive_rate_limits
        if page_index in page_cache:
            cached = page_cache[page_index]
            _append_detail(detail_lines, detail_box, f"Use cached page {page_index + 1}: {len(cached.get('data') or [])} game(s) ({purpose})")
            return cached
        start_offset = page_index * page_size
        display_page = int(progress_page if progress_page is not None else page_index + 1)
        display_max = int(progress_max if progress_max is not None else planned_cap)
        while True:
            _wait_until_paced(
                f"Pacing API requests before {purpose} page {page_index + 1}.",
                display_page,
                display_max,
            )
            rolling = tracker.mark()
            render(f"{purpose}: checking page {page_index + 1}. Requests in last {SYNC_REQUEST_WINDOW_SECONDS}s: {rolling}.", display_page, display_max)
            _append_detail(detail_lines, detail_box, f"Request page {page_index + 1} start={start_offset} size={page_size} ({purpose}); rolling={rolling}/{SYNC_REQUEST_WINDOW_SECONDS}s")
            try:
                page = fetch_one_page_with_meta(api_key, account, mode, page_size, start_offset)
                consecutive_rate_limits = 0
                data = page.get("data") or []
                if not isinstance(data, list):
                    data = []
                page["data"] = data
                page_cache[page_index] = page
                _append_detail(detail_lines, detail_box, f"Page {page_index + 1}: {len(data)} game(s)")
                return page
            except requests.HTTPError as exc:
                if getattr(exc, "response", None) is not None and exc.response.status_code == 429:
                    rate_limits += 1
                    consecutive_rate_limits += 1
                    try:
                        live_settings = load_config().get("settings", {})
                        live_cooldown = int(live_settings.get("cooldown", rate_limit_cooldown))
                    except Exception:
                        live_cooldown = rate_limit_cooldown
                    cooldown = _cooldown_for_rate_limit(exc, live_cooldown)
                    _append_detail(detail_lines, detail_box, f"429 on page {page_index + 1}; adaptive cooldown {cooldown}s (streak {consecutive_rate_limits})")
                    _pause_countdown(
                        f"⏸ Rate limited on page {page_index + 1}. Waiting for the API bucket to recover.",
                        cooldown,
                        display_page,
                        display_max,
                    )
                    continue
                raise

    update_sync_meta(
        account,
        started_at=datetime.now(timezone.utc).isoformat(),
        status="running",
        mode=mode,
        planned_cap=planned_match_cap,
    )

    # Rank metadata is useful, but it should not stop match syncing. It still
    # counts against the same API key bucket, so it goes through the same pacing
    # and adaptive cooldown as match-history pages.
    try:
        _wait_until_paced("Pacing API requests before current-rank metadata check.", 0, planned_cap)
        rolling = tracker.mark()
        render(f"Checking current rank metadata… Requests in last {SYNC_REQUEST_WINDOW_SECONDS}s: {rolling}.", 0, planned_cap)
        mmr = fetch_current_mmr(api_key, account)
        consecutive_rate_limits = 0
        if mmr:
            set_player_meta(account, **mmr)
            _append_detail(detail_lines, detail_box, "Current-rank metadata updated.")
    except requests.HTTPError as exc:
        if getattr(exc, "response", None) is not None and exc.response.status_code == 429:
            rate_limits += 1
            consecutive_rate_limits += 1
            cooldown = _cooldown_for_rate_limit(exc, rate_limit_cooldown)
            _append_detail(detail_lines, detail_box, f"429 while checking current rank; adaptive cooldown {cooldown}s before match sync.")
            _pause_countdown("⏸ Current-rank request hit the API limit. Waiting before match sync.", cooldown, 0, planned_cap)
        else:
            raise
    except Exception as exc:
        _append_detail(detail_lines, detail_box, f"Current-rank metadata skipped: {exc}")

    # Smart no-op check: if the newest API page is already saved, there is
    # usually nothing new to download because match history is newest-first.
    first_page = fetch_offset(0, "newest-page check")
    first_data = first_page.get("data") or []
    if smart_sync and existing_count and first_data:
        first_row = extract_row(first_data[0], account)
        if first_row and str(first_row.get("match_id")) in existing_ids:
            detected_pages = int(sync_meta.get("detected_pages") or 1) if str(sync_meta.get("detected_pages") or "").isdigit() else 1
            stop_reason = "Newest page is already saved; smart re-sync skipped old pages."
            render(stop_reason, 1, max(detected_pages, 1), 0)
            _append_detail(detail_lines, detail_box, stop_reason)
            update_sync_meta(
                account,
                finished_at=datetime.now(timezone.utc).isoformat(),
                status="up_to_date",
                detected_pages=detected_pages,
                last_checked_page=1,
                total_requests=tracker.total,
                new_matches=0,
            )
            progress.progress(1.0, text=stop_reason)
            return {
                "saved_new": 0,
                "updated_existing": 0,
                "skipped": 0,
                "requests_sent": 1,
                "requests_attempted": tracker.total,
                "requests_last_60s_peak": tracker.peak_window,
                "rate_limits": rate_limits,
                "processed_matches": 0,
                "available_matches": detected_pages,
                "fetchable_matches": detected_pages,
                "planned_match_checks": planned_match_cap,
                "detected_pages": detected_pages,
                "stop_reason": stop_reason,
            }

    if not first_data:
        detected_pages = 0
        stop_reason = "No matches returned on page 1."
        render(stop_reason, 0, 1, 0)
        update_sync_meta(
            account,
            finished_at=datetime.now(timezone.utc).isoformat(),
            status="empty",
            detected_pages=0,
            last_checked_page=1,
            total_requests=tracker.total,
            new_matches=0,
        )
        progress.progress(1.0, text=stop_reason)
        return {
            "saved_new": 0,
            "updated_existing": 0,
            "skipped": 0,
            "requests_sent": 1,
            "requests_attempted": tracker.total,
            "requests_last_60s_peak": tracker.peak_window,
            "rate_limits": rate_limits,
            "processed_matches": 0,
            "available_matches": 0,
            "fetchable_matches": 0,
            "planned_match_checks": planned_match_cap,
            "detected_pages": 0,
            "stop_reason": stop_reason,
        }

    if detect_max_pages:
        render("Detecting max page…", 1, planned_cap)
        last_offset = planned_cap - 1
        last_page = fetch_offset(last_offset, "max-page probe", progress_page=1, progress_max=planned_cap)
        if last_page.get("data"):
            detected_pages = planned_cap
            _append_detail(detail_lines, detail_box, f"Configured last request page {planned_cap} has content; using cap as max.")
        else:
            low = 0
            high = last_offset
            while low + 1 < high:
                mid = (low + high) // 2
                mid_page = fetch_offset(mid, "binary max-page probe", progress_page=1, progress_max=planned_cap)
                if mid_page.get("data"):
                    low = mid
                else:
                    high = mid
            detected_pages = low + 1
            _append_detail(detail_lines, detail_box, f"Detected last valid page: {detected_pages}")
    else:
        detected_pages = planned_cap

    max_to_download = min(planned_cap, max(0, int(detected_pages or 0)))
    max_to_download_matches = min(planned_match_cap, max_to_download * page_size)
    if max_to_download <= 0:
        stop_reason = "No downloadable pages detected."
        render(stop_reason, 0, 1, 0)
    else:
        estimated_total_seconds = int(max_to_download * max(request_delay, 0.01))
        render(
            f"Detected {max_to_download} request page(s), up to {max_to_download_matches} game(s). Starting download…",
            0,
            max_to_download,
            estimated_total_seconds,
        )
        _append_detail(detail_lines, detail_box, f"Download phase starts: {max_to_download} request page(s), size={page_size}.")

        duplicate_streak = 0
        for offset in range(max_to_download):
            remaining = max(max_to_download - offset, 0)
            eta = int(remaining * max(request_delay, 0.01))
            page = fetch_offset(offset, "download")
            batch = page.get("data") or []
            if not batch:
                stop_reason = "API returned an empty page during download."
                _append_detail(detail_lines, detail_box, stop_reason)
                break

            page_had_new = False
            for match in batch:
                if processed_matches >= planned_match_cap:
                    stop_reason = "Reached configured match cap."
                    break
                row = extract_row(match, account)
                if row is None or not row.get("match_id"):
                    skipped += 1
                    continue
                match_id = str(row["match_id"])
                already_saved = match_id in existing_ids
                if already_saved:
                    duplicate_streak += 1
                else:
                    duplicate_streak = 0
                    page_had_new = True
                is_new = save_match(account, row)
                existing_ids.add(match_id)
                if is_new:
                    saved_new += 1
                else:
                    updated_existing += 1
                processed_matches += 1
                downloaded_matches += 1

            render(
                f"Downloaded page {offset + 1}/{max_to_download}.",
                offset + 1,
                max_to_download,
                eta,
            )
            update_sync_meta(
                account,
                status="running",
                last_checked_page=offset + 1,
                detected_pages=max_to_download,
                new_matches=saved_new,
                updated_matches=updated_existing,
            )

            if processed_matches >= planned_match_cap:
                _append_detail(detail_lines, detail_box, stop_reason)
                break

            if smart_sync and existing_count and duplicate_streak >= SMART_SYNC_DUPLICATE_STOP_STREAK and not page_had_new:
                stop_reason = (
                    f"Smart sync stopped after {duplicate_streak} already-saved game(s); "
                    "older pages are assumed cached."
                )
                _append_detail(detail_lines, detail_box, stop_reason)
                break

            if offset + 1 < max_to_download:
                try:
                    live_settings = load_config().get("settings", {})
                    request_delay = max(0.0, float(live_settings.get("request_delay", request_delay)))
                except Exception:
                    pass
                time.sleep(request_delay)
        else:
            stop_reason = "Reached detected max page."

    elapsed = time.time() - started
    progress.progress(1.0, text=stop_reason)
    render(stop_reason, max_to_download, max(max_to_download, 1), 0)
    _append_detail(detail_lines, detail_box, f"Finished: {stop_reason}")

    update_sync_meta(
        account,
        finished_at=datetime.now(timezone.utc).isoformat(),
        status="finished",
        stop_reason=stop_reason,
        detected_pages=detected_pages,
        last_checked_page=max_to_download,
        total_requests=tracker.total,
        peak_60s=tracker.peak_window,
        new_matches=saved_new,
        updated_matches=updated_existing,
        elapsed_seconds=int(elapsed),
    )

    st.success(
        f"Finished {account.label}: new {saved_new}, updated {updated_existing}, skipped {skipped}. "
        f"Detected pages: {detected_pages}; requests: {tracker.total}; stop: {stop_reason}"
    )
    return {
        "saved_new": saved_new,
        "updated_existing": updated_existing,
        "skipped": skipped,
        "requests_sent": tracker.total,
        "requests_attempted": tracker.total,
        "requests_last_60s_peak": tracker.peak_window,
        "rate_limits": rate_limits,
        "processed_matches": processed_matches,
        "available_matches": detected_pages,
        "fetchable_matches": max_to_download_matches,
        "planned_match_checks": planned_match_cap,
        "detected_pages": detected_pages,
        "stop_reason": stop_reason,
    }
