"""SO-101 arm pick-and-place loop with MQTT fault reporting.

Runs a recorded pick-and-place episode on the SO-101 arm. On every cycle:
    1. Play the approach segment (home -> above bin, gripper open).
    2. Attempt the grab up to N times, offsetting pan/lift slightly between
       attempts. After each try, read the actual gripper position; if it stayed
       above --gripper-threshold, something is held and we continue. Otherwise
       synthesize an abort (open gripper, rise back to pre-grab pose) and try
       the next offset.
    3. On success, play transport + return (return is pre-slowed in the parquet).
    4. If every offset failed, publish a fault, then smoothly interpolate from
       the current pose to the home pose before waiting for a resume command --
       the arm never jumps straight back in a single frame.

The recording must expose three segment boundaries as frame indices:
    --approach-end  : one past the last frame of approach (pre-grab pose)
    --grab-end      : one past the last frame of grab (gripper check happens here)
    --transport-end : one past the last frame of transport

Defaults target demo5-clean (see build_demo5_clean.py), which splices out
the retry thrashing baked into demo5 and stretches the return segment 2x.
"""
import argparse
import os
import time
import json
import threading
import paho.mqtt.client as mqtt
import pandas as pd
from pathlib import Path
from lerobot.robots.so101_follower.so101_follower import SO101Follower
from lerobot.robots.so101_follower.config_so101_follower import SO101FollowerConfig

MOTOR_NAMES = [
    "shoulder_pan", "shoulder_lift", "elbow_flex",
    "wrist_flex", "wrist_roll", "gripper",
]
POS_KEYS = [f"{n}.pos" for n in MOTOR_NAMES]
GRIPPER_KEY = "gripper.pos"
PAN_KEY = "shoulder_pan.pos"
LIFT_KEY = "shoulder_lift.pos"
ELBOW_KEY = "elbow_flex.pos"
WRIST_KEY = "wrist_flex.pos"

# Offsets for retry attempts in degrees, applied to (pan, lift, elbow).
# Tuned for gummy bears in an 11cm-diameter bin centred under the gripper.
# At working distance, 1° pan ≈ 0.5cm lateral, so 4° stays well inside the
# bin walls.  Positive lift = push deeper into the bin.
DEFAULT_RETRY_OFFSETS = "0,5,0;10,7,0;-10,7,0;0,10,0"

# Gripper position the abort motion opens to between retry attempts. Wider
# than the recording's ~30 so the open-then-close cycle reads clearly.
ABORT_GRIPPER_OPEN = 42.0


def parse_offsets(s):
    out = []
    for triple in s.split(";"):
        triple = triple.strip()
        if not triple:
            continue
        parts = triple.split(",")
        if len(parts) == 2:
            dp, dl = parts
            de = "0"
        elif len(parts) == 3:
            dp, dl, de = parts
        else:
            raise ValueError(f"bad offset '{triple}' (expected 'pan,lift' or 'pan,lift,elbow')")
        out.append((float(dp), float(dl), float(de)))
    return out


# --- CLI + env config ---
parser = argparse.ArgumentParser(description="SO-101 arm pick-and-place loop with MQTT fault reporting")
parser.add_argument("--port", default=os.environ.get("ROBOT_PORT", "/dev/tty.usbmodem5B3E1199171"),
                    help="USB serial port for the SO-101")
parser.add_argument("--broker", default=os.environ.get("MQTT_BROKER", "broker.emqx.io"),
                    help="MQTT broker address")
parser.add_argument("--topic-prefix", default=os.environ.get("TOPIC_PREFIX", "emqx/hannover/demo"),
                    help="MQTT topic prefix")
parser.add_argument("--dataset", default=os.environ.get("DATASET_PATH", str(Path(__file__).parent / "datasets/demo5-clean")),
                    help="Path to the dataset directory. Defaults to the bundled demo5-clean in the repo.")
parser.add_argument("--episode", type=int, default=int(os.environ.get("EPISODE", "0")),
                    help="Episode number to replay")
parser.add_argument("--approach-end", type=int, default=200,
                    help="Frame index where the approach segment ends (first grab frame is here). Default matches demo5-clean.")
parser.add_argument("--grab-end", type=int, default=215,
                    help="Frame index where the grab segment ends. Gripper is polled right after this frame.")
parser.add_argument("--transport-end", type=int, default=325,
                    help="Frame index where the transport segment ends (= start of return).")
parser.add_argument("--retry-offsets", default=DEFAULT_RETRY_OFFSETS,
                    help='Semicolon-separated (pan_deg,lift_deg[,elbow_deg]) triples. '
                         'Example: "0,0,0;7,0,0;0,0,4;-7,0,0" (4 attempts: centre, right, farther, left).')
parser.add_argument("--gripper-threshold", type=float, default=float(os.environ.get("GRIPPER_EMPTY_THRESHOLD", "19.0")),
                    help="Gripper position above this after a grab = something held (success).")
parser.add_argument("--abort-seconds", type=float, default=1.0,
                    help="Duration of the open-and-rise abort between retries. Visible telegraph "
                         "to the audience that the pick failed and the arm is trying again.")
parser.add_argument("--grip-settle-seconds", type=float, default=0.5,
                    help="Wait this long after the gripper close before polling position.")
parser.add_argument("--descend-seconds", type=float, default=0.5,
                    help="Duration of descent from pre-grab hover to bottom of bin (gripper open).")
parser.add_argument("--close-seconds", type=float, default=0.4,
                    help="Duration of gripper close at the bottom of the bin.")
parser.add_argument("--wrist-grab-offset", type=float, default=10.0,
                    help="Degrees to curl wrist_flex inward during descent so the gripper "
                         "fingers angle toward the bin center and don't catch the lip.")
parser.add_argument("--extra-depth", type=float, default=8.0,
                    help="Extra degrees of shoulder_lift to push the open gripper deeper "
                         "into the bin beyond the recorded bottom position.")
parser.add_argument("--to-source-seconds", type=float, default=1.5,
                    help="Duration of the interpolation from bin-2 drop pose back to above-source-bin "
                         "(pre-grab pose) after a successful pick-and-place. The arm stays near the "
                         "workspace instead of folding home between cycles.")
parser.add_argument("--to-source-lift", type=float, default=30.0,
                    help="Degrees to raise shoulder_lift while crossing the workspace on the way back "
                         "to source. Larger value = arm more vertical / end-effector clears the bins.")
parser.add_argument("--fail-return-seconds", type=float, default=1.5,
                    help="Duration of the smooth interpolated return to home when every retry failed. "
                         "Goes *directly* to home -- the arm does NOT detour through the target bin, "
                         "so fault dispatch matches the visual (no pretend delivery).")
parser.add_argument("--fps", type=int, default=int(os.environ.get("FPS", "30")),
                    help="Playback frames per second")
parser.add_argument("--debug", action="store_true", default=os.environ.get("DEBUG", "").lower() in ("1", "true", "yes"),
                    help="Dry run: play the entire episode printing gripper values at every step, then exit.")
args = parser.parse_args()

RETRY_OFFSETS = parse_offsets(args.retry_offsets)

# --- Load episode ---
dataset_path = Path(args.dataset)
df = pd.read_parquet(dataset_path / f"data/chunk-000/episode_{args.episode:06d}.parquet")

actions = []
for _, row in df.iterrows():
    vals = row["action"]
    action = {f"{name}.pos": float(vals[i]) for i, name in enumerate(MOTOR_NAMES)}
    actions.append(action)

N = len(actions)
assert 0 < args.approach_end <= args.grab_end <= args.transport_end <= N, \
    f"segment boundaries out of order: approach={args.approach_end} grab={args.grab_end} transport={args.transport_end} N={N}"
print(f"Loaded {N} frames from {dataset_path}/episode_{args.episode:06d}.parquet")
print(f"  approach : 0..{args.approach_end - 1}  ({args.approach_end} frames)")
print(f"  grab     : {args.approach_end}..{args.grab_end - 1}  ({args.grab_end - args.approach_end} frames)")
print(f"  transport: {args.grab_end}..{args.transport_end - 1}  ({args.transport_end - args.grab_end} frames)")
print(f"  return   : {args.transport_end}..{N - 1}  ({N - args.transport_end} frames)")
print(f"Retry offsets (pan, lift, elbow): {RETRY_OFFSETS}")
print(f"Grab: descend {args.descend_seconds}s, close {args.close_seconds}s, settle {args.grip_settle_seconds}s, threshold {args.gripper_threshold}")

# --- Connect robot ---
robot = SO101Follower(SO101FollowerConfig(port=args.port, id="follower_arm"))
robot.connect()


# --- Playback primitives ---
def play(frames):
    """Send each dict-of-positions to the robot at the configured FPS."""
    period = 1.0 / args.fps
    t = time.monotonic()
    for a in frames:
        robot.send_action(a)
        t += period
        time.sleep(max(0, t - time.monotonic()))


def apply_offset(pose, dpan, dlift, delbow):
    p = dict(pose)
    p[PAN_KEY] += dpan
    p[LIFT_KEY] += dlift
    p[ELBOW_KEY] += delbow
    return p


def current_pose():
    """Read the actual robot pose (same keys as the action dicts)."""
    obs = robot.get_observation()
    return {k: float(obs[k]) for k in POS_KEYS}


def interp_to(target, n_frames):
    """Interpolate from the robot's current pose to target over n_frames, inclusive of target."""
    start = current_pose()
    period = 1.0 / args.fps
    t = time.monotonic()
    for i in range(1, n_frames + 1):
        frac = i / n_frames
        frame = {k: start[k] + (target[k] - start[k]) * frac for k in POS_KEYS}
        robot.send_action(frame)
        t += period
        time.sleep(max(0, t - time.monotonic()))


def interp_via_raised(target, n_frames, lift_delta=30.0):
    """Interp current -> target via a raised-lift waypoint.

    Rather than a straight joint-space line (which dips the end-effector through
    the middle of the workspace), rise first, swing at the raised height, then
    descend. `lift_delta` is added to `shoulder_lift` (more negative = arm tipped
    up on SO-101, so we subtract) at both endpoints to define the high waypoint.
    """
    start = current_pose()
    raised_start = {**start, LIFT_KEY: start[LIFT_KEY] - lift_delta}
    raised_end = {**target, LIFT_KEY: target[LIFT_KEY] - lift_delta}
    n_rise = max(1, n_frames // 4)
    n_swing = max(1, n_frames // 2)
    n_descend = max(1, n_frames - n_rise - n_swing)
    interp_to(raised_start, n_rise)
    interp_to(raised_end, n_swing)
    interp_to(target, n_descend)


# --- Debug mode: play the whole episode and log gripper ---
if args.debug:
    try:
        for i, action in enumerate(actions):
            robot.send_action(action)
            time.sleep(1.0 / args.fps)
            obs = robot.get_observation()
            print(f"step {i:4d} (t={i / args.fps:.1f}s): gripper={obs[GRIPPER_KEY]:.4f}")
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        robot.disconnect()
    raise SystemExit(0)


# --- MQTT ---
resume_event = threading.Event()
resume_event.set()
RESUME_TOPIC = f"{args.topic_prefix}/arm/resume"


def on_connect(client, userdata, flags, rc, properties=None):
    client.subscribe(RESUME_TOPIC)
    print(f"Subscribed to {RESUME_TOPIC}")


def on_message(client, userdata, msg):
    if msg.topic == RESUME_TOPIC:
        print("Resume command received")
        resume_event.set()


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_connect = on_connect
client.on_message = on_message
client.connect(args.broker, 1883)
client.loop_start()


# --- Main loop ---
approach_frames = actions[:args.approach_end]
transport_frames = actions[args.grab_end:args.transport_end]
return_frames = actions[args.transport_end:]
pre_grab_pose = actions[args.approach_end - 1]  # last frame of approach (hovering above bin)
grab_bottom_pose = actions[args.grab_end - 1]   # last frame of grab (arm at bottom of bin)
grab_close_value = grab_bottom_pose[GRIPPER_KEY] # how closed the gripper gets in the recording
# Use the recording's gripper-open width (from approach end) — wide enough to
# accept a gummy bear but narrow enough not to catch the bin lip on descent.
gripper_open_value = pre_grab_pose[GRIPPER_KEY]
print(f"Gripper open value from recording: {gripper_open_value:.1f}")
# Bottom of bin with gripper open and wrist curled inward — the descent target.
# extra-depth pushes the open gripper deeper before closing.
bottom_open = {**grab_bottom_pose, GRIPPER_KEY: gripper_open_value,
               WRIST_KEY: grab_bottom_pose[WRIST_KEY] + args.wrist_grab_offset,
               LIFT_KEY: grab_bottom_pose[LIFT_KEY] + args.extra_depth}
# Raised hover with gripper open and wrist curled — the arm rises here between
# retries, well above the bin, already curled so it enters from above cleanly.
hover_open = {**pre_grab_pose, GRIPPER_KEY: gripper_open_value,
              LIFT_KEY: pre_grab_pose[LIFT_KEY] - 25,
              WRIST_KEY: pre_grab_pose[WRIST_KEY] + args.wrist_grab_offset}
home_pose = actions[-1]  # final frame of the recorded return

cycle = 0
at_source = False  # true once the arm is hovering above the source bin
try:
    while True:
        cycle += 1

        # 1. Approach -- only from home. Between cycles the arm stays above the
        # source bin, so we skip the home-to-source leg.
        if not at_source:
            play(approach_frames)
            at_source = True

        # 2. Retry loop: descend with gripper open, close, check, rise if failed
        success = False
        last_gripper = None
        descend_n = max(1, int(args.descend_seconds * args.fps))
        close_n = max(1, int(args.close_seconds * args.fps))
        rise_n = max(1, int(args.abort_seconds * args.fps))
        for attempt, (dpan, dlift, delbow) in enumerate(RETRY_OFFSETS, 1):
            print(f"Cycle {cycle} | attempt {attempt}/{len(RETRY_OFFSETS)}: offset pan={dpan:+.1f} lift={dlift:+.1f} elbow={delbow:+.1f}")
            target_bottom = apply_offset(bottom_open, dpan, dlift, delbow)
            interp_to(target_bottom, descend_n)
            target_closed = {**target_bottom, GRIPPER_KEY: grab_close_value}
            interp_to(target_closed, close_n)
            time.sleep(args.grip_settle_seconds)
            last_gripper = robot.get_observation()[GRIPPER_KEY]
            print(f"  gripper after grab: {last_gripper:.2f} (threshold {args.gripper_threshold:.1f})")
            if last_gripper > args.gripper_threshold:
                success = True
                break
            if attempt < len(RETRY_OFFSETS):
                interp_to(hover_open, rise_n)

        if success:
            # 3. Transport: lift, carry, drop. Then hop back to pre-grab pose so
            # the next cycle can start a fresh grab without folding all the way
            # home and unfolding again.
            play(transport_frames)
            interp_via_raised(pre_grab_pose, int(args.to_source_seconds * args.fps),
                              lift_delta=args.to_source_lift)
            at_source = True
            client.publish(f"{args.topic_prefix}/arm/telemetry", json.dumps({
                "source": "so101_follower",
                "type": "pick_success",
                "cycle": cycle,
                "attempt": attempt,
                "gripper": last_gripper,
                "timestamp": time.time(),
            }))
            print(f"Cycle {cycle}: pick OK (attempt {attempt}, gripper={last_gripper:.2f})")
        else:
            # 4. All retries failed: fault + smooth slow return home. Clear the
            # at_source flag so the next cycle (after resume) replays the full
            # approach from home.
            client.publish(f"{args.topic_prefix}/arm/fault", json.dumps({
                "source": "so101_follower",
                "type": "pick_failed",
                "detail": f"gripper_closed_on_nothing_after_{len(RETRY_OFFSETS)}_attempts",
                "cycle": cycle,
                "gripper": last_gripper,
                "timestamp": time.time(),
            }))
            print(f">>> Cycle {cycle}: PICK FAILED after {len(RETRY_OFFSETS)} attempts (gripper={last_gripper:.2f})")
            # Follow the transport trajectory halfway (same motion as success),
            # then retract to home from the midpoint.
            mid = len(transport_frames) // 4
            play(transport_frames[:mid])
            interp_to(home_pose, int(args.fail_return_seconds * args.fps))
            at_source = False
            print(f"    home; waiting for resume on {RESUME_TOPIC}")
            resume_event.clear()
            resume_event.wait()
            print("Resuming...")

except KeyboardInterrupt:
    print("Stopped.")
finally:
    client.loop_stop()
    robot.disconnect()
