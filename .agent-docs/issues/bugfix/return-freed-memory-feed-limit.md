> Work complete — PR ready to merge.

# Issues: bugfix/return-freed-memory-feed-limit

## The feed's image returns freed memory

**GitHub issue**: #99

**Blocked by**: None

**User stories**: 1, 2, 3, 4

### What to build

The dashboard-feed image sets two glibc allocator settings, one memory pool for all threads and a fixed size above which
freed blocks go straight back, so that the feed's memory levels off well inside its 128 MB limit. The image smoke test
checks that the running feed has both.

### Acceptance criteria

- [x] Given the built image runs through its compose service, when the smoke test reads the running feed process's environment, then `MALLOC_ARENA_MAX` is 1 and `MALLOC_MMAP_THRESHOLD_` is 131072.
- [x] Given an image without those settings, when the smoke test runs in CI, then it fails and names the missing settings' check.
- [x] Given the settings are in place, when the smoke test and the test suite run, then every existing check still passes.

---
