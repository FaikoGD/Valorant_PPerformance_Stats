# VALORANT Performance Dashboard v3.4.1_Beta

Local Streamlit dashboard for VALORANT performance analytics using HenrikDev match history data.

## Version format

Versions now follow:

```text
vX.Y.Z_State
```

- `X` = major version
- `Y` = minor version
- `Z` = hotfix number
- `State` = `Beta`, `Stable`, or `Perview`

Current version: **v3.4.1_Beta**

## v3.4.1_Beta hotfix summary

This is a hotfix update from **v3.4.0_Beta** focused on request pacing, 429 recovery, and player-match extraction reliability.


### v3.4.1_Beta hotfixes

- Every HenrikDev request now goes through one shared local rate limiter: current-rank checks, newest-page checks, max-page probes, binary probes, downloads, and retries.
- Max-page detection can no longer burst multiple API requests in a few seconds before the download phase.
- 429 handling now uses adaptive cooldown escalation instead of retrying every 15 seconds repeatedly.
- Default delay is now 6.25 seconds, targeting roughly 9-10 requests/minute with safer spacing.
- Cached probe pages are now logged clearly when reused during the download phase.
- Player extraction is more tolerant of Henrik payload shape/name-field changes, including compact player-specific payloads and normalized Riot IDs.

### Sync/API

- Uses HenrikDev v4 match-history batching with `size` 1-10.
- Safe default is now `size=10`, so 300 matches should need roughly 30 match-history requests instead of 300.
- Default delay changed to 6.25 seconds, which is slightly below 10 requests/minute.
- Default sync mode for new configs is `all`, so recent non-competitive games are less likely to be missed.
- Sync progress now treats one progress page as one API request, while the match limit remains a match cap.

### Headshot guides

- Radiant HS% guide minimum reduced from 50.0% to 30.0%.
- HS% chart clamps below-Iron values inside the graph instead of drawing outside the chart area.
- HS division chart now uses grouped family labels such as `Iron 1/2/3`, `Bronze 1/2/3`, etc.
- Division separators are subtle; tier-family separators are stronger.

### Weapon filters

- Added grouped weapon filters:
  - Sidearms
  - SMGs
  - Shotguns
  - Rifles
  - Sniper Rifles
  - Machine Guns
  - Melee
  - Misc / Mode Items
- Added special/mode items such as Golden Gun and Snowball Launcher.
- Weapon filtering uses stable dashboard-local weapon IDs internally so display-name variations do not break filtering.

### Rank badges

- Rank badge lookup now checks local asset filenames with spaces, underscores, and different casing before downloading.
- This should make already-downloaded rank assets appear more reliably.

## Update safely

Stop Streamlit first with `Ctrl+C`, then overwrite the app files.

Keep your local files/folders:

```text
data/
.env
assets/
.venv/
```

Then run:

```powershell
streamlit run app.py
```

or:

```bat
start.bat
```
