from __future__ import annotations

import json
import os
import ssl
import threading
import time
from typing import Any, TypedDict
from urllib.parse import urlparse

from paho.mqtt import client as mqtt

# Spec commands -> Hiwonder action-group files shipped on the PuppyPi image.
# Names match device-spec.json exactly; action-group filenames match what the
# PuppyPi firmware looks for under /home/pi/PuppyPi_PC_Software/ActionGroups.
COMMAND_ACTION_GROUPS = {
    "sit": "sit.d6ac",
    "stand": "stand.d6ac",
    "wave": "wave.d6ac",
    "bow": "bow.d6ac",
    "nod": "nod.d6ac",
    "shake_hands": "shake_hands.d6ac",
    "shake_head": "shake_head.d6ac",
    "stretch": "stretch.d6ac",
    "push_up": "push-up.d6ac",
    "jump": "jump.d6ac",
    "moonwalk": "moonwalk.d6ac",
    "lie_down": "lie_down.d6ac",
}

# Postural commands leave the dog in a resting pose; everything else is a trick
# that returns to "standing" when the action group finishes.
POSTURE_STATUS = {
    "sit": "sitting",
    "stand": "standing",
    "lie_down": "lying_down",
}

# 2S LiPo voltage-to-percent mapping (millivolts), matches puppy_responder.py.
BATTERY_FULL_MV = 8400
BATTERY_EMPTY_MV = 6600
BATTERY_PUBLISH_INTERVAL_S = 10.0

# Matches DEFAULT_HEARTBEAT_INTERVAL_MS in the reference TS device SDK. The
# gateway marks devices offline if status pings stop arriving.
HEARTBEAT_INTERVAL_S = 30.0

# ROS + Hiwonder helpers are optional: the device process still runs (in
# simulated mode) on a dev laptop without rospy / action_group_control.
_rospy = None
_UInt16 = None
_run_action_group = None
try:  # pragma: no cover - only succeeds inside the PuppyPi ROS1 container
    import rospy as _rospy  # type: ignore
    from std_msgs.msg import UInt16 as _UInt16  # type: ignore
    from action_group_control import runActionGroup as _run_action_group  # type: ignore
except Exception as _ros_import_error:  # noqa: BLE001 - log and continue
    print(f"[device] ROS/action_group unavailable ({_ros_import_error}); simulated mode")


class GeneratedDeviceState(TypedDict):
    status: str
    battery_level: float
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
        # MQTT v5 matches the reference TS device SDK; the Device Agent gateway
        # relies on v5 connect properties for device routing and subscription grants.
        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=self._client_id,
            protocol=mqtt.MQTTv5,
        )

        # LWT: if we drop unexpectedly, the broker publishes "offline" on our
        # telemetry topic so the gateway flips the device state immediately.
        self._telemetry_topic_resolved = self._resolve_topic("deviceTelemetry")
        if self._telemetry_topic_resolved:
            will_payload = {
                "type": "status",
                "ts": int(time.time() * 1000),
                "data": {"status": "offline"},
                "metadata": {"productId": product_id},
            }
            self._client.will_set(
                self._telemetry_topic_resolved,
                payload=json.dumps(will_payload),
                qos=1,
                retain=False,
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
        self._client.on_subscribe = self._on_subscribe
        self._client.on_publish = self._on_publish
        # Route paho's own logger through print so TLS handshakes, reconnect
        # attempts, and broker disconnect reasons show up in the console.
        self._client.enable_logger()

        self._on_connected_callback: Any = None
        self._on_command_callback: Any = None
        self._connected = False
        self._inflight_publishes: dict[int, str] = {}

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
        del userdata, properties
        if reason_code.is_failure:
            print(
                f"[device-sdk] CONNECT FAILED host={self._host}:{self._port} "
                f"client_id={self._client_id} reason={reason_code} "
                f"(check MQTT_USERNAME / MQTT_PASSWORD / broker ACL)"
            )
            return
        self._connected = True
        print(
            f"[device-sdk] CONNECTED host={self._host}:{self._port} "
            f"tls={self._use_tls} client_id={self._client_id} "
            f"session_present={flags.get('session present') if isinstance(flags, dict) else flags} "
            f"reason={reason_code}"
        )
        commands_topic = self._resolve_topic("deviceCommands")
        if commands_topic:
            result, mid = client.subscribe(commands_topic, qos=1)
            print(f"[device-sdk] subscribe request topic={commands_topic} qos=1 mid={mid} result={result}")
        if self._on_connected_callback:
            self._on_connected_callback()

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: mqtt.ReasonCode,
        properties: Any,
    ) -> None:
        # paho 2.x + MQTTv5 + CallbackAPIVersion.VERSION2 adds disconnect_flags
        # between userdata and reason_code; a 5-arg signature crashes here.
        del client, userdata, disconnect_flags, properties
        was_connected = self._connected
        self._connected = False
        # Reason 0 / NORMAL_DISCONNECTION is a clean local disconnect. Anything
        # else (auth failure, ACL, keepalive timeout, broker kicked us, TLS
        # error) is what we want visibility on.
        severity = "INFO" if (was_connected and getattr(reason_code, "value", None) == 0) else "WARN"
        print(f"[device-sdk] DISCONNECTED reason={reason_code} severity={severity}")

    def _on_subscribe(
        self,
        client: mqtt.Client,
        userdata: Any,
        mid: int,
        reason_code_list: Any,
        properties: Any,
    ) -> None:
        del client, userdata, properties
        # SUBACK reason codes >= 128 indicate a rejected subscription (ACL, etc.)
        codes = [str(rc) for rc in (reason_code_list or [])]
        print(f"[device-sdk] SUBACK mid={mid} codes={codes}")

    def _on_publish(
        self,
        client: mqtt.Client,
        userdata: Any,
        mid: int,
        reason_code: Any = None,
        properties: Any = None,
    ) -> None:
        del client, userdata, reason_code, properties
        # Only log if we tracked this mid (QoS >= 1 sends we care about).
        topic = self._inflight_publishes.pop(mid, None)
        if topic and self.mqtt_debug:
            print(f"[device-sdk] PUBACK mid={mid} topic={topic}")

    def _on_message(self, client: mqtt.Client, userdata: Any, message: mqtt.MQTTMessage) -> None:
        del client, userdata
        try:
            payload = json.loads(message.payload.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            print(f"[device-sdk] invalid JSON payload: {message.payload!r}")
            return

        print(f"[device-sdk] RX topic={message.topic} qos={message.qos} payload={payload}")

        if self._on_command_callback:
            self._on_command_callback(payload)

    def set_on_connected(self, callback: Any) -> None:
        self._on_connected_callback = callback

    def set_on_command(self, callback: Any) -> None:
        self._on_command_callback = callback

    def connect(self) -> None:
        print(
            f"[device-sdk] connecting host={self._host}:{self._port} "
            f"tls={self._use_tls} client_id={self._client_id} "
            f"username={self._username or '(none)'}"
        )
        print(f"[device-sdk] resolved topics:")
        for key in ("deviceCommands", "deviceResponses", "deviceTelemetry", "deviceEvent"):
            print(f"    {key:<18} -> {self._resolve_topic(key) or '(empty)'}")
        try:
            # clean_start=True: never resume a prior session on the broker.
            # Together with a unique client_id this prevents takeover loops
            # between overlapping client instances.
            self._client.connect(
                self._host, self._port, keepalive=60, clean_start=True,
            )
        except TypeError:
            # Older paho without clean_start kwarg — fall back silently.
            self._client.connect(self._host, self._port, keepalive=60)
        except Exception as e:
            print(f"[device-sdk] connect() raised: {type(e).__name__}: {e}")
            raise
        self._client.loop_start()

    def disconnect(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    @property
    def is_connected(self) -> bool:
        return self._connected

    def _metadata(self) -> dict:
        """Metadata envelope expected by the gateway on every outbound payload."""
        return {"productId": self.product_id}

    def _publish_tracked(self, topic: str, payload: str, qos: int, label: str) -> None:
        """Publish + track in-flight QoS>=1 messages so PUBACKs can be logged.

        If we're not connected yet the publish is queued by paho; we log a
        WARN so silent drops are visible (the SDK previously returned early
        with no output, which is what masked the "is the device even
        connected?" question).
        """
        if not self._connected:
            print(f"[device-sdk] WARN publish while DISCONNECTED topic={topic} label={label} (will queue)")
        info = self._client.publish(topic, payload, qos=qos, retain=False)
        if qos >= 1 and info.mid is not None:
            self._inflight_publishes[info.mid] = topic
        if self.mqtt_debug:
            print(f"[device-sdk] TX topic={topic} qos={qos} mid={info.mid} rc={info.rc} label={label}")

    def publish_telemetry(self, telemetry_type: str, data: dict) -> None:
        topic = self._resolve_topic("deviceTelemetry")
        if not topic:
            print("[device-sdk] WARN deviceTelemetry topic not configured")
            return
        payload = {
            "type": telemetry_type,
            "ts": int(time.time() * 1000),
            "data": data,
            "metadata": self._metadata(),
        }
        # QoS 1 matches the TS SDK; the gateway uses the status message to mark
        # the device online in the UI and will drop QoS 0 under load.
        self._publish_tracked(topic, json.dumps(payload), qos=1, label=f"telemetry:{telemetry_type}")

    def publish_status(self, status: str, state: dict) -> None:
        self.publish_telemetry("status", {"status": status, "state": state})

    def publish_response(self, command: str, response: dict, request_id: str | None = None) -> None:
        topic = self._resolve_topic("deviceResponses")
        if not topic:
            print("[device-sdk] WARN deviceResponses topic not configured")
            return
        payload = {
            "code": response.get("code", 0),
            "msg": response.get("msg", "ok"),
            "data": response.get("data"),
            "requestId": request_id,
            "ts": int(time.time() * 1000),
            "metadata": self._metadata(),
        }
        self._publish_tracked(topic, json.dumps(payload), qos=1, label=f"response:{command}")

    def publish_event(self, event_name: str, event_data: dict) -> None:
        topic = self._resolve_topic("deviceEvent")
        if not topic:
            print("[device-sdk] WARN deviceEvent topic not configured")
            return
        # TS SDK shape: {type: "event", data: {event: <name>, ...payload}}.
        # The gateway keys off data.event to look up the modeled event.
        payload = {
            "type": "event",
            "ts": int(time.time() * 1000),
            "data": {"event": event_name, **(event_data or {})},
            "metadata": self._metadata(),
        }
        self._publish_tracked(topic, json.dumps(payload), qos=1, label=f"event:{event_name}")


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
    ) -> None:
        self._spec = self._load_spec()
        self._state: dict = {
  "status": "standing",
  "battery_level": 86.5,
  "fault_state": "normal"
}
        self._model_id = "model_f8069605d49c971ba3d0a613e0ac0255"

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

        # Concurrency: at most one action group in flight; incoming commands
        # while busy are rejected with 409 instead of queued so the caller sees
        # the current posture rather than a stale ack.
        self._action_lock = threading.Lock()
        self._busy = False

        # Battery is filled in by a ROS subscriber (see _init_ros) and flushed
        # into telemetry by _battery_loop. In simulated mode it stays None and
        # battery_level keeps the spec default.
        self._battery_mv: int | None = None
        self._battery_lock = threading.Lock()

        self._ros_ready = False
        self._init_ros()

    def _init_ros(self) -> None:
        """Bring up rospy + battery subscriber if the ROS1 stack is available."""
        if _rospy is None or _UInt16 is None:
            return
        try:
            _rospy.init_node("robotic_dog_device", anonymous=True, disable_signals=True)
            _rospy.Subscriber("/ros_robot_controller/battery", _UInt16, self._on_battery)
            self._ros_ready = True
            print("[device] rospy ready; subscribed to /ros_robot_controller/battery")
        except Exception as e:  # noqa: BLE001
            print(f"[device] rospy init failed ({e}); continuing without live battery")

    def _on_battery(self, msg: Any) -> None:
        with self._battery_lock:
            self._battery_mv = int(msg.data)

    @staticmethod
    def _battery_percent(mv: int) -> float:
        pct = (mv - BATTERY_EMPTY_MV) / (BATTERY_FULL_MV - BATTERY_EMPTY_MV) * 100
        return max(0.0, min(100.0, round(pct, 1)))

    def _battery_loop(self) -> None:
        """Background thread: republish battery_level telemetry on changes."""
        while True:
            time.sleep(BATTERY_PUBLISH_INTERVAL_S)
            with self._battery_lock:
                mv = self._battery_mv
            if mv is None:
                continue
            pct = self._battery_percent(mv)
            if self._state.get("battery_level") != pct:
                self._state["battery_level"] = pct
                self.publish_state_snapshot()

    def _heartbeat_loop(self) -> None:
        """Background thread: periodic 'online' ping so the UI keeps the device registered."""
        while True:
            time.sleep(HEARTBEAT_INTERVAL_S)
            self.publish_state_snapshot()

    def _load_spec(self) -> DeviceSpec:
        spec_path = os.path.join(os.path.dirname(__file__), "..", "device-spec.json")
        with open(spec_path, "r", encoding="utf-8") as f:
            return DeviceSpec(json.load(f))

    @property
    def current_state(self) -> dict:
        return dict(self._state)

    @property
    def is_connected(self) -> bool:
        return self._client.is_connected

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

        with self._action_lock:
            if self._busy:
                self._client.publish_response(cmd, {
                    "code": 409,
                    "msg": "Robot is busy executing a previous command.",
                    "data": {"ok": False, "command": cmd, "params": params, "state": self._state},
                }, request_id=request_id)
                return
            self._busy = True

        # Ack *after* the action group finishes so the response reflects the
        # real post-execution state. Action groups are 1-5s; well within the
        # UI's 30s send_command timeout. We run inside a worker thread so the
        # paho network loop isn't blocked.
        def _worker() -> None:
            try:
                error = self._run_command(cmd)
                if error is None:
                    self._client.publish_response(cmd, {
                        "code": 0, "msg": "ok",
                        "data": {"ok": True, "command": cmd, "params": params, "state": self._state},
                    }, request_id=request_id)
                else:
                    self._client.publish_response(cmd, {
                        "code": 500, "msg": error,
                        "data": {"ok": False, "command": cmd, "params": params, "state": self._state},
                    }, request_id=request_id)
            finally:
                with self._action_lock:
                    self._busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def _run_command(self, cmd: str) -> str | None:
        """Drive the dog through the action group mapped to ``cmd``.

        Returns None on success, or an error message string on failure (the
        caller uses this to shape the command response). On failure also
        flips fault_state to "error" and emits a fault_reported event.
        """
        action = COMMAND_ACTION_GROUPS.get(cmd)
        if action is None:
            return None

        starting_status = POSTURE_STATUS.get(cmd, f"performing:{cmd}")
        self._state["status"] = starting_status
        if self._state.get("fault_state") != "normal":
            self._state["fault_state"] = "normal"
        self.publish_state_snapshot()

        try:
            if _run_action_group is not None:
                _run_action_group(action, wait=True)
            else:
                # Simulated mode: stand in for the ~2s action-group runtime so
                # the busy window is visible in tests without real hardware.
                time.sleep(0.2)
        except Exception as e:  # noqa: BLE001 - surface as a modeled fault
            message = f"{cmd} ({action}) failed: {e}"
            self._state["status"] = "standing"
            self._state["fault_state"] = "error"
            self.publish_state_snapshot()
            self.send_event("fault_reported", {
                "fault_code": "action_group_failed",
                "fault_message": message,
            })
            return message

        if cmd not in POSTURE_STATUS:
            self._state["status"] = "standing"
        self.publish_state_snapshot()
        return None

    def publish_state_snapshot(self) -> None:
        self._client.publish_status("online", self._state)

    def send_event(self, event_name: str, payload: dict | None = None) -> None:
        self._client.publish_event(event_name, payload or {})

    def start(self) -> None:
        self._client.connect()
        threading.Thread(target=self._battery_loop, daemon=True).start()
        threading.Thread(target=self._heartbeat_loop, daemon=True).start()

    def stop(self) -> None:
        self._client.disconnect()
