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
| `factory-.../arm/fault` | Arm | Pick failure detected |
| `factory-.../arm/telemetry` | Arm | Successful pick cycle |
| `factory-.../dog/status` | Dog | Dispatch ack, inspection result |

## Components

### `run.py` -- Robotic Arm Controller

Replays a recorded pick-and-place episode on the SO-101 arm in a loop. At a configured step, checks the gripper position -- if the gripper closed on nothing (below threshold), publishes a fault to EMQX.

**Requirements:** Python 3, `paho-mqtt`, `pandas`, `lerobot`

**Run (on Mac Mini):**

```bash
ssh runner@192.168.13.189
cd ~/lerobot
conda activate lerobot
python run.py
```

**Configuration (in-file constants):**

| Constant | Description |
|----------|-------------|
| `ROBOT_PORT` | USB serial port for the SO-101 |
| `MQTT_BROKER` | EMQX broker address |
| `EPISODE` | Which recorded episode to replay |
| `GRIPPER_CHECK_STEP` | Step number to check gripper state |
| `GRIPPER_EMPTY_THRESHOLD` | Gripper position below this = failed pick |
| `START_STEP` / `END_STEP` | Trim the replay range |

### `puppy_responder.py` -- PuppyPi Fault Responder

Subscribes to the arm fault topic. On fault, the dog stands up, walks to the inspection point, nods (inspects), publishes a diagnosis, and sits back down.

**Run (SSH into Raspberry Pi, copy into the running container, execute):**

```bash
ssh pi@raspberrypi.local
docker cp puppy_responder.py 82df:/home/ubuntu/software/puppypi_control/puppy_responder.py
docker exec -it 82df /bin/bash -c "cd /home/ubuntu/software/puppypi_control && python3 puppy_responder.py"
```

Replace `82df` with the actual container ID (`docker ps`).

## Demo Flow

1. Arm replays pick-and-place in a loop
2. Visitor removes object from source bin
3. Arm gripper closes on nothing -- fault published to EMQX
4. PuppyPi receives fault, walks to source bin, inspects
5. Dog publishes diagnosis (`source_bin_empty`), returns to rest
6. Cycle repeats
