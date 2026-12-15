> Work complete — PR ready to merge.

# Issues: chore/docs-tidy

## Correct the .env comment and group the glossary

**GitHub issue**: #31

**Blocked by**: None

**User stories**: 1, 2, 3

### What to build

Change the first line of `.gitignore` to say that the real `.env` is a plain file at `~/pi-trmnl/.env` on the Pi, mode 600. That matches the README and what's actually on the Pi. Then group the seven terms in the domain glossary (`.agent-docs/context.md`) under three headings, "Services and storage", "Display" and "Deployment", and leave every definition word for word.

### Acceptance criteria

- [x] Given the Pi keeps a plain ~/pi-trmnl/.env, when I read the first line of .gitignore, then it describes that file and agrees with the README.
- [x] Given the comment changed, when I run git check-ignore, then .env and .env.local are ignored and .env.example is not.
- [x] Given the glossary is grouped under Services and storage, Display and Deployment, when I compare the seven definitions with main, then each is word for word the same.

---
