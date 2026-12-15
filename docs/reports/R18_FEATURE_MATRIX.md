# R18 Feature Matrix

Image: `efadf8e-ci-43`; total 148; summary {'NOT_VERIFIED': 86, 'PASS': 53, 'PARTIAL': 9}.

| ID | Area | Feature | Status | Evidence |
|---|---|---|---|---|
| R18-001 | Design 2.0 / R18 | Digest preview snapshot with token, expiry and changed delta | PASS | Preview required; changed stories return preview_changed with delta and zero provider call. |
| R18-002 | Design 2.0 / R18 | Digest coverage counts and skipped reasons | PASS | Selected/readable/sent/skipped plus window/scanned/language/unread/truncation; reason details. |
| R18-003 | Design 2.0 / R18 | Citation audit persisted for streamed digests | PASS | Final digest 137 stored sent, prompt_version and citation_audit. |
| R18-004 | Knowledge / R18 | Anchored highlights with prefix/suffix/offsets and language | PARTIAL | Object anchors stored; relocation/ORPHANED and translated-layer anchors not implemented. |
| R18-005 | Knowledge / R18 | Highlight create/persist and note edit | PASS | Production selection created anchor; note persisted across reload; export includes note. |
| R18-006 | Knowledge / R18 | Tag add and Markdown export with tags | PARTIAL | Tag add and export with ## Tags verified; rename/delete/filter not rerun. |
| R18-007 | Knowledge / R18 | Unified knowledge library and batch export | PARTIAL | Saved list reusable; no dedicated unified library or batch export. |
| R18-008 | Knowledge / R18 | Owner isolation and input/XSS/IDOR hardening | PARTIAL | Owner-scoped API tests and CSRF/login; no production cross-owner adversarial pass. |
| R18-009 | CI / R18 | Candidate image browser E2E in GitHub-hosted runner | PASS | Workflow 49481057471 candidate 11/11 against efadf8e-ci-43. |
| R18-010 | Design 2.0 / R18 | Digest rail active/aria-current state | PASS | Final production /digest active link title AI 摘要, aria-current=page. |
| R18-011 | Knowledge / R18 | Knowledge API idempotency and conflict contract | PASS | Create idempotency, update expected_updated_at conflict, delete keeps saved story; tests. |
| R18-012 | Design 2.0 / R18 | A11y 200% zoom, legacy regressions, schedule/Ask/translation rerun | NOT_VERIFIED | Inherited R17 evidence only; not rerun on efadf8e. |
