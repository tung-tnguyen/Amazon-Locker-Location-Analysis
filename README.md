# Steam Data Analytics

An independent data engineering and analytics project using public Steam app,
tag, and review data originally collected for a game-recommender study.

The aim is to build a reliable, traceable data foundation and use it to answer
credible questions about player feedback. The analytical question will be chosen
through feasibility checks; no game cohort or complaint taxonomy is committed.

## Current status

- Separate local Git repository and an independent copy of four raw source files.
- Transfer manifest with SHA-256 hashes in `docs/source_snapshot.json`.
- Aggregate assessment from the originating project under `docs/reference/`.
- Read-only source profiling command; no database or validated topic analysis yet.

The recommender, ML outputs, and HPCC experiments remain in their original project.
No GitHub remote has been created or data uploaded.

## Getting started

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/profile_sources.py
```

The raw files are intentionally excluded from Git. They are available locally;
cloning this repository alone will not reproduce the data. The manifest describes
the initial snapshot. It records a transfer date, not when each source was fetched.

## Working direction

1. Profile coverage, source fields, quality, and sampling limitations.
2. Compare several analysis questions using small SQL explorations.
3. Build isolated, repeatable ingestion with explicit grains, validation, and run history.
4. Choose a focused analysis after checking feasibility and stakeholder usefulness.

PostgreSQL is a candidate for the relational foundation, not an implemented feature.
Scheduling, dashboards, and automatic topic labels will follow only when justified.
See `docs/project_direction.md` for scope and constraints.

## Data handling

Reviews are self-selected collected samples, not representative estimates of all
players or the Steam catalog. Do not infer sales, retention, or causality from them.
Source language labels are unverified. App eligibility needs review, and tag
coverage is incomplete. Do not expose user IDs or publish raw review text.

`data/raw` preserves the imported snapshot. Future transformations belong in
`data/staging` and `data/curated`; reports belong in `reports`, SQL in `sql`.
