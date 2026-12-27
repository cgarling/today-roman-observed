# Today Roman Observed

## [**See what Roman observed today: cgarling.github.io/today-roman-observed**](https://cgarling.github.io/today-roman-observed/)

A daily summary of the Nancy Grace Roman Space Telescope's Wide Field Instrument observations, from public MAST metadata: programs, targets, filters, footprints on the sky, and links to the L2 images.

- `update.py` saves each UTC day to `site/data/`, which is kept on the separate `data` branch. By default it rechecks the last 7 days, and any day up to 30 days back that still lacks L2 files.
- `site/` is the whole website: plain HTML and JavaScript, with no build step.
- `.github/workflows/update.yml` runs the update and publishes the site.

Get the code without the data:

```bash
git clone --single-branch https://github.com/cgarling/today-roman-observed.git
```

Run it locally (needs `pdftotext` from Poppler):

```bash
pip install -r requirements.txt
python update.py --start 2026-12-26 --end 2026-12-26
python -m http.server --directory site
python tests/test_update.py && node --test tests/test_geometry.mjs
```

Credits: [MAST](https://mast.stsci.edu/), DSS2 images from NASA's [SkyView](https://skyview.gsfc.nasa.gov/), and [roman-wfi-tools](https://github.com/RomanSpaceTelescope/roman-wfi-tools), whose MAST and footprint work this follows. `site/catalog.json` is adapted from [OpenNGC](https://github.com/mattiaverga/OpenNGC) and is licensed CC-BY-SA-4.0. Nearby galaxies in it are from the [Local Volume Database](https://github.com/apace7/local_volume_database) v1.1.3 ([Pace 2025, The Open Journal of Astrophysics, 8, 142](https://doi.org/10.33232/001c.144859)). The Sky page uses [Aladin Lite](https://github.com/cds-astro/aladin-lite) (`site/aladin/`, unmodified, LGPL-3.0), DSS2 tiles from ESA or CDS, and the Gaia DR4 star map by Sandro Moreira and André Moitinho (ESA/Gaia/DPAC), kept in [today-roman-observed-gaia-tiles](https://github.com/cgarling/today-roman-observed-gaia-tiles). Not an official NASA or STScI project.
