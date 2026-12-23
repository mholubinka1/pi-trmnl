# Disruptions come from TfL for TfL lines, and from two National Rail feeds for National Rail

Each rail and tram card shows its line status in its title, and the Travel Disruptions section shows each card's next
disruption. TfL runs the trams and the London Overground lines, so for those the feed uses TfL's line status for
today through the next 14 days, keeping disruptions that list the card's stop or affect the whole line. For National
Rail stations the feed reads two products from Rail Data Marketplace, each with its own subscription key:

- **Current, unplanned disruption** comes from the National Rail Disruptions API, which is looked up by station code.
- **Planned work**, under way or in the next 14 days, comes from Knowledgebase Incidents, matched to the station as
  described below.

Incidents that affect only London Overground are left to TfL in both. The owner wanted the line and route, not just the
train company: TfL's status for National Rail covers whole train companies only, such as "southeastern".

## Matching planned work to a station

Checked on 2026-12-22 against a live answer of 956 incidents. Route text and summaries usually name the ends of a line,
so a small station is rarely named, and the station names that do appear are often bus directions. The feed therefore
uses the station's own trains. The departure board gives where each train started and where it calls next, and the feed
adds these up over time for each train company. A planned incident for the same company applies in one of two ways:

- **At the station:** it names the station outside bus and ticket directions, or it affects a stretch "between A and
  B" that one train through the station links. That train started at A, or beyond it, and calls later at B. Two trains
  that leave the station in opposite directions, one for A and one for B, link it too, when one of them started at a
  later stop of the other. If the stretch is "via" somewhere, the station or one of its trains must come to that place
  before A or B, or the work is on the other side of a loop.
- **Further along:** the stretch or place it affects is among the later stops of one train from the station, however
  far away, or only its route text fits a train through the station.

The rule was frozen, then tried once on 12 stations around Great Britain that it had not been tuned on. It put 157
incidents at the station, of which about 14 (9%) were wrong on reading them. At least two incidents that name the
station and change its trains were missed. Further-along matches (347) were not checked one by one and are less exact.

Those figures describe the prototype. The shipped rule corrects most of the wrong matches found, and puts 181 incidents
at the same 12 stations. As it was corrected using those stations, that is not a second blind test, and its error rate
on other stations has not been measured.

## Considered Options

- **TfL's status for every card.** One source and no new key. It was rejected because National Rail appears there
  only as whole companies, which the owner called too generic, and it showed "Good Service" across Christmas closures.
- **The departure board's station messages only.** The feed already fetches them, so nothing is new. It was rejected
  because they cover only disruption happening now, so a planned closure would not show until it started.
- **The Knowledgebase alone, matching the station's name.** This was the first decision. Route text and summaries named
  none of the four small stations tried, and live incidents often do not name the smaller stations they affect.
- **The Disruptions API alone.** It matched live incidents to stations exactly, but returned no planned closures for
  stations that the Knowledgebase showed closing within the week.

## Consequences

Planned work is matched from free text, so some is missed and some is wrong. Known gaps are incidents that name no
stretch ("various routes"), and work on a stretch that the station's trains pass through without calling at its ends.
A sentence that gives ticket advice is ignored whole, even if it also says which trains are stopped.
A board gives some names a qualifier in brackets, such as a county, that incidents may leave out, so the name alone
matches too. Where one company serves two places of that name, work at either is taken for both.

The feed must see a station's trains before it can match by stretch. Until it has, only incidents naming the station
apply. Once it has seen any, a company none of whose trains it has seen is taken not to serve the station. If the feed
restarts while all of one company's trains there are replaced, that company's work is not shown until one runs again.

The feed learns that a station is on the London Overground from a departure on its card run by it. A card with no
departures says nothing either way, so the feed asks TfL whether an Overground station has that name. Otherwise a
restart at night or during a full closure would hide the closure. That costs one TfL search after a restart for each
empty card whose station is not on the Overground.
If the feed restarts while an Overground station's card lists only another company's trains, that station shows no TfL
status until its card is empty or an Overground train is on it.
