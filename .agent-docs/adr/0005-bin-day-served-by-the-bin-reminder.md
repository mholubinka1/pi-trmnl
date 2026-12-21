# Bin day is served by the bin reminder, and the feed fetches it

The header shows the next bin collection. bromley-bin-reminder already scrapes Bromley's waste site every day, using
Selenium and Firefox on pi-media. It gains a small read-only JSON endpoint with the next collection's date and bins,
and the feed, on pi-desktop, fetches it from the `bins.url` set in `config.yml`. When the fetch fails the header
leaves bin day out. The bin reminder's side is built and released in its own repo, which makes the JSON a contract
between the two repos.

## Considered Options

- **The feed scrapes Bromley's site itself.** No change in another repo. It was rejected because it duplicates the
  scraper, and the site may need a real browser, which the feed's image does not have.
- **A JSON file on a share both Pis mount.** No HTTP server in the bin reminder. It was rejected because it ties the
  feed to a network mount between the two Pis.
- **The bin reminder pushes collections to the feed.** It was rejected because the feed would gain its first write
  endpoint.
