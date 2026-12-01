#!/bin/sh
set -eu

root_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if ! command -v tizen >/dev/null 2>&1; then
  echo "Tizen CLI not found. Install Samsung Tizen Studio and add its CLI to PATH." >&2
  exit 1
fi

if [ -z "${TIZEN_SECURITY_PROFILE:-}" ]; then
  echo "Set TIZEN_SECURITY_PROFILE to the signing profile created in Tizen Studio." >&2
  exit 1
fi

work_dir=$(mktemp -d)
trap 'rm -rf "$work_dir"' EXIT HUP INT TERM
node "$root_dir/scripts/sync-login-gallery.js"
cp "$root_dir/config.xml" "$root_dir/index.html" "$root_dir/styles.css" "$work_dir/"
cp -R "$root_dir/js" "$work_dir/"
if [ -d "$root_dir/assets" ]; then
  cp -R "$root_dir/assets" "$work_dir/"
fi

tizen package -t wgt -s "$TIZEN_SECURITY_PROFILE" -- "$work_dir"

package=$(find "$work_dir" -maxdepth 1 -type f -name '*.wgt' -print -quit)
if [ -z "$package" ]; then
  echo "Tizen CLI completed but did not produce a WGT package." >&2
  exit 1
fi

mkdir -p "$root_dir/releases"
cp "$package" "$root_dir/releases/Sonaris-KV.wgt"
printf 'Created signed Tizen package: %s\n' "$root_dir/releases/Sonaris-KV.wgt"
