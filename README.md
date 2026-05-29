# VALORANT Performance Dashboard v3.4.0_Beta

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

Current version: **v3.4.0_Beta**

## v3.4.0_Beta update summary

This is a minor update from **v3.3.0_Beta** because it changes sync behavior, weapon filtering, HS% guide scaling, and chart readability.

### Sync/API

- Uses HenrikDev v4 match-history batching with `size` 1-10.
- Safe default is now `size=10`, so 300 matches should need roughly 30 match-history requests instead of 300.
- Default delay changed to 6.05 seconds, which is slightly below 10 requests/minute.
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
