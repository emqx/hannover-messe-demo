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
| `.../dog/battery` | Dog | Battery voltage / percent, published every `--battery-interval` seconds |
| `.../dog/command` | Dashboard → Dog | Manual commands: `{"type":"inspect"}` triggers a full dispatch, `{"type":"action","name":"wave.d6ac"}` plays a whitelisted action group |
| `.../inspection/result` | Analyzer | YOLO classification + confidence |
| `.../operator/alert` | Analyzer | Human-readable recommendation |

### Username on broker.emqx.io

The scripts connect to the public broker broker.emqx.io by default. It gives each username its own topic space, so all components must use the same username. Each script (`run.py`, `arm_bus.py`, `puppy_responder.py`, `analyzer.py`) takes it from `--username` or `MQTT_USERNAME`, or generates a random one, and prints it at start (`Username: emqx-...`). Pass the printed username to the other scripts, and set it in the dashboard settings. Use a unique, hard-to-guess username, for example a long random string.

## Components

### `run.py` -- Robotic Arm Controller

Drives the SO-101 arm through a pick-and-place loop. The recording (`demo5-clean`)
is split into four segments at frame indices: approach (0..199), grab (200..214),
transport (215..324), return (325..554). Approach and transport are replayed verbatim;
the grab and the failure return are synthesised programmatically so retries and
fault behaviour are fully tunable.

**Per cycle:**

1. **Approach** — replay frames 0..199 (only on the first cycle and after a fault;
   between successful cycles the arm stays hovering above the source bin).
2. **Grab retry loop** — for each `(pan, lift, elbow)` offset in `--retry-offsets`:
   1. Interpolate down from the hover pose to the bottom of the bin with the gripper
      open and the wrist curled inward (`--wrist-grab-offset`) so it doesn't catch
      the bin lip. The bottom pose is pushed `--extra-depth` deeper than the recording.
   2. Close the gripper over `--close-seconds`, then wait `--grip-settle-seconds`.
   3. Read gripper position. Above `--gripper-threshold` → success (something held).
   4. On failure, rise back to the hover pose (25° above the recorded pre-grab,
      already wrist-curled) before the next attempt.
3. **Success** — replay transport (frames 215..324), then `interp_via_raised`
   back to the pre-grab hover (rises +`--to-source-lift`° before swinging across
   so the gripper clears the bins).
4. **All retries failed** — publish fault, play the **first quarter** of the
   transport trajectory (matches the success motion so the audience sees the
   start of a deliver), then interpolate to home over `--fail-return-seconds`.
   Wait for a resume on `.../arm/resume`.

All playback (recorded frames and interpolations) uses monotonic-clock timing
so FPS stays locked even when computation overhead would otherwise drift.

**Requirements:** Python 3, `paho-mqtt`, `pandas`, `lerobot`

**Run (on Mac Mini):**

```bash
ssh runner@192.168.2.1
conda activate lerobot
cd ~/hannover-messe-demo
python run.py --broker 192.168.2.1 --fps 60
```

All options can be set via CLI flags or environment variables (CLI takes precedence):

| Flag | Env var | Default | Description |
|------|---------|---------|-------------|
| `--port` | `ROBOT_PORT` | `/dev/tty.usbmodem5B3E1199171` | USB serial port |
| `--broker` | `MQTT_BROKER` | `broker.emqx.io` | MQTT broker address |
| `--topic-prefix` | `TOPIC_PREFIX` | `emqx/hannover/demo` | MQTT topic prefix |
| `--username` | `MQTT_USERNAME` | random | MQTT username. Use the same one for all components |
| `--dataset` | `DATASET_PATH` | `./datasets/demo5-clean` (bundled) | Dataset directory |
| `--episode` | `EPISODE` | `0` | Episode to replay |
| `--approach-end` | — | `200` | First frame of grab segment |
| `--grab-end` | — | `215` | First frame of transport (= original grab bottom pose) |
| `--transport-end` | — | `325` | First frame of return |
| `--retry-offsets` | — | `0,5,0;10,7,0;-10,7,0;0,10,0` | `(pan,lift,elbow)` offsets in degrees, semicolon-separated. First attempt is centre. |
| `--gripper-threshold` | `GRIPPER_EMPTY_THRESHOLD` | `19.0` | Above this after close = something held |
| `--descend-seconds` | — | `0.5` | Open-gripper descent into bin |
| `--close-seconds` | — | `0.4` | Gripper close at bottom |
| `--grip-settle-seconds` | — | `0.5` | Wait after close before reading position |
| `--abort-seconds` | — | `1.0` | Rise back to hover between failed attempts |
| `--wrist-grab-offset` | — | `10.0` | Degrees to curl `wrist_flex` inward during descent |
| `--extra-depth` | — | `8.0` | Extra `shoulder_lift` to push deeper than the recording's bottom |
| `--to-source-seconds` | — | `1.5` | After success: drop pose → pre-grab hover |
| `--to-source-lift` | — | `30.0` | Lift raised during the cross-back so the gripper clears bins |
| `--fail-return-seconds` | — | `1.5` | After fault midpoint: trajectory midpoint → home |
| `--fps` | `FPS` | `30` | Playback frames per second (we run 60 in production) |
| `--debug` | `DEBUG=1` | off | Dry run: replay the entire raw episode logging gripper at every frame, then exit |

**Tuning the grab for a different object/bin:** start with `--retry-offsets`
(lateral coverage, in degrees of pan), `--extra-depth` (how deep into the bin),
`--gripper-threshold` (set just above what the gripper reads when closed on
nothing — use `--debug` to find it), and `--wrist-grab-offset` (how much to
angle the gripper inward to clear the bin lip).

### `puppy_responder.py` -- PuppyPi Fault Responder

Subscribes to the arm fault topic. On fault, the dog:

1. Stands up
2. Walks forward (`--walk-duration` seconds at `--walk-speed` cm/s, ~40 cm default)
3. Turns right 90° to face the source bin
4. Steps forward a small `--approach-duration` to get closer to the bin
5. Captures three photos at distinct viewpoints (all standing, body yaw only):
   - looking right
   - direct (straight ahead)
   - looking left
6. Sits down at the inspection point

The dog stays at the inspection point; an operator repositions it between cycles. An earlier version walked back to the station autonomously, but open-loop dead-reckoning accumulated too much drift to land on the starting mark reliably. The actual diagnosis comes from the analyzer on the Mac Mini.

Uses ROS1 `puppy_control/Velocity` (Hiwonder) on `/puppy_control/velocity/autogait` for walking and turning. Without the `puppypi` overlay sourced, walking is disabled and the responder only poses/nods in place.

**Run (SSH into Raspberry Pi, copy into the running container, execute):**

```bash
ssh pi@raspberrypi.local
docker cp puppy_responder.py puppypi:/home/ubuntu/software/puppypi_control/puppy_responder.py
docker exec -it puppypi /bin/bash -c "cd /home/ubuntu/software/puppypi_control && python3 puppy_responder.py"
```

(Container is named `puppypi`; use `docker ps` to confirm.)

**Run headless as a systemd service (survives reboots, auto-restarts on failure):**

The demo-tuned wrapper lives at `/home/ubuntu/software/puppypi_control/run_puppy_responder.sh` inside the container — it sources ROS Noetic + puppypi overlays, unbuffers Python stdout, and execs `puppy_responder.py` with the current demo flags (`--broker 192.168.2.1 --topic-prefix emqx/hannover/demo --turn-duration 1.92 --inspection-pitch 0 --walk-duration 5 --approach-duration 2`). Edit the wrapper to tweak flags, then `sudo systemctl restart puppy-responder`.

Systemd unit on the Pi host (one-time install):

```bash
ssh pi@raspberrypi.local 'sudo tee /etc/systemd/system/puppy-responder.service >/dev/null <<"EOF"
[Unit]
Description=Hannover Messe puppy_responder (MQTT fault-response dog)
After=docker.service
Requires=docker.service

[Service]
Type=simple
Restart=on-failure
RestartSec=5
ExecStartPre=/bin/bash -c "until /usr/bin/docker ps --format {{.Names}} | grep -qx puppypi; do sleep 2; done"
ExecStart=/usr/bin/docker exec puppypi /home/ubuntu/software/puppypi_control/run_puppy_responder.sh
ExecStop=-/usr/bin/docker exec puppypi pkill -f "python3 puppy_responder.py"
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload && sudo systemctl enable --now puppy-responder'
```

Day-to-day:

```bash
ssh pi@raspberrypi.local sudo journalctl -u puppy-responder -f     # follow logs
ssh pi@raspberrypi.local sudo systemctl restart puppy-responder    # restart
ssh pi@raspberrypi.local systemctl status puppy-responder          # status
```

The device-agent toolkit (`robotic-dog-device.service`, see `device-agent-toolkit-robotic-dog-*/README.md`) runs as a separate unit in the same container, talking to a different broker (`tenant-a.localdev.com`). Both can run concurrently — each is its own Python process with its own ROS node name.

| Flag | Env var | Default | Description |
|------|---------|---------|-------------|
| `--broker` | `MQTT_BROKER` | `broker.emqx.io` | MQTT broker address |
| `--topic-prefix` | `TOPIC_PREFIX` | `emqx/hannover/demo` | MQTT topic prefix |
| `--username` | `MQTT_USERNAME` | random | MQTT username. Use the same one for all components |
| `--image-topic` | `IMAGE_TOPIC` | `/usb_cam/image_raw` | ROS image topic to pull frames from |
| `--no-camera` | | off | Skip camera, pose-only inspection |
| `--look-turn-duration` | | `0.5` | Seconds to spin the body (at `--turn-speed`) for each look view. Hiwonder's `Pose.yaw` is a no-op, so we use the gait yaw_rate for a real micro-turn. |
| `--inspection-pitch` | | `0.0` | Pitch held across all 3 look views (negative = head down / bow). `0` disables the bow; set e.g. `-15` to re-enable. |
| `--walk-speed` | | `8.0` | Forward walk speed in **cm/s** (Hiwonder Velocity.x) |
| `--walk-duration` | | `5.0` | Walk duration in seconds (~40 cm at 8 cm/s) |
| `--approach-duration` | | `1.0` | After the right turn toward the bin, step forward this many seconds before photographing (~8 cm at 8 cm/s). `0` disables. |
| `--turn-speed` | | `0.5` | Turn speed in rad/s (CCW positive; right turn uses `-speed`) |
| `--turn-duration` | | `2.0` | Turn duration in seconds (~90 degrees at 0.5 rad/s; tuned empirically) |
| `--stand-height` | | `-10.0` | Stand pose height in cm (Hiwonder: negative) |
| `--x-shift` | | `-0.5` | Stand pose x_shift in cm (balance trim) |
| `--no-walk` | | off | Disable puppy_control velocity, stand/nod/sit only |
| `--capture-loop` | | off | Training-data mode: stand in place, capture 3 views per Enter press (no walking, no fault subscription) |
| `--capture-count` | | `0` | Capture-loop: stop after N cycles (0 = until Ctrl+C) |
| `--battery-interval` | | `10.0` | Seconds between `dog/battery` publishes (0 disables). Reads `/ros_robot_controller/battery` (2S LiPo mV). |

Movement uses Hiwonder's `puppy_control/Velocity` on `/puppy_control/velocity/autogait` (autogait picks Trot). Units: `x` is **cm/s**, `yaw_rate` is **rad/s with CCW positive**. A stand `Pose` is published at startup to arm the gait engine -- tune `--x-shift` if the dog drifts forward or back while walking. The script uses ROS1 rospy (Noetic) -- make sure `/opt/ros/noetic/setup.bash` is sourced before running, and that `usb_cam_node` is already publishing on `/usb_cam/image_raw`.

### `analyzer.py` -- AI Inspection Analyzer

Runs on the Mac Mini. Collects camera frames from the dog, classifies when `inspection_complete` arrives (or after a timeout). Runs YOLO v8n on the last frame (3 classes: `empty_bin`, `wrong_item`, `clear`) and publishes one result per inspection to `.../inspection/result` and `.../operator/alert`.

**Requirements:** Python 3, `paho-mqtt`, plus `ultralytics` if using a YOLO model (not needed for `--mock` or `--claude`). `claude` CLI on `PATH` for `--claude` mode.

**Frame storage:** each inspection writes its JPEGs to a fresh `/tmp/hmd-analyzer-<ts>-xxxx/` directory. Classifiers operate on file paths, so nothing is decoded/re-encoded in memory and the frames stay around for debugging. With `--save-images DIR`, each incoming frame is additionally copied into that directory (unlabeled) for training-data collection.

**Run (on Mac Mini):**

```bash
ssh runner@192.168.2.1
python analyzer.py
```

| Flag | Env var | Default | Description |
|------|---------|---------|-------------|
| `--broker` | `MQTT_BROKER` | `broker.emqx.io` | MQTT broker address |
| `--topic-prefix` | `TOPIC_PREFIX` | `emqx/hannover/demo` | MQTT topic prefix |
| `--username` | `MQTT_USERNAME` | random | MQTT username. Use the same one for all components |
| `--model` | `YOLO_MODEL` | `hannover-best.pt` | Path to trained YOLO model |
| `--device` | `INFERENCE_DEVICE` | `mps` | Inference device (mps/cpu/cuda) |
| `--auto-resume` | | off | Auto-publish `.../arm/resume` after classification |
| `--resume-delay` | | `5.0` | Seconds to wait before auto-resume |
| `--mock` | | off | Random classification without YOLO (pipeline testing) |
| `--claude` | | off | Classify via `claude -p` CLI (no local model needed, sends all 3 frames per inspection) |
| `--claude-timeout` | | `60.0` | Seconds to wait for `claude -p` to return |
| `--save-images` | | off | Save received JPEGs to directory (training data collection) |

**Testing the pipeline without a trained model:**

```bash
python analyzer.py --mock --auto-resume
```

**Classifying with Claude (no model training required):**

```bash
python analyzer.py --claude --auto-resume
```

Sends all three camera views per inspection to `claude -p` with a structured prompt and parses the JSON reply (`{"classification": ..., "confidence": ..., "reasoning": ...}`). Slower than YOLO (~a few seconds per call) but no model to train and it can reason across all three views at once. Requires the `claude` CLI on `PATH`.

## Collecting a Training Dataset

The fastest way to gather classifier training data is to put the dog in `--capture-loop` mode (no walking, no fault subscription) and let it shoot the 3-view inspection on demand. The analyzer's `--save-images` writes every JPEG it receives to disk.

### 1. Stage three physical scenarios

Pick the three classes you want to discriminate. The defaults baked into `analyzer.py` are:

- **`empty_bin`** -- bin is empty (or contains too few items for the gripper to grab)
- **`wrong_item`** -- bin contains foreign objects (wrong color/shape, trash, tools)
- **`clear`** -- bin is well-stocked with the correct parts (used when the arm faults transiently on a good bin)

Position the dog at its inspection point, facing the bin, the same way it ends up after the production walk + turn. This keeps the training distribution aligned with runtime input.

### 2. Start the analyzer in collection mode (Mac Mini)

One folder per class. Stop and restart between classes so each class lands in its own directory:

```bash
python analyzer.py \
  --broker broker.emqx.io \
  --username <your-username> \
  --topic-prefix emqx/hannover/demo \
  --mock \
  --save-images ./training-data/empty_bin
```

Use the same `<your-username>` for the analyzer and the dog. `--mock` skips YOLO (you don't have a model yet). Each received frame is written as `./training-data/<class>/<timestamp>.jpg`.

### 3. Start the dog in capture-loop mode (Pi container)

```bash
docker exec -it 82df bash -c "source /opt/ros/noetic/setup.bash && \
  source /home/ubuntu/puppypi/devel/setup.bash && \
  cd /home/ubuntu/software/puppypi_control && \
  python3 puppy_responder.py \
    --broker broker.emqx.io \
    --username <your-username> \
    --topic-prefix emqx/hannover/demo \
    --capture-loop"
```

Each Enter press makes the dog perform the full 3-view inspection (direct, bow, sit) and publish 3 JPEGs to `dog/camera`. The analyzer's `--save-images` saves them automatically. Use `--capture-count 20` to auto-stop after 20 cycles.

### 4. Cycle through the scenarios

Per scenario, aim for **~20 cycles = ~60 photos per class** (the 3 distinct dog poses give natural variation per cycle):

1. Stage the bin for the current class.
2. Press Enter on the Pi terminal -- 3 frames published.
3. Re-stage with slight variations (move items around, change lighting) -- press Enter again.
4. After ~20 cycles, Ctrl+C the analyzer, restart it pointing at the next class folder, then move on to the next bin scenario.

For the **`clear`** class the arm normally won't fault on a healthy bin -- since you're using `--capture-loop` you don't need a fault to trigger anything; just stage a clean, full bin and capture as usual.

### 5. Cull and reorganize for YOLO classification training

YOLOv8 classification expects `train/<class>/*.jpg` and `val/<class>/*.jpg`:

```bash
cd training-data
python - <<'EOF'
import os, glob, random, shutil
random.seed(0)
for cls in ["empty_bin", "wrong_item", "clear"]:
    files = sorted(glob.glob(f"{cls}/*.jpg"))
    random.shuffle(files)
    split = int(len(files) * 0.8)
    for d in ("train", "val"):
        os.makedirs(f"dataset/{d}/{cls}", exist_ok=True)
    for f in files[:split]:
        shutil.copy(f, f"dataset/train/{cls}/")
    for f in files[split:]:
        shutil.copy(f, f"dataset/val/{cls}/")
EOF
```

Skim each folder first and delete blurry, occluded, or ambiguous frames before splitting.

### 6. Train

```bash
pip install ultralytics
yolo classify train data=./dataset model=yolov8n-cls.pt epochs=50 imgsz=224
```

Best weights land at `runs/classify/train*/weights/best.pt`.

### 7. Deploy

```bash
cp runs/classify/train/weights/best.pt ./hannover-best.pt
python analyzer.py --broker broker.emqx.io --username <your-username> \
  --topic-prefix emqx/hannover/demo --model hannover-best.pt --auto-resume
```

Drop `--mock`. If a class is consistently misclassified, repeat the capture loop for that scenario and retrain.

### `dashboard.html` -- Live Operator Dashboard

Single-file HTML page. Open it in a browser to see component status, the last three photos the dog published, and the operator recommendation in real time. No backend -- it connects directly to the MQTT broker over WebSockets.

```bash
open dashboard.html
# or
python3 -m http.server 8000   # then visit http://localhost:8000/dashboard.html
```

The broker and topic prefix can be configured two ways:

1. **Settings modal** (gear icon in the header) — lets you set broker URL, topic prefix, username, and password. Saved to `localStorage`. Click **Save & connect** to tear down the current MQTT client and reconnect with the new settings.
2. **URL query string** — overrides the stored values on next load:
   ```
   dashboard.html?broker=wss://broker.emqx.io:8084/mqtt&prefix=emqx/hannover/demo
   ```
   The query string does not set the username. With broker.emqx.io, set the username that the scripts print in the Settings modal.

The broker URL supports `ws://` (plain) and `wss://` (TLS). For private brokers with self-signed TLS certificates, trust the CA at the OS or browser level first — the browser's TLS stack can't be overridden from JavaScript.

What it shows:
- Connection status (top right) with the active topic prefix.
- Three status cards (Arm / Dog / Analyzer) with a colored dot: green idle, yellow in-progress, red fault.
- Operator recommendation banner, colored by classification (`empty_bin` red, `wrong_item` yellow, `clear` green).
- Three live photo slots (right / direct / left), reset on each `dog/status: dispatch_started`.
- Rolling event log (last 40 messages).

## Services on the Mac Mini

Three components run as user-level `launchd` agents on the Mac Mini (`runner@10.72.44.4` over upstream WiFi, or `runner@192.168.2.1` from the booth LAN). They start at login, auto-restart on crash (`KeepAlive`, `ThrottleInterval=10`), and log to `/tmp/hmd-*.log`. The arm agent is marked `ProcessType=Interactive` with `Nice=-5` so macOS schedules it on a performance core — without this, a user LaunchAgent is treated as a background daemon and the 60 FPS servo loop runs noticeably slowly.

| Service | Plist | Command | Log |
|---------|-------|---------|-----|
| `com.hmd.arm` | `~/Library/LaunchAgents/com.hmd.arm.plist` | `python run.py --broker 192.168.2.1 --fps 60` (uses bundled `./datasets/demo5-clean`) | `/tmp/hmd-arm.log` |
| `com.hmd.analyzer` | `~/Library/LaunchAgents/com.hmd.analyzer.plist` | `python analyzer.py --broker 192.168.2.1 --claude` | `/tmp/hmd-analyzer.log` |
| `com.hmd.dashboard` | `~/Library/LaunchAgents/com.hmd.dashboard.plist` | `python3 -m http.server 8000 --bind 0.0.0.0` | `/tmp/hmd-dashboard.log` |

All three use the `lerobot` conda env Python at `/Users/runner/miniconda3/envs/lerobot/bin/python` (except the dashboard, which only needs system `python3`). The analyzer plist puts `/Users/runner/.local/bin` on `PATH` so the `claude` CLI is findable.

Day-to-day:

```bash
# Status
ssh runner@192.168.2.1 'launchctl list | grep hmd'

# Follow a log
ssh runner@192.168.2.1 'tail -f /tmp/hmd-arm.log'

# Restart one service
ssh runner@192.168.2.1 'launchctl kickstart -k gui/$(id -u)/com.hmd.arm'

# Stop / start (pick up plist edits)
ssh runner@192.168.2.1 'launchctl unload ~/Library/LaunchAgents/com.hmd.arm.plist'
ssh runner@192.168.2.1 'launchctl load   ~/Library/LaunchAgents/com.hmd.arm.plist'
```

Edit the plist, then `unload`+`load` to pick up the change — `launchctl kickstart` only restarts the existing definition.

The dashboard is reachable on the booth LAN at `http://192.168.2.1:8000/dashboard.html`. It connects directly to the MQTT broker over WebSockets (see `dashboard.html` for its settings modal).

## Demo Flow

1. Arm replays pick-and-place in a loop
2. Visitor removes object from source bin
3. Arm gripper closes on nothing -- arm returns to initial position, fault published to EMQX
4. PuppyPi receives fault, walks to source bin, captures photo, publishes to `.../dog/camera`
5. Analyzer receives image, runs YOLO -- publishes classification to `.../inspection/result` and recommendation to `.../operator/alert`
6. Dog nods, returns to rest
7. Resume command sent to `.../arm/resume` (auto-resume from analyzer, Rule Engine, or manual)
8. Arm resumes cycling

To resume manually: `mosquitto_pub -h <broker> -u <username> -t "emqx/hannover/demo/arm/resume" -m "go"`

## Operator Manual

### Daily startup

1. Power on the Mac Mini, GL.iNet travel router, arm, and PuppyPi. The three Mac services and the PuppyPi `puppy-responder.service` start automatically at boot.
2. Verify the broker: the travel router runs the Mac Mini on `192.168.2.1`; EMQX is started by `homebrew.mxcl.emqx@6` at boot.
3. Open `http://192.168.2.1:8000/dashboard.html` on the booth laptop. Confirm green dots on Arm, Dog, Analyzer and that the battery card is populated.
4. Place the PuppyPi on its starting mark, facing the arm.

The arm will begin its pick-and-place loop immediately and publish a fault the first time the bin is empty.

### Between cycles

The dog stays at the inspection point after photographing — it does **not** autonomously return to the station. Pick it up and place it back on the starting mark before the next fault, or press **Inspect** on the dashboard to dispatch it again from wherever it is.

### Resetting the arm manually

If the arm is paused waiting on `arm/resume` and the analyzer didn't auto-resume (it shouldn't — the plist has no `--auto-resume`), click **Resume arm** on the dashboard, or:

```bash
mosquitto_pub -h 192.168.2.1 -t "emqx/hannover/demo/arm/resume" -m "go"
```

### If the arm stops moving or moves very slowly

Almost always one of:

- **Gripper (motor ID 6) disconnected.** Symptom in `/tmp/hmd-arm.log`: `Missing motor IDs: - 6`. Re-seat the daisy-chain connector between wrist-roll and gripper on both ends, then `launchctl kickstart -k gui/$(id -u)/com.hmd.arm`.
- **All motors missing (`{}` in log).** USB cable popped out, or the 12 V supply dropped. Reconnect and restart the arm service.
- **Service throttled to efficiency cores.** Symptom: arm runs at a crawl, log shows normal cycles just very slow. Confirm the plist still has `<key>ProcessType</key><string>Interactive</string>` and reload; `launchctl print gui/$(id -u)/com.hmd.arm | grep spawn` should say `spawn type = interactive (4)`.

### If the dog won't join the booth WiFi

The PuppyPi's WiFi config lives at `/home/pi/hiwonder-toolbox/wifi_conf.py`:

- `WIFI_MODE = 2` → station mode, uses `WIFI_STA_SSID` / `WIFI_STA_PASSWORD`.
- `WIFI_MODE = 1` → AP mode, broadcasts `HW-<8-char-CPU-ID>` with password `hiwonder`.

When packing/shipping or moving between venues, switch to AP mode so the dog is always reachable without knowing the next network's SSID in advance:

```bash
ssh pi@raspberrypi.local "sudo sed -i 's/^WIFI_MODE = 2/WIFI_MODE = 1/' /home/pi/hiwonder-toolbox/wifi_conf.py && sudo reboot"
```

At the venue, connect a laptop to the dog's AP, SSH in, edit the file back to `WIFI_MODE = 2` with the correct SSID/password, and reboot.

### Shutdown

Services will still be running when you power-cycle; no graceful shutdown is required. If you want to stop everything cleanly:

```bash
ssh runner@192.168.2.1 '
  launchctl unload ~/Library/LaunchAgents/com.hmd.arm.plist
  launchctl unload ~/Library/LaunchAgents/com.hmd.analyzer.plist
  launchctl unload ~/Library/LaunchAgents/com.hmd.dashboard.plist
'
ssh pi@raspberrypi.local 'sudo systemctl stop puppy-responder'
```

Power off the arm's 12 V supply before disconnecting servos, and put the dog on its charger.
