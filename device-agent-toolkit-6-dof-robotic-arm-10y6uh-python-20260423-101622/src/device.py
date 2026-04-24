import json
import os
import ssl
import threading
import time
from typing import Any, TypedDict
from urllib.parse import urlparse

from paho.mqtt import client as mqtt

import tricks
from arm_client import ArmClient


class GeneratedDeviceState(TypedDict):
    arm_state: str
    cycle_status: str
    gripper_position: float
    motor_temperature: float
    motor_current: float
    fault_state: str


class DeviceSpec:
    def __init__(self, spec: dict) -> None:
        self.name = spec.get("name", "")
        self.description = spec.get("description", "")
        self.telemetry = spec.get("telemetry", {})
        self.commands = spec.get("commands", {})
        self.events = spec.get("events", {})


def _normalize_type(type_str: str) -> str:
    t = type_str.strip().lower()
    if t in ("boolean", "bool"):
        return "boolean"
    if t in ("number", "integer", "int", "float", "double"):
        return "number"
    if t in ("object", "json"):
        return "object"
    if t in ("array", "list"):
        return "array"
    return "string"


def _value_type_of(value: Any) -> str | None:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return None


def _is_compatible(spec_type: str, value: Any) -> bool:
    return _value_type_of(value) == _normalize_type(spec_type)


def validate_command_against_spec(spec: DeviceSpec, command: str, params: dict) -> dict:
    cmd_spec = spec.commands.get(command)
    allowed = list(spec.commands.keys())
    if not cmd_spec:
        return {
            "valid": False,
            "errors": [f'Unknown command "{command}". Use a command name defined in spec.commands.'],
            "allowedCommands": allowed,
            "expectedCommand": None,
        }

    errors = []
    parameters = cmd_spec.get("parameters", {})

    for param_name, param_spec in parameters.items():
        value = params.get(param_name)
        if value is None:
            if param_spec.get("required", False):
                errors.append(f'Missing required parameter "{param_name}".')
            continue
        if not _is_compatible(param_spec.get("type", "string"), value):
            expected = _normalize_type(param_spec.get("type", "string"))
            errors.append(f'Parameter "{param_name}" has invalid type. Expected {expected}.')

    known = set(parameters.keys())
    for param_name in params:
        if param_name not in known:
            errors.append(f'Unknown parameter "{param_name}".')

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "allowedCommands": allowed,
        "expectedCommand": {
            "description": cmd_spec.get("description", ""),
            "parameters": {
                name: {
                    "type": _normalize_type(p.get("type", "string")),
                    "required": p.get("required", False),
                    "description": p.get("description", ""),
                }
                for name, p in parameters.items()
            },
        },
    }


def apply_command_to_state(spec: DeviceSpec, state: dict, command: str, params: dict) -> dict:
    next_state = dict(state)

    for key, value in params.items():
        if key in next_state:
            next_state[key] = value

    first_value = next(iter(params.values())) if params else None

    if "online" in next_state:
        next_state["online"] = True
    if "connected" in next_state:
        next_state["connected"] = True

    if command in next_state and first_value is not None:
        next_state[command] = first_value

    if (
        params
        and command in spec.telemetry
        and _normalize_type(spec.telemetry[command].get("type", "string")) == "object"
    ):
        next_state[command] = params

    if "last_command" in next_state:
        next_state["last_command"] = command

    if "updated_at" in next_state:
        next_state["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S.%fZ", time.gmtime())

    return next_state


class DeviceClient:
    def __init__(
        self,
        *,
        broker_url: str,
        namespace: str,
        product_id: str,
        device_id: str,
        topic_templates: dict[str, str],
        client_id: str | None = None,
        username: str | None = None,
        password: str | None = None,
        mqtt_debug: bool = False,
        tls_ca_file: str | None = None,
        tls_cert_file: str | None = None,
        tls_key_file: str | None = None,
        tls_reject_unauthorized: bool = True,
    ) -> None:
        self.broker_url = broker_url
        self.namespace = namespace
        self.product_id = product_id
        self.device_id = device_id
        self.topic_templates = topic_templates
        self.mqtt_debug = mqtt_debug
        self._username = username
        self._password = password
        self._tls_ca_file = tls_ca_file
        self._tls_cert_file = tls_cert_file
        self._tls_key_file = tls_key_file
        self._tls_reject_unauthorized = tls_reject_unauthorized

        parsed = urlparse(broker_url)
        self._host = parsed.hostname or "localhost"
        self._use_tls = parsed.scheme == "mqtts" or bool(
            tls_ca_file or tls_cert_file or tls_key_file
        )
        self._port = parsed.port or (8883 if self._use_tls else 1883)

        self._client_id = client_id or f"{namespace}/dev/{device_id}"
        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=self._client_id
        )

        if username:
            self._client.username_pw_set(username, password=password)

        if self._use_tls:
            cert_reqs = ssl.CERT_REQUIRED if tls_reject_unauthorized else ssl.CERT_NONE
            self._client.tls_set(
                ca_certs=tls_ca_file,
                certfile=tls_cert_file,
                keyfile=tls_key_file,
                cert_reqs=cert_reqs,
            )
            if not tls_reject_unauthorized:
                self._client.tls_insecure_set(True)

        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message
        self._client.on_disconnect = self._on_disconnect

        self._on_connected_callback: Any = None
        self._on_command_callback: Any = None
        self._connected = False

    def _resolve_topic(self, key: str) -> str:
        template = self.topic_templates.get(key, "")
        return (
            template.replace("{{productId}}", self.product_id)
            .replace("{{deviceId}}", self.device_id)
            .replace("{productId}", self.product_id)
            .replace("{deviceId}", self.device_id)
        )

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: dict,
        reason_code: mqtt.ReasonCode,
        properties: Any,
    ) -> None:
        del userdata, flags, properties
        if reason_code.is_failure:
            print(f"[device-sdk] connect failed: {reason_code}")
            return
        self._connected = True
        commands_topic = self._resolve_topic("deviceCommands")
        if commands_topic:
            client.subscribe(commands_topic, qos=1)
            if self.mqtt_debug:
                print(f"[device-sdk] subscribed to {commands_topic}")
        if self._on_connected_callback:
            self._on_connected_callback()

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        reason_code: mqtt.ReasonCode,
        properties: Any,
    ) -> None:
        del client, userdata, properties
        self._connected = False
        if self.mqtt_debug:
            print(f"[device-sdk] disconnected: {reason_code}")

    def _on_message(self, client: mqtt.Client, userdata: Any, message: mqtt.MQTTMessage) -> None:
        del client, userdata
        try:
            payload = json.loads(message.payload.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            print(f"[device-sdk] invalid JSON payload: {message.payload!r}")
            return

        if self.mqtt_debug:
            print(f"[device-sdk] command: {payload}")

        if self._on_command_callback:
            self._on_command_callback(payload)

    def set_on_connected(self, callback: Any) -> None:
        self._on_connected_callback = callback

    def set_on_command(self, callback: Any) -> None:
        self._on_command_callback = callback

    def connect(self) -> None:
        self._client.connect(self._host, self._port, keepalive=60)
        self._client.loop_start()

    def disconnect(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    def publish_telemetry(self, telemetry_type: str, data: dict) -> None:
        topic = self._resolve_topic("deviceTelemetry")
        if not topic or not self._connected:
            return
        payload = {
            "type": telemetry_type,
            "ts": int(time.time() * 1000),
            "data": data,
        }
        self._client.publish(topic, json.dumps(payload), qos=0, retain=False)
        if self.mqtt_debug:
            print(f"[device-sdk] published telemetry to {topic}")

    def publish_status(self, status: str, state: dict) -> None:
        self.publish_telemetry("status", {"status": status, "state": state})

    def publish_response(self, command: str, response: dict, request_id: str | None = None) -> None:
        topic = self._resolve_topic("deviceResponses")
        if not topic or not self._connected:
            return
        # Canonical DeviceResponseMessage shape: code/msg/data/requestId/ts at
        # top level (see _references/device-sdk/src/client.ts sendResponse).
        # `response` here is itself a {code, msg, data} dict from the caller.
        payload = {
            "code": response.get("code", 0),
            "msg": response.get("msg", "ok"),
            "data": response.get("data"),
            "ts": int(time.time() * 1000),
        }
        if request_id:
            payload["requestId"] = request_id
        self._client.publish(topic, json.dumps(payload), qos=1, retain=False)
        if self.mqtt_debug:
            print(f"[device-sdk] published response to {topic}")

    def publish_event(self, event_name: str, event_data: dict) -> None:
        topic = self._resolve_topic("deviceEvent")
        if not topic or not self._connected:
            return
        payload = {
            "type": event_name,
            "ts": int(time.time() * 1000),
            "data": event_data,
        }
        self._client.publish(topic, json.dumps(payload), qos=1, retain=False)
        if self.mqtt_debug:
            print(f"[device-sdk] published event to {topic}")


NOT_IMPLEMENTED_COMMANDS = {
    "pick": "run.py owns the pick-and-place cycle; this agent does not execute pick.",
    "place": "run.py owns the pick-and-place cycle; this agent does not execute place.",
    "reach": "free-form target_pose reaches are not implemented in this agent.",
    "start_cycle": "cycle control lives in run.py; send a resume signal there instead.",
    "pause_cycle": "cycle control lives in run.py; send a resume signal there instead.",
    "resume_cycle": "cycle control lives in run.py; send a resume signal there instead.",
}


class GeneratedDevice:
    def __init__(
        self,
        *,
        broker_url: str,
        namespace: str | None = None,
        product_id: str,
        device_id: str,
        topic_templates: dict[str, str],
        client_id: str | None = None,
        username: str | None = None,
        password: str | None = None,
        mqtt_debug: bool = False,
        mqtt_tls_insecure: bool = False,
        mqtt_tls_ca_file: str | None = None,
        mqtt_tls_cert_file: str | None = None,
        mqtt_tls_key_file: str | None = None,
        mqtt_tls_reject_unauthorized: bool | None = None,
        arm_client: ArmClient | None = None,
    ) -> None:
        self._spec = self._load_spec()
        self._state: dict = {
  "arm_state": "idle",
  "cycle_status": "idle",
  "gripper_position": 100,
  "shoulder_pan_position": 0.0,
  "shoulder_lift_position": 0.0,
  "elbow_flex_position": 0.0,
  "wrist_flex_position": 0.0,
  "wrist_roll_position": 0.0,
  "motor_temperature": 41.8,
  "motor_current": 1.6,
  "fault_state": "ok"
}
        self._model_id = "model_81671657b110a583fcc541a45073e49e"

        tls_reject = (
            mqtt_tls_reject_unauthorized
            if mqtt_tls_reject_unauthorized is not None
            else (not mqtt_tls_insecure)
        )

        self._client = DeviceClient(
            broker_url=broker_url,
            namespace=namespace or "namespace-001",
            product_id=product_id,
            device_id=device_id,
            topic_templates=topic_templates,
            client_id=client_id,
            username=username,
            password=password,
            mqtt_debug=mqtt_debug,
            tls_ca_file=mqtt_tls_ca_file,
            tls_cert_file=mqtt_tls_cert_file,
            tls_key_file=mqtt_tls_key_file,
            tls_reject_unauthorized=tls_reject,
        )

        self._client.set_on_connected(self._on_connected)
        self._client.set_on_command(self._handle_command)

        self._arm = arm_client or ArmClient()
        self._motion_lock = threading.Lock()

    def _load_spec(self) -> DeviceSpec:
        spec_path = os.path.join(os.path.dirname(__file__), "..", "device-spec.json")
        with open(spec_path, "r", encoding="utf-8") as f:
            return DeviceSpec(json.load(f))

    @property
    def current_state(self) -> dict:
        return dict(self._state)

    def _on_connected(self) -> None:
        self.publish_state_snapshot()

    def _handle_command(self, command_msg: dict) -> None:
        cmd = command_msg.get("cmd", "")
        params = command_msg.get("params", {}) or {}
        request_id = command_msg.get("requestId")

        validation = validate_command_against_spec(self._spec, cmd, params)

        if not validation["valid"]:
            response = {
                "code": 400,
                "msg": validation["errors"][0] if validation["errors"] else f"Invalid command: {cmd}",
                "data": {
                    "ok": False,
                    "command": cmd,
                    "params": params,
                    "errors": validation["errors"],
                    "state": self._state,
                },
            }
            self._client.publish_response(cmd, response, request_id=request_id)
            return

        if cmd in NOT_IMPLEMENTED_COMMANDS:
            self._respond_not_implemented(cmd, params, request_id=request_id)
            return

        if cmd in tricks.TRICKS or cmd in {"home", "open_gripper", "close_gripper", "hold", "move_joints", "play_keyframes"}:
            threading.Thread(
                target=self._execute_motion,
                args=(cmd, params, request_id),
                daemon=True,
            ).start()
            return

        # Unknown-to-this-agent but spec-valid: fall back to generic state apply.
        next_state = apply_command_to_state(self._spec, self._state, cmd, params)
        self._state = next_state
        self.publish_state_snapshot()
        self._client.publish_response(cmd, {
            "code": 0,
            "msg": "ok",
            "data": {"ok": True, "command": cmd, "params": params, "state": next_state},
        }, request_id=request_id)

    def _respond_not_implemented(self, cmd: str, params: dict, request_id: str | None = None) -> None:
        reason = NOT_IMPLEMENTED_COMMANDS[cmd]
        self._client.publish_response(cmd, {
            "code": 501,
            "msg": f"not_implemented: {reason}",
            "data": {
                "ok": False,
                "command": cmd,
                "params": params,
                "error": "not_implemented",
                "state": self._state,
            },
        }, request_id=request_id)
        self.send_event("operation_completed", {
            "operation": cmd,
            "result": "not_implemented",
            "details": {"reason": reason},
        })

    def _execute_motion(self, cmd: str, params: dict, request_id: str | None = None) -> None:
        if not self._motion_lock.acquire(blocking=False):
            self._client.publish_response(cmd, {
                "code": 409,
                "msg": "busy",
                "data": {
                    "ok": False,
                    "command": cmd,
                    "params": params,
                    "error": "busy",
                    "state": self._state,
                },
            }, request_id=request_id)
            return
        try:
            self._state["arm_state"] = f"moving:{cmd}"
            self.publish_state_snapshot()

            ok, details = self._run_motion(cmd, params)

            self._state["arm_state"] = "idle"
            if ok:
                self._state["fault_state"] = "ok"
            else:
                self._state["fault_state"] = details.get("error", "motion_failed")

            pose = self._arm.read_pose(timeout=1.0)
            if pose:
                # Surface every joint angle in telemetry so the LLM can reason
                # about current pose. Field names mirror the device-spec.json.
                _joint_to_field = {
                    "shoulder_pan.pos": "shoulder_pan_position",
                    "shoulder_lift.pos": "shoulder_lift_position",
                    "elbow_flex.pos": "elbow_flex_position",
                    "wrist_flex.pos": "wrist_flex_position",
                    "wrist_roll.pos": "wrist_roll_position",
                    "gripper.pos": "gripper_position",
                }
                for src, dst in _joint_to_field.items():
                    if src in pose:
                        self._state[dst] = float(pose[src])

            self.publish_state_snapshot()

            self.send_event("operation_completed", {
                "operation": cmd,
                "result": "ok" if ok else "failed",
                "details": details,
            })
            if not ok:
                self.send_event("fault_detected", {
                    "code": details.get("error", "motion_failed"),
                    "message": f"{cmd} failed: {details.get('error', 'unknown')}",
                })

            self._client.publish_response(cmd, {
                "code": 0 if ok else 500,
                "msg": "ok" if ok else details.get("error", "motion_failed"),
                "data": {
                    "ok": ok,
                    "command": cmd,
                    "params": params,
                    "details": details,
                    "state": self._state,
                },
            }, request_id=request_id)
        finally:
            self._motion_lock.release()

    def _run_motion(self, cmd: str, params: dict) -> tuple[bool, dict]:
        if cmd in tricks.TRICKS:
            keyframes = tricks.TRICKS[cmd]()
            total = 0.0
            for index, (target, duration) in enumerate(keyframes):
                res = self._arm.move(target, duration)
                total += float(res.get("elapsed_s", 0.0))
                if not res.get("ok"):
                    return False, {
                        "trick": cmd,
                        "failed_keyframe": index,
                        "keyframes": len(keyframes),
                        "elapsed_s": round(total, 3),
                        "error": res.get("error", "motion_failed"),
                    }
            return True, {
                "trick": cmd,
                "keyframes": len(keyframes),
                "elapsed_s": round(total, 3),
            }

        if cmd == "home":
            res = self._arm.move(dict(tricks.HOME_POSE), duration_s=2.0)
            return self._scalar_result(res)

        if cmd == "open_gripper":
            res = self._arm.move({"gripper.pos": tricks.GRIPPER_OPEN}, duration_s=0.6)
            return self._scalar_result(res)

        if cmd == "close_gripper":
            res = self._arm.move({"gripper.pos": tricks.GRIPPER_CLOSED}, duration_s=0.6)
            return self._scalar_result(res)

        if cmd == "hold":
            duration = float(params.get("duration_sec", 0) or 0)
            time.sleep(max(0.0, duration))
            return True, {"duration_sec": duration}

        if cmd == "move_joints":
            target = self._joints_to_target(params.get("joints") or {})
            if not target:
                return False, {"error": "no_joints_specified"}
            duration = float(params.get("duration_sec", 1.0) or 1.0)
            res = self._arm.move(target, duration_s=duration)
            ok, details = self._scalar_result(res)
            details["joints"] = list(target.keys())
            return ok, details

        if cmd == "play_keyframes":
            keyframes = params.get("keyframes") or []
            # The device-agent platform sometimes serialises arrays as objects
            # with stringified indices (e.g. {"0": {...}, "1": {...}, "length": 3})
            # or even double-wraps as {"keyframes": [...]}. Normalise all forms.
            if isinstance(keyframes, dict):
                if "keyframes" in keyframes and isinstance(keyframes["keyframes"], (list, dict)):
                    keyframes = keyframes["keyframes"]
                if isinstance(keyframes, dict):
                    # collect numeric-keyed entries, drop "length" etc
                    numbered = [(int(k), v) for k, v in keyframes.items() if str(k).isdigit()]
                    keyframes = [v for _, v in sorted(numbered)]
            if not isinstance(keyframes, list) or not keyframes:
                return False, {"error": "no_keyframes"}
            total = 0.0
            for index, kf in enumerate(keyframes):
                if not isinstance(kf, dict):
                    return False, {"error": f"keyframe_{index}_not_object", "elapsed_s": round(total, 3)}
                target = self._joints_to_target(kf.get("joints") or {})
                if not target:
                    return False, {"error": f"keyframe_{index}_no_joints", "elapsed_s": round(total, 3)}
                duration = float(kf.get("duration_sec", 1.0) or 1.0)
                res = self._arm.move(target, duration_s=duration)
                total += float(res.get("elapsed_s", 0.0))
                if not res.get("ok"):
                    return False, {
                        "failed_keyframe": index,
                        "error": res.get("error", "motion_failed"),
                        "elapsed_s": round(total, 3),
                    }
            return True, {"keyframes": len(keyframes), "elapsed_s": round(total, 3)}

        return False, {"error": "unhandled_motion"}

    @staticmethod
    def _joints_to_target(joints: dict) -> dict:
        """Translate {joint_name: degrees} to {joint_name.pos: clamped_degrees}.
        Unknown joints are dropped silently. Each value is clamped to within
        +/- tricks.MAX_DELTA of tricks.HOME_POSE for that joint."""
        if not isinstance(joints, dict):
            return {}
        target: dict[str, float] = {}
        for name, value in joints.items():
            if not isinstance(name, str):
                continue
            key = name if name.endswith(".pos") else f"{name}.pos"
            if key not in tricks.POS_KEYS:
                continue
            try:
                v = float(value)
            except (TypeError, ValueError):
                continue
            lo = tricks.HOME_POSE[key] - tricks.MAX_DELTA
            hi = tricks.HOME_POSE[key] + tricks.MAX_DELTA
            target[key] = max(lo, min(hi, v))
        return target

    @staticmethod
    def _scalar_result(res: dict) -> tuple[bool, dict]:
        ok = bool(res.get("ok"))
        details: dict[str, Any] = {"elapsed_s": float(res.get("elapsed_s", 0.0))}
        if not ok:
            details["error"] = res.get("error", "motion_failed")
        return ok, details

    def publish_state_snapshot(self) -> None:
        self._client.publish_status("online", self._state)

    def send_event(self, event_name: str, payload: dict | None = None) -> None:
        self._client.publish_event(event_name, payload or {})

    def start(self) -> None:
        self._arm.start()
        self._client.connect()

    def stop(self) -> None:
        self._client.disconnect()
        self._arm.stop()
