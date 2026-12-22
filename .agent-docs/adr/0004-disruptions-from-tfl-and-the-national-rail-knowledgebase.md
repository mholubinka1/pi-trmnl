# Disruptions come from TfL for TfL lines and from the National Rail Knowledgebase for National Rail

Each rail and tram card shows its line status in its title, and the Disruptions section shows each card's next
disruption. TfL runs the trams and the London Overground lines, so for those the feed uses TfL's line status for
today through the next 14 days, keeping disruptions that list the card's stop or affect the whole line. For National
Rail stations the feed reads Knowledgebase Incidents from Rail Data Marketplace, with its own subscription key, and
keeps incidents whose route text names the card's station. The owner wanted the line and route, not just the train
company: TfL's status for National Rail covers whole train companies only, such as "southeastern".

## Considered Options

- **TfL's status for every card.** One source and no new key. It was rejected because National Rail appears there
  only as whole companies, which the owner called too generic, and it showed "Good Service" across Christmas closures.
- **The departure board's station messages only.** The feed already fetches them, so nothing is new. It was rejected
  because they cover only disruption happening now, so a planned closure would not show until it started.

## Consequences

Knowledgebase incidents name stations in free text, so a station is matched by name. An incident that spells the
station differently is missed, and that card shows no disruption rather than a wrong one.

The feed learns that a station is on the London Overground from a departure on its card run by it, so other stations
cost no TfL calls. If the feed restarts while no such train is listed, such as during a full closure, that station shows
no TfL status until one is.
