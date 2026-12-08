# Study data

The datasets describe Detroit locker locations, household estimates, walking
access and candidate host sites. They contain public listings and geographic
estimates; household points represent Census blocks rather than individual homes.

| Location | Contents |
| --- | --- |
| `raw/lockers/` | Original overlapping Amazon locator responses |
| `raw/census/` | Census block polygons and source metadata |
| `raw/external/*.json` | Census/ACS responses and OSM download metadata |
| `interim/study/` | Detroit boundaries, Census estimates, streets, barriers and host businesses used for ingestion |
| `processed/analysis/inputs/` | The current versioned database export used by the analysis |
| `processed/analysis/baseline/` | Block and area coverage, access flags and sensitivity results |
| `processed/analysis/candidates/` | Candidate scores, selected sites and cached route distances |
| `processed/reference/` | Frozen regression results |
| `manifest.json` | Required-file sizes, SHA-256 checksums and original locker timestamps |

`processed/analysis/current_export.json` identifies the active input export.
The five selected sites and their addresses are in
`processed/analysis/candidates/shortlist.json`. Coverage and gains estimate walking
access, not customer demand or revenue. Source restriction flags do not establish
public access.

## Verify the data

From the repository root:

```bash
python scripts/verify_data.py --restore-timestamps
```

This checks every distributed input and analysis file before restoring the source
modification times used to identify the locker snapshot. The timestamps are file
collection proxies. Git does not preserve them.

The EDA notebook can run using the included data and figures. Running the complete
data engineering pipeline additionally requires PostgreSQL/PostGIS and the Python
dependencies listed in the root README.

## Original downloads

`locker-source-data-v1.tar.gz` contains the original downloads and prepared
`data/interim/study/` inputs. `source_archive.json` records its SHA-256 checksum,
file sizes and source timestamps. The archive omits regenerated snapshot copies.
The statewide OSM PBF is included in the archive; the pipeline and EDA use the
smaller extracted Detroit street data included in the repository.

After downloading the archive, extract it at the repository root and verify:

```bash
tar -xzf /path/to/locker-source-data-v1.tar.gz
python scripts/verify_data.py --restore-timestamps
```

Sources: Amazon's public locker locator, US Census TIGERweb, ACS through Census
Reporter, and OpenStreetMap through BBBike. Original source URLs and dates are
recorded in the source manifests.
