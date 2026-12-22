# Bin day is served by the bin reminder, and the feed fetches it

The header shows the next bin collection. bromley-bin-reminder already scrapes Bromley's waste site every day, using
Selenium and Firefox. It runs on pi-desktop beside the feed, in its own Docker stack. It gains a small read-only JSON
endpoint with the next collection's date and bins, published on a host port, and the feed fetches it from the
`bins.url` set in `config.yml`. When the fetch fails the header keeps the last bin day until its date passes. The bin
reminder's side is built and released in its own repo, which makes the JSON a contract between the two repos.

## Considered Options

- **The feed scrapes Bromley's site itself.** No change in another repo. It was rejected because it duplicates the
  scraper, and the site may need a real browser, which the feed's image does not have.
- **A JSON file in a folder both stacks mount.** No HTTP server in the bin reminder. It was rejected because it ties the
  two stacks to one folder's path and file format.
- **A Docker network shared by the two stacks.** No published port. It was rejected because the bin reminder could not
  start, and reminders would be lost, whenever the Terminus stack's network was missing.
- **The bin reminder pushes collections to the feed.** It was rejected because the feed would gain its first write
  endpoint.
