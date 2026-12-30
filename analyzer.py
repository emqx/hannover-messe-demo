#!/usr/bin/env python3
"""AI inspection analyzer - receives dog camera images via MQTT, runs YOLO or Claude.

Runs on the Mac Mini. Each incoming JPEG is written to a per-inspection directory
under /tmp (so classifiers can operate on file paths, and frames stay around for
debugging). On inspection_complete (or after a timeout fallback) the collected
paths are handed to the chosen classifier; the result is published back to MQTT.

If --save-images is set, each received JPEG is also copied into that directory for
training-data collection.
"""
import argparse
import os
import secrets
import json
import shutil
import tempfile
import time
import threading
import paho.mqtt.client as mqtt

# --- CLI + env config ---
parser = argparse.ArgumentParser(description="AI inspection analyzer (runs on Mac Mini)")
parser.add_argument("--broker", default=os.environ.get("MQTT_BROKER", "broker.emqx.io"),
                    help="MQTT broker address")
parser.add_argument("--topic-prefix", default=os.environ.get("TOPIC_PREFIX", "emqx/hannover/demo"),
                    help="MQTT topic prefix")
# broker.emqx.io gives each username its own topic space. Use the same username for
# run.py, puppy_responder.py, analyzer.py and the dashboard.
parser.add_argument("--username", default=os.environ.get("MQTT_USERNAME") or f"emqx-{secrets.token_hex(8)}",
                    help="MQTT username (default: random)")
parser.add_argument("--model", default=os.environ.get("YOLO_MODEL", "hannover-best.pt"),
                    help="Path to YOLO model")
parser.add_argument("--device", default=os.environ.get("INFERENCE_DEVICE", "mps"),
                    help="Inference device: mps, cpu, cuda")
parser.add_argument("--auto-resume", action="store_true",
                    help="Automatically resume arm after classification")
parser.add_argument("--resume-delay", type=float, default=5.0,
                    help="Seconds to wait before auto-resume (gives audience time to read)")
parser.add_argument("--mock", action="store_true",
                    help="Mock classification without YOLO (for pipeline testing)")
parser.add_argument("--claude", action="store_true",
                    help="Classify with the 'claude -p' CLI instead of YOLO. Sends all received "
                         "frames to Claude with a structured prompt and parses the JSON reply. "
                         "No model training required -- useful while the setup is still in flux.")
parser.add_argument("--claude-timeout", type=float, default=60.0,
                    help="Seconds to wait for 'claude -p' to return before giving up")
parser.add_argument("--save-images", default=None,
                    help="Directory to save received images (for collecting training data)")
parser.add_argument("--timeout", type=float, default=5.0,
                    help="Seconds to wait for inspection_complete before classifying anyway")
args = parser.parse_args()

DOG_CAMERA_TOPIC = f"{args.topic_prefix}/dog/camera"
DOG_STATUS_TOPIC = f"{args.topic_prefix}/dog/status"
RESULT_TOPIC = f"{args.topic_prefix}/inspection/result"
OPERATOR_TOPIC = f"{args.topic_prefix}/operator/alert"
RESUME_TOPIC = f"{args.topic_prefix}/arm/resume"

# Load YOLO model (skip in mock/claude modes)
model = None
if not args.mock and not args.claude:
    from ultralytics import YOLO
    model = YOLO(args.model)
    print(f"Loaded YOLO model: {args.model} (device: {args.device})")

if args.claude:
    # Verify the CLI is on PATH upfront so we fail early rather than per-inspection
    import shutil as _shutil
    if _shutil.which("claude") is None:
        raise SystemExit("ERROR: --claude given but 'claude' CLI not found on PATH")
    print("Using 'claude -p' for classification (no local model loaded)")

RECOMMENDATIONS = {
    "empty_bin": "Source bin is empty or missing. Refill required before resuming production.",
    "wrong_item": "Incorrect items in source bin. Remove foreign objects and restock correct parts.",
    "clear": "Source bin looks normal. Possible transient fault -- safe to resume.",
    "error": "Analyzer could not classify the scene. Manual inspection required; do NOT auto-resume.",
}


def _load_claude_auth_env():
    """Load CLAUDE_CODE_OAUTH_TOKEN (or ANTHROPIC_API_KEY) from ~/.claude.auth if present.

    LaunchAgents can't read the user's login keychain reliably, so we keep the token in a
    shell-style env file (`KEY=value` per line) and merge it into the subprocess env.
    """
    path = os.path.expanduser("~/.claude.auth")
    if not os.path.exists(path):
        return {}
    env = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


CLAUDE_AUTH_ENV = _load_claude_auth_env()
if args.claude and CLAUDE_AUTH_ENV:
    print(f"Loaded {list(CLAUDE_AUTH_ENV.keys())} from ~/.claude.auth")

# --- In-flight inspection state ---
# Each inspection opens a fresh /tmp/hmd-analyzer-<ts>-xxxx/ directory and streams JPEGs
# into it as they arrive. classify() works from file paths, not in-memory buffers.
# All fields are guarded by `_state_lock`.
_state = {
    "dir": None,       # str | None -- current inspection's tmp dir
    "paths": [],       # list[str] -- frames saved so far, in arrival order
    "timer": None,     # threading.Timer | None -- fallback "classify even if no status arrives"
}
_state_lock = threading.Lock()


def _new_inspection_dir():
    return tempfile.mkdtemp(prefix=f"hmd-analyzer-{int(time.time() * 1000)}-", dir="/tmp")


CLAUDE_PROMPT = (
    "You are inspecting images from a robot dog's camera at a pick-and-place station that just "
    "failed to grab a part. Your job is to diagnose the SOURCE BIN.\n\n"
    "Scene layout (important):\n"
    "  - The SOURCE BIN is always on the RIGHT side of the frame.\n"
    "  - When healthy, it is FULL of identical correct parts (well-stocked, reachable by the gripper).\n"
    "  - The left side of the frame is the drop/target area and is not what you are judging.\n"
    "  - Multiple images may be provided from different angles (looking right / direct / left).\n\n"
    "Classify into exactly ONE of:\n"
    "  - 'empty_bin': the bin on the right is empty, nearly empty (too few parts for the gripper), "
    "OR the bin is missing / not visible / knocked over / out of frame. If you cannot clearly see "
    "a full bin on the right, choose this.\n"
    "  - 'wrong_item': the bin contains foreign/incorrect objects (wrong color, trash, tools, debris) "
    "mixed in or instead of the correct parts.\n"
    "  - 'clear': the bin on the right is clearly visible AND full of the correct parts. Only pick "
    "this when you are confident the bin looks healthy -- a transient fault is the only remaining "
    "explanation.\n\n"
    "When in doubt, prefer 'empty_bin' over 'clear' -- a false 'clear' causes the arm to resume "
    "into a bad state.\n\n"
    "Reply with ONLY a single JSON object on one line, no prose, no code fences:\n"
    '{"classification": "empty_bin|wrong_item|clear", "confidence": 0.0-1.0, "reasoning": "one short sentence"}\n'
)


def _classify_claude(paths):
    """Invoke 'claude -p' with the collected frames attached via @path. Returns (class, confidence, ms)."""
    import subprocess, re

    t0 = time.time()
    prompt = CLAUDE_PROMPT + "\nImages:\n" + "\n".join(f"@{p}" for p in paths)

    env = {**os.environ, **CLAUDE_AUTH_ENV}

    try:
        result = subprocess.run(
            ["claude", "-p", prompt],
            capture_output=True, text=True, timeout=args.claude_timeout, env=env,
        )
    except subprocess.TimeoutExpired:
        print(f"claude -p timed out after {args.claude_timeout}s")
        return "error", 0.0, (time.time() - t0) * 1000

    inference_ms = (time.time() - t0) * 1000

    # claude CLI prints auth / usage errors to stdout, not stderr -- log both.
    if result.returncode != 0:
        print(f"claude -p exit {result.returncode}: stdout={result.stdout[:300]!r} stderr={result.stderr[:200]!r}")
        return "error", 0.0, inference_ms

    match = re.search(r"\{.*?\}", result.stdout, re.DOTALL)
    if not match:
        print(f"No JSON in claude output: {result.stdout[:200]}")
        return "error", 0.0, inference_ms
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError as e:
        print(f"JSON parse failed ({e}); raw: {result.stdout[:200]}")
        return "error", 0.0, inference_ms

    cls = parsed.get("classification", "clear")
    conf = float(parsed.get("confidence", 0.0))
    reasoning = parsed.get("reasoning", "")
    if reasoning:
        print(f"Claude reasoning: {reasoning}")
    if cls not in RECOMMENDATIONS or cls == "error":
        print(f"Unknown class '{cls}' from Claude, flagging as error")
        cls = "error"
    return cls, conf, inference_ms


def classify(paths):
    """Dispatch to mock / Claude / YOLO. Returns (class_name, confidence, inference_ms)."""
    if args.mock:
        import random
        time.sleep(0.05)
        cls = random.choice(["empty_bin", "wrong_item", "clear"])
        return cls, round(random.uniform(0.85, 0.99), 3), 50.0

    if args.claude:
        return _classify_claude(paths)

    # YOLO accepts a file path directly. Use the most recent frame (single-image classifier).
    t0 = time.time()
    results = model(paths[-1], device=args.device, verbose=False)
    inference_ms = (time.time() - t0) * 1000

    r = results[0]
    if hasattr(r, "probs") and r.probs is not None:
        class_id = r.probs.top1
        return r.names[class_id], float(r.probs.top1conf), inference_ms
    if r.boxes is not None and len(r.boxes) > 0:
        best = r.boxes.conf.argmax()
        class_id = int(r.boxes.cls[best])
        return r.names[class_id], float(r.boxes.conf[best]), inference_ms
    return "clear", 0.0, inference_ms


def do_classify(client):
    """Snapshot the current inspection's state, then classify + publish."""
    with _state_lock:
        if _state["timer"] is not None:
            _state["timer"].cancel()
            _state["timer"] = None
        paths = _state["paths"]
        tmpdir = _state["dir"]
        _state["paths"] = []
        _state["dir"] = None

    if not paths:
        return

    print(f"Classifying {len(paths)} frame(s) from {tmpdir}")
    class_name, confidence, inference_ms = classify(paths)
    recommendation = RECOMMENDATIONS.get(class_name, f"Unknown classification: {class_name}")

    print(f"Classification: {class_name} ({confidence:.1%}) in {inference_ms:.0f}ms")
    print(f"Recommendation: {recommendation}")

    # Publish inspection result
    client.publish(RESULT_TOPIC, json.dumps({
        "source": "analyzer",
        "type": "inspection_result",
        "classification": class_name,
        "confidence": round(confidence, 3),
        "inference_ms": round(inference_ms, 1),
        "recommendation": recommendation,
        "frames_received": len(paths),
        "timestamp": time.time()
    }))

    # Publish operator alert
    client.publish(OPERATOR_TOPIC, json.dumps({
        "source": "analyzer",
        "type": "operator_recommendation",
        "classification": class_name,
        "recommendation": recommendation,
        "timestamp": time.time()
    }))

    # Auto-resume after a delay (separate thread to not block MQTT).
    # Skip on 'error' -- we don't know the bin state, so operator must intervene.
    if args.auto_resume and class_name != "error":
        def delayed_resume():
            print(f"Auto-resuming arm in {args.resume_delay}s...")
            time.sleep(args.resume_delay)
            client.publish(RESUME_TOPIC, json.dumps({
                "source": "analyzer",
                "classification": class_name,
                "timestamp": time.time()
            }))
            print("Resume published")
        threading.Thread(target=delayed_resume, daemon=True).start()


def _arm_timeout(client):
    """(Re)start the fallback timer -- if inspection_complete never arrives, classify anyway."""
    with _state_lock:
        if _state["timer"] is not None:
            _state["timer"].cancel()
        _state["timer"] = threading.Timer(args.timeout, do_classify, args=[client])
        _state["timer"].start()


def _store_frame(payload):
    """Write an incoming JPEG to the current inspection's tmp dir. Returns the path."""
    with _state_lock:
        if _state["dir"] is None:
            _state["dir"] = _new_inspection_dir()
            print(f"New inspection dir: {_state['dir']}")
        idx = len(_state["paths"])
        path = os.path.join(_state["dir"], f"frame_{idx:02d}.jpg")
    # Write outside the lock -- the path is already reserved by index
    with open(path, "wb") as f:
        f.write(payload)
    with _state_lock:
        _state["paths"].append(path)
        count = len(_state["paths"])
    return path, count


def on_connect(client, userdata, flags, rc, properties=None):
    client.subscribe(DOG_CAMERA_TOPIC)
    client.subscribe(DOG_STATUS_TOPIC)
    print(f"Subscribed to {DOG_CAMERA_TOPIC} and {DOG_STATUS_TOPIC}")


def on_message(client, userdata, msg):
    if msg.topic == DOG_CAMERA_TOPIC:
        path, count = _store_frame(msg.payload)
        print(f"Frame {count} ({len(msg.payload)} bytes) -> {path}")

        if args.save_images:
            os.makedirs(args.save_images, exist_ok=True)
            target = os.path.join(args.save_images, f"{int(time.time() * 1000)}.jpg")
            shutil.copyfile(path, target)
            print(f"  copied to training set: {target}")

        _arm_timeout(client)
        return

    if msg.topic == DOG_STATUS_TOPIC:
        try:
            status = json.loads(msg.payload)
        except Exception:
            return
        status_type = status.get("type")
        print(f"Dog status: {status_type}")
        if status_type == "inspection_complete":
            do_classify(client)
        return


def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    print(f"Username: {args.username}")
    client.username_pw_set(args.username)
    client.connect(args.broker, 1883)

    if args.mock:
        mode = "MOCK"
    elif args.claude:
        mode = "CLAUDE CLI"
    else:
        mode = args.model
    print(f"Analyzer running ({mode}), waiting for dog camera images...")
    client.loop_forever()


if __name__ == "__main__":
    main()
