#!/bin/sh
# Field measurements from a square in Gothenburg (Lindberg and others, 2008), for the test that compares our outdoor
# studies with them. They come from SOLWEIG's own repository and are not kept in this one.
set -eu
to="$(dirname "$0")/../services/api/tests/data/gothenburg"
from=https://raw.githubusercontent.com/UMEP-dev/solweig/v0.1.0b106/tests/validation/gustav_adolfs
mkdir -p "$to"
for file in DSM_GA.tif DEM_GA.tif CDSM_GA.tif LC_GA.tif measurements_ga.csv poi.geojson \
  MetFile_20051011.txt MetFile_20060726.txt MetFile_20060801.txt; do
  curl -fsSL --retry 3 -o "$to/$file" "$from/$file"
done
cd "$to"
{ sha256sum -c - 2>/dev/null || shasum -a 256 -c -; } <<'SUMS'
6468fea5af688e394d1f9097ad04a12b0f60d1bddd6024654b2458d02f72238d  DSM_GA.tif
24df0bb8e1513524cbd691544b73b0e63e41a15f7ac0ea095bddb1d4d70ef1e7  DEM_GA.tif
db8474882996c9de91aaff6b1c4bed85dc15e6c8c0aa7590ab4220c6fe6057cb  CDSM_GA.tif
0b8c5f77d2ff2debe3290ef97cd91a14fd42f573a6463ba3e8f4c50345ebfb57  LC_GA.tif
4949dd45e549ca943ea001eff829b67a92ce47281b5cfde731a646fa59866eb5  measurements_ga.csv
148b0db86edcec3270286a380e426f418c40d3bb7ecb9762ed860dbcf485d010  poi.geojson
4bed76e708b0402a57d470351c6bb3d7ba9a5dd15c7eac3fb2f949ac2cc9e98f  MetFile_20051011.txt
2a0a64f1c637820bbeaefecd7051403ad525d001a76e87a9d7d8fe98cf837859  MetFile_20060726.txt
3f3ff36ac3365f82d2b41bb1db98fb1995d0ceb0b1fcc1587621ce393c7c8900  MetFile_20060801.txt
SUMS
