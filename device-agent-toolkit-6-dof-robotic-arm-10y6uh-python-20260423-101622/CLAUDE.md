# CLAUDE.md

This folder is a generated Device Agent local device toolkit for one modeled device instance.

## Current defaults

- Device name: 6-DOF Robotic Arm
- Runtime: Python
- Namespace: tenant-a
- Product ID: 6-dof-robotic-arm-10y6uh
- Default device ID: 6-dof-robotic-arm-10y6uh-local-20260423101610

## Files to focus on

- `src/device.py`: refine the default spec-driven command handling, state changes, and event emission.
- `src/main.py`: keep runtime startup and env wiring compatible.
- `device-spec.json`: source of truth for commands, telemetry fields, and events.
- `README.md`: quick-start and developer guidance for this generated toolkit.

## Rules

1. Keep MQTT topics and payloads compatible with the Device Agent platform.
2. Do not rename command names, parameter names, telemetry fields, or event names from `device-spec.json`.
3. Runtime state must stay inside the telemetry fields defined by `device-spec.json`.
4. After each real state change, call `device.publish_state_snapshot()` immediately.
5. Emit modeled events only with `device.send_event(event_name, payload)`, using exact event names and output fields from `device-spec.json`.
6. Keep the scaffold README as the base. Keep `CLAUDE.md`, `device-spec.json`, and `.env.example` unchanged. If README.md needs changes, make only the smallest incremental update needed.
7. Prefer editing `src/device.py` and other bundle-local business-logic files.
8. Do not install dependencies, do not run the project, and do not execute runtime verification commands.
