> Work complete — PR ready to merge.

# Issues: feature/weather

## Open-Meteo weather in /dashboard.json

**GitHub issue**: #14

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6

### What to build

The weather source calling Open-Meteo for the configured 2-decimal location, cached for 10 minutes with
stale-on-error, served as current conditions plus daily high, low, rain chance and a closed set of icon names
mapped from WMO codes.

### Acceptance criteria

- [x] Given a recorded Open-Meteo response, when Terminus GETs /dashboard.json, then weather has current temp and icon and one entry per configured day with high, low, rain_pct and icon, and validates against the schema.
- [x] Given every WMO code in the fixture set, when mapped, then each yields one of the enum icon names.
- [x] Given repeated GETs over 10 minutes, when they complete, then exactly one Open-Meteo call was made.
- [x] Given a successful fetch followed by a failure, when Terminus GETs /dashboard.json, then the last forecast is served with stale true and transport is intact.
- [x] Given a failure with no prior success, when Terminus GETs /dashboard.json, then weather is unavailable and transport is intact.
- [x] Given the quiet window, when Terminus GETs /dashboard.json, then no Open-Meteo call is made.
- [x] Given a latitude with 3 decimals, when the feed starts, then validation fails naming weather.latitude.

---
