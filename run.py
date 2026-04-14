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

# --- CLI + env config ---
parser = argparse.ArgumentParser(description="SO-101 arm pick-and-place loop with MQTT fault reporting")
parser.add_argument("--port", default=os.environ.get("ROBOT_PORT", "/dev/tty.usbmodem5B3E1199171"),
                    help="USB serial port for the SO-101")
parser.add_argument("--broker", default=os.environ.get("MQTT_BROKER", "broker.emqx.io"),
                    help="MQTT broker address")
parser.add_argument("--topic-prefix", default=os.environ.get("TOPIC_PREFIX", "emqx/hannover/demo"),
                    help="MQTT topic prefix")
parser.add_argument("--dataset", default=os.environ.get("DATASET_PATH", str(Path.home() / ".cache/huggingface/lerobot/Xbox6149/demo4")),
                    help="Path to the dataset directory")
parser.add_argument("--episode", type=int, default=int(os.environ.get("EPISODE", "0")),
                    help="Episode number to replay")
parser.add_argument("--gripper-check-step", type=int, default=int(os.environ.get("GRIPPER_CHECK_STEP", "180")),
                    help="Step at which to check gripper state")
parser.add_argument("--gripper-threshold", type=float, default=float(os.environ.get("GRIPPER_EMPTY_THRESHOLD", "19.0")),
                    help="Gripper position below this = failed pick")
parser.add_argument("--start-step", type=int, default=int(os.environ.get("START_STEP", "0")),
                    help="First step to replay")
parser.add_argument("--end-step", type=int, default=int(os.environ.get("END_STEP", "390")),
                    help="Last step to replay")
parser.add_argument("--debug", action="store_true", default=os.environ.get("DEBUG", "").lower() in ("1", "true", "yes"),
                    help="Dry run: print gripper values at every step, then exit")
parser.add_argument("--fps", type=int, default=int(os.environ.get("FPS", "30")),
                    help="Playback frames per second")
args = parser.parse_args()

# --- Load episode ---
dataset_path = Path(args.dataset)
df = pd.read_parquet(dataset_path / f"data/chunk-000/episode_{args.episode:06d}.parquet")

MOTOR_NAMES = [
    "shoulder_pan",
    "shoulder_lift",
    "elbow_flex",
    "wrist_flex",
    "wrist_roll",
    "gripper",
]

actions = []
for _, row in df.iterrows():
    vals = row["action"]
    action = {f"{name}.pos": float(vals[i]) for i, name in enumerate(MOTOR_NAMES)}
    actions.append(action)

# --- Connect robot ---
config = SO101FollowerConfig(
    port=args.port,
    id="follower_arm",
)
robot = SO101Follower(config)
robot.connect()

# --- Debug mode: print gripper values and exit ---
if args.debug:
    try:
        for i, action in enumerate(actions):
            robot.send_action(action)
            time.sleep(1.0 / args.fps)
            obs = robot.get_observation()
            gripper_pos = obs["gripper.pos"]
            print(f"step {i:4d} (t={i/args.fps:.1f}s): gripper={gripper_pos:.4f}")
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        robot.disconnect()
    raise SystemExit(0)

# --- Initial position (first action in the episode) ---
initial_action = actions[args.start_step]

# --- Connect MQTT ---
resume_event = threading.Event()
resume_event.set()  # start unblocked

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

cycle = 0

try:
    while True:
        cycle += 1
        pick_failed = False

        for i, action in enumerate(actions[args.start_step:args.end_step]):
            robot.send_action(action)
            time.sleep(1.0 / args.fps)

            if i == args.gripper_check_step:
                obs = robot.get_observation()
                gripper_pos = obs["gripper.pos"]
                print(f"Cycle {cycle} | gripper @ step {i}: {gripper_pos:.4f}")

                if gripper_pos < args.gripper_threshold:
                    pick_failed = True
                    break

        if pick_failed:
            # Return arm to initial position
            robot.send_action(initial_action)
            time.sleep(0.5)

            client.publish(f"{args.topic_prefix}/arm/fault", json.dumps({
                "source": "so101_follower",
                "type": "pick_failed",
                "detail": "gripper_closed_on_nothing",
                "cycle": cycle,
                "timestamp": time.time()
            }))
            print(f">>> Cycle {cycle}: PICK FAILED - returned to initial position, waiting for resume on {RESUME_TOPIC}")

            # Wait for resume command
            resume_event.clear()
            resume_event.wait()
            print("Resuming...")
        else:
            client.publish(f"{args.topic_prefix}/arm/telemetry", json.dumps({
                "source": "so101_follower",
                "type": "pick_success",
                "cycle": cycle,
                "timestamp": time.time()
            }))
            print(f"Cycle {cycle}: pick OK")

except KeyboardInterrupt:
    print("Stopped.")
finally:
    client.loop_stop()
    robot.disconnect()
