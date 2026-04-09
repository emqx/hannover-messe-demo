# Hannover Messe EMQX Demo

A robotic arm runs a pick-and-place cycle. When a visitor empties the source bin, the arm fails to pick and publishes a fault to EMQX. The EMQX Rule Engine dispatches a PuppyPi robot dog to inspect the source area. The dog walks over, inspects, and publishes a diagnosis -- all coordinated through MQTT.

*"The arm knows something broke. The robot dog figures out why. EMQX connects them."*

## Architecture

```
SO-101 Arm (USB) ──► Mac Mini (EMQX broker) ◄── PuppyPi Dog (WiFi/MQTT)
       │                    │                         │
   pick fails          Rule Engine              walk + inspect
       │              fault → dispatch                │
       └──► arm/fault ──────────────────► arm/fault ──┘
                            │
                     dog/status (diagnosis)
```

- **SO-101 Arm** -- 6-DOF robotic arm, servo feedback only (no camera). Detects *that* the pick failed, not *why*.
- **PuppyPi Dog** -- Raspberry Pi 5 quadruped running ROS in Docker. Dispatched to physically inspect the source bin.
- **EMQX** -- MQTT broker with Rule Engine orchestrating fault → dispatch → inspect → diagnose.

## MQTT Topics

| Topic | Publisher | Purpose |
|-------|-----------|---------|
| `.../arm/fault` | Arm | Pick failure detected |
| `.../arm/telemetry` | Arm | Successful pick cycle |
| `.../arm/resume` | Operator / Rule Engine | Resume arm after fault |
| `.../dog/status` | Dog | Dispatch ack, inspection result |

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

Subscribes to the arm fault topic. On fault, the dog stands up, walks to the inspection point, nods (inspects), publishes a diagnosis, and sits back down.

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

## Demo Flow

1. Arm replays pick-and-place in a loop
2. Visitor removes object from source bin
3. Arm gripper closes on nothing -- arm returns to initial position, fault published to EMQX
4. PuppyPi receives fault, walks to source bin, inspects
5. Dog publishes diagnosis (`source_bin_empty`), returns to rest
6. Resume command sent to `.../arm/resume` (via Rule Engine, dashboard button, or CLI)
7. Arm resumes cycling

To resume manually: `mosquitto_pub -h <broker> -t "emqx/hannover/demo/arm/resume" -m "go"`
