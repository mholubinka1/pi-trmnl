# Docs tidy: the .env comment and the glossary groups

> The sleep window, the Quiet window and the `asleep` flag described here have since been removed: see the spec
> `feature/remove-sleep-window.md`.

## Problem Statement

Two docs mislead whoever reads them next.

- **The `.gitignore` comment is wrong.** Its first line says the real `.env` is a symlink to `$TERMINUS_ROOT/config/.env` on the Pi. A check on the Pi over SSH on 15 December 2026 found `~/pi-trmnl/.env` is a plain file with mode 600, and `$TERMINUS_ROOT/config/` doesn't exist. The README already describes it correctly, so the two disagree.
- **The glossary is one flat list.** `.agent-docs/context.md` lists its seven terms under a single "Language" heading. Each `/implement` run's `init-agent-docs` step offers to regroup them, so the same rewrite comes back every time until it's either applied or refused.

## Solution

- **The comment:** it now says the real `.env` is a plain file at `~/pi-trmnl/.env` on the Pi, with mode 600, which matches the README.
- **The glossary:** the seven terms are grouped under three headings, "Services and storage", "Display" and "Deployment". Every definition stays word for word as it is.

## User Stories

1. As someone setting up or repairing the Pi, I want `.gitignore` and the README to agree on where the real `.env` lives, so that I don't go looking for a symlink that isn't there.
2. As an agent or contributor reading the glossary, I want related terms grouped under headings, so that I can find a term by what it's about.
3. As the maintainer, I want the regroup applied once, so that `/implement` stops offering it.

## Implementation Decisions

- **`.gitignore`:** only the first line, a comment, changes. The ignore rules `.env`, `.env.*` and `!.env.example` are untouched.
- **Domain glossary (`.agent-docs/context.md`):** the "Language" heading becomes three headings:
  - "Services and storage": Terminus, dashboard-feed and pi-media;
  - "Display": Board and Quiet window;
  - "Deployment": Deploy files and Reference copy.
- **Wording is kept:** an earlier saved patch also reworded the dashboard-feed and Quiet window definitions. That rewording is left out.

## Testing Decisions

There's no code to test, so these checks verify the change instead:

- `git check-ignore` still ignores `.env` and `.env.local`, and still doesn't ignore `.env.example`.
- A script confirms the seven definition blocks in `context.md` match `main` byte for byte.
- pre-commit passes, including markdownlint.

## Out of Scope

- Any other wording in the README, `.env.example` or the glossary.
- New glossary terms.

## Further Notes

These two items came from handoff 5's outstanding list, items 3 and 4.
