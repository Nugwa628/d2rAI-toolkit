# Lists mesh islands by size and removes those under N faces.
# General; `fidelity islands` is the tool.
"""island scan of the joined master 'body' (per material set); prints islands by size. argv: [delete_below_faces]"""
import bpy, bmesh, sys, numpy as np
a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
thr = int(a[0]) if a else 0
o = bpy.data.objects["body"]; mats = [m.name for m in o.data.materials]
bm = bmesh.new(); bm.from_mesh(o.data); bm.faces.ensure_lookup_table()
seen = set(); isl = []
for f in bm.faces:
    if f.index in seen: continue
    st = [f]; seen.add(f.index); fs = []
    while st:
        x = st.pop(); fs.append(x)
        for e in x.edges:
            for y in e.link_faces:
                if y.index not in seen: seen.add(y.index); st.append(y)
    P = np.array([v.co[:] for x in fs for v in x.verts])
    isl.append((len(fs), mats[fs[0].material_index], P.mean(0), float(np.linalg.norm(P.max(0) - P.min(0))), fs))
isl.sort(key=lambda x: -x[0])
print("ISL total islands", len(isl), "faces", len(bm.faces))
for n, m, c, diag, _ in isl[:6]: print("ISL big", n, m, np.round(c, 2).tolist(), "diag %.2f" % diag)
small = [x for x in isl if x[0] < thr]
print("ISL below %d faces: %d islands, %d faces" % (thr, len(small), sum(x[0] for x in small)))
from collections import Counter
print("ISL small by set", Counter(x[1] for x in small))
for n, m, c, diag, _ in sorted(small, key=lambda x: -x[3])[:15]: print("ISL small", n, m, np.round(c, 2).tolist(), "diag %.2f" % diag)
if thr and len(a) > 1:
    bmesh.ops.delete(bm, geom=[f for x in small for f in x[4]], context="FACES"); bm.to_mesh(o.data)
    bpy.ops.wm.save_as_mainfile(filepath=a[1]); print("ISL saved", a[1], len(o.data.polygons))
from collections import Counter
gn = {g.index: g.name for g in o.vertex_groups}
for n, m, c, diag, fs in isl[3:8]:
    vs = {v.index for x in fs for v in x.verts}
    print("ISLW", n, np.round(c, 2).tolist(), Counter(gn[max(o.data.vertices[i].groups, key=lambda g: g.weight).group] for i in vs if o.data.vertices[i].groups).most_common(4))
