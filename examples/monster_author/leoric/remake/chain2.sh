#!/bin/sh
# Runs stage 2: build2, islands, preview export.
# Leoric run order.
# Stage 2: the new mesh into the approved rig (master.remake.blend), loose islands removed, then a preview export.
# Needs LEORIC_WORK (run folder with master.polish.blend, remake/stage1.blend, remake/sword2/sword_baked.blend,
# remake/final/), TK (toolkit checkout) and BLENDER.
set -e
H=$(cd "$(dirname "$0")" && pwd); B="${BLENDER:-blender}"; W="${LEORIC_WORK:?}"; R="$W/remake"
"$B" -b "$W/master.polish.blend" -P "$H/build2_bl.py" -- "$R/stage1.blend" "$R/sword2/sword_baked.blend" "$W/master.remake.blend" "$R/final" 2>&1 | grep -E "MASTER|REPOSED"
"$B" -b "$W/master.remake.blend" -P "$H/islands_bl.py" -- 200 "$W/master.remake.blend" 2>&1 | grep -E "ISL (total|below|saved)"
cd "${TK:?}"; export ASSETKIT_CONFIG="$W/assetkit.toml" PYTHONPATH="$TK"
rm -rf "$R/export" "$R/stage"
"$B" -b "$W/master.remake.blend" -noaudio --python-exit-code 1 --python assetkit/monster3d/blender/author_bl.py -- export "$R/export" 2>&1 | grep -E "^lod"
py -3 -m assetkit.monster3d author hd "$R/export" "$R/stage" --monster "$W/monster.json" 2>&1 | tail -1
