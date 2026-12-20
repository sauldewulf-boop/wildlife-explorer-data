set -euo pipefail
python3 -m venv "$RUNNER_TEMP/venv"
py="$RUNNER_TEMP/venv/bin/python"
echo "$RUNNER_TEMP/venv/bin" >> "$GITHUB_PATH"
if [ "$CHANNEL" = monthly ]; then
  "$py" -m pip install -q flask requests pycountry numpy pillow openpyxl shapely pyproj pyshp rasterio
  if [ "$1" = acquire ] && [ "$SAOLA_TEST" = 0 ]; then
    "$py" -m pip install -q torch torchvision --index-url https://download.pytorch.org/whl/cpu
  fi
fi
