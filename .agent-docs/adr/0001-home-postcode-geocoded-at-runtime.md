# The home postcode is stored in config.yml and geocoded at runtime

`config.yml`'s `weather` block holds the home postcode, and the dashboard-feed turns it into coordinates through
postcodes.io on its first weather refresh, instead of Setup geocoding once and writing rounded coordinates. One
human-readable value then drives both Setup's stop search and the forecast, and is easy to change by hand.

## Considered Options

- **Setup writes 2-decimal coordinates; the postcode is never stored.** Rejected: the user wants the postcode to be
  the config's input. It would have kept the stored location to about 1 km and removed a runtime call.

## Consequences

- The config holds a more exact location (a postcode covers about 15 homes) in a file that is world-readable on
  pi-media. The feed never logs the postcode, and still sends Open-Meteo only 2-decimal coordinates.
- postcodes.io is a runtime dependency. When it fails, weather shows as unavailable and the lookup is retried on the
  weather's 10-minute cadence. Trains and buses are unaffected.
