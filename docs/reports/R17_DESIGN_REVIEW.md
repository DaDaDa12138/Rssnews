# R17 Design 2.0 review

Reviewed production image `rssnews/web:c7267c2f8c0af4e5485ff5ec7cb6eb428b62fd96-ci-39` via 72 production screenshots, four comparison composites, live DOM checks and the 9/9 hosted browser smoke.

## What now holds

- **One shell**: reader, `/digest`, `/reader/briefs/`, brief detail and notifications share the rail/topbar token language. Desktop rail and mobile five-icon rail remain stable; Saved stays in More, not a sixth tab.
- **Digest workspace**: intro, configuration, structured preview, generated result and history are all populated states. The final preview shows Picked / Readable / Skipped / Sources / Est. tokens / Output. Empty right-pane state is gone.
- **Brief detail**: one h1, themes before metadata, numbered citations, source sections, analysis details closed by default. At ≤1100px the aside moves below the content.
- **Brief workspace**: real Latest / History / Schedules / Alerts tabs; compact schedule row actions; New schedule enters the create form; Edit keeps an unlisted `Asia/Tokyo` timezone.
- **Mobile**: 320/360/390 article bodies are real text/images with no horizontal overflow or duplicate title. More → Saved reaches `/saved`. English article translation shows progress, Chinese and bilingual states.
- **Typography and language**: Korean brief/article/source lines use the bundled Noto Sans KR face with the correct `lang`; no tofu boxes on final image. Chinese UI labels, brief statuses, timestamps and the citation summary are localized.

## Design judgment

- The digest preview is now an inspectable work surface rather than a status line. The remaining mismatch (picker 338 vs preview 335) should be made explicit with a fingerprint/delta, not hidden.
- Brief detail is content-first on both desktop and 1024/390. The opened “analysis details” disclosure keeps metrics available without pushing the reading down.
- 1024 drawer overlays the list; content column measures 643px and text 523px. This is a responsive viewport measurement, not a 200% browser zoom test.
- The Korean fix is a language-scoping fix, not a font substitution: article and source lines carry the content language, so the existing face resolves.

## Remaining risks

1. No browser trace/video; 63 of 72 screenshots were captured on earlier R17 images, though all retain per-shot image provenance.
2. Real 200% zoom, complete Tab order, focus restoration and scroll lock are NOT_RUN.
3. No performance/resource trace for reader, digest or translation.
4. Legacy account/OPML/settings surfaces still use older chrome; not all were re-regressed.
5. Weekly/incremental schedules and notification mark-read/Ask no-match paths were not rerun.
6. Dark coverage is present for reader, brief and schedules, but not every dialog/workspace.

This review is not a WCAG certification. The 14 PARTIAL gates and 143 findings record the limitations; none was relabelled PASS.
