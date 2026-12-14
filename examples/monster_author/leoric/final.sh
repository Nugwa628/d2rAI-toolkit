#!/bin/sh
# The final export of a finished master: HD unit, Legacy render and files, author check.
# General.
# The final export of a finished master: HD unit, Legacy render and files, and the HD vs Legacy check.
# Usage: sh final.sh <master.blend> <monster.json> <out dir>   (Windows, with the py launcher)
# Needs: TK (toolkit checkout at the pinned toolkit.version), BLENDER (4.5), ASSETKIT_CONFIG (an assetkit.toml whose
# [monster3d] d2r_data points at the donor's extracted game files).
set -e
M=$(cd "$(dirname "$1")" && pwd)/$(basename "$1"); J=$(cd "$(dirname "$2")" && pwd)/$(basename "$2"); F=$3; B=${BLENDER:-blender}
: "${TK:?toolkit checkout}" "${ASSETKIT_CONFIG:?assetkit.toml}" "${F:?out dir}"
export ASSETKIT_M3D_BLENDER=$B
mkdir -p "$F"; F=$(cd "$F" && pwd); cd "$TK"
"$B" -b "$M" -noaudio --python-exit-code 1 --python assetkit/monster3d/blender/author_bl.py -- export "$F/export" > "$F/export.log" 2>&1
py -3 -m assetkit.monster3d author hd --monster "$J" "$F/export" "$F/stage" > "$F/hd.log" 2>&1
"$B" -b "$M" -noaudio --python-exit-code 1 --python assetkit/monster3d/blender/author_bl.py -- render "$J" "$F/render" --ss 2 > "$F/render.log" 2>&1
py -3 -m assetkit.monster3d author legacy --monster "$J" "$F/render" "$F/data" > "$F/legacy.log" 2>&1
rc=0; py -3 -m assetkit.monster3d author check --monster "$J" "$F/stage" "$F/data" > "$F/check.log" 2>&1 || rc=$?
tail -2 "$F/check.log"
[ $rc -eq 0 ] || echo "CHECK FAILED ($rc)"
exit $rc
