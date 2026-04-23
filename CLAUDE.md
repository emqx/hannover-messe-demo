# Hannover Messe Demo — Project Context

A trade-show demo: an SO-101 robotic arm runs a pick-and-place loop. When a pick fails, the arm publishes a fault to EMQX; a PuppyPi robot dog is dispatched to inspect the source bin, takes three photos, and sends them to an AI analyzer (YOLO or Claude CLI). Results go to a browser dashboard.

The full architecture, components, and operator manual live in `README.md`. This file is a quick orientation for working in the repo.

## Topology (booth)

- **Mac Mini** — `runner@10.72.44.4` over upstream WiFi (en1), `runner@192.168.2.1` from the booth LAN (en0). Acts as enterprise-WiFi NAT gateway: `pfctl` + `dnsmasq`, `net.inet.ip.forwarding=1` persisted via `/Library/LaunchDaemons/com.hmd.ip-forward.plist`. Hosts EMQX broker (`192.168.2.1:1883` TCP, `:8083` WebSocket), the arm controller, the analyzer, and the dashboard HTTP server.
- **GL.iNet travel router** — WAN on Mac's en0 (DHCP from dnsmasq), LAN `192.168.8.0/24`. Devices on the booth LAN reach EMQX via the Mac.
- **PuppyPi** — `192.168.8.242`, runs ROS1 Noetic in Docker. The fault responder lives at `/home/ubuntu/software/puppypi_control/run_puppy_responder.sh` inside the container, run as `puppy-responder.service`.

## Mac Mini services

User LaunchAgents at `~/Library/LaunchAgents/`:

- `com.hmd.arm-bus.plist` → `arm_bus.py` (owns the SO-101 USB; MQTT harness). **This is the only service that touches the servo bus.** `ProcessType=Interactive`, `Nice=-5` are required; without them, the 60 FPS servo loop crawls.
- `com.hmd.arm.plist` → `run.py` (pick-and-place cycle controller). MQTT-only client of `arm_bus`. No USB, no CPU priority needed.
- `com.hmd.analyzer.plist` → `analyzer.py`. `EnvironmentVariables.PATH` must include `/Users/runner/.local/bin` so the `claude` CLI is found.
- `com.hmd.dashboard.plist` → `python3 -m http.server 8000`.

Plist templates are kept in `launchd/` in the repo so they're versioned alongside the code that depends on them.

System LaunchDaemons at `/Library/LaunchDaemons/`:

- `com.hmd.nat.plist` — loads the pf anchor at boot.
- `com.hmd.ip-forward.plist` — sets `net.inet.ip.forwarding=1` at boot (macOS doesn't honour `/etc/sysctl.conf`).
- `homebrew.mxcl.dnsmasq.plist`, `homebrew.mxcl.emqx@6` — DHCP and broker.

All `python` invocations on the Mac Mini use `/Users/runner/miniconda3/envs/lerobot/bin/python` (the `lerobot` conda env).

## The arm: `arm_bus.py` + `run.py`

**Two-process architecture.** `arm_bus.py` owns the USB connection to the SO-101 and exposes an MQTT command surface (`arm/cmd`, `arm/result`, `arm/state`, `arm/health`) under `--topic-prefix`. `run.py` is a pure MQTT client that drives the pick-and-place cycle by sending `move` and `play` commands to the harness. The device-agent (separate repo at `~/work/device-agent`) uses the same protocol. Only `arm_bus` opens `/dev/tty.usbmodem...`.

Protocol (all under `{prefix}/`):
- `arm/cmd` ← `{op: "move"|"play"|"stop", id, ...}` — clients send commands with correlation IDs
- `arm/result` → `{id, ok, elapsed_s, [error]}` — harness publishes per-command outcomes
- `arm/state` → `{positions: {motor.pos: ...}, ts}` — retained pose stream (commanded during motion, actual when idle at 10 Hz)
- `arm/health` → `{bus_connected, ts}` — retained health flag

The recorded episode `demo5-clean` (bundled at `datasets/demo5-clean/`) is split at frame indices into approach (0..199), grab (200..214), transport (215..324), return (325..554). **Approach and transport are replayed verbatim** from the parquet via `play`. **Grab, between-retry rise, and failure return are synthesised programmatically** in `run.py` and sent as `move` commands. Do not edit the parquet to change grab behaviour.

Key `run.py` flags (full table in README): `--retry-offsets`, `--gripper-threshold`, `--descend-seconds`, `--close-seconds`, `--grip-settle-seconds`, `--wrist-grab-offset`, `--extra-depth`, `--fail-return-seconds`.

`run.py` blocks on each `arm/result` message before issuing the next command — motions are strictly serial. `--cmd-timeout` (default 30s) is the safety net if the harness dies mid-motion.

## Recurring gotchas

- **Motor 6 (gripper) missing on connect** — `Missing motor IDs: - 6` in `/tmp/hmd-arm.log`. The daisy-chain connector between wrist-roll and gripper is loose. Reseat both ends; KeepAlive auto-retries every 10s, so no manual restart is needed once the connector is fixed.
- **Battery telemetry stops** — `ros_robot_controller` node hangs. Restart the ROS launch inside the puppypi container, then `systemctl restart puppy-responder`.
- **Dashboard hangs on load** — almost always the broker default. Local copy of `mqtt.min.js` and a local-broker default with `connectTimeout: 5000` are bundled to avoid this; check those if it regresses.

## Deploying changes

For `run.py` (cycle controller, no USB):
```bash
scp run.py runner@10.72.44.4:~/hannover-messe-demo/run.py
ssh runner@10.72.44.4 'launchctl unload ~/Library/LaunchAgents/com.hmd.arm.plist; sleep 1; launchctl load ~/Library/LaunchAgents/com.hmd.arm.plist; sleep 3; tail -10 /tmp/hmd-arm.log'
```

For `arm_bus.py` (USB owner — restart drops servo bus briefly):
```bash
scp arm_bus.py runner@10.72.44.4:~/hannover-messe-demo/arm_bus.py
ssh runner@10.72.44.4 'launchctl unload ~/Library/LaunchAgents/com.hmd.arm-bus.plist; sleep 1; launchctl load ~/Library/LaunchAgents/com.hmd.arm-bus.plist; sleep 3; tail -10 /tmp/hmd-arm-bus.log'
```

When restarting `arm_bus`, `run.py` will hit `--cmd-timeout` on its in-flight command. KeepAlive will restart `run.py` and it'll pick up where it left off (re-doing the approach because `at_source = False` at startup).

If you change a `run.py` default that's also hardcoded as a flag in the plist, update both. Plist templates are in `launchd/`.
