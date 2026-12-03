# Direction and decisions

Agreed December 2, 2026.

This project is separate from the ML recommender. Its broad subject is Steam
player feedback, with credible DE and DA deliverables. Preserve room to change
the analytical question as evidence develops. The previous six-game technical
complaint proposal was exploratory and is not the agreed scope.

## Evidence already available

The originating audit found 59,688 raw review rows and 59,449 nonblank,
deduplicated reviews across 498 apps. Metadata covers 499 apps from 500 seed apps.
SteamSpy tags cover only 100 apps. Four apps have software-related genres.
The ML-filtered review table excludes 44,023 normalized raw reviews and is not
an appropriate default source for general player-feedback analysis.

The current collector has retry, deduplication, resume, and per-file atomic
checkpoint behavior. It does not constitute a refresh pipeline for edited
reviews. The separate repository does not yet contain a source collector.

## First milestones

- Verify the imported snapshot and document field meaning and limitations.
- Assess a few analytical questions before committing to special-purpose labels.
- Define table grains, keys, provenance, and accepted/quarantined record rules.
- Demonstrate safe reruns and recovery before adding scheduling.

Do not call a proposed schema, analysis, dashboard, or business impact completed.
The copied aggregate audit includes the earlier candidate cohorts as historical
feasibility evidence only. Current scope is governed by this document.

## Boundaries

No writes to the recommender, shared datasets, or its experiments. No HPCC
connection without an explicit request. Keep raw identifiers and review text out
of tracked files and downstream public artifacts. Use local copies, not shared
writable source files. Explain design choices in plain language as work proceeds.
