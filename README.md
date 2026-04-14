# Hannover Messe EMQX Demo

A robotic arm runs a pick-and-place cycle. When a visitor empties the source bin, the arm fails to pick and publishes a fault to EMQX. The EMQX Rule Engine dispatches a PuppyPi robot dog to inspect the source area. The dog walks over, inspects, and publishes a diagnosis -- all coordinated through MQTT.

*"The arm knows something broke. The robot dog figures out why. EMQX connects them."*

## Architecture

```
SO-101 Arm (USB) ──► Mac Mini (EMQX + Analyzer) ◄── PuppyPi Dog (WiFi/MQTT)
       │                    │                              │
   pick fails          Rule Engine                  walk + photograph
       │              fault → dispatch                     │
       └── arm/fault ──►    ├────────────────► arm/fault ──┘
                            │                       │
                            │               dog/camera (JPEG)
                            │                       │
                            ◄───────────────────────┘
                            │
                       YOLO inference
                            │
                  inspection/result + operator/alert
                            │
                       arm/resume
```

- **SO-101 Arm** -- 6-DOF robotic arm, servo feedback only (no camera). Detects *that* the pick failed, not *why*.
- **PuppyPi Dog** -- Raspberry Pi 5 quadruped running ROS in Docker. Walks to source bin, captures a photo, publishes it over MQTT.
- **Analyzer** -- YOLO v8n running natively on Mac Mini (Metal GPU). Classifies the camera frame and publishes a diagnosis.
- **EMQX** -- MQTT broker with Rule Engine orchestrating fault → dispatch → inspect → classify → resolve.

## MQTT Topics

| Topic | Publisher | Purpose |
|-------|-----------|---------|
| `.../arm/fault` | Arm | Pick failure detected |
| `.../arm/telemetry` | Arm | Successful pick cycle |
| `.../arm/resume` | Analyzer / Operator | Resume arm after fault |
| `.../dog/status` | Dog | Dispatch ack, inspection complete |
| `.../dog/camera` | Dog | JPEG frame from inspection point |
| `.../inspection/result` | Analyzer | YOLO classification + confidence |
| `.../operator/alert` | Analyzer | Human-readable recommendation |

## Components

### `run.py` -- Robotic Arm Controller

Replays a recorded pick-and-place episode on the SO-101 arm in a loop. At a configured step, checks the gripper position -- if the gripper closed on nothing (below threshold), publishes a fault to EMQX, returns the arm to its initial position, and waits for a resume command on `.../arm/resume` before continuing.

**Requirements:** Python 3, `paho-mqtt`, `pandas`, `lerobot`

**Run (on Mac Mini):**

```bash
ssh runner@192.168.13.189
cd ~/lerobot
conda activate lerobot
python run.py
```

All options can be set via CLI flags or environment variables (CLI takes precedence):

| Flag | Env var | Default | Description |
|------|---------|---------|-------------|
| `--port` | `ROBOT_PORT` | `/dev/tty.usbmodem5B3E1199171` | USB serial port |
| `--broker` | `MQTT_BROKER` | `broker.emqx.io` | MQTT broker address |
| `--topic-prefix` | `TOPIC_PREFIX` | `emqx/hannover/demo` | MQTT topic prefix |
| `--dataset` | `DATASET_PATH` | `~/.cache/.../demo3` | Dataset directory |
| `--episode` | `EPISODE` | `0` | Episode to replay |
| `--gripper-check-step` | `GRIPPER_CHECK_STEP` | `180` | Step to check gripper |
| `--gripper-threshold` | `GRIPPER_EMPTY_THRESHOLD` | `19.0` | Below this = failed pick |
| `--start-step` | `START_STEP` | `0` | First step to replay |
| `--end-step` | `END_STEP` | `345` | Last step to replay |
| `--fps` | `FPS` | `30` | Playback speed |
| `--debug` | `DEBUG=1` | off | Print gripper values every step, then exit |

**Debug mode** -- run one pass printing gripper position at every step to find the right threshold and check step:

```bash
python run.py --debug
```

### `inspect_episode.py` -- Episode Inspector

Prints per-window movement summary for a recorded episode and recommends `--start-step` / `--end-step` values for `run.py`.

```bash
python inspect_episode.py
python inspect_episode.py --dataset /path/to/dataset --episode 2 --window 60
```

### `puppy_responder.py` -- PuppyPi Fault Responder

Subscribes to the arm fault topic. On fault, the dog:

1. Stands up
2. Walks forward (~one body length via `puppy_control/Velocity`)
3. Turns right 90° to face the source bin
4. Captures three photos at distinct viewpoints:
   - direct (standing, straight ahead)
   - bowing (pitch down, head over the bin)
   - sitting (lower angle, looking up at the arm)
5. Stands back up, turns right another 90° to face the station
6. Walks forward back to the station
7. Turns 180° to restore the original orientation, then sits down

The actual diagnosis comes from the analyzer on the Mac Mini.

Uses ROS1 `puppy_control/Velocity` (Hiwonder) on `/puppy_control/velocity/autogait` for walking and turning. Without the `puppypi` overlay sourced, walking is disabled and the responder only poses/nods in place.

**Run (SSH into Raspberry Pi, copy into the running container, execute):**

```bash
ssh pi@raspberrypi.local
docker cp puppy_responder.py 82df:/home/ubuntu/software/puppypi_control/puppy_responder.py
docker exec -it 82df /bin/bash -c "cd /home/ubuntu/software/puppypi_control && python3 puppy_responder.py"
```

Replace `82df` with the actual container ID (`docker ps`).

| Flag | Env var | Default | Description |
|------|---------|---------|-------------|
| `--broker` | `MQTT_BROKER` | `broker.emqx.io` | MQTT broker address |
| `--topic-prefix` | `TOPIC_PREFIX` | `emqx/hannover/demo` | MQTT topic prefix |
| `--image-topic` | `IMAGE_TOPIC` | `/usb_cam/image_raw` | ROS image topic to pull frames from |
| `--no-camera` | | off | Skip camera, pose-only inspection |
| `--bow-pitch` | | `-20.0` | Pitch angle (deg) for the bow view — negative = head down |
| `--bow-height` | | `-9.0` | Body height in cm while bowing |
| `--walk-speed` | | `8.0` | Forward walk speed in **cm/s** (Hiwonder Velocity.x) |
| `--walk-duration` | | `2.5` | Walk duration in seconds (~one body length at 8 cm/s) |
| `--turn-speed` | | `0.5` | Turn speed in rad/s (CCW positive; right turn uses `-speed`) |
| `--turn-duration` | | `2.0` | Turn duration in seconds (~90 degrees at 0.5 rad/s; tuned empirically) |
| `--return-turn-duration` | | `1.76` | Duration of the 90° turn pointing the dog back at the station (shorter to compensate for drift after sit/stand) |
| `--aboutface-duration` | | `2×return-turn` | Duration of the final 180° turn (defaults to `2 × --return-turn-duration` so both return turns share the same correction) |
| `--stand-height` | | `-10.0` | Stand pose height in cm (Hiwonder: negative) |
| `--x-shift` | | `-0.5` | Stand pose x_shift in cm (balance trim) |
| `--no-walk` | | off | Disable puppy_control velocity, stand/nod/sit only |

Movement uses Hiwonder's `puppy_control/Velocity` on `/puppy_control/velocity/autogait` (autogait picks Trot). Units: `x` is **cm/s**, `yaw_rate` is **rad/s with CCW positive**. A stand `Pose` is published at startup to arm the gait engine -- tune `--x-shift` if the dog drifts forward or back while walking. The script uses ROS1 rospy (Noetic) -- make sure `/opt/ros/noetic/setup.bash` is sourced before running, and that `usb_cam_node` is already publishing on `/usb_cam/image_raw`.

### `analyzer.py` -- AI Inspection Analyzer

Runs on the Mac Mini. Collects camera frames from the dog, classifies when `inspection_complete` arrives (or after a timeout). Runs YOLO v8n on the last frame (3 classes: `empty_bin`, `wrong_item`, `clear`) and publishes one result per inspection to `.../inspection/result` and `.../operator/alert`.

**Requirements:** Python 3, `paho-mqtt`, `opencv-python`, `numpy`, `ultralytics`

**Run (on Mac Mini):**

```bash
ssh runner@192.168.13.189
python analyzer.py
```

| Flag | Env var | Default | Description |
|------|---------|---------|-------------|
| `--broker` | `MQTT_BROKER` | `broker.emqx.io` | MQTT broker address |
| `--topic-prefix` | `TOPIC_PREFIX` | `emqx/hannover/demo` | MQTT topic prefix |
| `--model` | `YOLO_MODEL` | `hannover-best.pt` | Path to trained YOLO model |
| `--device` | `INFERENCE_DEVICE` | `mps` | Inference device (mps/cpu/cuda) |
| `--auto-resume` | | off | Auto-publish `.../arm/resume` after classification |
| `--resume-delay` | | `5.0` | Seconds to wait before auto-resume |
| `--mock` | | off | Random classification without YOLO (pipeline testing) |
| `--save-images` | | off | Save received JPEGs to directory (training data collection) |

**Testing the pipeline without a trained model:**

```bash
python analyzer.py --mock --auto-resume
```

**Collecting training data** -- run the demo loop with `--save-images`, then label the saved JPEGs:

```bash
python analyzer.py --mock --save-images ./training-data --auto-resume
```

## Demo Flow

1. Arm replays pick-and-place in a loop
2. Visitor removes object from source bin
3. Arm gripper closes on nothing -- arm returns to initial position, fault published to EMQX
4. PuppyPi receives fault, walks to source bin, captures photo, publishes to `.../dog/camera`
5. Analyzer receives image, runs YOLO -- publishes classification to `.../inspection/result` and recommendation to `.../operator/alert`
6. Dog nods, returns to rest
7. Resume command sent to `.../arm/resume` (auto-resume from analyzer, Rule Engine, or manual)
8. Arm resumes cycling

To resume manually: `mosquitto_pub -h <broker> -t "emqx/hannover/demo/arm/resume" -m "go"`
