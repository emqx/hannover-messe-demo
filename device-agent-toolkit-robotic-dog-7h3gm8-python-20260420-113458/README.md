# Robotic Dog — Device Toolkit

Generated local device toolkit for Device Agent.

- Runtime: Python
- Namespace: tenant-a
- Product ID: robotic-dog-7h3gm8
- Default device ID: robotic-dog-7h3gm8-local-20260420113451

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your broker and credentials
python3 src/main.py
```

Or via the wrapper, which also sources ROS Noetic + puppypi overlays when present (so real action groups and battery telemetry work on the PuppyPi):

```bash
./run.sh
```

## Deploy to PuppyPi

The toolkit runs inside the PuppyPi's ROS1 Noetic container (named `puppypi`). Install path used in the demo: `/home/ubuntu/software/puppypi_control/device-agent-toolkit-robotic-dog-7h3gm8-python-20260420-113458/`.

### First-time install

```bash
# 1. copy the bundle into the container
scp -r . pi@raspberrypi.local:/tmp/bundle
ssh pi@raspberrypi.local docker cp \
  /tmp/bundle puppypi:/home/ubuntu/software/puppypi_control/device-agent-toolkit-robotic-dog-7h3gm8-python-20260420-113458

# 2. configure + install
ssh pi@raspberrypi.local docker exec puppypi bash -lc "\
  cd /home/ubuntu/software/puppypi_control/device-agent-toolkit-robotic-dog-7h3gm8-python-20260420-113458 && \
  cp -n .env.example .env && \
  python3 -m pip install -r requirements.txt"
# edit .env inside the container with broker/credentials
```

### `.env` notes

- `MQTT_HOST_ALIASES` — `run.sh` appends these lines to `/etc/hosts` at each launch, because Docker regenerates that file on every container restart. Values with spaces **must be quoted** (bash sources the file). Semicolon-separate multiple entries.
  ```env
  MQTT_HOST_ALIASES="192.168.1.125 tenant-a.localdev.com"
  # or: MQTT_HOST_ALIASES="192.168.1.125 tenant-a.localdev.com;10.0.0.2 emqx.internal"
  ```
- `MQTT_CLIENT_ID` — `main.py` always appends a `Date.now()` suffix so two processes can't collide on the same MQTT client id. The value in `.env` is the **base**; the actual id is `<base>/<epoch-ms>`.
- `load_dotenv(override=True)` — the `.env` file wins over any pre-exported shell env vars.

### Run as a systemd service (laptop-less)

Keeps the toolkit alive across reboots, crashes, and network flaps. The wrapper `run.sh` handles overlay sourcing, `/etc/hosts` aliases, `.env`, and unbuffered Python stdout (so logs appear live under `journalctl`).

```bash
# One-time unit install on the Pi host
ssh pi@raspberrypi.local 'sudo tee /etc/systemd/system/robotic-dog-device.service >/dev/null <<"EOF"
[Unit]
Description=Robotic Dog device-agent toolkit (runs inside puppypi container)
After=docker.service
Requires=docker.service

[Service]
Type=simple
Restart=on-failure
RestartSec=5
ExecStartPre=/bin/bash -c "until /usr/bin/docker ps --format {{.Names}} | grep -qx puppypi; do sleep 2; done"
ExecStart=/usr/bin/docker exec puppypi /home/ubuntu/software/puppypi_control/device-agent-toolkit-robotic-dog-7h3gm8-python-20260420-113458/run.sh
ExecStop=-/usr/bin/docker exec puppypi pkill -f "python3 src/main.py"
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload && sudo systemctl enable --now robotic-dog-device'
```

Day-to-day:

```bash
ssh pi@raspberrypi.local sudo journalctl -u robotic-dog-device -f      # follow logs
ssh pi@raspberrypi.local sudo systemctl restart robotic-dog-device     # restart
ssh pi@raspberrypi.local systemctl status robotic-dog-device           # status
```

Code update + redeploy:

```bash
scp -r . pi@raspberrypi.local:/tmp/bundle
ssh pi@raspberrypi.local 'docker cp /tmp/bundle/. puppypi:/home/ubuntu/software/puppypi_control/device-agent-toolkit-robotic-dog-7h3gm8-python-20260420-113458/ && \
  sudo systemctl restart robotic-dog-device'
```

The toolkit and `puppy_responder.py` run side-by-side in the same container as independent processes — each calls `rospy.init_node()` under a different node name.

## Product model

### Commands

- `sit`: Move the robot dog into a sitting posture.. Params: none.
- `stand`: Move the robot dog into a standing posture.. Params: none.
- `wave`: Make the robot dog wave.. Params: none.
- `bow`: Make the robot dog bow.. Params: none.
- `nod`: Make the robot dog nod.. Params: none.
- `shake_hands`: Make the robot dog shake hands.. Params: none.
- `shake_head`: Make the robot dog shake its head.. Params: none.
- `stretch`: Make the robot dog stretch.. Params: none.
- `push_up`: Make the robot dog perform a push-up trick.. Params: none.
- `jump`: Make the robot dog jump.. Params: none.
- `moonwalk`: Make the robot dog perform a moonwalk trick.. Params: none.
- `lie_down`: Move the robot dog into a lying-down posture.. Params: none.

### Telemetry

- `status`: Current posture or operating status of the robot dog.. Type: string. Default: "standing".
- `battery_level`: Remaining battery level as a percentage.. Type: number. Default: 86.5.
- `fault_state`: Current fault state of the robot dog.. Type: string. Default: "normal".

### Events

- `fault_reported`: error. Raised when the robot dog detects or reports a fault.. Payload fields: fault_code (string, required), fault_message (string, required).

## Files to focus on

- `src/device.py` — refine spec-driven command handling, state changes, and event emission.
- `src/main.py` — runtime startup and env wiring.
- `device-spec.json` — source of truth for commands, telemetry fields, and events.
