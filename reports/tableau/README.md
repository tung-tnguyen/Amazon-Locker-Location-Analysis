# Detroit locker dashboard

[Locker_expansion_1.twbx](Locker_expansion_1.twbx) is the saved Tableau workbook.
It packages the chart data and geographic boundaries without a database connection.

| File | Contents |
| --- | --- |
| `dashboard_data.csv` | 45 rows: headline metrics, five proposed sites, 28 existing lockers, selection comparisons and walking-speed scenarios |
| `coverage_areas.geojson` | 625 Census block groups with household estimates and current/proposed coverage |
| `manifest.json` | Analysis version, row counts and SHA-256 checksums for the exported data |

The CSV's `View` field identifies separate datasets. Summing across all views would
count results more than once. Site gains exclude households already covered by
existing lockers and previously selected sites. Coverage fields are proportions;
missing coverage means excluded or no household estimate.

The export command rebuilds the CSV, GeoJSON and manifest from validated study
results. The saved workbook is maintained separately.

```bash
.venv/bin/locker-location tableau
```
