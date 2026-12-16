#!/bin/sh
# Download the pinned public reference data used to derive station coordinates, verify
# SHA-256 against committed manifests, then build data/processed/atp-match-full.csv from the
# private assessment CSV. Existing verified files are not downloaded again.
#
#   ATP run 2026-12-05-13-32-33, 43 spiders (CC0)  ~119 MB
#   Census cb_2024_us_state_500k + 2024 place gazetteer (public domain)  ~4.4 MB
set -eu

RUN=2026-12-05-13-32-33
ATP_BASE="https://alltheplaces-data.openaddresses.io/runs/$RUN/output"
ATP_DIR="data/processed/atp/$RUN"
CENSUS_DIR="data/processed/census"
MANIFESTS="scripts/manifests"
CSV="${1:-data/input/fuel-prices-for-be-assessment.csv}"
PYTHON="${PYTHON:-python}"

[ -f "$CSV" ] || { echo "Missing private assessment CSV: $CSV" >&2; exit 1; }
mkdir -p "$ATP_DIR" "$CENSUS_DIR/states"

for f in $(awk '{print $2}' "$MANIFESTS/atp-$RUN.sha256"); do
  [ -f "$ATP_DIR/$f" ] || curl -fsSL --max-time 120 -o "$ATP_DIR/$f" "$ATP_BASE/$f"
done
(cd "$ATP_DIR" && sha256sum -c --quiet "$OLDPWD/$MANIFESTS/atp-$RUN.sha256")

[ -f "$CENSUS_DIR/cb_2024_us_state_500k.zip" ] || curl -fsSL --max-time 120 \
  -o "$CENSUS_DIR/cb_2024_us_state_500k.zip" \
  https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_500k.zip
[ -f "$CENSUS_DIR/2024_Gaz_place_national.zip" ] || curl -fsSL --max-time 120 \
  -o "$CENSUS_DIR/2024_Gaz_place_national.zip" \
  https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_place_national.zip
(cd "$CENSUS_DIR" && sha256sum -c --quiet "$OLDPWD/$MANIFESTS/census-2024.sha256")
"$PYTHON" -c "import zipfile; zipfile.ZipFile('$CENSUS_DIR/cb_2024_us_state_500k.zip').extractall('$CENSUS_DIR/states'); zipfile.ZipFile('$CENSUS_DIR/2024_Gaz_place_national.zip').extractall('$CENSUS_DIR')"

"$PYTHON" scripts/phase0_enrichment.py --input "$CSV" --atp-dir "$ATP_DIR" \
  --census-dir "$CENSUS_DIR" --output data/processed/atp-match-full.csv
