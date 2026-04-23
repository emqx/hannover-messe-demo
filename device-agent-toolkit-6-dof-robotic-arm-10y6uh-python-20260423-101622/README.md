# 6-DOF Robotic Arm — Device Toolkit

Generated local device toolkit for Device Agent.

- Runtime: Python
- Namespace: tenant-a
- Product ID: 6-dof-robotic-arm-10y6uh
- Default device ID: 6-dof-robotic-arm-10y6uh-local-20260423101610

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your broker and credentials
python3 src/main.py
```

## Product model

### Commands

- `pick`: Pick up an object from a target pose.. Params: target_pose (object, required).
- `place`: Place an object at a target pose.. Params: target_pose (object, required).
- `home`: Move the arm to its home position.. Params: none.
- `open_gripper`: Open the gripper.. Params: none.
- `close_gripper`: Close the gripper.. Params: none.
- `reach`: Move the arm to a target pose without performing a pick or place action.. Params: target_pose (object, required).
- `hold`: Hold the current pose for a specified duration.. Params: duration_sec (number, required).
- `wave`: Perform a wave trick motion.. Params: none.
- `salute`: Perform a salute trick motion.. Params: none.
- `bow`: Perform a bow trick motion.. Params: none.
- `point`: Perform a pointing trick motion.. Params: none.
- `shake_hands`: Perform a handshake trick motion.. Params: none.
- `stretch`: Perform a stretch trick motion.. Params: none.
- `curl_up`: Perform a curled-up trick motion.. Params: none.
- `nod`: Perform a nodding trick motion.. Params: none.
- `show_off_flex`: Perform a show-off flex trick motion.. Params: none.
- `start_cycle`: Start the continuous pick-and-place cycle.. Params: none.
- `pause_cycle`: Pause the continuous pick-and-place cycle.. Params: none.
- `resume_cycle`: Resume the continuous pick-and-place cycle.. Params: none.

### Telemetry

- `arm_state`: Current overall arm state.. Type: string. Default: "idle".
- `cycle_status`: Current continuous cycle status.. Type: string. Default: "idle".
- `gripper_position`: Current gripper opening position as a percentage.. Type: number. Default: 100.
- `motor_temperature`: Current motor temperature in degrees Celsius.. Type: number. Default: 41.8.
- `motor_current`: Current motor load current in amperes.. Type: number. Default: 1.6.
- `fault_state`: Current fault state of the arm.. Type: string. Default: "ok".

### Events

- `cycle_state_changed`: info. Emitted when the continuous pick-and-place cycle changes state.. Payload fields: cycle_status (string, required), reason (string, optional).
- `operation_completed`: info. Emitted when a motion, pick, place, or trick operation completes.. Payload fields: operation (string, required), result (string, required), details (object, optional).
- `fault_detected`: alert. Emitted when the arm detects a fault condition.. Payload fields: code (string, required), message (string, optional).

## Files to focus on

- `src/device.py` — refine spec-driven command handling, state changes, and event emission.
- `src/main.py` — runtime startup and env wiring.
- `device-spec.json` — source of truth for commands, telemetry fields, and events.
