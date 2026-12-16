# Original results (December 2025)

These tables and maps come from the first version of the project. **They were not produced by the current code** and are kept for comparison.

| Year | Overall accuracy | Cocoa F1 (25% held out) | Validation polygons mapped as cocoa |
|---|---|---|---|
| 2018 | 0.754 | 0.766 | 12 of 37 (32%) |
| 2019 | 0.765 | 0.716 | 31 of 37 (84%) |

## Read the maps with care

The first version used at most 12 scenes per year for the whole study area, and it gave a class to pixels that had no imagery. Most of those pixels became "cocoa".

Measured from the saved figures, so approximate:

| | 2018 | 2019 |
|---|---|---|
| Study area without imagery | 5% | 28% |
| Share of the mapped cocoa that lies in those gaps | 17% | 46% |

In 2019, about 3 of the 37 validation polygons also fall in a gap, so the 84% is probably too high. Do not use these maps to estimate cocoa area.

Each result comes from a single random split. Training samples are clustered, so a random split tends to overstate accuracy.

| 2018 | 2019 |
|---|---|
| ![Composite 2018](composite_2018.png) | ![Composite 2019](composite_2019.png) |
| ![Land cover 2018](landcover_2018.png) | ![Land cover 2019](landcover_2019.png) |
