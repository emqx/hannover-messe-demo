import time
import json
import paho.mqtt.client as mqtt
import pandas as pd
from pathlib import Path
from lerobot.robots.so101_follower.so101_follower import SO101Follower
from lerobot.robots.so101_follower.config_so101_follower import SO101FollowerConfig

# --- Config ---
ROBOT_PORT = "/dev/tty.usbmodem5B3E1199171"
MQTT_BROKER = "broker.emqx.io"
EPISODE = 0 
FPS = 30

# --- Load episode ---
dataset_path = Path.home() / ".cache/huggingface/lerobot/Xbox6149/demo3"
df = pd.read_parquet(dataset_path / f"data/chunk-000/episode_{EPISODE:06d}.parquet")

# Build list of action dicts (matching send_action's expected format)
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
    port=ROBOT_PORT,
    id="follower_arm",
)
robot = SO101Follower(config)
robot.connect()

# --- Connect MQTT ---
client = mqtt.Client()
client.connect(MQTT_BROKER, 1883)
client.loop_start()

# --- First, do a dry run to find gripper threshold ---
# Uncomment this block once to see gripper values:
#
#for i, action in enumerate(actions):
#    robot.send_action(action)
#    time.sleep(1.0 / FPS)
#    obs = robot.get_observation()
#    gripper_pos = obs["gripper.pos"]
#    print(f"step {i}: gripper={obs['gripper.pos']:.4f}")
#    if i % 30 == 0:  # print every second
#        print(f"step {i:4d} (t={i/30:.1f}s): gripper={gripper_pos:.4f}")
#robot.disconnect()
#exit()

# --- Tune these after dry run ---
GRIPPER_CHECK_STEP = 180      # well after close, value has settled
GRIPPER_EMPTY_THRESHOLD = 19.0  # below this = nothing grabbed

START_STEP = 0  # tune: where motion begins
END_STEP   = 345 # tune: where motion ends

cycle = 0


try:
    while True:
        cycle += 1
        pick_failed = False

        for i, action in enumerate(actions[START_STEP:END_STEP]):
            robot.send_action(action)
            time.sleep(1.0 / FPS)

            # Check gripper at the critical moment
            if i == GRIPPER_CHECK_STEP:
                obs = robot.get_observation()
                gripper_pos = obs["gripper.pos"]
                print(f"Cycle {cycle} | gripper @ step {i}: {gripper_pos:.4f}")

                if gripper_pos < GRIPPER_EMPTY_THRESHOLD:
                    pick_failed = True

        if pick_failed:
            client.publish("factory-1cce3cf1-cfb3-495f-b3bc-5a12179e5c74/arm/fault", json.dumps({
                "source": "so101_follower",
                "type": "pick_failed",
                "detail": "gripper_closed_on_nothing",
                "cycle": cycle,
                "timestamp": time.time()
            }))
            print(f">>> Cycle {cycle}: PICK FAILED - fault published to EMQX")
        else:
            client.publish("factory-1cce3cf1-cfb3-495f-b3bc-5a12179e5c74/arm/telemetry", json.dumps({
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
