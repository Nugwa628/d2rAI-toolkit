"""HD-only walk cadence for author exports."""
import math
import warnings


def positive(value):
    if value is None:
        raise ValueError("missing duration or speed")
    n = float(value)
    if not math.isfinite(n) or n <= 0:
        raise ValueError("expected a positive finite duration or speed")
    return n


def run_speed(value, velocity):
    """Blank and nonpositive Run entries mean the monster has no separate run speed."""
    speed = float(value or 0)
    return velocity if speed <= 0 else positive(speed)


def with_duration(monster):
    """Apply the HD override without editing the shared classic specification."""
    if "hd_walk" not in monster:
        return monster
    modes = dict(monster["modes"])
    if "WL" not in modes:
        raise ValueError("hd_walk needs a WL mode")
    modes["WL"] = dict(modes["WL"], hd_length=positive(monster["hd_walk"]["duration"]))
    return dict(monster, modes=modes)


def configure_walk(unit, config, classic, *, check=False):
    """Match period = clip seconds * baseMoveSpeed / movement speed."""
    duration = positive(config["duration"])
    velocity = positive(config.get("velocity", config.get("Velocity")))
    run = run_speed(config.get("run", config.get("Run")), velocity)
    override = config.get("base_move_speed")
    target = config.get("target_period", config.get("period"))
    if target is None and override is None:
        raise ValueError("hd_walk needs target_period or base_move_speed")
    period = positive(target) if target is not None else positive(override) * duration / velocity
    if override is not None and not math.isclose(positive(override), velocity * period / duration):
        raise ValueError("base_move_speed disagrees with target_period")
    found = False
    for entity in unit["entities"]:
        for component in entity["components"]:
            if component["type"] != "MoveAnimationSelectComponent":
                continue
            for option in component["animationOptions"]:
                if option["animationName"].lower() not in ("walk", "walk2"):
                    continue
                walking = option.get("validForWalk", True)
                if not walking and not option.get("validForRun"):
                    continue
                found |= walking
                speed = velocity if walking else run
                base = positive(speed * period / duration)
                old = positive(option["baseMoveSpeed"])
                if check:
                    if not math.isclose(old, base):
                        raise ValueError("incorrect HD walk baseMoveSpeed")
                    continue
                if classic * old / speed < period / 2:
                    warnings.warn("classic WL at donor baseMoveSpeed exceeds twice the target cadence")
                option["baseMoveSpeed"] = base
    if not found:
        raise ValueError("missing walk option in MoveAnimationSelectComponent")
    return {"duration": duration, "period": period, "shared_run_period": period * velocity / run}
