# Hannover Messe Demo — Project Context

A trade-show demo: an SO-101 robotic arm runs a pick-and-place loop. When a pick fails, the arm publishes a fault to EMQX; a PuppyPi robot dog is dispatched to inspect the source bin, takes three photos, and sends them to an AI analyzer (YOLO or Claude CLI). Results go to a browser dashboard.

The full architecture, components, and operator manual live in `README.md`. This file is a quick orientation for working in the repo.

## Topology (booth)

- **Mac Mini** — `runner@10.72.44.4` over upstream WiFi (en1), `runner@192.168.2.1` from the booth LAN (en0). Acts as enterprise-WiFi NAT gateway: `pfctl` + `dnsmasq`, `net.inet.ip.forwarding=1` persisted via `/Library/LaunchDaemons/com.hmd.ip-forward.plist`. Hosts EMQX broker (`192.168.2.1:1883` TCP, `:8083` WebSocket), the arm controller, the analyzer, and the dashboard HTTP server.
- **GL.iNet travel router** — WAN on Mac's en0 (DHCP from dnsmasq), LAN `192.168.8.0/24`. Devices on the booth LAN reach EMQX via the Mac.
- **PuppyPi** — `192.168.8.242`, runs ROS1 Noetic in Docker. The fault responder lives at `/home/ubuntu/software/puppypi_control/run_puppy_responder.sh` inside the container, run as `puppy-responder.service`.

## Mac Mini services

User LaunchAgents at `~/Library/LaunchAgents/`:

- `com.hmd.arm.plist` → `run.py` (the arm controller). `ProcessType=Interactive`, `Nice=-5` are required; without them, macOS schedules the user agent as a background daemon and the 60 FPS servo loop crawls.
- `com.hmd.analyzer.plist` → `analyzer.py`. `EnvironmentVariables.PATH` must include `/Users/runner/.local/bin` so the `claude` CLI is found.
- `com.hmd.dashboard.plist` → `python3 -m http.server 8000`.

System LaunchDaemons at `/Library/LaunchDaemons/`:

- `com.hmd.nat.plist` — loads the pf anchor at boot.
- `com.hmd.ip-forward.plist` — sets `net.inet.ip.forwarding=1` at boot (macOS doesn't honour `/etc/sysctl.conf`).
- `homebrew.mxcl.dnsmasq.plist`, `homebrew.mxcl.emqx@6` — DHCP and broker.

All `python` invocations on the Mac Mini use `/Users/runner/miniconda3/envs/lerobot/bin/python` (the `lerobot` conda env).

## The arm: `run.py`

The recorded episode `demo5-clean` is split into four segments at frame indices: approach (0..199), grab (200..214), transport (215..324), return (325..554). **Approach and transport are replayed verbatim** from the parquet. **The grab and the failure return are synthesised programmatically** so retries, depth, and fault visuals are tunable via flags — do not edit the parquet to change grab behaviour.

Key flags (full table in README): `--retry-offsets`, `--gripper-threshold`, `--descend-seconds`, `--close-seconds`, `--grip-settle-seconds`, `--wrist-grab-offset`, `--extra-depth`, `--fail-return-seconds`.

All playback uses monotonic-clock timing (in `play()`, `interp_to()`) so FPS stays locked when computation overhead would otherwise drift.

## Recurring gotchas

- **Motor 6 (gripper) missing on connect** — `Missing motor IDs: - 6` in `/tmp/hmd-arm.log`. The daisy-chain connector between wrist-roll and gripper is loose. Reseat both ends; KeepAlive auto-retries every 10s, so no manual restart is needed once the connector is fixed.
- **Battery telemetry stops** — `ros_robot_controller` node hangs. Restart the ROS launch inside the puppypi container, then `systemctl restart puppy-responder`.
- **Dashboard hangs on load** — almost always the broker default. Local copy of `mqtt.min.js` and a local-broker default with `connectTimeout: 5000` are bundled to avoid this; check those if it regresses.

## Deploying a `run.py` change

```bash
scp run.py runner@10.72.44.4:~/hannover-messe-demo/run.py
ssh runner@10.72.44.4 'launchctl unload ~/Library/LaunchAgents/com.hmd.arm.plist; sleep 1; launchctl load ~/Library/LaunchAgents/com.hmd.arm.plist; sleep 3; tail -10 /tmp/hmd-arm.log'
```

The plist hardcodes some `run.py` flags; remember to update both the file and the plist if you change a default that's also passed explicitly.
