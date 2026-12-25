#!/bin/sh
# Download EnergyPlus, check it, and keep only what a simulation needs: infrastructure/energyplus.sh <folder>
set -eu
to=$1
release=https://github.com/NatLabRockies/EnergyPlus/releases/download/v26.2.0
name=EnergyPlus-26.2.0-4bd7a1f26f
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) build=Linux-Ubuntu24.04-x86_64 sum=b848da8236482a2171a67d7eab00c82162105b653ffab3ae3b6c2217c433a8a1 ;;
  Linux-aarch64) build=Linux-Ubuntu24.04-arm64 sum=55c56e47dfca6ca3a967c9442d2f1d934e4806bcec40a0e41c3d03d1ad67fae8 ;;
  Darwin-arm64) build=Darwin-macOS14.0-arm64 sum=e32766aa8e81c56ee3771d6eb25b31ffde1512c4b191749c3f4de5a38a4ba560 ;;
  *) echo "There is no EnergyPlus build here for $(uname -s) $(uname -m)." >&2; exit 1 ;;
esac
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl -fsSL --retry 3 -o "$work/all.tar.gz" "$release/$name-$build.tar.gz"
if command -v sha256sum >/dev/null; then echo "$sum  $work/all.tar.gz" | sha256sum -c -
else echo "$sum  $work/all.tar.gz" | shasum -a 256 -c -; fi
mkdir "$work/all"
tar -xzf "$work/all.tar.gz" -C "$work/all" --strip-components 1
rm "$work/all.tar.gz"
mkdir -p "$to"
to=$(cd "$to" && pwd)  # it may be relative, and we change folder below
cd "$work/all"
for file in energyplus energyplus-26.2.0 Energy+.schema.epJSON LICENSE.txt lib*.so* lib*.dylib; do
  if [ -e "$file" ]; then cp -P "$file" "$to/"; fi
done
