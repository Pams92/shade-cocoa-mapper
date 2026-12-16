# Results for version 1.0 (December 2026)

Full run over the whole study area (142 × 141 km, part of Ituri Province and neighbouring North Kivu) at 20 m, for 2018 and 2019. The run used the settings in [`config.yaml`](../../config.yaml) and version 0.11.0 of the code, which has the same workflow code as 1.0.

## Accuracy

| | 2018 | 2019 |
|---|---|---|
| Study area with valid imagery | 99.9% | 99.9% |
| Samples used | 1,133 of 1,178 | 1,119 of 1,163 |
| **Cocoa F1, unseen 5 km blocks** | **0.75** | **0.75** |
| Cocoa precision, unseen blocks | 0.69 | 0.71 |
| Cocoa recall, unseen blocks | 0.81 | 0.80 |
| Overall accuracy, unseen blocks | 0.78 | 0.81 |
| Cocoa F1, random split | 0.76 | 0.76 |
| May 2018 cocoa fields mapped as cocoa | 27 of 37 (73%) | 31 of 37 (84%) |

Scores are means over ten repeats of a 4-fold split. They describe the reference samples, which were not drawn at random across the study area, so they are not the accuracy of the map as a whole.

![Cocoa precision, recall and F1](figures/accuracy.png)

## What is confused with cocoa

Of the samples mapped as cocoa, about 3 in 10 belong to another class.

| True class of the false cocoa | 2018 | 2019 |
|---|---|---|
| Secondary forest | 47% | 40% |
| Agriculture | 25% | 22% |
| Primary forest | 12% | 18% |
| Urban, savanna and water | 16% | 20% |

Two classes are weak in their own right. Only 21% (2018) and 42% (2019) of secondary forest samples are identified correctly, and almost none of the 42 agriculture samples. **Do not use the agriculture class.**

## Did the extra bands help?

Cocoa F1 on unseen blocks:

| Model input | 2018 | 2019 |
|---|---|---|
| Four original bands (blue, green, red, near-infrared) | 0.71 | 0.69 |
| Ten bands | 0.74 | 0.76 |
| Six indices only | 0.64 | 0.60 |
| Ten bands and six indices (used for the maps) | 0.75 | 0.75 |

## Maps

| 2018 | 2019 |
|---|---|
| ![Land cover 2018](figures/landcover_2018.png) | ![Land cover 2019](figures/landcover_2019.png) |
| ![Composite 2018](figures/composite_2018.png) | ![Composite 2019](figures/composite_2019.png) |

**Map files.** [`rasters/landcover_2018.tif`](rasters/landcover_2018.tif) and [`rasters/landcover_2019.tif`](rasters/landcover_2019.tif) are GeoTIFFs at 20 m in UTM zone 35N (EPSG:32635). They open in QGIS with the colors shown here. Pixel values:

| 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|
| no imagery | agriculture | cocoa | primary forest | savanna | secondary forest | urban | water |

**Where the maps are least reliable**

- **South-east corner, both years.** Cloud, shadow and possibly snow remain over the Rwenzori Mountains. The water and urban classes there are wrong.
- **South-west edge, 2019.** Small leftover clouds cause speckle.
- **Far from the samples.** Cocoa samples are clustered in a few areas, so accuracy elsewhere is less certain.

`tables/mapped_area.csv` counts pixels per class. Because of the errors above, it is **not an estimate of cocoa area**, and the difference between the two years is not a measure of change.
