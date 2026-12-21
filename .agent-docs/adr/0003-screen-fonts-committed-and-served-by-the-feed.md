# Screen fonts are committed unchanged and served by the feed

The Kindle screen sets rail cards in a Rail Alphabet look-alike and the tram cards and bus panel in Railway, a
Johnston look-alike. Both font files are committed, unchanged, in `dashboard-feed/src/dashboard_feed/fonts/` with
their licences. The feed serves them at `/fonts/<name>`, along with a stylesheet, `/fonts/screen.css`, that holds
their `@font-face` rules. The template links that stylesheet from `http://dashboard-feed:8080/fonts/`. CI therefore renders exactly what the Kindle shows, and nothing has to be put on
the Pi by hand.

- **Railway** (Greg Fleming, 2012) is under the SIL Open Font License 1.1, with the Reserved Font Name "Railway".
  The OTF is committed as downloaded, with the licence text beside it. Renaming is needed only for a modified copy.
- **British Rail Light and Dark** come from Strathpeffer Junction, whose downloads are under CC BY-NC-ND 4.0. That
  licence allows unchanged, non-commercial copies with credit. `NOTICE.md` gives the source and the licence, and the
  files must never be converted, subset or renamed. The site doesn't say who made the fonts: it says a free version
  "was made available a number of years ago via the Railways Archive website". So the licence rests on uncertain
  origins. The owner accepted that risk. If a rights holder objects, the fonts are removed and the screen falls back
  to DejaVu Sans. The files stay in git history.

## Considered Options

- **Keep the rail font on the Pi only, outside git.** This was the plan while the font seemed to have no licence. It
  was dropped once the site's CC BY-NC-ND terms were found, because CI would then render rail cards in a fallback
  font and could never show the real screen.
- **Mount the fonts as system fonts in the Terminus worker.** Nothing is fetched at render time. It was rejected
  because the deploy would have to copy fonts to the Pi, it depends on the Terminus image's fontconfig, and every
  developer and CI would have to install the fonts.
- **Put the `@font-face` rules in the template's own `<style>`.** This was the first version. On the Pi, every card
  rendered in DejaVu Sans: Terminus cleans the rendered page with the `sanitize` gem, whose CSS allow-list drops
  `src` and `font-display`. The allow-list keeps a `<link rel="stylesheet">`, and a linked stylesheet is never
  cleaned, so the rules moved there. A test checks the template's inline CSS against a copy of that allow-list.
- **Inline the fonts as base64 in the template.** Nothing is fetched and nothing is deployed. It was rejected because
  the template stored in Terminus would grow to about 250 KB, and provision and the CI render would both have to
  inline the fonts the same way.

## Consequences

- The fonts use `font-display: swap`, and every font stack ends in DejaVu Sans. If a font is late or missing, its
  text shows in DejaVu Sans, which is wider, never blank.
- The CI render fails if either font fails to load. On the Pi, #17's check that Terminus renders like CI confirms
  that its Chromium waits for the fonts.
- Terminus takes its screenshot as soon as the network is quiet. A font that has loaded, or come from Chromium's
  cache, can still be undrawn at that moment, and about 1 render in 5 came out in DejaVu Sans. So the template's
  script keeps a request to the feed's `/fonts/settle` open until every screen font has loaded and two frames have
  been drawn, then cancels it. The feed answers it after 5 seconds anyway, so a font that never arrives can't
  stall the render.
- The template must keep to CSS that the sanitizer allows. When Terminus is upgraded, refresh
  `tests/fixtures/terminus/sanitize-css-properties.txt` from its `sanitize` gem.
