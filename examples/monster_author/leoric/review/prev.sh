#!/bin/sh
# Export a blend to HD and run frames.py on the given clips.
# Leoric only (its run folder layout, frames.py); general form becomes `review clips` (#564).
# prev.sh <blend> <tag> <clip:frames>... : export HD from the blend, render 3 facings at gameplay frames, make GIF + sheet
set -e
export ASSETKIT_CONFIG=${LEORIC_WORK:?}/assetkit.toml
B=$1; TAG=$2; shift 2
H=$(cd "$(dirname "$0")" && pwd); export TK="$(cd "${TK:-../d2rAI-toolkit}" && pwd)"
case "$TAG" in ""|*/*|.|..) echo "bad tag" >&2; exit 1;; esac
P="$LEORIC_WORK/rig2/prev/$TAG"
rm -rf -- "$P"; mkdir -p "$P"
cd "$TK"
"${BLENDER:-blender}" -b "$B" -noaudio --python-exit-code 1 --python assetkit/monster3d/blender/author_bl.py -- export "$P/export" > "$P/export.log" 2>&1
python -m assetkit.monster3d author hd --monster "$LEORIC_WORK/monster.json" "$P/export" "$P/stage" > "$P/hd.log" 2>&1
python "$H/frames.py" "$P" "$@"
