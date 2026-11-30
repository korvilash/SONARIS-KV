#!/bin/sh
set -eu

root_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root_dir"

mkdir -p releases
output="releases/Sonaris-KV-unsigned.wgt"
rm -f "$output"
zip -X -r "$output" config.xml index.html styles.css js
printf 'Created unsigned Tizen package: %s\n' "$output"
