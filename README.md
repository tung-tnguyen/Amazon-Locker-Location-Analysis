# Amazon Locker Location Analysis

Where could five additional lockers improve household walking access in Detroit?
The five proposed sites could bring **12,355 extra estimated households** within a
ten-minute walk, raising coverage from **10.25% to 15.06%**. Public access, host suitability, demand and financial returns require
verification before investment.

**[Project report](PROJECT_REPORT.md)**: findings, methodology, pipeline and schema.

**[Tableau dashboard](https://public.tableau.com/app/profile/tung.nguyen2901/viz/Locker_expansion_1/Lockerexpansion?publish=yes)**: interactive dashboard
with household coverage, proposed locations and site comparisons.

## Structure

```text
├── PROJECT_REPORT.md
├── pyproject.toml              # Dependencies and Airflow dependency group
├── configs/                    # Source versions, analysis assumptions, reference fingerprints
├── data/                       # Source data, analysis inputs and results
│   ├── raw/                    # Original downloads and immutable snapshot archives
│   ├── interim/                # Transformed study inputs
│   └── processed/              # Database exports, analysis datasets, frozen regression reference
├── locker_location/            # Installable Python package
│   ├── data/                   # Collection, extraction, validation and database export
│   ├── ingestion/              # Transactional source loaders
│   ├── database/               # Private database, bootstrap and result publication
│   ├── analysis/               # EDA notebook, walking coverage, selection and sensitivity
│   ├── visualization/          # Report and figures
│   ├── transform.py            # dbt execution
│   └── pipeline.py             # Workflow stages
├── pipelines/                  # SQL migrations, dbt project and Airflow DAG
├── reports/                    # Generated HTML reports, diagnostics and validation receipts
│   ├── figures/                # Charts, pipeline and schema diagrams
│   └── tableau/                # Tableau workbook and supporting data exports
├── scripts/airflow.sh           # Isolated local Airflow installation and commands
└── tests/                      # Unit and database integration checks
```

## Run

Run all commands from the repository root using **Python 3.13**.
Activate that Python environment first. The setup commands use `python`; if the
installed interpreter is named `python3.13` or `python3`, use that command instead.
The included data supports the EDA notebook without a database. Rebuilding the
full pipeline requires **PostgreSQL 16 with PostGIS** and the separate Airflow
environment.

### Install and verify the data

```bash
python --version  # Must report Python 3.13.x
python -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e '.[eda]'
.venv/bin/python scripts/verify_data.py --restore-timestamps
```

The repository includes the ingestion inputs, current database export, analysis
results and notebook figures. Timestamp restoration is required after cloning:
locker source modification times form part of the pinned snapshot identity.
Dataset contents and the separate original-download archive are described in
[data/README.md](data/README.md).

### Explore the analysis

```bash
.venv/bin/jupyter lab locker_location/analysis/01_eda.ipynb
```

The notebook uses the included study data; PostgreSQL and Airflow are not needed.

### Rebuild the full pipeline

The bundled database installer is macOS-specific. The full workflow has been
tested on macOS only.

```bash
.venv/bin/locker-location install-tools
bash scripts/airflow.sh install
bash scripts/airflow.sh init
bash scripts/airflow.sh check
bash scripts/airflow.sh test
.venv/bin/locker-location origin-sensitivity
.venv/bin/locker-location report
.venv/bin/locker-location tableau
```

The Airflow test command executes all six stages:
`ingest → dbt → export → baseline → shortlist → publish`, then checks the
published results. The remaining commands rebuild the household-origin
sensitivity results, project report and figures, and Tableau data exports.
The saved Tableau workbook is maintained separately.

A successful run reports passing dbt tests, six successful Airflow tasks,
14,357 published block records and five proposed sites. The main result remains
**12,355 additional estimated households**, with **15.06% combined coverage**.

For another PostgreSQL installation, skip `install-tools` and set
`PARCEL_PG_BIN` to its binary directory before running the remaining commands.
That installation must provide PostgreSQL 16 and PostGIS. The project creates
its own database cluster and uses a Unix socket under `.run/postgres` on port
55442; it does not connect to the system database server.

`bash scripts/airflow.sh start` opens the local Airflow service; the DAG is
`locker_location_analysis`. Individual stages can also run through
`.venv/bin/locker-location pipeline STAGE`; run these separately from Airflow.
The report build requires a successful Airflow validation receipt.

Use `.venv/bin/locker-location db stop` to stop the project database and
`.venv/bin/locker-location db start` to start it again.
`analytics.latest_study_results` exposes the latest published KPIs.

Reproduction uses the pinned inputs in `configs/parcel_analysis_inputs_v1.json`.
Collection commands fetch a new study version; they are not required to rerun
this analysis. The workflow has no recurring refresh.

## Validate

```bash
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m tests.integration.check_ingestion
.venv/bin/python -m tests.integration.check_spatial
.venv/bin/python -m tests.integration.check_analytics
```

The dbt build runs its own quality tests. Loader integration checks use disposable
PostgreSQL clusters; the analytics check needs a successful dbt build and the running project database. Schema SQL
and dbt definitions are under `pipelines/`.

Analysis results are in `data/processed/analysis/`; HTML reports are in
`reports/baseline/` and `reports/candidates/`. Validation receipts are in
`reports/validation/`.
