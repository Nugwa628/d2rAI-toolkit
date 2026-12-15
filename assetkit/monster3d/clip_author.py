"""Humanoid clip builders returning clips.clip_keys triples for clips_bl.key_pose.

Bone maps go from anatomical role to rig name. Angles are in degrees about
armature rest axes. Frame counts are durations, with both endpoints sampled.
"""
import math

import numpy as np

from . import clips


def _hermite(ts, ys, u, periodic):
    t, y, x = (np.asarray(a, dtype=float) for a in (ts, ys, u))
    if (t.ndim != 1 or len(t) < 2 or y.shape[:1] != t.shape or not np.all(np.diff(t) > 0)
            or not all(np.isfinite(a).all() for a in (t, y, x))):
        raise ValueError("expected finite samples at matching, strictly increasing times")
    tail = (1,) * (y.ndim - 1)
    h = np.diff(t).reshape((-1,) + tail)
    slopes = np.diff(y, axis=0) / h
    tangent = np.zeros_like(y)
    if periodic:
        if not np.array_equal(y[0], y[-1]):
            raise ValueError("periodic track needs a repeated endpoint")
        x = t[0] + (x - t[0]) % (t[-1] - t[0])
        prev = np.roll(h, 1, axis=0)
        tangent[:-1] = (h * np.roll(slopes, 1, axis=0) + prev * slopes) / (h + prev)
        tangent[-1] = tangent[0]
    else:
        x = np.clip(x, t[0], t[-1])
        # PCHIP weighted harmonic mean. Stop at extrema, plateaus and endpoints.
        a, b = slopes[:-1], slopes[1:]
        w1, w2 = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
        np.divide((w1 + w2) * a * b, w1 * b + w2 * a, out=tangent[1:-1], where=a * b > 0)
    i = np.clip(np.searchsorted(t, x, side="right") - 1, 0, len(t) - 2)
    s = (x - t[i]).reshape(x.shape + tail) / h[i]
    return ((1 - s)**2 * ((1 + 2*s) * y[i] + s * h[i] * tangent[i])
            + s**2 * ((3 - 2*s) * y[i+1] - (1 - s) * h[i] * tangent[i+1]))


def eval_periodic_hermite(ts, ys, u):
    """C1 periodic Catmull-Rom, including the closing knot. u can be an array."""
    return _hermite(ts, ys, u, True)


def eval_nonuniform_hermite(ts, ys, u):
    """Componentwise monotone C1 Hermite with constant holds outside the keys."""
    return _hermite(ts, ys, u, False)


def solve_two_bone_leg_ik(forward, down, thigh_length, calf_length):
    """Return thigh pitch, positive knee flexion and leveling ankle pitch (degrees).
    In the sagittal plane a link at pitch a points along (-sin a, cos a)
    in (forward, down). Refuse infeasible contacts instead of moving the foot.
    """
    a, b = thigh_length, calf_length
    d = math.hypot(forward, down)
    if min(a, b, d) <= 0 or not abs(a-b) - 1e-12 <= d <= a+b + 1e-12:
        raise ValueError("unreachable leg target; check hip height, stride and segment lengths")
    knee = math.acos(np.clip((d*d - a*a - b*b) / (2*a*b), -1, 1))
    hip = math.atan2(-forward, down) - math.atan2(b * math.sin(knee), a + b * math.cos(knee))
    return tuple(map(math.degrees, (hip, knee, -hip - knee)))


def _pelvis(bones):
    return bones.get("pelvis") or bones["cog"]


def build_symmetric_walk_cycle(bone_map, frame_count=48, *, thigh_length=.5, calf_length=.5,
                               stride_length=.65, lift_height=.12, stance=.6, bob=.025,
                               hip_height=None, hip_yaw=7, chest_yaw=10, arm_swing=16, knee_axis="x"):
    """Straight, vertical bind legs, Z up, -Y forward for X hinges (+X for Y).
    Map pelvis or cog and thigh_L/calf_L/foot_L and corresponding _R roles.
    Optional spine, chest and arm_L/arm_R. Distances use rig units. Stance
    covers [0, stance] per leg, sliding back at constant in-place travel speed
    stride_length per cycle. Hip height is measured above the ankle plane.
    """
    if (frame_count < 4 or not .5 <= stance < 1 or knee_axis not in ("x", "y")
            or min(stride_length, lift_height, bob) < 0):
        raise ValueError("invalid walk parameters")
    length = thigh_length + calf_length
    if hip_height is None:
        hip_height = .94 * length
    pelvis = _pelvis(bone_map)
    trunk = [bone_map[k] for k in ("spine", "chest") if k in bone_map]
    phases = np.arange(frame_count + 1) / frame_count
    wave = eval_periodic_hermite([0, .25, .5, .75, 1], [1, 0, -1, 0, 1], phases)
    keys = []
    for t, turn in zip(phases, wave):
        height = hip_height - bob * math.sin(4 * math.pi * (t % 1))
        yaw = hip_yaw * turn
        pose = {pelvis: {"rot": [("z", yaw)]}}
        pose.setdefault(bone_map.get("cog", pelvis), {"rot": []})["loc"] = (0, 0, height - length)
        for name in trunk:
            pose[name] = {"rot": [("z", -(hip_yaw + chest_yaw) * turn / len(trunk))]}
        for side, offset in (("_L", 0), ("_R", .5)):
            phase = (t + offset) % 1
            swing = max(0., (phase - stance) / (1 - stance))
            # A smoothstep advances one stride in swing, matching stance velocity at both ends.
            forward = stride_length * (stance / 2 - phase + swing**2 * (3 - 2*swing))
            lift = lift_height * math.sin(math.pi * swing)**2
            hip, knee, ankle = solve_two_bone_leg_ik(forward, height - lift, thigh_length, calf_length)
            # Cancel inherited yaw after pitching so each leg tracks its own sagittal plane.
            pose[bone_map["thigh" + side]] = {"rot": [(knee_axis, hip), ("z", -yaw)]}
            pose[bone_map["calf" + side]] = {"rot": [(knee_axis, knee)]}
            pose[bone_map["foot" + side]] = {"rot": [(knee_axis, ankle)]}
            if "arm" + side in bone_map:
                pose[bone_map["arm" + side]] = {"rot": [(knee_axis, arm_swing * math.cos(2*math.pi*phase))]}
        keys.append((float(t), pose, False))
    return keys


def build_kinetic_melee_swing(bone_map, frame_count, hit_frame, *, ready_pose=None,
                              windup_deg=-85, strike_deg=65, follow_deg=85,
                              half_width=None, joint_delay=None, follow_frame=None,
                              samples_per_frame=4, axis="z"):
    """A planar swing around a common rest axis, sampled in the game frame clock.

    Map pelvis (or cog), torso, shoulder, elbow, wrist. ready_pose is a clips
    pose keyed by actual bone names. Angles are total excursions from ready
    at full load, end of the fast stroke and end of follow-through respectively.
    half_width and joint_delay are in frames. The velocity being synchronized is
    the sum of chain angular velocities (blade heading), independent of blade length.
    """
    if (not 0 < hit_frame < frame_count or samples_per_frame < 1 or axis not in ("x", "y", "z")
            or not all(float(n).is_integer() for n in (frame_count, hit_frame, samples_per_frame))):
        raise ValueError("expected an interior hit frame, positive sample rate and x/y/z axis")
    space = min(hit_frame, frame_count - hit_frame)
    width = .3 * space if half_width is None else half_width
    delay = .15 * width if joint_delay is None else joint_delay
    follow = hit_frame + .55 * (frame_count - hit_frame) if follow_frame is None else follow_frame
    if not (0 < delay <= .2 * width and 0 < hit_frame - width - 2*delay
            and hit_frame + width + 2*delay < follow < frame_count):
        raise ValueError("swing timing leaves no room for load, overlapping stroke or recovery")

    chain = [_pelvis(bone_map)] + [bone_map[k] for k in ("torso", "shoulder", "elbow", "wrist")]
    if len(set(chain)) != len(chain):
        raise ValueError("the swing requires five distinct joints")
    times = np.arange(frame_count * samples_per_frame + 1) / samples_per_frame
    angles = {}
    # Each stroke is a Hermite smoothstep with parabolic velocity. Mirror
    # weights and offsets about impact so the combined parabola peaks at e1.
    for i, (bone, weight) in enumerate(zip(chain, (.15, .2, .3, .2, .15))):
        center = hit_frame + (i - 2) * delay
        start, end = center - width, center + width
        # Separate eased segments give zero velocity at each handoff even
        # when the follow-through keeps turning in the same direction.
        knots = (0, start, end, follow, frame_count)
        turns = np.diff([0, windup_deg, strike_deg, follow_deg, 0])
        angles[bone] = weight * sum(eval_nonuniform_hermite([a, b], [0, turn], times)
                                    for a, b, turn in zip(knots, knots[1:], turns))

    # An extreme follow-through or short recovery can outrun the strike.
    # Check the actual authoring samples before emitting a mistimed action.
    speed = np.abs(np.gradient(sum(angles.values())))
    impact = int(hit_frame * samples_per_frame)
    if speed[impact] <= np.max(np.delete(speed, impact)):
        raise ValueError("blade speed must peak at hit_frame; shorten the stroke or soften the recovery")

    ready = ready_pose or {}
    keys = []
    for i, t in enumerate(times):
        pose = clips.merge(ready)
        if 0 < t < frame_count:
            for bone, track in angles.items():
                pose.setdefault(bone, {"rot": []})["rot"].append((axis, float(track[i])))
        keys.append((float(t / frame_count), pose, False))
    return keys
