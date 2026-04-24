"""Joint-space keyframe generators for trick motions.

Each trick returns a list of ``(target_pose, duration_s)`` tuples. Callers
feed each tuple to ``ArmClient.move(target, duration_s)`` in order; arm_bus
interpolates between the robot's current pose and each target.

Safety rules followed by every trick:
  - start by opening the gripper to ``GRIPPER_OPEN`` (avoids dropping a
    held object mid-motion -- the release happens cleanly at trick start)
  - every keyframe stays within ``MAX_DELTA`` of ``HOME_POSE`` on every joint
  - the final keyframe is ``HOME_POSE`` (gripper closed to home width)

Anchor poses are extracted from
``~/work/hannover-messe-demo/datasets/demo5-clean/data/chunk-000/episode_000000.parquet``:
  - HOME_POSE        -> last frame (index 554) of the recording
  - PRE_GRAB_POSE    -> frame 199 (hovering above source bin, gripper open)
  - GRAB_BOTTOM_POSE -> frame 214 (bottom of bin, gripper closed on payload)

SO-101 joint conventions (inferred from the recording):
  - shoulder_lift : more positive = arm rotated forward/down from stowed
  - elbow_flex    : more positive = elbow more curled
  - shoulder_pan  : negative = rotated toward the source bin (left)
  - wrist_flex    : small range; positive tilts the gripper down
  - wrist_roll    : rolls the gripper around its long axis
  - gripper       : ~0 closed, ~31 open
"""

HOME_POSE: dict[str, float] = {
    "shoulder_pan.pos": 3.4241244792938232,
    "shoulder_lift.pos": -100.0,
    "elbow_flex.pos": 93.63925170898438,
    "wrist_flex.pos": 72.92964935302734,
    "wrist_roll.pos": -3.9091389179229736,
    "gripper.pos": 0.4166666567325592,
}

PRE_GRAB_POSE: dict[str, float] = {
    "shoulder_pan.pos": -58.21011734008789,
    "shoulder_lift.pos": -8.281314849853516,
    "elbow_flex.pos": 41.39027786254883,
    "wrist_flex.pos": 55.65449523925781,
    "wrist_roll.pos": -31.748546600341797,
    "gripper.pos": 31.41666603088379,
}

GRAB_BOTTOM_POSE: dict[str, float] = {
    "shoulder_pan.pos": -57.976654052734375,
    "shoulder_lift.pos": -14.440282821655273,
    "elbow_flex.pos": 40.027259826660156,
    "wrist_flex.pos": 59.83971405029297,
    "wrist_roll.pos": -31.484416961669922,
    "gripper.pos": 6.166666507720947,
}

GRIPPER_OPEN: float = PRE_GRAB_POSE["gripper.pos"]
GRIPPER_CLOSED: float = GRAB_BOTTOM_POSE["gripper.pos"]

MOTOR_NAMES = ["shoulder_pan", "shoulder_lift", "elbow_flex",
               "wrist_flex", "wrist_roll", "gripper"]
POS_KEYS = [f"{n}.pos" for n in MOTOR_NAMES]

MAX_DELTA = 120.0


def _clamp(pose: dict[str, float]) -> dict[str, float]:
    out = dict(pose)
    for key in POS_KEYS:
        lo = HOME_POSE[key] - MAX_DELTA
        hi = HOME_POSE[key] + MAX_DELTA
        out[key] = max(lo, min(hi, out[key]))
    return out


def _offset(base: dict[str, float], **deltas: float) -> dict[str, float]:
    pose = dict(base)
    for name, dv in deltas.items():
        pose[f"{name}.pos"] = pose[f"{name}.pos"] + dv
    return _clamp(pose)


def _home_open() -> dict[str, float]:
    """Home pose with the gripper opened -- every trick's first keyframe."""
    pose = dict(HOME_POSE)
    pose["gripper.pos"] = GRIPPER_OPEN
    return pose


def _home_return() -> dict[str, float]:
    return dict(HOME_POSE)


def wave() -> list[tuple[dict[str, float], float]]:
    base = _home_open()
    up = _offset(base, shoulder_lift=35, elbow_flex=-25)
    return [
        (base, 0.5),
        (up, 1.0),
        (_offset(up, wrist_roll=30), 0.35),
        (_offset(up, wrist_roll=-30), 0.35),
        (_offset(up, wrist_roll=30), 0.35),
        (_offset(up, wrist_roll=-30), 0.35),
        (up, 0.35),
        (_home_return(), 1.2),
    ]


def salute() -> list[tuple[dict[str, float], float]]:
    base = _home_open()
    lifted = _offset(base, shoulder_lift=30)
    saluting = _offset(lifted, elbow_flex=-30, wrist_flex=-25)
    return [
        (base, 0.5),
        (lifted, 0.8),
        (saluting, 0.8),
        (saluting, 1.0),
        (lifted, 0.7),
        (_home_return(), 1.2),
    ]


def bow() -> list[tuple[dict[str, float], float]]:
    base = _home_open()
    tipped_forward = _offset(base, shoulder_lift=25, wrist_flex=-15)
    return [
        (base, 0.5),
        (tipped_forward, 1.2),
        (tipped_forward, 1.0),
        (_home_return(), 1.2),
    ]


def nod() -> list[tuple[dict[str, float], float]]:
    base = _home_open()
    presenting = _offset(base, shoulder_lift=20)
    down = _offset(presenting, wrist_flex=20)
    up = _offset(presenting, wrist_flex=-20)
    return [
        (base, 0.5),
        (presenting, 0.6),
        (down, 0.4),
        (up, 0.4),
        (down, 0.4),
        (up, 0.4),
        (presenting, 0.4),
        (_home_return(), 1.0),
    ]


def point() -> list[tuple[dict[str, float], float]]:
    base = _home_open()
    pointing = _offset(base, shoulder_pan=-35, shoulder_lift=30, elbow_flex=-35, wrist_flex=-10)
    return [
        (base, 0.5),
        (pointing, 1.2),
        (pointing, 1.0),
        (_home_return(), 1.4),
    ]


def shake_hands() -> list[tuple[dict[str, float], float]]:
    base = _home_open()
    extended = _offset(base, shoulder_lift=35, elbow_flex=-30)
    shake_up = _offset(extended, shoulder_lift=45)
    shake_down = _offset(extended, shoulder_lift=25)
    return [
        (base, 0.5),
        (extended, 1.0),
        (shake_up, 0.3),
        (shake_down, 0.3),
        (shake_up, 0.3),
        (shake_down, 0.3),
        (extended, 0.4),
        (_home_return(), 1.2),
    ]


def stretch() -> list[tuple[dict[str, float], float]]:
    base = _home_open()
    high_reach = _offset(base, shoulder_lift=40, elbow_flex=-40, wrist_flex=-25)
    side_reach = _offset(high_reach, shoulder_pan=-30)
    other_side = _offset(high_reach, shoulder_pan=30)
    return [
        (base, 0.5),
        (high_reach, 1.2),
        (side_reach, 1.0),
        (other_side, 1.2),
        (high_reach, 0.8),
        (_home_return(), 1.4),
    ]


def curl_up() -> list[tuple[dict[str, float], float]]:
    base = _home_open()
    curled = _offset(base, shoulder_lift=-10, elbow_flex=35, wrist_flex=25)
    return [
        (base, 0.5),
        (curled, 1.2),
        (curled, 1.2),
        (_home_return(), 1.4),
    ]


def show_off_flex() -> list[tuple[dict[str, float], float]]:
    base = _home_open()
    flex = _offset(base, shoulder_lift=30, elbow_flex=40, wrist_flex=-15)
    pump_in = _offset(flex, elbow_flex=5, wrist_roll=20)
    pump_out = _offset(flex, elbow_flex=-5, wrist_roll=-20)
    return [
        (base, 0.5),
        (flex, 1.0),
        (pump_in, 0.4),
        (pump_out, 0.4),
        (pump_in, 0.4),
        (pump_out, 0.4),
        (flex, 0.4),
        (_home_return(), 1.2),
    ]


TRICKS: dict[str, callable] = {
    "wave": wave,
    "salute": salute,
    "bow": bow,
    "nod": nod,
    "point": point,
    "shake_hands": shake_hands,
    "stretch": stretch,
    "curl_up": curl_up,
    "show_off_flex": show_off_flex,
}
