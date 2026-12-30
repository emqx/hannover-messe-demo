"""SO-101 arm pick-and-place loop with MQTT fault reporting.

Talks to arm_bus over MQTT for all servo motion (no direct USB access).
Cycle logic, retry loop, and fault publishing are unchanged.

Per cycle:
    1. Play approach (home -> above bin, gripper open).
    2. Retry loop: descend, close, settle, check gripper. On fail, rise back
       to a high hover and try the next offset.
    3. On success: play transport, then via-raised interpolation back to the
       pre-grab pose for the next cycle.
    4. On exhaustion: publish fault, play first quarter of transport, then
       interpolate home; wait for arm/resume.
"""
import argparse
import os
import secrets
import time
import json
import threading
import uuid
import paho.mqtt.client as mqtt
import pandas as pd
from pathlib import Path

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
DEFAULT_RETRY_OFFSETS = "0,5,0;10,7,0;-10,7,0;0,10,0"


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
parser = argparse.ArgumentParser(description="SO-101 arm pick-and-place loop (arm_bus client)")
parser.add_argument("--broker", default=os.environ.get("MQTT_BROKER", "broker.emqx.io"),
                    help="MQTT broker address")
parser.add_argument("--topic-prefix", default=os.environ.get("TOPIC_PREFIX", "emqx/hannover/demo"),
                    help="MQTT topic prefix")
# broker.emqx.io gives each username its own topic space. Use the same username for
# run.py, arm_bus.py, puppy_responder.py, analyzer.py and the dashboard.
parser.add_argument("--username", default=os.environ.get("MQTT_USERNAME") or f"emqx-{secrets.token_hex(8)}",
                    help="MQTT username (default: random)")
parser.add_argument("--dataset", default=os.environ.get("DATASET_PATH", str(Path(__file__).parent / "datasets/demo5-clean")),
                    help="Path to the dataset directory. Defaults to the bundled demo5-clean in the repo.")
parser.add_argument("--episode", type=int, default=int(os.environ.get("EPISODE", "0")),
                    help="Episode number to replay")
parser.add_argument("--approach-end", type=int, default=200,
                    help="Frame index where the approach segment ends (first grab frame is here).")
parser.add_argument("--grab-end", type=int, default=215,
                    help="Frame index where the grab segment ends.")
parser.add_argument("--transport-end", type=int, default=325,
                    help="Frame index where the transport segment ends (= start of return).")
parser.add_argument("--retry-offsets", default=DEFAULT_RETRY_OFFSETS,
                    help='Semicolon-separated (pan_deg,lift_deg[,elbow_deg]) triples.')
parser.add_argument("--gripper-threshold", type=float, default=float(os.environ.get("GRIPPER_EMPTY_THRESHOLD", "19.0")),
                    help="Gripper position above this after a grab = something held (success).")
parser.add_argument("--abort-seconds", type=float, default=1.0,
                    help="Duration of the open-and-rise abort between retries.")
parser.add_argument("--grip-settle-seconds", type=float, default=0.5,
                    help="Wait this long after the gripper close before polling position.")
parser.add_argument("--descend-seconds", type=float, default=0.5,
                    help="Duration of descent from pre-grab hover to bottom of bin (gripper open).")
parser.add_argument("--close-seconds", type=float, default=0.4,
                    help="Duration of gripper close at the bottom of the bin.")
parser.add_argument("--wrist-grab-offset", type=float, default=10.0,
                    help="Degrees to curl wrist_flex inward during descent.")
parser.add_argument("--extra-depth", type=float, default=8.0,
                    help="Extra degrees of shoulder_lift to push the open gripper deeper into the bin.")
parser.add_argument("--to-source-seconds", type=float, default=1.5,
                    help="Duration of the interpolation from drop pose back to pre-grab hover after a successful pick.")
parser.add_argument("--to-source-lift", type=float, default=30.0,
                    help="Degrees to raise shoulder_lift while crossing the workspace on the way back to source.")
parser.add_argument("--fail-return-seconds", type=float, default=1.5,
                    help="Duration of the smooth interpolated return to home when every retry failed.")
parser.add_argument("--fps", type=int, default=int(os.environ.get("FPS", "30")),
                    help="Playback frames per second")
parser.add_argument("--cmd-timeout", type=float, default=30.0,
                    help="Seconds to wait for an arm/result before giving up on a command.")
parser.add_argument("--state-timeout", type=float, default=10.0,
                    help="Seconds to wait for the first arm/state on startup.")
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

# --- MQTT topics + client state ---
CMD_TOPIC = f"{args.topic_prefix}/arm/cmd"
RESULT_TOPIC = f"{args.topic_prefix}/arm/result"
STATE_TOPIC = f"{args.topic_prefix}/arm/state"
RESUME_TOPIC = f"{args.topic_prefix}/arm/resume"

resume_event = threading.Event()
resume_event.set()

_waiters = {}            # cid -> (Event, result_dict)
_waiters_lock = threading.Lock()
_state = {"positions": None, "ts": None}
_state_lock = threading.Lock()


def on_connect(c, _u, _f, _rc, _p=None):
    c.subscribe([(STATE_TOPIC, 0), (RESULT_TOPIC, 0), (RESUME_TOPIC, 0)])
    print(f"Subscribed to state/result/resume under {args.topic_prefix}/arm/")


def on_message(_c, _u, msg):
    if msg.topic == RESUME_TOPIC:
        print("Resume command received")
        resume_event.set()
        return
    try:
        payload = json.loads(msg.payload)
    except Exception as e:
        print(f"Bad payload on {msg.topic}: {e}")
        return
    if msg.topic == STATE_TOPIC:
        with _state_lock:
            _state["positions"] = payload.get("positions")
            _state["ts"] = payload.get("ts")
    elif msg.topic == RESULT_TOPIC:
        cid = payload.get("id")
        with _waiters_lock:
            entry = _waiters.get(cid)
        if entry is not None:
            evt, result = entry
            result.update(payload)
            evt.set()


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_connect = on_connect
client.on_message = on_message
print(f"Username: {args.username}")
client.username_pw_set(args.username)
client.connect(args.broker, 1883)
client.loop_start()

# Wait for first state message before issuing any commands.
print(f"Waiting for arm/state (timeout {args.state_timeout}s)...")
deadline = time.monotonic() + args.state_timeout
while time.monotonic() < deadline:
    with _state_lock:
        if _state["positions"] is not None:
            break
    time.sleep(0.1)
else:
    raise SystemExit("Timed out waiting for arm/state -- is arm_bus running?")
print("arm/state received; ready.")


# --- Motion primitives (MQTT round-trips to arm_bus) ---
def _send_and_wait(op, **payload):
    cid = str(uuid.uuid4())
    payload["op"] = op
    payload["id"] = cid
    evt = threading.Event()
    result = {}
    with _waiters_lock:
        _waiters[cid] = (evt, result)
    try:
        client.publish(CMD_TOPIC, json.dumps(payload))
        if not evt.wait(args.cmd_timeout):
            raise RuntimeError(f"arm cmd {op} timed out after {args.cmd_timeout}s")
    finally:
        with _waiters_lock:
            _waiters.pop(cid, None)
    if not result.get("ok"):
        raise RuntimeError(f"arm cmd {op} failed: {result.get('error')}")
    return result


def play(frames):
    """Play a list of pre-computed frames at the configured FPS."""
    if not frames:
        return
    _send_and_wait("play", frames=list(frames), fps=args.fps)


def apply_offset(pose, dpan, dlift, delbow):
    p = dict(pose)
    p[PAN_KEY] += dpan
    p[LIFT_KEY] += dlift
    p[ELBOW_KEY] += delbow
    return p


def current_pose():
    """Latest pose from arm/state. Returns a dict of all POS_KEYS."""
    with _state_lock:
        positions = _state["positions"]
    if positions is None:
        raise RuntimeError("no arm/state received")
    return {k: float(positions[k]) for k in POS_KEYS}


def current_gripper():
    return current_pose()[GRIPPER_KEY]


def interp_to(target, n_frames):
    """Move to target over n_frames at the configured FPS. Server interpolates."""
    duration_s = max(n_frames, 1) / args.fps
    _send_and_wait("move", target=target, duration_s=duration_s, fps=args.fps)


def interp_via_raised(target, n_frames, lift_delta=30.0):
    """Three-phase rise -> swing -> descend, avoiding mid-workspace dip."""
    start = current_pose()
    raised_start = {**start, LIFT_KEY: start[LIFT_KEY] - lift_delta}
    raised_end = {**target, LIFT_KEY: target[LIFT_KEY] - lift_delta}
    n_rise = max(1, n_frames // 4)
    n_swing = max(1, n_frames // 2)
    n_descend = max(1, n_frames - n_rise - n_swing)
    interp_to(raised_start, n_rise)
    interp_to(raised_end, n_swing)
    interp_to(target, n_descend)


# --- Anchor poses ---
approach_frames = actions[:args.approach_end]
transport_frames = actions[args.grab_end:args.transport_end]
return_frames = actions[args.transport_end:]
pre_grab_pose = actions[args.approach_end - 1]
grab_bottom_pose = actions[args.grab_end - 1]
grab_close_value = grab_bottom_pose[GRIPPER_KEY]
gripper_open_value = pre_grab_pose[GRIPPER_KEY]
print(f"Gripper open value from recording: {gripper_open_value:.1f}")
bottom_open = {**grab_bottom_pose, GRIPPER_KEY: gripper_open_value,
               WRIST_KEY: grab_bottom_pose[WRIST_KEY] + args.wrist_grab_offset,
               LIFT_KEY: grab_bottom_pose[LIFT_KEY] + args.extra_depth}
hover_open = {**pre_grab_pose, GRIPPER_KEY: gripper_open_value,
              LIFT_KEY: pre_grab_pose[LIFT_KEY] - 25,
              WRIST_KEY: pre_grab_pose[WRIST_KEY] + args.wrist_grab_offset}
home_pose = actions[-1]


# --- Main loop ---
cycle = 0
at_source = False
try:
    while True:
        cycle += 1

        if not at_source:
            play(approach_frames)
            at_source = True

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
            last_gripper = current_gripper()
            print(f"  gripper after grab: {last_gripper:.2f} (threshold {args.gripper_threshold:.1f})")
            if last_gripper > args.gripper_threshold:
                success = True
                break
            if attempt < len(RETRY_OFFSETS):
                interp_to(hover_open, rise_n)

        if success:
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
            client.publish(f"{args.topic_prefix}/arm/fault", json.dumps({
                "source": "so101_follower",
                "type": "pick_failed",
                "detail": f"gripper_closed_on_nothing_after_{len(RETRY_OFFSETS)}_attempts",
                "cycle": cycle,
                "gripper": last_gripper,
                "timestamp": time.time(),
            }))
            print(f">>> Cycle {cycle}: PICK FAILED after {len(RETRY_OFFSETS)} attempts (gripper={last_gripper:.2f})")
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
