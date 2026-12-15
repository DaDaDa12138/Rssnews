# R18 v0.18.0 Release Notes

Image: `rssnews/web:efadf8e7599ddcdde627c6f3631c7dcac3ba559f-ci-43`

## Included

- Preview snapshot token with expiry/cutoff/hash list and changed-delta rejection.
- Coverage counts and skip reasons in preview and digest metadata.
- Citation audit persisted for blocking and streamed digests.
- Candidate-image GitHub-hosted browser E2E (11/11 passed).
- Anchored highlights, notes, idempotent/conflict-aware knowledge API, Markdown export with tags.
- Reuse of existing Saved/tag/note storage; no schema migration.

## Verification

- CI 49480615750: 852 Django tests + 28 deploy tests, success.
- Image workflow 49481057471; candidate 11/11; production smoke 9/9.
- Final production digest 137: 200 stories, 7 bullets, sent/manifest/citation audit persisted.
- Backup `/srv/backups/full-20261215-144801`; deploy live/ready/worker/ai 200; test user removed; autologin 403.

## Not complete

- R18 gates: 20 PASS / 21 PARTIAL / 3 NOT_RUN. Semantic citation audit remains 5 digests/30 claims; anchor relocation and translated anchors are not implemented; unified library/batch export, 200% zoom, legacy/schedule/translation reruns and 24h observation remain open.

## Erratum

R17 report's 727,421 token delta used the R15 baseline. Correct R17 delta is 155,406 tokens / 21 attempts. See `R18_AI_RECONCILIATION.json`.
