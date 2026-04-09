# EMQX production cell inspection demo for Hannover Messe

**A robotic arm runs a pick-and-place cycle inside a floor arena. A visitor empties the source bin. The arm fails to pick, publishes a fault to EMQX -- but it does not know why. The Rule Engine dispatches a robot dog across the arena to inspect the source area. The dog walks there, its camera classifies the root cause, and the diagnosis appears on screen in seconds.** One SO-101 arm, one PuppyPi robot dog, a Mac Mini running EMQX and edge AI, and a layer of simulated endpoints -- all on an air-gapped booth network, staged in a 2 x 2 m stanchion-fenced arena at the front of the booth. The arm knows something is wrong; the dog figures out what.

---

## 1. Concept: why this demo, why EMQX

The demo shows one clean causal chain, end to end:

```
visitor disruption -> arm fault (cause unknown) -> EMQX ingestion
-> Rule Engine decision -> robot dog dispatch to source area
-> AI inspection + root cause classification -> display + dashboard
-> loop closed
```

This is not a robotics demo that happens to use MQTT. It is an EMQX demo where the arm is the production line and the robot dog is the diagnostic endpoint. The arm detects THAT something went wrong (servo feedback: "gripper closed on nothing"), but it cannot determine WHY. The dog is dispatched to a physically separate inspection point -- the source bin area -- to visually classify the root cause. The Rule Engine is visibly doing work: evaluating fault alerts, creating inspection tasks, routing commands. The visitor physically causes the disruption and watches the consequence. That is the loop that makes EMQX memorable on the booth floor.

**What EMQX features are visible to the visitor:**

- Multiple publishers (arm, robot dog, AI, simulated fleet) -> one broker
- Real-time Rule Engine firing on arm fault alerts
- Event-driven orchestration (fault -> dispatch -> inspect -> classify -> resolve)
- Live topic flow in the EMQX Dashboard and Flow Designer
- Time-series telemetry in Grafana via the native InfluxDB connector
- Simulated scale (10-20 additional endpoints) alongside real hardware

**Why the dog, not just the arm's own camera?**

The arm is a dumb actuator with servo feedback only. It knows the pick failed, not why. In a real factory, the production cell PLC reports "cycle fault" but cannot see the supply chain. A mobile inspection robot is dispatched to the source area -- a physically separate location -- to diagnose the root cause. This is not redundant sensing; it is separation of concerns: production vs. diagnostics.

**Industrial story it maps to:**

Production cell fault -> ambiguous root cause -> automated inspection dispatch -> AI-assisted diagnosis at a remote point -> operator visibility and event log. This is exception handling with mobile diagnostics -- the use case every manufacturing visitor at Hannover Messe is thinking about.

**Booth one-liner:**

*"The arm knows something broke. The robot dog figures out why. EMQX connects them."*

---

## 2. Architecture: every component and data flow

The demo runs entirely on a local network with no internet dependency. The physical components are: one PuppyPi robot dog (Raspberry Pi 5), one SO-101 robotic arm (USB to Mac Mini), an optional ESP32 status beacon, and the Mac Mini M2 hosting the broker, arm controller, coordinator, AI inference, databases, and dashboards. The arm is a dumb actuator -- servo feedback only, no diagnostic camera. The dog is the diagnostic tool.

```
+-----------------------------------------------------------------------+
|                  BOOTH LOCAL NETWORK (WiFi / Ethernet)                 |
|                  GL.iNet Travel Router (192.168.8.0/24)                |
+-----------------------------------------------------------------------+
|                                                                       |
|  +------------------+    +----------------+                           |
|  |  PuppyPi Dog     |    | Status Beacon  |                          |
|  |  (Raspberry Pi 5)|    | (ESP32-S3)     |                          |
|  |                  |    |                |                           |
|  |  ROS2 Humble     |    | LED strip      |                          |
|  |  + /odom         |    | umqtt          |                          |
|  |  + /camera/image |    +-------+--------+                          |
|  |  + /cmd_vel      |            | MQTT                              |
|  |                  |            |                                    |
|  |  Python Bridge   |  MQTT      |                                    |
|  |  (paho+rclpy)  --+----+      |                                    |
|  +------------------+    |      |                                    |
|                          v      v                                    |
|            +---------------------------------------------------+     |
|            |           MAC MINI M2                             |     |
|            |                                                   |     |
|            |  +---------------------------------------------+  |     |
|            |  |  OrbStack (Docker)                          |  |     |
|            |  |  +-----------+  +----------------+          |  |     |
|            |  |  |  EMQX     |  |  InfluxDB 2    |          |  |     |
|            |  |  |  :1883 TCP|  |  :8086         |          |  |     |
|            |  |  |  :8083 WS |  +----------------+          |  |     |
|            |  |  |  :18083 UI|  +----------------+          |  |     |
|            |  |  |  Rule Eng |->|  Grafana       |          |  |     |
|            |  |  |           |  |  :3000         |          |  |     |
|            |  |  +-----------+  +----------------+          |  |     |
|            |  +---------------------------------------------+  |     |
|            |                                                   |     |
|            |  +----------------+  +------------------------+   |     |
|            |  | YOLO v8n       |  | Coordinator            |   |     |
|            |  | (Native MPS)   |  | (Native Python)        |   |     |
|            |  +----------------+  +------------------------+   |     |
|            |                                                   |     |
|            |  +----------------+  +------------------------+   |     |
|            |  | Arm Controller |  | Fleet Simulator        |   |     |
|            |  | (Native Python)|  | 10-20 synthetic devices|   |     |
|            |  | + USB serial   |  +------------------------+   |     |
|            |  +----------------+                               |     |
|            |       |                                           |     |
|            |       | USB                                       |     |
|            |       v                                           |     |
|            |  +----------------+                               |     |
|            |  | SO-101 Arm     |                               |     |
|            |  | 6-DOF + gripper|                               |     |
|            |  | (no camera)    |                               |     |
|            |  +----------------+                               |     |
|            +---------------------------------------------------+     |
|                          |                                           |
|                          v                                           |
|            +---------------------------+                             |
|            |  Display Monitor          |                             |
|            |  Split screen:            |                             |
|            |  +------+-------+-------+ |                             |
|            |  | EMQX |Grafana|AI Dec | |                             |
|            |  | Dash |+fleet |+Camera| |                             |
|            |  +------+-------+-------+ |                             |
|            +---------------------------+                             |
+-----------------------------------------------------------------------+
```

**Protocol map:** The arm connects to the Mac Mini via **USB serial** (BusLinker board). It has no camera -- fault detection is servo feedback only. The arm controller publishes to EMQX on **localhost:1883** -- from the MQTT perspective, the arm is just another device on the bus. The robot dog connects via **MQTT 5.0 on TCP 1883** over WiFi. Browser dashboards connect via **MQTT over WebSocket on 8083**. EMQX Dashboard served over **HTTP on 18083**. Grafana queries InfluxDB over **HTTP on 8086**. YOLO runs as a native macOS process using Metal GPU. All network traffic stays on the **192.168.8.0/24** subnet provided by the travel router.

**Critical architectural decision:** YOLO must run natively on macOS, not in Docker. Docker Desktop and OrbStack on macOS cannot pass Metal GPU access into Linux containers. Running inference in Docker falls back to CPU-only, with a severe performance drop. EMQX, InfluxDB, and Grafana run comfortably in Docker since they need no GPU.

---

## 3. Booth layout and physical constraints

The booth is a **PREM fair-package Premium (Typ Exclusive)** stand in **Hall 15, Stand E25**, measuring **5,000 mm x 4,000 mm** (20.0 m2). Stand handover is **24 hours before show opening** (show dates: 20-24 April 2026).

### What the booth includes

- **Floor:** Raised floor, 101 mm, anthracite velour carpet
- **Walls:** RW72 white, 3,000 mm height
- **Backlit walls:** 2 units, each 2,000 x 3,000 mm (for branding/architecture diagrams -- not dense text)
- **Light pole:** 1 unit
- **Furniture:** 1 table, 4 chairs, 1 bar counter, 1 bar stool, 1 brochure rack
- **Cabin:** Enclosed storage room with door (right side of the booth)
- **Power:** 4 sockets -- **position and count must be confirmed at least 4 weeks before show opening (deadline ~March 23)**

### Recommended layout

The floor plan (see `UP-260603S929-Hannover_Messe-EMQ-15-E25_10254001.pdf`) shows the cabin/storage room on the right, a backlit wall on the left, and the open front facing the aisle.

- **Floor arena (2 x 2 m):** Place at the **front-right area** of the booth, directly visible from the aisle. Move the bar counter left toward the meeting area to clear space. The arena sits in front of the right-side backlit wall (Leuchtwand), which becomes the demo backdrop. Four retractable-belt stanchions (90 cm tall, 2 m belts) define the perimeter. One belt section unclips for operator access during resets.
- **Display monitor:** Mounted on a floor stand or the right-side Leuchtwand, positioned at eye level (140-160 cm) so it is visible above the stanchion line and from the aisle. Split-screen: EMQX Dashboard, Grafana, AI Decision panel.
- **Bar counter and chairs:** Shifted left, deeper inside the booth for follow-up conversations after the demo hook.
- **Backlit walls:** Right-side wall is the demo backdrop (architecture diagram or EMQX brand visual). Left-side wall serves the meeting/counter area. Not for walls of text.
- **Cabin area:** Store spare parts, tools, power supplies, transport cases, and the reset laptop. Power outlet (10 kW panel) is in this area.
- **Mac Mini:** On a small shelf or stand just outside the arena fence (rear corner, near the Leuchtwand), with cables routed under the stanchion line. Close to both the arm (USB serial) and the power outlet P3.

### Floor arena layout (2 x 2 m)

```
         aisle (visitors watch from here)
         ================================================
         |                                              |
  belt   |  [Dog home]                                  |  belt
  post   |  + Beacon                                    |  post
         |                                              |
         |       obstacle         obstacle              |
         |                                              |
         |                   [SOURCE BIN]               |
         |                   (inspect here)             |
         |                                              |
         |                                              |
         |                          [ARM on platform]   |
         |                           pick <- source     |
         |                           place -> [Drop]    |
  belt   |                                              |  belt
  post   |             <- operator access ->            |  post
         ================================================
                        (rear, toward Leuchtwand)
```

**The separation is obvious.** The source bin sits roughly 1 meter from the arm platform. A visitor looking in sees two clearly distinct zones: the arm station (back-right) and the source bin inspection point (center). The dog's home is at the front-left, diagonally opposite the arm. When dispatched, the dog walks ~1.5 m across the arena floor to the source bin -- a real walk, visible and deliberate.

The arm sits on a low platform (a 40 x 40 cm plywood board, 5-10 cm raised, weighted or clamped) so the pick-and-place action is visible from outside the stanchions. The source bin is at floor level in the center of the arena. Two small fixed obstacles (decorative pylons, 15-20 cm tall) sit along the dog's path as visual texture. The dog walks around them on pre-programmed paths.

The stanchions define the space and keep visitors from stepping on the robots, while the retractable belts allow full visibility from all sides. The 90 cm belt height means adults look slightly down into the arena -- a natural viewing angle that makes the whole scene legible at a glance.

The status beacon (ESP32 + LED strip) sits near the dog's home and is visible from 3+ meters.

### Electrical plan

Total power draw estimate: Mac mini M2 (~50 W), 1 RPi 5 in PuppyPi (~15 W), SO-101 arm 12V PSU (~25 W), monitor (~45 W), router (~12 W), ESP32 beacon (~1 W). **Under 150 W total.** One surge-protected power strip with an EU Schuko adapter covers it. Bring a short extension cord and Velcro/cable clips.

Request power sockets close to: (1) the arena rear corner (Mac Mini + arm PSU), (2) the display monitor position, (3) a general-purpose outlet for the charger/router.

### PuppyPi battery management

The PuppyPi runs on a 7.4V 2200mAh LiPo battery. Expect 45-60 minutes of active walking. For a full show day (8 hours):

- Purchase **3-4 spare battery packs** (same 7.4V 2200mAh LiPo, 2S)
- Bring a **LiPo balance charger** that can charge one pack while others are in use
- Rotate batteries during natural demo pauses (between visitor groups)
- In Mode A (unattended loop), the dog walks ~40 seconds per cycle (longer path on the floor) with 60-90 seconds rest between cycles, extending effective battery life to ~1.5-2 hours per pack

---

## 4. Hardware and bill of materials

### Design decisions (locked in)

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Mobile robot | PuppyPi (quadruped dog) | Crowd-stopping visual impact from the aisle; same Hiwonder/ROS2 ecosystem |
| Production cell | SO-101 arm (6-DOF) | Visible "factory" action; visitor-created faults are intuitive |
| Visitor trigger | Physical disruption (empty source bin; place wrong item) | More engaging than sensors; the visitor breaks the production line |
| Status indicator | ESP32 + LED strip near the arm | Visible state from 3+ meters; "many devices, one broker" story |
| Navigation | Deterministic waypoint routing | Reliable all-day operation; no Nav2 heroics |
| AI classification | Constrained YOLO with 3 fixed classes (empty_bin, wrong_item, clear) | Bounded classification, not open-ended; reliable under booth conditions |
| Platform software | Stock Hiwonder image (ROS2 in Docker) | Reflash to native only if Docker becomes a real blocker |
| Simulation | 10-20 synthetic endpoints | Enough for scale story without looking like fake inflation |

### Robot dog

| Item | Qty | Unit Price | Total | Source |
|------|-----|-----------|-------|--------|
| Hiwonder PuppyPi Standard Kit (RPi 5 4GB, ROS2) | 1 | $600 | $600 | hiwonder.com |
| Spare LiPo battery packs (7.4V 2200mAh 2S) | 3 | $20 | $60 | Amazon |
| LiPo balance charger | 1 | $25 | $25 | Amazon |
| **Robot subtotal** | | | **$685** | |

### Robotic arm

| Item | Qty | Unit Price | Total | Source |
|------|-----|-----------|-------|--------|
| Hiwonder LeRobot SO-101 Starter Kit (assembled, no camera needed) | 1 | $340 | $340 | hiwonder.com |
| Small colored cubes (2-3 cm, 8 pcs, assorted colors) | 1 set | $12 | $12 | Amazon / craft store |
| Small bins/trays for source and drop zones (~10x10 cm) | 2 | $5 | $10 | Container store / Amazon |
| **Arm subtotal** | | | **$362** | |

### Status beacon

| Item | Qty | Unit Price | Total | Notes |
|------|-----|-----------|-------|-------|
| ESP32-S3 DevKit board | 1 | $8 | $8 | WiFi built-in |
| WS2812B LED strip (8-LED segment) | 1 | $3 | $3 | State indicator |
| 3D-printed or acrylic housing | 1 | $5 | $5 | Professional look |
| USB-C power cable | 1 | $3 | $3 | Power from USB charger |
| **Beacon subtotal** | | | **$19** | |

### Arena and obstacle props

| Item | Qty | Unit Price | Total | Notes |
|------|-----|-----------|-------|-------|
| VEVOR retractable belt stanchions (90 cm, 2 m belt, black) | 1 set (4 posts) | $60 | $60 | Amazon.de -- defines 2x2 m arena |
| Arm platform (40x40 cm plywood board, weighted) | 1 | $15 | $15 | Raises arm 5-10 cm for visibility |
| Floor cable covers (1 m sections) | 2 | $8 | $16 | USB serial + power cables across arena edge |
| Fixed obstacles (decorative pylons, 15-20 cm tall) | 2 | $8 | $16 | 3D-printed or wooden blocks |
| Visitor obstacle props (soft blocks, easy to place/remove) | 3 | $5 | $15 | Foam or rubber, safe if knocked over |
| **Arena/obstacle subtotal** | | | **$122** | |

### Networking

| Item | Qty | Est. Price | Total | Notes |
|------|-----|-----------|-------|-------|
| GL.iNet GL-AXT1800 (Slate AX) travel router | 1 | $80 | $80 | Dual-band WiFi 6, 5 GHz isolation |
| Cat6 Ethernet cables (1m) | 3 | $5 | $15 | Mac Mini + fallbacks |
| USB Ethernet adapter (for Mac Mini if needed) | 1 | $18 | $18 | M2 has built-in Gigabit Ethernet |
| **Networking subtotal** | | | **$113** | |

### Display and presentation

| Item | Qty | Est. Price | Total | Notes |
|------|-----|-----------|-------|-------|
| Portable 15.6" USB-C monitor (1080p+) | 1 | $180 | $180 | Skip if booth provides display |
| HDMI cable (2m, backup) | 1 | $10 | $10 | |
| Tabletop banner/signage ("Powered by EMQX") | 1 | $80 | $80 | Roll-up or acrylic stand |
| **Display subtotal** | | | **$270** | |

### Power and transport

| Item | Qty | Est. Price | Total | Notes |
|------|-----|-----------|-------|-------|
| Power strip (6-outlet, EU plug or with adapter) | 1 | $25 | $25 | Surge protection |
| EU plug adapters (Type F/Schuko) | 4 | $5 | $20 | For US power supplies |
| Cable management (velcro ties, cable clips) | 1 set | $12 | $12 | Clean booth presentation |
| Padded carrying case | 1 | $60 | $60 | For robot dog and arm |
| **Power/transport subtotal** | | | **$117** | |

### Cost summary

| Category | Total |
|----------|-------|
| Robot dog (PuppyPi + batteries) | $685 |
| Robotic arm (SO-101 + props) | $362 |
| Status beacon | $19 |
| Arena and obstacle props | $122 |
| Networking | $113 |
| Display and presentation | $270 |
| Power and transport | $117 |
| **Grand total** | **$1,688** |
| Already owned (Mac Mini M2) | $0 |

Within the $2,000 budget, with ~$310 remaining for contingencies (spare ESP32, spare servos, better housing, monitor stand, or any unforeseen needs).

### Reliability spares (from contingency budget)

- 1x spare ESP32 board (pre-flashed with beacon firmware)
- Spare LED strip
- Spare USB cables and power adapters
- Non-slip mat section for PuppyPi walking path (rubber/silicone mat, if carpet is too slippery)
- Lane tape / vinyl tape (for marking the dog path and inspection point on the arena floor -- professional look)
- One manual robot-control fallback input (keyboard teleop on the Mac mini)

---

## 5. MQTT topic design and data flow

The topic hierarchy follows the **Unified Namespace (UNS)** pattern: `{enterprise}/{site}/{area}/{line}/{device_type}/{device_id}/{data_type}`. For this demo: `emqx/hannover/hall15/line1/...`. This mirrors how a real factory would organize mixed-fleet telemetry using the ISA-95 hierarchy and maps cleanly to EMQX Rule Engine SQL wildcards -- e.g., `emqx/+/+/+/arm/+/fault` catches every arm fault at every site.

### Complete topic structure

| MQTT Topic | Direction | QoS | Rate | Payload | Source | Status |
|------------|-----------|-----|------|---------|--------|--------|
| `emqx/hannover/hall15/line1/arm/a1/status` | Arm ctrl -> Broker | 1 | 1 Hz | ~120 B | Arm controller (retained) | Done |
| `emqx/hannover/hall15/line1/arm/a1/fault` | Arm ctrl -> Broker | 1 | On event | ~150 B | Arm controller | Done |
| `emqx/hannover/hall15/line1/arm/a1/telemetry` | Arm ctrl -> Broker | 0 | 1 Hz | ~100 B | Arm controller (cycle count, servo temp) | Done |
| `emqx/hannover/hall15/line1/beacon/b1/led` | Coordinator -> Beacon | 1 | On event | ~50 B | Coordinator | Done |
| `emqx/hannover/hall15/line1/robot/d1/odom` | Dog -> Broker | 0 | 5 Hz | ~250 B | PuppyPi bridge | Done |
| `emqx/hannover/hall15/line1/robot/d1/camera/image` | Dog -> Broker | 0 | 3 Hz | ~40 KB | PuppyPi camera (CompressedImage JPEG) | Done |
| `emqx/hannover/hall15/line1/robot/d1/status` | Dog -> Broker | 1 | 1 Hz | ~150 B | Bridge heartbeat (retained) | Done |
| `emqx/hannover/hall15/line1/robot/d1/commands/navigate` | Coordinator -> Dog | 1 | On event | ~100 B | Coordinator | Done |
| `emqx/hannover/hall15/line1/robot/d1/commands/velocity` | Coordinator -> Dog | 1 | On event | ~80 B | Coordinator | Done |
| `emqx/hannover/hall15/line1/ai/classification` | Mac -> Broker | 0 | On event | ~200 B | YOLO inference | Done |
| `emqx/hannover/hall15/line1/task/assigned` | Coordinator -> Broker | 1 | On event | ~200 B | Coordinator | Done |
| `emqx/hannover/hall15/line1/task/completed` | Coordinator -> Broker | 1 | On event | ~250 B | Coordinator | Done |
| `emqx/hannover/hall15/line1/workflow/audit` | Coordinator -> Broker | 1 | On event | ~300 B | Coordinator (full lifecycle) | Done |
| `emqx/hannover/hall15/line1/demo/mode` | Operator -> Broker | 1 | On change | ~40 B | Operator control (retained) | Done |
| `emqx/hannover/hall15/line1/sim/+/telemetry` | Mac -> Broker | 0 | 1 Hz | ~150 B | Fleet simulator | Done |
| `emqx/hannover/hall15/line1/sim/+/status` | Mac -> Broker | 1 | 0.2 Hz | ~100 B | Fleet simulator (retained) | Done |

**QoS rationale:** Telemetry streams use **QoS 0** (fire-and-forget) -- a dropped reading at 1-5 Hz is invisible. Fault and command topics use **QoS 1** (at-least-once) -- a missed fault or dispatch would visibly break the demo. State and status topics use **QoS 1 with retain** so dashboards show current state after reconnection.

### Example JSON payloads

**Arm fault** (`emqx/hannover/hall15/line1/arm/a1/fault`):
```json
{
  "arm_id": "a1",
  "timestamp": 1741094400.123,
  "fault_type": "pick_failed",
  "detail": "gripper closed without resistance -- cause unknown",
  "cycle_count": 42
}
```

The arm reports THAT it failed and HOW (servo feedback), but not WHY. Root cause determination is the dog's job.

**Arm status** (`emqx/hannover/hall15/line1/arm/a1/status`, retained):
```json
{
  "arm_id": "a1",
  "state": "running",
  "cycle_count": 42,
  "last_fault": null,
  "since": 1741094300.000
}
```

**LED command** (`emqx/hannover/hall15/line1/beacon/b1/led`):
```json
{
  "color": "red",
  "mode": "solid"
}
```

Color semantics: `green` = arm running normally, `red` = fault detected / awaiting inspection, `blue` = robot dog dispatched / inspection in progress, `green_blink` = just resolved (blinks 3x then settles to solid green). The blink gives visitors a visual cue that resolution just happened -- without it, the station silently returns to healthy and the moment is lost.

**Navigate command** (`emqx/hannover/hall15/line1/robot/d1/commands/navigate`):
```json
{
  "task_id": "task_0042",
  "target": "source_bin",
  "waypoint": {"x": 1.0, "y": 1.0, "theta": 0.0},
  "speed": 0.12
}
```

**AI classification** (`emqx/hannover/hall15/line1/ai/classification`):
```json
{
  "timestamp": 1741094405.678,
  "task_id": "task_0042",
  "model": "yolov8n-hannover",
  "classification": "empty_bin",
  "confidence": 0.94,
  "inference_ms": 14.2
}
```

**Task completed** (`emqx/hannover/hall15/line1/task/completed`):
```json
{
  "task_id": "task_0042",
  "classification": "empty_bin",
  "confidence": 0.94,
  "dispatched_at": 1741094400.200,
  "arrived_at": 1741094408.100,
  "classified_at": 1741094409.700,
  "total_ms": 9500
}
```

### EMQX Rule Engine rules

**Rule 1 -- Arm fault -> create inspection task:**
```sql
SELECT
  payload.arm_id AS arm_id,
  payload.timestamp AS ts,
  payload.fault_type AS fault_type
FROM
  "emqx/hannover/hall15/line1/arm/+/fault"
```
**Action 1:** Republish to `emqx/hannover/hall15/line1/task/pending` (consumed by the coordinator).
**Action 2:** Write to InfluxDB measurement `arm_faults`.

**Rule 2 -- AI classification -> record and close loop:**
```sql
SELECT
  payload.task_id AS task_id,
  payload.classification AS classification,
  payload.confidence AS confidence,
  payload.inference_ms AS latency,
  payload.timestamp AS ts
FROM
  "emqx/hannover/hall15/line1/ai/classification"
WHERE
  payload.confidence > 0.5
```
**Action:** Write to InfluxDB measurement `inspections`.

**Rule 3 -- All telemetry -> time-series storage:**
```sql
SELECT
  clientid AS device_id,
  payload
FROM
  "emqx/hannover/hall15/line1/+/+/telemetry"
```
**Action:** Write to InfluxDB measurement `device_telemetry`.

These rules are configured through the EMQX Dashboard's visual Flow Designer -- no code deployment needed. The Flow Designer view itself is a key demo visual: visitors can see data flowing from arm fault topics through rules to the InfluxDB sink.

---

## 6. Arm controller (SO-101 pick-and-place loop)

The arm controller runs on the Mac Mini as a native Python process. It controls the SO-101 via USB serial (BusLinker board + STS3215 servos) and publishes to EMQX on localhost. The arm has no camera and no diagnostic capability. It detects faults through servo feedback only: if the gripper closes past a threshold without resistance, the pick failed. It publishes THAT it failed and HOW (servo data), but not WHY. Root cause determination is the dog's job.

### Controller implementation

```python
#!/usr/bin/env python3
"""SO-101 arm controller for Hannover Messe demo.
Runs a pick-and-place loop, detects faults via servo feedback only.
Publishes status and faults to EMQX. No camera, no diagnostics."""

import json
import time
import paho.mqtt.client as mqtt

# --- Configuration ---
BROKER = "localhost"
ARM_ID = "a1"
PREFIX = f"emqx/hannover/hall15/line1/arm/{ARM_ID}"

# --- Servo abstraction ---
# The actual servo commands depend on the STS3215 library.
# Calibrate these positions during Week 2 setup.
POSITIONS = {
    "home":       [2048, 2048, 2048, 2048, 2048, 2048],
    "pick_above": [2048, 1500, 2200, 2048, 2048, 2048],
    "pick_grab":  [2048, 1200, 2400, 2048, 2048, 2048],
    "pick_lift":  [2048, 1500, 2200, 2048, 2048, 2048],
    "drop_above": [1200, 1500, 2200, 2048, 2048, 2048],
    "drop_release":[1200, 1200, 2400, 2048, 2048, 2048],
    "drop_lift":  [1200, 1500, 2200, 2048, 2048, 2048],
}
GRIPPER_OPEN = 2048
GRIPPER_CLOSED = 1024
GRIPPER_EMPTY_THRESHOLD = 1100  # if gripper closes past this, nothing grabbed


class ArmHardware:
    """Abstraction over STS3215 servo control via BusLinker.
    Replace this class internals with actual scservo_sdk calls."""

    def __init__(self, port="/dev/tty.usbmodem*"):
        # TODO: Initialize serial connection to BusLinker board
        # from scservo_sdk import *
        # self.port_handler = PortHandler(port)
        # self.packet_handler = sms_sts(self.port_handler)
        self.connected = False
        print(f"Arm hardware init on {port}")

    def connect(self):
        """Open serial connection to BusLinker."""
        # TODO: self.port_handler.openPort()
        self.connected = True
        print("Arm connected")

    def move_to(self, position_name, duration_ms=1000):
        """Move all servos to a named position."""
        positions = POSITIONS.get(position_name)
        if not positions:
            return
        # TODO: Send position commands to each servo
        # for i, pos in enumerate(positions):
        #     self.packet_handler.WritePosEx(i+1, pos, speed, acc)
        time.sleep(duration_ms / 1000.0)

    def gripper_close(self):
        """Close gripper. Returns actual servo position after closing."""
        # TODO: Command gripper servo to close
        # self.packet_handler.WritePosEx(GRIPPER_ID, GRIPPER_CLOSED, ...)
        time.sleep(0.5)
        # TODO: Read actual gripper position
        # return self.packet_handler.ReadPos(GRIPPER_ID)
        return GRIPPER_CLOSED  # placeholder

    def gripper_open(self):
        """Open gripper."""
        # TODO: Command gripper servo to open
        time.sleep(0.3)


class ArmController:
    """Pick-and-place loop with servo-only fault detection."""

    def __init__(self):
        self.arm = ArmHardware()
        self.cycle_count = 0
        self.state = "initializing"
        self.fault_active = False

        # MQTT setup
        self.client = mqtt.Client(client_id=f"arm_{ARM_ID}",
                                  protocol=mqtt.MQTTv5)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.will_set(
            f"{PREFIX}/status",
            json.dumps({"arm_id": ARM_ID, "state": "offline"}),
            qos=1, retain=True
        )
        self.client.connect(BROKER, 1883)
        self.client.loop_start()

    def _on_connect(self, client, userdata, flags, rc, props=None):
        print(f"Arm controller connected (rc={rc})")
        client.subscribe(f"{PREFIX}/commands/#", qos=1)
        self._publish_status("idle")

    def _on_message(self, client, userdata, msg):
        """Handle commands (e.g., resume after fault resolution)."""
        try:
            payload = json.loads(msg.payload)
            if "resume" in msg.topic:
                print("Resume command received -- clearing fault")
                self.fault_active = False
        except Exception as e:
            print(f"Command error: {e}")

    def _publish_status(self, state):
        self.state = state
        self.client.publish(f"{PREFIX}/status", json.dumps({
            "arm_id": ARM_ID,
            "state": state,
            "cycle_count": self.cycle_count,
            "since": time.time()
        }), qos=1, retain=True)

    def _publish_fault(self, fault_type, detail=""):
        """Publish fault with servo data only. No root cause -- that
        is the dog's job."""
        self.client.publish(f"{PREFIX}/fault", json.dumps({
            "arm_id": ARM_ID,
            "timestamp": time.time(),
            "fault_type": fault_type,
            "detail": detail,
            "cycle_count": self.cycle_count
        }), qos=1)
        print(f"FAULT: {fault_type} -- {detail}")

    def _publish_telemetry(self):
        self.client.publish(f"{PREFIX}/telemetry", json.dumps({
            "arm_id": ARM_ID,
            "timestamp": time.time(),
            "cycle_count": self.cycle_count,
            "state": self.state
        }))

    def run_cycle(self):
        """Execute one pick-and-place cycle.
        Returns 'ok' or 'pick_failed' based on gripper feedback."""
        self.arm.move_to("pick_above", 800)
        self.arm.move_to("pick_grab", 600)

        gripper_pos = self.arm.gripper_close()

        # Servo feedback: did we grab something?
        if gripper_pos < GRIPPER_EMPTY_THRESHOLD:
            # Gripper closed fully -- nothing there. Cause unknown.
            self.arm.gripper_open()
            self.arm.move_to("home", 800)
            return "pick_failed"

        self.arm.move_to("pick_lift", 600)
        self.arm.move_to("drop_above", 800)
        self.arm.move_to("drop_release", 600)
        self.arm.gripper_open()
        self.arm.move_to("drop_lift", 600)
        self.arm.move_to("home", 800)

        self.cycle_count += 1
        return "ok"

    def run(self):
        """Main loop: pick-and-place with servo-only fault detection."""
        self.arm.connect()
        self.arm.move_to("home")
        self._publish_status("running")

        while True:
            if self.fault_active:
                time.sleep(0.5)
                continue

            result = self.run_cycle()
            if result == "pick_failed":
                self.fault_active = True
                self._publish_fault("pick_failed",
                    "gripper closed without resistance -- cause unknown")
                self._publish_status("fault")
                self.arm.move_to("home")
                # Wait for resolution (coordinator sends resume
                # after dog inspection + visitor fixes the issue)
                continue

            self._publish_telemetry()
            self._publish_status("running")
            time.sleep(1.0)  # pause between cycles for visual clarity


if __name__ == '__main__':
    print("SO-101 Arm Controller starting (servo feedback only, no camera)")
    controller = ArmController()
    controller.run()
```

### Arm physical setup

**The arm workspace must not look like a student lab.** This is a trade show booth in front of enterprise buyers:

- **Source bin:** A small, clean tray or container (~10x10 cm), positioned ~1 m from the arm platform in the center of the arena. The arm reaches toward the source bin at the edge of its range. This is the inspection point the dog visits. Visitors reach over the stanchion belt or step inside (with permission) to remove cubes. Label it: "Supply Point."
- **Drop zone:** A matching tray right next to the arm on its far side. The arm places cubes here. This is secondary to the demo; the primary fault mode is source-side.
- **Arm label:** "Production Cell A1 -- Assembly Station."
- **Cable routing:** USB serial cable from the arm platform to the Mac Mini must be routed cleanly along the arena rear edge, under the stanchion belt, or through a cable channel. Use cable covers or tape on the floor to prevent tripping.

### Calibration during Week 2

1. Connect the SO-101 via USB. Verify servo IDs and communication with the BusLinker utility.
2. Manually position the arm at each waypoint (home, pick_above, pick_grab, etc.) using the Hiwonder servo debug tool. Record the servo positions.
3. Update the `POSITIONS` dictionary with actual values.
4. Tune the gripper threshold: close the gripper on a cube and record the position; close on nothing and record. Set `GRIPPER_EMPTY_THRESHOLD` between the two values.
5. Run 100+ continuous cycles to verify reliability. The arm must be rock-solid before adding the dog.

---

## 7. Robot dog bridge and navigation

The PuppyPi runs ROS2 Humble inside a Docker container on Raspberry Pi OS (stock Hiwonder image). A custom Python bridge on the robot translates between ROS2 topics and MQTT -- adapted for the PuppyPi's gait controller.

### Bridge implementation

```python
#!/usr/bin/env python3
"""ROS2-to-MQTT bridge for PuppyPi robot dog.
Runs on the dog's Raspberry Pi 5 (inside or outside Docker).
Bridges ROS2 topics to JSON over MQTT via EMQX."""

import json
import time
import base64
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy
import paho.mqtt.client as mqtt

from sensor_msgs.msg import CompressedImage
from nav_msgs.msg import Odometry
from geometry_msgs.msg import Twist


class PuppyPiBridge(Node):
    def __init__(self):
        super().__init__('hannover_mqtt_bridge')

        # --- Parameters ---
        self.declare_parameter('mqtt_host', '192.168.8.100')
        self.declare_parameter('mqtt_port', 1883)
        self.declare_parameter('robot_id', 'd1')
        self.declare_parameter('prefix', 'emqx/hannover/hall15/line1/robot')

        self.host = self.get_parameter('mqtt_host').value
        self.port = self.get_parameter('mqtt_port').value
        self.rid = self.get_parameter('robot_id').value
        self.pfx = f"{self.get_parameter('prefix').value}/{self.rid}"

        # --- MQTT setup ---
        self.mqc = mqtt.Client(
            client_id=f'robot_{self.rid}_bridge',
            protocol=mqtt.MQTTv5
        )
        self.mqc.will_set(
            f'{self.pfx}/status',
            json.dumps({"online": False, "timestamp": time.time()}),
            qos=1, retain=True
        )
        self.mqc.on_connect = self._on_connect
        self.mqc.on_message = self._on_message
        self.mqc.connect(self.host, self.port, keepalive=30)
        self.mqc.loop_start()

        # --- QoS profiles ---
        best_effort = QoSProfile(
            depth=1,
            reliability=ReliabilityPolicy.BEST_EFFORT,
            durability=DurabilityPolicy.VOLATILE
        )

        # --- Subscribers (ROS2 -> MQTT) ---
        self.create_subscription(
            Odometry, '/odom', self._cb_odom, 10)
        self.create_subscription(
            CompressedImage, '/camera/image/compressed',
            self._cb_image, best_effort)

        # --- Publishers (MQTT -> ROS2) ---
        self.cmd_vel_pub = self.create_publisher(Twist, '/cmd_vel', 10)

        # --- Rate limiters ---
        self._last_image = 0.0
        self._last_odom = 0.0

        # --- Navigation state ---
        self.current_target = None
        self.current_position = None

        # --- Heartbeat timer ---
        self.create_timer(1.0, self._heartbeat)
        self.get_logger().info(
            f'Bridge [{self.rid}] -> EMQX at {self.host}:{self.port}')

    def _pub(self, suffix, data, qos=0, retain=False):
        self.mqc.publish(
            f'{self.pfx}/{suffix}', json.dumps(data),
            qos=qos, retain=retain)

    # --- MQTT callbacks ---
    def _on_connect(self, client, userdata, flags, rc, properties=None):
        self.get_logger().info(f'MQTT connected (rc={rc})')
        client.subscribe(f'{self.pfx}/commands/#', qos=1)
        self._pub('status', {"online": True, "robot_id": self.rid,
            "state": "idle", "timestamp": time.time()}, qos=1, retain=True)

    def _on_message(self, client, userdata, msg):
        try:
            payload = json.loads(msg.payload)
            cmd = msg.topic.split('commands/')[-1]

            if cmd == 'velocity':
                t = Twist()
                t.linear.x = float(payload.get('linear_x', 0))
                t.angular.z = float(payload.get('angular_z', 0))
                self.cmd_vel_pub.publish(t)

            elif cmd == 'navigate':
                self.current_target = payload.get('waypoint')
                self._pub('status', {
                    "online": True, "robot_id": self.rid,
                    "state": "navigating",
                    "target": payload.get('target'),
                    "timestamp": time.time()
                }, qos=1, retain=True)
                self.get_logger().info(
                    f'Navigate to {payload.get("target")}')
                # NOTE: actual gait-based navigation logic goes here.
                # For deterministic demo, use pre-programmed cmd_vel
                # sequences timed to walk to each target. See
                # "Navigation approach" below.

        except Exception as e:
            self.get_logger().error(f'Command error: {e}')

    # --- ROS2 -> MQTT converters ---
    def _cb_odom(self, msg: Odometry):
        now = time.time()
        if now - self._last_odom < 0.2:  # 5 Hz max
            return
        self._last_odom = now
        p = msg.pose.pose
        self.current_position = {
            'x': p.position.x, 'y': p.position.y}
        self._pub('odom', {
            'timestamp': now,
            'position': {'x': p.position.x,
                'y': p.position.y, 'z': p.position.z},
            'orientation': {'x': p.orientation.x,
                'y': p.orientation.y, 'z': p.orientation.z,
                'w': p.orientation.w},
            'linear_velocity': {
                'x': msg.twist.twist.linear.x,
                'y': msg.twist.twist.linear.y},
            'angular_velocity_z': msg.twist.twist.angular.z,
        })

    def _cb_image(self, msg: CompressedImage):
        now = time.time()
        if now - self._last_image < 0.33:  # 3 Hz max
            return
        self._last_image = now
        self.mqc.publish(
            f'{self.pfx}/camera/image',
            base64.b64encode(bytes(msg.data)),
            qos=0)

    def _heartbeat(self):
        state = "idle"
        if self.current_target:
            state = "en_route"
        self._pub('status', {
            'online': True,
            'timestamp': time.time(),
            'robot_id': self.rid,
            'state': state,
            'position': self.current_position,
            'target': self.current_target
        }, qos=1, retain=True)


def main():
    rclpy.init()
    node = PuppyPiBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.mqc.loop_stop()
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()
```

### Navigation approach: deterministic gait sequences

**Do not use Nav2 for the booth demo.** Nav2 autonomous navigation on a quadruped in a 2 x 2 m floor arena is fragile and hard to debug under time pressure. Instead, use pre-programmed gait sequences.

The coordinator knows the source bin area's position relative to the dog's home. When dispatching, it sends a sequence of `velocity` commands (timed `cmd_vel` messages) that walk the dog along a known path. The PuppyPi's gait controller translates velocity commands into leg movements.

**Key difference from wheeled robots:** The PuppyPi cannot strafe laterally like a mecanum-wheeled car. It walks forward, turns in place, then walks forward again. Paths should be simple: turn to face the target, walk forward, stop. The dog's walking speed is ~0.1-0.12 m/s. On a ~1.5 m path with one turn, expect ~15-20 seconds travel time -- long enough to be dramatic, short enough to hold attention.

**Calibration during Week 3:** Walk the dog from home to the source bin using teleop on the actual arena floor surface, record the odometry coordinates and the `cmd_vel` sequence that got it there. Store these as a lookup table in the coordinator. The path should route around the two fixed obstacles. Small drift is invisible over a 1.5 m walk on a floor surface. This takes an afternoon and produces reliable paths for demo day.

**Obstacles are visual texture, not a technical claim.** The two fixed obstacle props sit along the dog's path to make the walk look more interesting from the aisle. The dog's pre-programmed path routes around them. Do not attempt dynamic obstacle avoidance -- it adds complexity and failure modes that are not part of the demo's core story. If a visitor places something in the path and the dog bumps it, the operator manually resets. Keep obstacles small and lightweight so they fall over harmlessly if the dog walks into one.

---

## 8. AI classification: constrained YOLO on arrival

When the robot dog arrives at the source bin, its camera faces the bin. YOLO classifies the scene into one of three bounded categories. This is not open-ended "what went wrong?" -- it is a constrained scene classifier trained on specific source bin states. The arm reported "pick failed, cause unknown." The dog's job is to determine the root cause.

### Custom YOLO model

**Fine-tune YOLOv8n on exactly 3 classes:**

| YOLO Class | What the dog's camera sees | Diagnosis for operator |
|------------|---------------------------|----------------------|
| `empty_bin` | Source bin has no cubes | Supply depleted -- restock needed |
| `wrong_item` | Wrong color/size object, or foreign object in bin | Wrong material -- swap required |
| `clear` | Bin looks normal (cubes present, correct type) | False alarm / already resolved |

**Primary fault mode:** `empty_bin` -- this is the demo's main story. The visitor empties the bin, the arm fails, the dog diagnoses "empty bin." Clean and intuitive.

**Backup fault mode:** `wrong_item` -- for the second demo run or technical visitors. The operator (or visitor) places a wrong-colored object in the bin. The arm still fails to pick (wrong size/shape), the dog diagnoses "wrong item." This shows the AI is doing real classification, not just checking "empty vs. not."

**Training procedure (Week 4, ~2 hours total):**
1. Photograph the source bin from the dog's camera angle at its inspection point (~50 images per class, vary lighting). Empty bin, bin with wrong objects, bin with correct cubes.
2. Label with Roboflow (free tier) -- scene classification, label the entire frame.
3. Train YOLOv8n for 50 epochs: `yolo train model=yolov8n.pt data=hannover.yaml epochs=50`
4. Export to CoreML for Metal acceleration: `yolo export model=best.pt format=coreml`

A custom model trained on exactly these 3 states from the dog's specific vantage point will reliably hit >95% confidence.

### AI inference bridge

```python
#!/usr/bin/env python3
"""AI classification bridge for Hannover Messe demo.
Subscribes to robot dog camera images via MQTT.
Runs YOLO classification when coordinator signals inspection.
Publishes classification result back to MQTT."""

import json, base64, time, io
import paho.mqtt.client as mqtt
from PIL import Image
import numpy as np
from ultralytics import YOLO

BROKER = "localhost"
YOLO_MODEL = YOLO("hannover-best.pt")  # custom-trained model

# State: only classify when dog is inspecting
inspecting = False
current_task_id = None

def on_message(client, userdata, msg):
    global inspecting, current_task_id

    topic = msg.topic

    # Listen for robot status to know when it arrives
    if topic == "emqx/hannover/hall15/line1/robot/d1/status":
        status = json.loads(msg.payload)
        if status.get("state") == "inspecting":
            inspecting = True
        else:
            inspecting = False
        return

    # Listen for task assignments to track task context
    if topic == "emqx/hannover/hall15/line1/task/assigned":
        task = json.loads(msg.payload)
        current_task_id = task.get("task_id")
        return

    # Process camera images only when inspecting
    if "camera/image" in topic and inspecting and current_task_id:
        img_bytes = base64.b64decode(msg.payload)
        img = Image.open(io.BytesIO(img_bytes))
        img_array = np.array(img)

        t0 = time.time()
        results = YOLO_MODEL(img_array, device="mps",
                             conf=0.5, verbose=False)
        yolo_ms = (time.time() - t0) * 1000

        classification = "clear"  # default: no fault detected
        confidence = 1.0

        for r in results:
            if len(r.boxes) > 0:
                best = max(r.boxes, key=lambda b: float(b.conf))
                classification = r.names[int(best.cls)]
                confidence = round(float(best.conf), 3)
                break

        client.publish("emqx/hannover/hall15/line1/ai/classification", json.dumps({
            "timestamp": time.time(),
            "task_id": current_task_id,
            "model": "yolov8n-hannover",
            "classification": classification,
            "confidence": confidence,
            "inference_ms": round(yolo_ms, 1)
        }))

        print(f"Classified: {classification} "
              f"({confidence:.0%}) in {yolo_ms:.0f}ms")

        # Reset -- one classification per task
        inspecting = False
        current_task_id = None

client = mqtt.Client(client_id="ai_classifier",
                     protocol=mqtt.MQTTv5)
client.on_message = on_message
client.connect(BROKER, 1883)
client.subscribe("emqx/hannover/hall15/line1/robot/d1/camera/image", qos=0)
client.subscribe("emqx/hannover/hall15/line1/robot/d1/status", qos=1)
client.subscribe("emqx/hannover/hall15/line1/task/assigned", qos=1)
print("AI Classification Bridge running -- YOLOv8n-hannover")
client.loop_forever()
```

---

## 9. Coordinator: the brain that ties it all together

The coordinator runs on the Mac Mini as a native Python process. It subscribes to arm faults and robot dog status, makes dispatch decisions, sends navigation commands, manages the beacon LED state, and publishes task lifecycle events. This is the orchestration logic that would be a fleet management system in production.

```python
#!/usr/bin/env python3
"""Demo coordinator for Hannover Messe.
Manages the arm fault -> robot dog dispatch -> AI inspect -> resolve loop."""

import json
import time
import threading
import paho.mqtt.client as mqtt
from collections import deque

BROKER = "localhost"

# --- Pre-calibrated waypoints (set during Week 3) ---
SOURCE_BIN_WAYPOINT = {"x": 1.0, "y": 1.0, "theta": 0.0}
HOME_WAYPOINT = {"x": 1.0, "y": 0.4, "theta": 0.0}


class Coordinator:
    def __init__(self):
        self.client = mqtt.Client(client_id="coordinator",
                                  protocol=mqtt.MQTTv5)
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message
        self.client.connect(BROKER, 1883)

        self.task_queue = deque()
        self.current_task = None
        self.robot_state = "idle"
        self.task_counter = 0

    def on_connect(self, client, userdata, flags, rc, props=None):
        print(f"Coordinator connected (rc={rc})")
        client.subscribe("emqx/hannover/hall15/line1/arm/+/fault", qos=1)
        client.subscribe("emqx/hannover/hall15/line1/robot/d1/status", qos=1)
        client.subscribe("emqx/hannover/hall15/line1/ai/classification", qos=1)

    def on_message(self, client, userdata, msg):
        payload = json.loads(msg.payload)
        topic = msg.topic

        if "/fault" in topic:
            self._handle_fault(payload)
        elif "robot/d1/status" in topic:
            self._handle_robot_status(payload)
        elif "ai/classification" in topic:
            self._handle_classification(payload)

    def _handle_fault(self, fault):
        """Arm fault -> create task and dispatch if robot is free."""
        self.task_counter += 1
        task = {
            "task_id": f"task_{self.task_counter:04d}",
            "fault_type": fault.get("fault_type"),
            "created_at": time.time(),
            "waypoint": SOURCE_BIN_WAYPOINT,
        }

        # Set beacon LED to red
        self.client.publish(
            "emqx/hannover/hall15/line1/beacon/b1/led",
            json.dumps({"color": "red", "mode": "solid"}), qos=1)

        if self.robot_state == "idle" and not self.current_task:
            self._dispatch(task)
        else:
            self.task_queue.append(task)
            print(f"Task queued: {task['task_id']} "
                  f"(queue depth: {len(self.task_queue)})")

    def _dispatch(self, task):
        """Send robot dog to inspect the source bin area."""
        self.current_task = task
        self.robot_state = "dispatched"

        # Set beacon LED to blue (inspection in progress)
        self.client.publish(
            "emqx/hannover/hall15/line1/beacon/b1/led",
            json.dumps({"color": "blue", "mode": "solid"}), qos=1)

        # Publish task assignment
        self.client.publish("emqx/hannover/hall15/line1/task/assigned", json.dumps({
            "task_id": task["task_id"],
            "fault_type": task["fault_type"],
            "dispatched_at": time.time()
        }), qos=1)

        # Send navigation command to robot dog
        self.client.publish(
            "emqx/hannover/hall15/line1/robot/d1/commands/navigate",
            json.dumps({
                "task_id": task["task_id"],
                "target": "source_bin",
                "waypoint": task["waypoint"],
                "speed": 0.10
            }), qos=1)

        print(f"Dispatched {task['task_id']} -> source bin area "
              f"(fault: {task['fault_type']})")

    def _handle_robot_status(self, status):
        """Track robot state. When arrived -> trigger inspection."""
        self.robot_state = status.get("state", "idle")

        if self.robot_state == "arrived" and self.current_task:
            self.client.publish(
                "emqx/hannover/hall15/line1/robot/d1/status",
                json.dumps({
                    "online": True,
                    "robot_id": "d1",
                    "state": "inspecting",
                    "timestamp": time.time()
                }), qos=1, retain=True)

    def _handle_classification(self, result):
        """AI classified the workspace -> resolve task."""
        if not self.current_task:
            return

        task = self.current_task
        now = time.time()

        # Set beacon LED to green-blink (resolved)
        self.client.publish(
            "emqx/hannover/hall15/line1/beacon/b1/led",
            json.dumps({"color": "green_blink", "mode": "solid"}), qos=1)

        # Publish task completed
        completed_payload = {
            "task_id": task["task_id"],
            "classification": result["classification"],
            "confidence": result["confidence"],
            "dispatched_at": task["created_at"],
            "classified_at": now,
            "total_ms": int((now - task["created_at"]) * 1000)
        }
        self.client.publish("emqx/hannover/hall15/line1/task/completed",
                            json.dumps(completed_payload), qos=1)

        # Publish full audit record
        self.client.publish("emqx/hannover/hall15/line1/workflow/audit", json.dumps({
            **completed_payload,
            "fault_type": task["fault_type"],
            "robot_id": "d1",
            "resolved_at": now
        }), qos=1)

        print(f"Task {task['task_id']} completed: "
              f"{result['classification']}")

        # Send arm resume command
        self.client.publish("emqx/hannover/hall15/line1/arm/a1/commands/resume",
                            json.dumps({"resume": True}), qos=1)

        # Set robot to "returning" state
        self.robot_state = "returning"
        self.client.publish(
            "emqx/hannover/hall15/line1/robot/d1/status",
            json.dumps({"online": True, "robot_id": "d1",
                         "state": "returning", "timestamp": now}),
            qos=1, retain=True)

        # Clear current task
        self.current_task = None

        # Send robot dog home
        self.client.publish(
            "emqx/hannover/hall15/line1/robot/d1/commands/navigate",
            json.dumps({
                "task_id": "return_home",
                "target": "home",
                "waypoint": HOME_WAYPOINT,
                "speed": 0.10
            }), qos=1)

        # Dispatch next queued task if any
        if self.task_queue:
            next_task = self.task_queue.popleft()
            threading.Timer(3.0, self._dispatch, args=[next_task]).start()

    def run(self):
        self.client.loop_forever()


if __name__ == '__main__':
    print("Coordinator starting -- arm fault -> robot dog dispatch loop")
    coordinator = Coordinator()
    coordinator.run()
```

---

## 10. Status beacon (ESP32 + LEDs)

A single ESP32-S3 with a WS2812B LED strip sits near the source bin area. It subscribes to LED commands from the coordinator and displays the system state. This is the simplest device on the network but it serves two purposes: visible state indication from the aisle, and one more independent MQTT device contributing to the "many publishers, one broker" narrative.

```python
"""Status beacon firmware for Hannover Messe demo.
Runs on ESP32-S3. Listens for LED commands from coordinator."""

import json
import time
import machine
import neopixel
from umqtt.simple import MQTTClient

# --- Configuration ---
BEACON_ID = "b1"
BROKER = "192.168.8.100"
WIFI_SSID = "HannoverDemo"
WIFI_PASS = "emqx2026booth"

# --- Hardware ---
LED_PIN = machine.Pin(48)
NUM_LEDS = 8
np = neopixel.NeoPixel(LED_PIN, NUM_LEDS)

COLORS = {
    "green":  (0, 40, 0),
    "red":    (40, 0, 0),
    "blue":   (0, 0, 40),
    "yellow": (40, 30, 0),
    "off":    (0, 0, 0),
}

def set_leds(color_name):
    c = COLORS.get(color_name, COLORS["off"])
    for i in range(NUM_LEDS):
        np[i] = c
    np.write()

def connect_wifi():
    import network
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    wlan.connect(WIFI_SSID, WIFI_PASS)
    while not wlan.isconnected():
        time.sleep(0.5)
    print(f"WiFi connected: {wlan.ifconfig()[0]}")

def blink_resolved():
    for _ in range(3):
        set_leds("green")
        time.sleep(0.3)
        set_leds("off")
        time.sleep(0.2)
    set_leds("green")

def on_message(topic, msg):
    try:
        payload = json.loads(msg)
        color = payload.get("color", "off")
        if color == "green_blink":
            blink_resolved()
        else:
            set_leds(color)
    except Exception as e:
        print(f"LED cmd error: {e}")

def main():
    connect_wifi()
    set_leds("green")

    client = MQTTClient(
        f"beacon_{BEACON_ID}",
        BROKER,
        port=1883,
        keepalive=30
    )
    client.set_callback(on_message)
    client.connect()
    client.subscribe(f"emqx/hannover/hall15/line1/beacon/{BEACON_ID}/led")

    while True:
        client.check_msg()
        time.sleep(0.1)

main()
```

---

## 11. Fleet simulator: synthetic scale layer

A lightweight Python script running on the Mac Mini publishes synthetic telemetry from 10-20 virtual devices (sensors, robots, gateways) through the same EMQX broker. The purpose is to make the EMQX Dashboard and Grafana show a realistic device estate, not just the 3 physical devices.

```python
#!/usr/bin/env python3
"""Fleet simulator: 10-20 synthetic endpoints publishing
through EMQX alongside the real demo hardware."""

import json, time, random, math, threading
import paho.mqtt.client as mqtt

BROKER = "localhost"

SIM_SENSORS = [f"sim_sensor_{i:02d}" for i in range(1, 13)]
SIM_ROBOTS = [f"sim_robot_{i:02d}" for i in range(1, 5)]
SIM_GATEWAYS = [f"sim_gw_{i:02d}" for i in range(1, 4)]

def sim_sensor(client, sensor_id):
    while True:
        client.publish(f"emqx/hannover/hall15/line1/sim/{sensor_id}/telemetry", json.dumps({
            "device_id": sensor_id,
            "timestamp": time.time(),
            "temperature": round(22.0 + random.gauss(0, 2), 1),
            "vibration_rms": round(0.3 + random.gauss(0, 0.1), 3),
            "humidity": round(45 + random.gauss(0, 5), 1),
        }))
        time.sleep(1.0 + random.uniform(-0.1, 0.1))

def sim_robot(client, robot_id):
    angle = random.uniform(0, 2 * math.pi)
    while True:
        angle += 0.05
        client.publish(f"emqx/hannover/hall15/line1/sim/{robot_id}/telemetry", json.dumps({
            "device_id": robot_id,
            "timestamp": time.time(),
            "position": {
                "x": round(2.0 + 1.5 * math.cos(angle), 2),
                "y": round(2.0 + 1.5 * math.sin(angle), 2)
            },
            "battery_pct": round(random.uniform(40, 95), 0),
            "state": random.choice(["idle", "navigating", "inspecting"]),
        }))
        time.sleep(0.5)

def sim_gateway(client, gw_id):
    while True:
        client.publish(f"emqx/hannover/hall15/line1/sim/{gw_id}/status", json.dumps({
            "device_id": gw_id,
            "timestamp": time.time(),
            "connected_devices": random.randint(8, 25),
            "throughput_msg_sec": random.randint(80, 250),
            "uptime_h": round(random.uniform(100, 2000), 0),
        }), retain=True, qos=1)
        time.sleep(5.0)

def main():
    client = mqtt.Client(client_id="fleet_simulator",
                         protocol=mqtt.MQTTv5)
    client.connect(BROKER, 1883)
    client.loop_start()

    threads = []
    for s in SIM_SENSORS:
        t = threading.Thread(target=sim_sensor, args=(client, s), daemon=True)
        t.start()
        threads.append(t)
    for r in SIM_ROBOTS:
        t = threading.Thread(target=sim_robot, args=(client, r), daemon=True)
        t.start()
        threads.append(t)
    for g in SIM_GATEWAYS:
        t = threading.Thread(target=sim_gateway, args=(client, g), daemon=True)
        t.start()
        threads.append(t)

    print(f"Fleet simulator running: {len(SIM_SENSORS)} sensors, "
          f"{len(SIM_ROBOTS)} robots, {len(SIM_GATEWAYS)} gateways")

    while True:
        time.sleep(60)

if __name__ == '__main__':
    main()
```

**Framing for visitors:** Do not present this as fake scale. Present it as: "The physical demo is these 3 devices -- the arm, the robot dog, and the status beacon. The same broker is simultaneously handling a simulated fleet of sensors, robots, and gateways. This is how real systems are developed and operated -- a mix of real assets, simulated assets, and centralized coordination through one event fabric."

---

## 12. Mac Mini software stack

The Mac Mini runs: containerized infrastructure (EMQX, InfluxDB, Grafana) via OrbStack, plus native processes (YOLO, coordinator, arm controller, fleet simulator).

**OrbStack is recommended** over Docker Desktop. OrbStack claims significantly faster startup, lower memory, and faster file I/O (see orbstack.dev for their benchmarks -- verify on your hardware before committing). Install with `brew install orbstack`. All `docker` and `docker compose` commands work identically.

### Docker Compose

```yaml
# docker-compose.yml -- Hannover Messe Demo Stack
version: "3.8"

services:
  emqx:
    image: emqx/emqx:latest
    container_name: emqx
    restart: unless-stopped
    environment:
      EMQX_NODE_NAME: "emqx@emqx-node"
      EMQX_DASHBOARD__DEFAULT_PASSWORD: "HannoverDemo2026!"
      EMQX_LISTENERS__TCP__DEFAULT__BIND: "0.0.0.0:1883"
      EMQX_LISTENERS__WS__DEFAULT__BIND: "0.0.0.0:8083"
    ports:
      - "1883:1883"    # MQTT TCP
      - "8083:8083"    # MQTT WebSocket
      - "8883:8883"    # MQTT TLS (optional)
      - "18083:18083"  # EMQX Dashboard
    volumes:
      - emqx-data:/opt/emqx/data
      - emqx-log:/opt/emqx/log
    healthcheck:
      test: ["CMD", "emqx", "ping"]
      interval: 10s
      timeout: 5s
      retries: 5

  influxdb:
    image: influxdb:2
    container_name: influxdb
    restart: unless-stopped
    environment:
      DOCKER_INFLUXDB_INIT_MODE: setup
      DOCKER_INFLUXDB_INIT_USERNAME: admin
      DOCKER_INFLUXDB_INIT_PASSWORD: HannoverDemo2026!
      DOCKER_INFLUXDB_INIT_ORG: emq-demo
      DOCKER_INFLUXDB_INIT_BUCKET: robot-telemetry
      DOCKER_INFLUXDB_INIT_ADMIN_TOKEN: hannover-demo-token-2026
    ports:
      - "8086:8086"
    volumes:
      - influxdb-data:/var/lib/influxdb2

  grafana:
    image: grafana/grafana:latest
    container_name: grafana
    restart: unless-stopped
    environment:
      GF_SECURITY_ADMIN_PASSWORD: HannoverDemo2026!
      GF_AUTH_ANONYMOUS_ENABLED: "true"
      GF_AUTH_ANONYMOUS_ORG_ROLE: Viewer
    ports:
      - "3000:3000"
    volumes:
      - grafana-data:/var/lib/grafana
      - ./grafana/provisioning:/etc/grafana/provisioning
      - ./grafana/dashboards:/var/lib/grafana/dashboards
    depends_on:
      influxdb:
        condition: service_started

volumes:
  emqx-data:
  emqx-log:
  influxdb-data:
  grafana-data:
```

### Native processes on macOS

```bash
# Install dependencies
pip install ultralytics paho-mqtt pillow numpy opencv-python

# Start native processes (use separate terminal tabs or a process manager)
python arm_controller.py &
python coordinator.py &
python ai_classifier.py &
python fleet_simulator.py &
```

### EMQX configuration after first boot

As of writing, EMQX v5.9+ under BSL 1.1 makes the Rule Engine and data integrations available on a single node without a commercial license. **Verify the current license terms at emqx.com before presenting.**

After `docker compose up`:

1. Open `http://localhost:18083` -- login with `admin` / `HannoverDemo2026!`
2. Navigate to **Integration -> Connectors -> Create -> InfluxDB**
3. Configure: Server `http://influxdb:8086`, Org `emq-demo`, Bucket `robot-telemetry`, Token `hannover-demo-token-2026`
4. Create the 3 rules from Section 5 via the **Flow Designer** or SQL editor
5. Enable **Topic Metrics** monitoring on `emqx/hannover/#`

---

## 13. Dashboard and visualization

The display monitor shows a **three-panel split screen**.

### Panel 1 -- EMQX Dashboard (`http://localhost:18083`)

Show the **Cluster Overview** page: real-time connection count (~22 clients: 1 robot dog + 1 arm controller + 1 beacon + coordinator + AI + simulator endpoints), message throughput graph, and the **Topic Metrics** view with `emqx/hannover/#` topics. The **Flow Designer** view is especially powerful -- it shows data flowing from arm fault topics through Rule Engine rules to the InfluxDB sink and task republish. Visitors can see the rule fire in real time when the arm triggers.

### Panel 2 -- Grafana Time-Series Dashboard (`http://localhost:3000`)

Pre-built dashboard with panels:

- **Arm fault timeline** (event markers showing when each fault occurred)
- **Robot dog position** (XY scatter plot from odometry, showing the path)
- **Task resolution time** (bar chart: dispatched -> classified, per task)
- **Fleet telemetry** (line charts from simulated sensors -- shows the scale estate)
- **AI classification log** (table: classification, confidence, time)
- **Arm cycle count** (counter showing production cycles completed)

### Panel 3 -- Camera + AI decision overlay (custom HTML page)

```html
<!-- Camera + classification overlay -->
<!-- IMPORTANT: vendor mqtt.min.js locally for air-gapped operation.
     Download once: curl -o mqtt.min.js https://unpkg.com/mqtt/dist/mqtt.min.js
     Serve from Mac Mini: python3 -m http.server 8080 -->
<script src="http://192.168.8.100:8080/mqtt.min.js"></script>
<div style="font-family: monospace; background: #111; color: #eee; padding: 20px;">
  <h2>Robot Dog Inspector -- Live Feed</h2>
  <canvas id="cam" width="640" height="480"></canvas>
  <p id="status" style="font-size: 20px; color: #0af;">Dog: idle</p>
  <div id="aiDecision" style="font-size: 32px; color: #0f0; padding: 16px;
       border: 2px solid #333; margin: 10px 0; text-align: center;">
    AI Decision: --
  </div>
  <h3>Task Log</h3>
  <ul id="log" style="max-height: 200px; overflow-y: auto;"></ul>
</div>
<script>
const BROKER_IP = '192.168.8.100';
const client = mqtt.connect(`ws://${BROKER_IP}:8083/mqtt`);
const ctx = document.getElementById('cam').getContext('2d');

client.on('connect', () => {
  client.subscribe('emqx/hannover/hall15/line1/robot/d1/camera/image');
  client.subscribe('emqx/hannover/hall15/line1/robot/d1/status');
  client.subscribe('emqx/hannover/hall15/line1/ai/classification');
  client.subscribe('emqx/hannover/hall15/line1/task/completed');
  client.subscribe('emqx/hannover/hall15/line1/arm/a1/status');
});

const DECISION_LABELS = {
  'empty_bin': 'EMPTY BIN -- Restocking Required',
  'wrong_item': 'WRONG ITEM -- Material Swap Required',
  'clear': 'ALL CLEAR -- No Issue Detected'
};

const DECISION_COLORS = {
  'empty_bin': '#ff4444',
  'wrong_item': '#ffaa00',
  'clear': '#44ff44'
};

client.on('message', (topic, msg) => {
  if (topic.includes('camera/image')) {
    const img = new window.Image();
    img.onload = () => ctx.drawImage(img, 0, 0, 640, 480);
    img.src = 'data:image/jpeg;base64,' + msg.toString();
  }
  if (topic.includes('robot/d1/status')) {
    const s = JSON.parse(msg.toString());
    const el = document.getElementById('status');
    el.innerText = `Dog: ${s.state}` +
      (s.target ? ` -> ${s.target}` : '');
    el.style.color = s.state === 'inspecting' ? '#ff0' :
                     s.state === 'navigating' ? '#0af' : '#0f0';
  }
  if (topic.includes('ai/classification')) {
    const c = JSON.parse(msg.toString());
    const el = document.getElementById('aiDecision');
    el.innerText = DECISION_LABELS[c.classification] || c.classification;
    el.style.color = DECISION_COLORS[c.classification] || '#fff';
    el.style.borderColor = DECISION_COLORS[c.classification] || '#333';
    setTimeout(() => {
      el.innerText = 'AI Decision: --';
      el.style.color = '#0f0';
      el.style.borderColor = '#333';
    }, 15000);
  }
  if (topic.includes('task/completed')) {
    const t = JSON.parse(msg.toString());
    const li = document.createElement('li');
    li.innerText = `${t.classification} (${(t.confidence*100).toFixed(0)}%) -- ${t.total_ms}ms total`;
    document.getElementById('log').prepend(li);
  }
});
</script>
```

The AI Decision panel is the centerpiece of this view. When a classification arrives, it displays the root cause diagnosis in large text with color coding (red for empty_bin, amber for wrong_item, green for clear). The decision stays on screen for 15 seconds so visitors can read it.

---

## 14. Eight-week build timeline

| Week | Focus | Deliverables | Risk Flags |
|------|-------|-------------|------------|
| **1** | **Procurement and Mac setup** | Order PuppyPi Standard Kit (RPi 5 4GB). Order SO-101 Starter Kit. Order spare batteries, charger, ESP32, LED strip, obstacle props, cubes, bins. Install OrbStack, `docker compose up` for EMQX + InfluxDB + Grafana. Install YOLO dependencies. Verify EMQX Dashboard loads, InfluxDB accepts writes, Grafana connects. | RISK: PuppyPi/SO-101 shipping delay -- order immediately, have backup seller. |
| **2** | **Arm setup and calibration** | Unbox SO-101. Connect via USB serial. Verify servo control with BusLinker utility. Calibrate all arm positions (home, pick, place). Build the pick-and-place loop. Tune gripper threshold for empty-pick detection. Run 100+ cycles to verify reliability. Assemble bins and cubes. Position source bin at edge of arm's reach. | RISK: Servo calibration takes patience. Budget a full day. The arm must be rock-solid before adding the robot. |
| **3** | **Robot dog unboxing and bridge** | Power up PuppyPi. SSH in, verify ROS2 in Docker. Confirm topic names with `ros2 topic list`. Write and deploy the MQTT bridge. Verify telemetry arrives in EMQX. Set up a 2x2 m test area on a similar carpet surface. Walk the dog from home to source bin via teleop (~1.5 m path), record waypoint coordinates and cmd_vel sequences. Test obstacle routing. | RISK: PuppyPi's gait on carpet may need tuning. Test on velour or similar short-pile carpet. Non-slip mat as backup. |
| **4** | **AI classification** | Photograph the source bin from the dog's camera at the inspection point (~50 images per class: empty_bin, wrong_item, clear). Label in Roboflow. Train custom YOLOv8n model. Test classification accuracy on live camera feed through MQTT round-trip. Iterate if accuracy is below 90%. | RISK: Lighting at the booth will differ from training environment. Photograph under multiple lighting conditions. Ensure the bin fills most of the dog's camera frame. |
| **5** | **Coordinator and integration** | Write the coordinator. Wire the full loop: arm fault -> coordinator dispatch -> dog navigation -> AI classification -> arm resume. Build the status beacon. Run 20+ full cycles. Tune timing, debounce, and task queue behavior. Start fleet simulator. | RISK: This is the hardest week. The coordinator orchestrates 4 subsystems. Debug one link at a time, not all at once. |
| **6** | **Dashboard and visualization** | Configure EMQX Rule Engine rules via Flow Designer. Build Grafana dashboard. Build camera + AI decision HTML overlay. Set up three-panel display layout. Tune Grafana queries for visual impact. | RISK: InfluxDB query performance. Keep retention policy to 1 hour to prevent memory bloat during repeated demos. |
| **7** | **Rehearsal and hardening** | Run the full demo 20+ times. Practice the talk track. Add auto-recovery: watchdog scripts, bridge reconnection, EMQX health checks. Build a "reset demo" script (clear InfluxDB, restart all processes, reset beacon LED to green, arm to home). Test air-gapped mode. Practice battery swap procedure. | RISK: Identify the weakest link under repeated cycling. Common failures: WiFi drops, dog battery drain, arm servo drift. |
| **8** | **Packaging and transport** | Pack all hardware. Create a single-page setup checklist. Full "cold start from packed state" rehearsal -- unpack, connect, boot, demo in under 15 minutes. Verify EU power compatibility. Ship or carry to Hannover. | RISK: EU Schuko adapters. All power supplies (RPi, Mac Mini, SO-101 12V) are universal voltage. Bring spares of everything small. |

### Key risks

See the full **Risk Register** in Section 17. The top risks during build are: arm servo calibration drift (mitigate with daily recalibration check), WiFi interference (mitigate with isolated 5 GHz network + Ethernet fallback), and dog battery drain during long show days (mitigate with spare packs). The floor arena keeps dog gait risk low -- stable carpet surface, generous room for odometry drift.

---

## 15. Booth demo script: two minutes from fault to resolution

### What the visitor sees

A floor arena behind retractable belts. In the back-right corner, a small robotic arm on a low platform picks colored cubes from a supply bin and places them in a tray. A robot dog sits at the front-left corner, motionless. A couple of small obstacles mark the path between them. A large monitor behind the arena -- mounted on the backlit wall or a floor stand -- shows three panels: a broker dashboard, time-series charts, and a camera feed with a large "AI Decision" display. A green LED beacon glows near the dog. Everything is calm, running. The supply bin sits in the center of the arena, clearly separate from the arm. The whole scene is visible from the aisle at a glance.

### Talk track (2 minutes)

**[0:00 -- Hook + interaction, 20 seconds]**
"See that arm picking cubes from the supply bin? Reach in and take a few out."
*(Operator unclips one stanchion belt so the visitor can reach the source bin in the center of the arena. Visitor empties the bin. Arm attempts pick, gripper closes on nothing. Beacon goes red. Robot dog stands up and starts walking across the arena toward the source bin.)*
"You just broke the production line. Watch the dog."

**[0:20 -- Dog walks, crowd watches, 15 seconds]**
*(The dog walks ~1.5 m across the arena, navigating around the obstacles. This is the most visually dramatic moment -- let it play out. The crowd watches a robot dog walk with purpose across a real floor space. It arrives at the source bin, stops, and its camera faces the bin.)*
"The arm knows the pick failed -- but it does not know why. EMQX dispatched the robot dog to inspect the supply point."

**[0:35 -- Architecture walkthrough, 40 seconds]**
"The arm reported 'pick failed' to EMQX, the MQTT broker running on that Mac Mini. The Rule Engine -- no code, just SQL -- evaluated the fault and created an inspection task. The dog walked to the supply bin, its camera sent a frame through MQTT, and our YOLO model classified the root cause. Look at the screen -- 'Empty bin.' That diagnosis flows back through EMQX, the operator sees what happened, and the whole event is logged."
*(Point at EMQX Flow Designer showing the data path. Point at the AI Decision panel. The dog walks back to its home position.)*

**[1:15 -- Scale narrative, 30 seconds]**
"Right now you're looking at 3 physical devices and about 20 simulated ones -- all publishing through the same broker. EMQX handles them identically. Now imagine this is not 3 devices but 3,000 -- across a factory floor, a warehouse, a logistics network. Same architecture, same broker, same Rule Engine. That's how real deployments scale: one event fabric across physical and digital assets."

**[1:45 -- Differentiation, 20 seconds]**
"This entire demo runs on a local network with no cloud dependency. EMQX runs on-premises, at the edge, or in your private cloud. No data leaves your network. And because it speaks standard MQTT, it works with every PLC, every sensor, every robot framework."

**[2:05 -- Close, 10 seconds]**
"Want to try it again? This time, put something wrong in the bin instead of emptying it. The AI will give a different diagnosis."
*(Invite them to trigger the backup fault mode. Transition to Flow Designer for technical conversation.)*

### Pivot points for follow-up conversations

- **"We use ROS2"** -> Show the 60-line bridge code. Explain how any ROS2 robot connects to EMQX.
- **"We have thousands of sensors"** -> Point at the simulated fleet in Grafana. Show EMQX handling 20+ concurrent publishers. Discuss clustering for larger deployments.
- **"We need cloud integration"** -> EMQX bridges to Kafka, AWS IoT, Azure. Show the 40+ native connectors in the Dashboard.
- **"What about latency?"** -> Point at the task resolution time in Grafana. Compare edge orchestration to cloud round-trip.
- **"Can we try it?"** -> Let them empty the bin or put wrong items in. Show the different AI classifications.
- **"Why doesn't the arm just look at it?"** -> "The arm is a dumb actuator -- servo feedback only. In a real factory, the PLC reports 'cycle fault' but can't see the supply chain. That's why you need mobile inspection."

---

## 16. Demo operating modes

The demo must handle three scenarios. Build and test all three.

### Mode A -- Unattended loop

For when booth staff are busy or away. The coordinator publishes a synthetic arm fault every 60-90 seconds. The robot dog dispatches, walks across the arena to the source bin, inspects, and the cycle repeats. Meanwhile the arm continues its pick-and-place loop (the synthetic faults don't require actual workspace disruption -- the coordinator injects them directly). The dashboard and beacon LEDs tell the story without narration. This mode keeps the booth alive during lulls and attracts visitors who see movement from the aisle.

**Implementation:** Add a `demo_mode` flag to the coordinator. When `mode == "auto"`, a background timer publishes a synthetic fault to `emqx/hannover/hall15/line1/arm/a1/fault` every 60-90 seconds. The rest of the pipeline runs identically.

### Mode B -- Visitor-trigger mode

The primary mode when booth staff are present. The arm runs its pick-and-place loop. A visitor empties the source bin (primary) or places wrong items in it (backup). The arm's pick fails, it publishes an ambiguous fault, and the dog is dispatched to diagnose. The operator narrates the live dispatch chain. This is the 2-minute talk track from Section 15.

### Mode C -- Fallback mode

If robot dog movement fails mid-demo (low battery, WiFi drop, gait issue):

1. Manually trigger a "virtual arrival" in the coordinator (a keyboard shortcut or MQTT publish: `emqx/hannover/hall15/line1/robot/d1/commands/force_arrive`).
2. The classification/update path still runs. The beacon resolves, the dashboard updates, the task log records the event.
3. The EMQX and Rule Engine story stays intact -- you lose the physical actuation but not the architecture narrative.

**You need this fallback.** Practice switching to it in under 30 seconds during Week 7 rehearsals.

### Mode switching

Add a simple control topic `emqx/hannover/hall15/line1/demo/mode` that accepts `{"mode": "auto"}`, `{"mode": "visitor"}`, or `{"mode": "fallback"}`. The coordinator subscribes and switches behavior. An operator can switch modes by publishing to this topic from the EMQX Dashboard's built-in MQTT client or from a small control script on the Mac mini.

---

## 17. Risk register

| # | Risk | Likelihood | Impact | Mitigation |
|---|------|-----------|--------|------------|
| 1 | **Dog gait instability on arena floor** -- PuppyPi slips on booth carpet or walks inconsistently | Low | Medium | Test on velour carpet surface in Week 3. Non-slip mat along walking path if needed. Low speed (0.10-0.12 m/s). Generous room for odometry drift on 1.5 m path. Have Mode C fallback ready. |
| 2 | **Dog battery drain** -- 45-60 min battery life requires frequent swaps during 8-hour show days | High | Medium | 3-4 spare LiPo packs + charger at booth. Swap during natural pauses between visitor groups. Mode A uses intermittent walking to extend battery life. |
| 3 | **Arm servo calibration drift** -- pick-and-place positions drift after hours of operation | Medium | Medium | Morning recalibration check (5 min). Conservative pick/place margins. Servo temperature monitoring via telemetry. Spare cubes in case of drops. |
| 4 | **Arm pick-and-place unreliability** -- arm misses picks or drops cubes unrelated to visitor interference | Medium | High | Extensive calibration in Week 2 (100+ cycles). Oversized gripper opening. Lightweight cubes. If persistent, simplify to slower cycle with longer pauses. |
| 5 | **AI classification unreliable** -- YOLO misclassifies under booth lighting | Medium | Medium | Constrained 3-class model on distinct workspace states. Train with varied lighting. Have a rules-only fallback (skip AI, resolve on arrival alone). |
| 6 | **WiFi interference at Hannover Messe** -- 2.4/5 GHz congested by thousands of devices | High | High | Travel router creates isolated 5 GHz network. Bring Cat6 Ethernet for Mac mini as wired fallback. Test on show day morning. |
| 7 | **Robot dog or arm DOA or shipping delay** | Low | High | Order early with easy-return policies. Each component degrades gracefully: without the dog, use Mode C (arm + EMQX + dashboard still works). Without the arm, use synthetic faults only. |
| 8 | **PuppyPi ROS2 topic names differ from expected** | Medium | Low | Verify with `ros2 topic list` immediately upon receipt in Week 3. The bridge code is easily adapted. |

---

## 18. Minimum viable version

If time gets tight, build this first and call it done:

- 1x SO-101 arm running pick-and-place loop
- Arm fault detection via servo feedback (pick_failed)
- EMQX + coordinator on Mac mini
- 1x status beacon (ESP32 + LED strip)
- **No robot dog yet** -- coordinator receives fault, logs it, updates beacon and dashboard, auto-resolves after 5 seconds
- 5-10 simulated endpoints
- One Grafana dashboard (arm fault timeline + fleet telemetry)
- Mode B (visitor-trigger) only

This version proves the core: production fault -> EMQX -> Rule Engine -> visible response -> dashboard. The arm is the star; EMQX is the brain.

**Then add, in order of value:**
1. PuppyPi robot dog (physical dispatch to source bin)
2. Camera AI classification (YOLO v8n: empty_bin, wrong_item, clear)
3. AI Decision display panel
4. Backup fault mode (wrong_item)
5. Mode A (unattended loop)
6. Obstacle props as visual texture along dog's path
7. Mode C fallback
8. Richer dashboard (task resolution times, classification log)

---

## Assumptions and open questions

**Assumptions:**
- The Mac Mini M2 has built-in Gigabit Ethernet.
- The PuppyPi Standard Kit (RPi 5 4GB) ships with ROS2 Humble in a Docker container on Raspberry Pi OS. Confirm upon receipt.
- The PuppyPi's camera publishes `sensor_msgs/CompressedImage`. Verify topic names with `ros2 topic list` upon receipt.
- The SO-101 Starter Kit includes one follower arm (assembled, no camera). It connects via USB serial through the BusLinker V3.0 board. The arm has no diagnostic camera -- fault detection is servo feedback only.
- ESP32-S3 board supports MicroPython with `umqtt` and `neopixel` libraries. Well-established; low risk.
- Booth provides EU Schuko mains power (booth spec: PREM fair-package Premium, Hall 15, Stand E25). The demo runs in a 2 x 2 m stanchion-fenced floor arena at the front-right of the booth.
- Booth footprint is 5,000 x 4,000 mm with a cabin/door on the right side. The bar counter can be moved left to clear the front-right area for the arena.
- Booth floor is raised (101 mm) with anthracite velour carpet -- suitable for PuppyPi walking.

**Open questions to resolve in Week 1:**
- Exact ROS2 topic names on the PuppyPi (varies by firmware -- check immediately upon receipt)
- Whether PuppyPi odometry is accurate enough for deterministic waypoint routing on a ~1.5 m path, or if camera-based correction is needed (floor arena is forgiving -- small drift is invisible)
- PuppyPi walking surface compatibility -- test on velour carpet or similar short-pile surface; order non-slip mat proactively as backup
- SO-101 gripper position threshold for detecting empty picks -- calibrate with actual cubes
- Dog camera angle at source bin inspection point -- ensure the bin fills most of the frame for reliable YOLO classification

**Booth logistics -- confirm before deadline (4 weeks before show = ~March 23):**
- Confirm socket count and positions with stand provider (4 sockets included, but position is flexible)
- Confirm with stand provider that the bar counter can be repositioned left to clear the front-right area for the 2 x 2 m floor arena
- Confirm backlit wall graphic dimensions and submit artwork (2 walls, each 2,000 x 3,000 mm)

---

## Conclusion

This demo achieves one thing cleanly: **a production line fault triggers a visible, end-to-end diagnostic response through EMQX.** The visitor empties the source bin. The arm fails to pick and publishes an ambiguous fault -- "pick failed, cause unknown." The Rule Engine dispatches the robot dog to the source bin -- a physically separate inspection point a meter away across the arena floor. The dog walks there, its camera feeds YOLO, which classifies the root cause: "empty bin." The diagnosis appears on screen. The arm knows something broke; the dog figured out why; EMQX connected them. The floor arena makes this separation viscerally obvious -- the dog's walk across the space is the moment that stops people in the aisle. That separation of concerns -- production vs. diagnostics, mediated by an event broker -- is the architecture story every manufacturing visitor at Hannover Messe will understand. The entire system runs on a Mac Mini, one Raspberry Pi, one USB-connected arm, and a single ESP32 -- air-gapped, self-hosted, and recoverable from any failure in under 2 minutes.
