# Detroit Amazon Locker Location Study

## Context

Parcel lockers give customers a place to collect packages. When choosing new locations, a locker operator needs to know how many more households could walk to a locker and whether a proposed site would duplicate access already provided nearby.

This study compares possible locker locations in Detroit using public locker listings, Census data and walking routes.

**Which five additional locker sites would put the largest estimated number of additional households within a 10-minute walk of the network?**

## Summary

Under the study's walking and access assumptions, adding lockers at the five proposed sites would put an estimated **12,355 more households** within a 10-minute walk of the network. Across the **256,848 estimated households** in the study area, coverage rises from **10.25% to 15.06%**, a **4.81 percentage-point increase**.

Selecting the five sites together produces **34.5% more additional household reach** than choosing the five highest individual scores, because overlapping reach is counted only once.

These sites should be investigated before deciding where to install lockers. Existing-locker access, host availability and walking connections need field checks. The household estimates describe potential walking access; they do not show how many people would use the lockers or how much revenue they would generate.

## Data

| Source | Purpose | Coverage |
| --- | --- | --- |
| Amazon public locator | Locker coordinates, addresses, access flags and hours | 41 overlapping searches; 91 unique regional lockers, including 28 inside Detroit |
| Census TIGERweb | City, block-group and block geography | 2024 boundaries; 14,357 blocks with 2020 population and housing counts |
| ACS via Census Reporter | Household estimates, housing characteristics and margins of error | 2020–2024 five-year estimates; 625 block groups; 17,558 city/block-group estimate rows |
| OpenStreetMap via BBBike | Streets, barriers and possible host businesses | 137,558 street ways, 3,035 host records and 12,856 barriers |


**What counts as a household?** A household is the people living in one occupied home, whether that is one person, a family or people sharing an apartment. It is not a count of individual people or Amazon customers.

**Why are the household counts estimated?** We do not have household addresses. Instead, we distribute Census household totals across small Census blocks using their housing-unit counts. Each block is represented by one point. If that point is within the walking limit, the model counts the households assigned to that block as covered. For example, a block assigned 50 households contributes 50 to the covered total when its point is within a 10-minute walk. This is what the report means by **modeled households**.

The study includes **621 block groups wholly inside Detroit**. Four that cross the boundary are excluded to avoid assigning all their households to the city. The locker inventory covers one operator and may be incomplete. Overlapping searches address the locator's result limit, but do not prove completeness. File modification times are used as collection-time proxies.

## Data engineering

### Pipeline

![Data engineering pipeline](reports/figures/07_pipeline.png)

Collection runs separately; Airflow coordinates ingestion, dbt transformations, exports and analysis.

Raw responses and downloads are saved with SHA-256 hashes. Ingestion validates coordinates, reconciles duplicate locker records, and loads the data into PostgreSQL/PostGIS. Source access flags are retained without treating them as proof of public access. Census years, variable definitions and missing values are preserved.

dbt then builds five staging views, two intermediate views and three analysis tables. These supply household weights, city lockers and study totals. Python reads a consistent database export to calculate routes and rank sites. Input versions and file/model-code hashes are recorded so each result can be traced to its sources.

Airflow runs six tasks: `ingest → dbt → export → baseline → shortlist → publish`. It allows one active run, with retries and task timeouts. Collection and household-origin stress tests run separately. The current workflow uses saved snapshots and has no recurring refresh. Ingestion uses ETL; dbt provides the ELT transformation step.

### Schema

![Source schema](reports/figures/08_source_schema.png)

**PK** marks a primary-key field and **FK** marks a foreign-key field; several fields can form one composite key. Solid arrows show enforced parent-to-child relationships. The diagram shows selected attributes and tables; file registries, staging and audit tables are omitted.

![Analysis schema](reports/figures/09_analysis_schema.png)

The analysis schema shows the prepared datasets and saved results. It connects household and locker data to each calculation run, its block coverage, selected sites and final KPIs. This makes the reported numbers traceable and available for Tableau without recalculating routes. **KEY** marks a row key checked by dbt, not an enforced database primary key. Dashed arrows show lineage through the Python analysis or the result view. Source IDs in `analysis_runs` are retained for lineage, not declared as source-table foreign keys.

Block coverage, selected sites and their parent analysis run are published in one transaction. Repeating the same publication skips existing rows. `analytics.latest_study_results` exposes the latest successful result; a later failed run leaves that publication available.

### Checks

**34 dbt checks**, **24 unit tests** and the complete **six-task Airflow run** pass. Checks cover keys, source versions, household totals, route logic, invalid weights and archive integrity. The database-backed analysis matches the reference results for every block's coverage/resolution status, total coverage, site order and portfolio gain. These checks verify the calculations, not physical access or commercial viability.

## Analysis

### Household estimates

Each 2020 Census block interior point is matched to its 2024 block group. The group's ACS household estimate is allocated in proportion to each block's housing units:

`block households = group households × block housing units / housing units across the group's study blocks`

![Household allocation](reports/figures/05_household_method.png)

In this example, a group has 200 households and 100 housing units. Blocks with 25 and 75 units receive weights of 50 and 150 households. This assumes uniform occupancy within the group. The points represent estimated household locations, not addresses; ACS margins of error are retained at the block-group level.

### Walking routes

Shared OpenStreetMap node IDs form a graph of **396,335 nodes and 507,366 edges**. Filtering accounts for pedestrian restrictions, sidewalks, private access, locked barriers and conditional access. We use **multi-source Dijkstra’s algorithm** to find each block point’s shortest route to an included locker, accounting for street-segment lengths and the point-to-network connections. Those straight-line connections approximate entrances and crossings.

The main case uses **10 minutes at 80 m/minute (800 m)**, with connections no longer than **75 m** at either end. It assumes listed lockers can be used and does not enforce opening hours. A point without a valid connection or route to an included locker is **unresolved**, rather than counted as unserved.

![Example walking route](reports/figures/10_walking_route.png)

This example reaches an Amazon Locker by a **652 m walking route**, compared with **423 m in a straight line**. The estimated walk is **8.1 minutes**, including the orange point-to-network connections; the block point represents estimated households, not a home address.

### Site selection

Candidates must be inside Detroit, have enough business identity, and fall into the fuel, convenience, supermarket, variety or grocery categories. Likely duplicate sites are merged. Sites within 100 m of an existing listed locker are excluded.

![Candidate screening](reports/figures/06_candidate_screening.png)

After screening, **606 sites** meet the 75 m network-connection limit; **594** add households in the main case. At each of five steps, the algorithm chooses the site with the largest remaining household gain. Households already covered by existing lockers or earlier selections are removed. Baseline-unresolved households are excluded from the main gain calculation.

## Results

The five sites add **12,355 households**, taking coverage from **10.25% to 15.06%**. The denominator is modeled study households, not Amazon customers or city market share.

![Proposed sites](reports/figures/02_expansion_map.png)

Colors show the estimated share of households within a ten-minute walk in each Census area after adding the five numbered locations; white circles mark existing city lockers. Gray areas are excluded or have no estimated households, and hatching marks areas where more than 20% of households have routes we could not assess.

| Order | Site | Additional households¹ | Cumulative gain |
| --- | --- | ---: | ---: |
| 1 | Sunoco | 3,464 | 3,464 |
| 2 | Seasons Market | 2,565 | 6,029 |
| 3 | La Mexicana Supermercado | 2,411 | 8,440 |
| 4 | Trumbull & Selden Market | 2,157 | 10,597 |
| 5 | Mobil | 1,758 | 12,355 |

¹ Gain after accounting for existing coverage and earlier selections; figures are rounded. These businesses have not agreed to host a locker. Public listings support some names and addresses, but do not establish operating status, space or capacity.

![Site gains and portfolio comparison](reports/figures/03_portfolio_value.png)

Choosing the five highest individual scores adds **9,187 unique households** after overlap is removed. Selecting sites together adds **12,355**, an improvement of **34.5%**. Both options contain five sites; their actual costs may differ. Greedy selection does not guarantee the best possible five-site combination.

## Sensitivity and limitations

![Sensitivity](reports/figures/04_sensitivity.png)

The left chart keeps the same five sites and compares their gain with a portfolio reselected at each walking speed. The right chart holds speed at 80 m/minute and changes the existing-locker access assumption. Both use 10 minutes and a 75 m connection limit. These scenarios are not confidence intervals.

- **Walking speed:** the same five sites add **7,988–15,981 households** at 60–100 m/minute. This retains about 92–100% of the gain from reselecting sites under each speed, assuming all collected lockers are usable. At 100 m/minute, only one of the original sites remains in the reselected portfolio.
- **Locker access:** restricting existing lockers to the source-flag-false subset reduces baseline coverage to **2.34%** and combined coverage to **7.15%**. That flag does not establish public access. Existing lockers need verification before a modeled gap is treated as an expansion opportunity.
- **Household locations:** 26 alternative origin choices, including 20 seeded random cases, produce baseline coverage of **9.9%–11.4%**. A typical block with housing measures about **97 × 222 m** using its minimum bounding rectangle. About **15.2%** of modeled households are in blocks longer than 400 m.
- **Unresolved routes:** about **5,939 households (2.31%)** remain unresolved in the main case.
- **Concentrated estimates:** roughly **72% of Sunoco's gain comes from three block points**. Their buildings, entrances and household weights need particular attention.

## Recommendation

Prioritize the five proposed locations for the next stage of expansion. Under the study assumptions, they could bring **12,355 additional households** within a ten-minute walk and raise coverage from **10.25% to 15.06%**.

Plan new locations together so that each locker reaches households the others do not. Accounting for overlap produced **34.5% more additional household reach** than choosing the five highest individual scores, making this a useful approach for future expansion rounds as well.

Treat these five locations as a starting point for a wider network. Most study households would still be outside estimated ten-minute coverage, and the final choice of hosts should balance household reach with costs and expected parcel demand.

