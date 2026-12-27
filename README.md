# Today Roman Observed

## [**See what Roman observed today: cgarling.github.io/today-roman-observed**](https://cgarling.github.io/today-roman-observed/)

A daily summary of the Nancy Grace Roman Space Telescope's Wide Field Instrument observations, from public MAST metadata: programs, targets, filters, footprints on the sky, and links to the L2 images.

- `update.py` saves each UTC day to `site/data/`. By default it rechecks the last 7 days, because some data arrive late.
- `site/` is the whole website: plain HTML and JavaScript, with no build step.
- `.github/workflows/update.yml` runs the update and publishes the site.

Run it locally (needs `pdftotext` from Poppler):

```bash
pip install -r requirements.txt
python update.py --start 2026-12-26 --end 2026-12-26
python -m http.server --directory site
python tests/test_update.py && node --test tests/test_geometry.mjs
```

Credits: [MAST](https://mast.stsci.edu/), DSS2 images from NASA's [SkyView](https://skyview.gsfc.nasa.gov/), and [roman-wfi-tools](https://github.com/RomanSpaceTelescope/roman-wfi-tools), whose MAST and footprint work this follows. `site/catalog.json` is adapted from [OpenNGC](https://github.com/mattiaverga/OpenNGC) and is licensed CC-BY-SA-4.0. Not an official NASA or STScI project.
