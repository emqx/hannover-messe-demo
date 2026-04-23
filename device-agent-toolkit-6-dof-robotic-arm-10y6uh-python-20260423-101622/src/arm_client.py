"""MQTT client for the arm_bus harness on the Mac Mini.

arm_bus.py owns the only USB connection to the SO-101 and accepts motion
commands over MQTT. Protocol (from arm_bus.py docstring):

  arm/cmd     ← {"op":"move"|"play"|"stop", "id":str, ...}
  arm/result  → {"id":str, "ok":bool, "elapsed_s":float, "error"?:str}
  arm/state   → {"positions":{motor.pos: float, ...}, "ts":float}  (retained)

This client exposes blocking move / play / stop / read_pose calls that
correlate each command with its result by id.
"""
import json
import os
import threading
import time
import uuid

import paho.mqtt.client as mqtt


MOTOR_NAMES = [
    "shoulder_pan", "shoulder_lift", "elbow_flex",
    "wrist_flex", "wrist_roll", "gripper",
]
POS_KEYS = [f"{n}.pos" for n in MOTOR_NAMES]

DEFAULT_BROKER = "192.168.2.1"
DEFAULT_PORT = 1883
DEFAULT_TOPIC_PREFIX = "emqx/hannover/demo"
DEFAULT_FPS = 60


class ArmClient:
    def __init__(
        self,
        broker: str | None = None,
        port: int | None = None,
        topic_prefix: str | None = None,
        default_fps: int = DEFAULT_FPS,
        client_id: str | None = None,
    ) -> None:
        self._broker = broker or os.getenv("ARM_BUS_BROKER", DEFAULT_BROKER)
        self._port = int(port or os.getenv("ARM_BUS_PORT", DEFAULT_PORT))
        prefix = topic_prefix or os.getenv("ARM_BUS_TOPIC_PREFIX", DEFAULT_TOPIC_PREFIX)
        self._cmd_topic = f"{prefix}/arm/cmd"
        self._result_topic = f"{prefix}/arm/result"
        self._state_topic = f"{prefix}/arm/state"
        self._default_fps = default_fps

        self._cv = threading.Condition()
        self._results: dict[str, dict] = {}
        self._state: dict | None = None

        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id or f"device-agent-arm-client-{uuid.uuid4().hex[:8]}",
        )
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message

    def _on_connect(self, client, _userdata, _flags, reason_code, _properties=None):
        if reason_code.is_failure:
            print(f"[arm-client] connect failed: {reason_code}")
            return
        client.subscribe(self._result_topic, qos=1)
        client.subscribe(self._state_topic, qos=0)

    def _on_message(self, _client, _userdata, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8", errors="replace"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        with self._cv:
            if msg.topic == self._result_topic:
                cid = payload.get("id")
                if cid:
                    self._results[cid] = payload
                    self._cv.notify_all()
            elif msg.topic == self._state_topic:
                self._state = payload
                self._cv.notify_all()

    def start(self) -> None:
        self._client.connect(self._broker, self._port, keepalive=30)
        self._client.loop_start()

    def stop(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    def read_pose(self, timeout: float = 2.0) -> dict | None:
        deadline = time.monotonic() + timeout
        with self._cv:
            while self._state is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not self._cv.wait(timeout=remaining):
                    return None
            positions = self._state.get("positions")
        return dict(positions) if isinstance(positions, dict) else None

    def _send_and_wait(self, payload: dict, timeout: float) -> dict:
        cid = payload.get("id") or str(uuid.uuid4())
        payload["id"] = cid
        self._client.publish(self._cmd_topic, json.dumps(payload), qos=1)
        deadline = time.monotonic() + timeout
        with self._cv:
            while cid not in self._results:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not self._cv.wait(timeout=remaining):
                    return {"id": cid, "ok": False, "elapsed_s": 0.0, "error": "timeout"}
            return self._results.pop(cid)

    def move(self, target: dict, duration_s: float, fps: int | None = None,
             timeout: float | None = None) -> dict:
        fps = fps or self._default_fps
        timeout = timeout if timeout is not None else duration_s + 5.0
        return self._send_and_wait(
            {"op": "move", "target": target, "duration_s": duration_s, "fps": fps},
            timeout=timeout,
        )

    def play(self, frames: list[dict], fps: int | None = None,
             timeout: float | None = None) -> dict:
        fps = fps or self._default_fps
        if timeout is None:
            timeout = (len(frames) / float(fps)) + 5.0
        return self._send_and_wait(
            {"op": "play", "frames": frames, "fps": fps},
            timeout=timeout,
        )

    def stop_motion(self, timeout: float = 2.0) -> dict:
        return self._send_and_wait({"op": "stop"}, timeout=timeout)
