# shade-cocoa-mapper

[![tests](https://github.com/Pams92/shade-cocoa-mapper/actions/workflows/tests.yml/badge.svg)](https://github.com/Pams92/shade-cocoa-mapper/actions/workflows/tests.yml)
[![DOI](https://zenodo.org/badge/github/1499759055.svg)](https://doi.org/10.5281/zenodo.25305995)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Map shade-grown cocoa from Sentinel-2 satellite imagery.

**Study area:** in and around Ituri Province, Democratic Republic of the Congo. The method has only been tested there. To use it elsewhere, supply your own study area and reference samples.

Cocoa grown under shade trees looks a lot like forest from space, which makes it hard to map. This project builds a cloud-masked Sentinel-2 composite for each year, trains a Random Forest on reference samples, and produces a 20 m land-cover map with seven classes: cocoa, primary forest, secondary forest, savanna, agriculture, urban and water.

![Land cover in 2019, with cocoa in brown](results/v1.0/figures/landcover_2019.png)

*Land cover in 2019 over the 142 × 141 km study area. Read [what the maps can and cannot be used for](#what-the-maps-can-and-cannot-be-used-for) before using them.*

## Background

This project follows a 2022 study by Kibambe Lubamba and Madibi Mubamba, which mapped shade-grown cocoa in Ituri with 30 m Landsat images. Checked against 37 fields mapped on the ground in May 2018, that model detected 38% of the cocoa area on average. The authors pointed to small fields and confusion with secondary forest as the main difficulties, and recommended finer imagery such as Sentinel.

This repository takes up that recommendation. It uses Sentinel-2, with cocoa reference data from the same study.

> Kibambe Lubamba, J.-P., & Madibi Mubamba, P. (2022). Détection automatique et cartographie des champs de cacaoyers sous-ombrage en zone forestière tropicale à l'aide d'images Landsat dans la Province de l'Ituri en République Démocratique du Congo. *Revue Africaine d'Environnement et d'Agriculture*, 5(1), 2–12. [AJOL](https://www.ajol.info/index.php/rafea/article/view/240235)

## Results

Full run over the study area at 20 m. The main scores come from 5 km blocks that the model had not seen.

| | 2018 | 2019 |
|---|---|---|
| Cocoa F1 | 0.75 | 0.75 |
| Cocoa precision | 0.69 | 0.71 |
| Cocoa recall | 0.81 | 0.80 |
| May 2018 cocoa fields mapped as cocoa | 27 of 37 | 31 of 37 |

In short, the maps find most cocoa, but about 3 in 10 samples mapped as cocoa are something else, most often secondary forest. See the [full results](results/v1.0/README.md) for the tables, both maps (as images and GeoTIFFs) and the least reliable areas. The [first version's results](results/original_2025/README.md) are kept for comparison only.

## What the maps can and cannot be used for

| Suitable | Not suitable |
|---|---|
| Seeing where cocoa-like agroforestry is concentrated in the study area | Reporting how many hectares of cocoa there are |
| Choosing places to visit for field checks | Deciding whether one particular field is cocoa |
| Comparing methods, bands and model settings | Measuring cocoa expansion or deforestation between 2018 and 2019 |
| Teaching, and as a starting point for better maps | Legal, compliance or enforcement decisions about farmers or land |

The main reason is that secondary forest and farmland are often mapped as cocoa. See [Limitations](#limitations).

## Quick start

Try the workflow on a small made-up scene. It needs no download and takes under a minute:

```bash
git clone https://github.com/Pams92/shade-cocoa-mapper.git
cd shade-cocoa-mapper
python -m venv .venv && source .venv/bin/activate    # Python 3.11
pip install -r requirements.txt && pip install --no-deps -e .
cocoa-mapper demo
```

Results are written to `demo_output/outputs/`.

## Map the study area

This step needs the reference samples, which are [available on request](data/README.md), or your own samples in the same format.

```bash
cocoa-mapper run --resolution 100    # trial run with coarse pixels
cocoa-mapper run                     # full 20 m run
```

Imagery is read from the public [Earth Search](https://earth-search.aws.element84.com/v1) catalogue, with no account needed. The 20 m run covers about 50 million pixels per year (200 million at 10 m) and uses several gigabytes of disk. Downloading took about 35 minutes for both years on a fast connection, and can take hours on a slow one. It works through the map in blocks: if it is interrupted, run the same command again to continue. Lower `--threads` on a slow connection. Composites are reused until the imagery settings change.

With Docker:

```bash
docker build -t shade-cocoa-mapper .
docker run --rm --user "$(id -u):$(id -g)" -v "$(pwd)":/project shade-cocoa-mapper
```

Years, cloud limit, scenes per tile, model settings and file paths are in [`config.yaml`](config.yaml). The [notebook](notebooks/walkthrough.ipynb) shows the same steps with figures.

## How it works

1. **Choose scenes.** For each Sentinel-2 tile, pick the clearest scenes that together cover the tile. Choosing per tile avoids leaving parts of the study area empty. Only free files are used, so no AWS account is needed.
2. **Build composites.** Mask clouds and shadows with the scene classification band. Match the brightness of overlapping scenes, so that the edges of satellite passes do not show up as changes in land cover. Then take the median of each year.
3. **Sample.** Read ten Sentinel-2 bands at each reference point and add six spectral indices, such as vegetation and moisture. Samples without imagery, and repeats in the same pixel, are dropped.
4. **Validate.** Repeat a 4-fold split ten times, in two ways: at random, and by 5 km blocks so that the model is tested on places it has not seen. The block scores are the fairer estimate.
5. **Map.** Train on all samples and classify each year. Pixels without imagery are marked "no imagery" and never given a class.
6. **Check against field boundaries.** Count how many of the 37 cocoa fields mapped on the ground in May 2018 are mapped as cocoa. These fields are not used for training, and most are more than 10 km from the nearest cocoa training point.

## Outputs

Everything goes to `outputs/`:

| File | Content |
|---|---|
| `rasters/landcover_<year>.tif` | Land-cover map (0 = no imagery; codes in `tables/class_codes.json`) |
| `rasters/composite_<year>_<resolution>m.tif` | Sentinel-2 median composite |
| `tables/summary.csv` | Coverage, sample counts and main scores per year |
| `tables/cross_validation.csv` | Scores for every repeat and split type |
| `tables/feature_comparison.csv` | Cocoa scores for different model inputs, including the four bands of the first version |
| `tables/confusion_<year>_<split>.csv` | Which classes are mistaken for each other |
| `tables/mapped_area.csv` | Mapped hectares per class |
| `figures/` | Maps and accuracy chart |

## Limitations

- The study area covers only part of Ituri Province and extends south into North Kivu, around Beni. Cocoa samples are clustered within it. Accuracy far from the samples is less certain.
- The agriculture class has only 42 samples and is almost never identified correctly. Do not use it.
- Clouds remain over the mountains in the south-east corner, so the classes there are not reliable.
- A single composite per year may not fully separate shaded cocoa from secondary forest.
- The validation fields contain cocoa only, so they measure missed cocoa, not false cocoa. Use the block-split precision for that, or add non-cocoa polygons.
- `mapped_area.csv` counts pixels. It is not corrected for classification errors.
- Brightness matching reduces differences between satellite passes but may not remove them. Compare the composite and the map before trusting a straight-edged pattern.
- Two single-year maps do not measure change. Differences between years include classification noise.

## Data availability

The land-cover maps, accuracy tables and code are published here. The reference samples show the exact locations of farmers' fields, so they are **available on request**. See the [data notes](data/README.md) for how to ask, where the data came from and its limits.

![Number of training samples in each 10 km cell of the study area](docs/images/samples.png)

## Development

```bash
ruff check . && ruff format --check . && pytest
```

## Citation and license

To cite the software or the maps:

> Madibi, P. M. (2026). *shade-cocoa-mapper: mapping shade-grown cocoa with Sentinel-2, applied in Ituri, DRC* (Version 1.0.0) [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.25305996

That DOI is for version 1.0.0. To link to the project in general, use https://doi.org/10.5281/zenodo.25305995, which always leads to the newest version.

If you use the reference data or build on the approach, please also cite the 2022 paper under [Background](#background). The code is under the [MIT license](LICENSE); see the [data notes](data/README.md) for the reference samples.

## Authorship and use of AI tools

This began as a final project for the GEOG313 course. The research question, study design, land-cover classes, non-cocoa reference samples and validation approach are the author's work. The cocoa reference data are those of the 2022 study, as described in the [data notes](data/README.md).

AI tools helped with the code. ChatGPT and Perplexity assisted with parts of the original version. Claude rewrote the code for the current version, and proposed the brightness matching, the extra bands and the block-based accuracy test. The author ran the workflow and is responsible for the results.

**Author:** Pacifique Mubamba Madibi (published as P. Madibi Mubamba in the 2022 paper)
