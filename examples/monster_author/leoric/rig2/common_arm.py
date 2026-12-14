# Arm alignment helpers (align, EXT) for polish2_bl.py.
# Leoric only (its sword-arm design); no toolkit successor.
# shared by fist2_bl.py / hang2_bl.py / heavy2_bl.py: Leoric's sword-arm design
import math
from mathutils import Vector, Matrix, Quaternion
EXT = 0.7                                                     # modelled forearm/hand extension past the wrist bone
ARM_U = Vector((-0.10, 0.45, -0.89)).normalized()             # hang: down, ~30 deg back, ~5 deg out
ARM_F = Vector((-0.08, 0.52, -0.85)).normalized()
def trail_dir(th_deg=-50.0):                                  # blade arc: -50 = 40 deg below horizontal, behind
    th = math.radians(th_deg)
    return (Vector((0, 0, -1)) * math.cos(th) + Vector((0, -1, 0)) * math.sin(th) + Vector((-0.12, 0, 0))).normalized()
OUT = Vector((-1, 0, 0))
def frame(a, b):
    x = a.normalized(); z = x.cross(b).normalized(); y = z.cross(x)
    return Matrix((x, y, z)).transposed()
def align(a_cur, b_cur, a_tgt, b_tgt):                        # rotation taking (a_cur, b_cur) onto (a_tgt, b_tgt)
    return (frame(a_tgt, b_tgt) @ frame(a_cur, b_cur).transposed()).to_quaternion()
def hand_axis_for(blade, fore, theta0):                       # hand axis at angle theta0 from the blade, toward the forearm
    n = blade.cross(fore)
    if n.length < 1e-6: n = blade.orthogonal()
    return (Quaternion(n.normalized(), theta0) @ blade).normalized()
