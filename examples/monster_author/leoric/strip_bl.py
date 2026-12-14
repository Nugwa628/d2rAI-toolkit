# Saves the master compressed with maps packed and no HIGH bake source: the copy that goes into Git.
# General.
"""Blender: save the master compressed with its maps packed (and without a HIGH bake-source collection, if any):
the editable source that goes into the repo.  blender -b master.blend -noaudio --python strip_bl.py -- out.blend"""
import sys, bpy
out = sys.argv[sys.argv.index("--") + 1]
high = bpy.data.collections.get("HIGH")
if high:
    for o in list(high.objects):
        bpy.data.objects.remove(o)
    bpy.data.collections.remove(high)
bpy.ops.outliner.orphans_purge(do_recursive=True)
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=out, compress=True, copy=True)
print("STRIP", out)
