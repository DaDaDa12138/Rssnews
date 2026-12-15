# Rssnews v0.19.0 — visible streaming digests and a Saved knowledge workspace

## What you can do now

### Watch an AI digest write itself

Open `/digest`, choose feeds and a window, preview the selection, then generate. The brief is now a durable background job:

- live text appears in the page before the digest finishes;
- progress shows real preparation/generation batches, not a fake percentage;
- reloading the page resumes the **same** job;
- **Stop generating** cancels it;
- a truncated model answer is labelled **Partial**, not Completed;
- cancelled and failed history entries show their real state.

Production evidence: digest 146 (final image) showed 568 characters at 62.3 s, 1678 characters at 65.1 s, and completed at 65.9 s with 8 themes from 167 readable stories. Digest 143 resumed after a reload without a second provider call.

### A real Saved knowledge workspace

Open `/saved/knowledge` (also linked from the sidebar and the mobile More sheet):

- highlighted stories with notes and tags;
- search and tag filters;
- edit the article note and each highlight note;
- delete a highlight without losing the saved story, tags or other notes;
- **Locate** returns to the article and focuses the highlighted passage;
- **Export Markdown** for one story includes the article note, tags and highlighted quotes.

### Cleaner digest design

- one primary action: **Preview selection → Generate this brief → Stop generating**;
- preview says **Estimated to send**, not Sent;
- the result is a single reading column with sources collapsed;
- dark mode and 320/390px reflow verified.

## Images and operations

- Production image: `rssnews/web:5fa8dd1a6100cb084d22000e6e941a10847aef4f-ci-45`
- Rollback image: `rssnews/web:ab04db111c27d7050460235eb4a8c14ead263338-ci-44`
- Backup before deploy: `/srv/backups/full-20261215-172410` (isolated restore passed)
- CI: 859 Django + 28 deploy tests; candidate browser smoke 12/12
- Production health: live/ready/worker/ai 200; no restarts, no OOM; 30-minute log error count 0

## Known limits

- The candidate image browser suite covers 12 flows including the knowledge workspace, but not the live streaming flow; streaming is covered by local 13/13 and production evidence.
- Knowledge list pagination beyond the first page was not exercised.
- Anchored highlights are claimed for reliable original text only; content-change/ambiguity invalidation and translated-text isolation were not tested.
- 200% browser zoom and a full accessibility/contrast audit were not run.
- Citation semantic quality was not re-audited in R19; structural coverage was verified.
- Legacy schedule/translation/Ask/notification regressions were not rerun.
- Production observation was 30 minutes, not 24 hours.
