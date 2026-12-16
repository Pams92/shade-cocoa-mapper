# Data

| File | Content | In this repository |
|---|---|---|
| `aoi.geojson` | Study area, about 142 × 141 km | Yes |
| `training_cocoa.geojson` | 545 cocoa points (280 for 2018, 265 for 2019), with `class` and `year` | On request |
| `training_other.geojson` | 898 polygons with `class`: water 231, primary forest 188, savanna 169, urban 157, secondary forest 111, agriculture 42 | On request |
| `validation_cocoa.geojson` | 37 cocoa field boundaries, with `id` and `class` | On request |

## Requesting the reference data

The reference data give the exact locations of farmers' fields, so they are shared on request and not published here. To ask for them, [open an issue](https://github.com/Pams92/shade-cocoa-mapper/issues) that says who you are and what you plan to do. Please do not post any field locations in the issue.

Save the files you receive in this folder, then run `cocoa-mapper run`. Git ignores them, so they will not be published by accident.

To try the workflow without them, run `cocoa-mapper demo`.

## Where the data came from

- **Cocoa training points:** existing field records from an agroforestry project that ran in the study area from 2009 to 2015. They were not collected by the author.
- **Cocoa validation fields:** boundaries mapped with GPS during a field campaign in May 2018, about 56 ha in total.
- **Other land-cover polygons:** collected by the author, Pacifique Mubamba Madibi.

The two cocoa datasets are described in:

> Kibambe Lubamba, J.-P., & Madibi Mubamba, P. (2022). Détection automatique et cartographie des champs de cacaoyers sous-ombrage en zone forestière tropicale à l'aide d'images Landsat dans la Province de l'Ituri en République Démocratique du Congo. *Revue Africaine d'Environnement et d'Agriculture*, 5(1), 2–12. [AJOL](https://www.ajol.info/index.php/rafea/article/view/240235)

The `year` column is the year of the satellite image a point is used with. It is not the year the field was planted or visited.

## Known limits

- The cocoa training records end in 2015, so a field may have changed by the time of the 2018 and 2019 images.
- Cocoa samples are clustered in a few areas, so they do not represent the whole study area.
- The validation polygons contain cocoa only. They can show how much cocoa is missed, but not how often other land is mapped as cocoa.
- Non-cocoa samples have no year. The same polygons are used for 2018 and 2019.

## Using your own data

Prepare files with the same columns, as GeoJSON in WGS 84 (EPSG:4326), then change the paths in `config.yaml`. To measure precision on independent data, add non-cocoa polygons and set `data.validation_other`.

Sentinel-2 imagery is provided by the EU Copernicus programme under its own terms.
