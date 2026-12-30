"""arm_bus.py — MQTT harness owning the SO-101 USB connection.

Both run.py and the device-agent talk to this harness over MQTT instead of
opening the servo bus directly. Topics (relative to --topic-prefix):

  arm/cmd     ← clients send {op, id, ...} commands
  arm/result  → harness publishes {id, ok, elapsed_s, [error]} per command
  arm/state   → harness streams pose + ts (retained)
  arm/health  → harness publishes connection state (retained)

Ops on arm/cmd:

  move : interpolate from current pose to a target over duration_s
         payload: {op:"move", id:str, target:{motor.pos: float, ...},
                   duration_s:float, fps:int=60}
         Only motors present in `target` are moved; the rest are held.

  play : send a sequence of frames at the requested fps
         payload: {op:"play", id:str, frames:[{motor.pos: float, ...}, ...],
                   fps:int=60}
         Missing motor keys in a frame are filled from the previous frame.

  stop : cancel the in-flight motion (the current move/play returns
         {ok:false, error:"cancelled"}). The arm holds its last commanded
         pose.
         payload: {op:"stop", id:str}

Concurrency: single-threaded executor. Commands are FIFO-queued. While a
motion runs, state is published per frame (commanded pose, no bus read).
While idle, state is published at IDLE_FPS reading actual pose from the bus.
"""
import argparse
import json
import os
import secrets
import queue
import threading
import time
import uuid
import paho.mqtt.client as mqtt
from lerobot.robots.so101_follower.so101_follower import SO101Follower
from lerobot.robots.so101_follower.config_so101_follower import SO101FollowerConfig

MOTOR_NAMES = [
    "shoulder_pan", "shoulder_lift", "elbow_flex",
    "wrist_flex", "wrist_roll", "gripper",
]
POS_KEYS = [f"{n}.pos" for n in MOTOR_NAMES]

IDLE_FPS = 10
DEFAULT_FPS = 60


def main():
    parser = argparse.ArgumentParser(description="MQTT harness for the SO-101 servo bus")
    parser.add_argument("--port", default=os.environ.get("ROBOT_PORT", "/dev/tty.usbmodem5B3E1199171"))
    parser.add_argument("--broker", default=os.environ.get("MQTT_BROKER", "192.168.2.1"))
    parser.add_argument("--topic-prefix", default=os.environ.get("TOPIC_PREFIX", "emqx/hannover/demo"))
    # broker.emqx.io gives each username its own topic space. Use the same username for
    # arm_bus.py and run.py.
    parser.add_argument("--username", default=os.environ.get("MQTT_USERNAME") or f"emqx-{secrets.token_hex(8)}",
                        help="MQTT username (default: random)")
    args = parser.parse_args()

    cmd_topic = f"{args.topic_prefix}/arm/cmd"
    result_topic = f"{args.topic_prefix}/arm/result"
    state_topic = f"{args.topic_prefix}/arm/state"
    health_topic = f"{args.topic_prefix}/arm/health"

    robot = SO101Follower(SO101FollowerConfig(port=args.port, id="follower_arm"))
    robot.connect()
    # lerobot's configure() leaves torque enabled, but we've seen cases where
    # the arm returns from a hand-manipulated or previously-disconnected state
    # with torque still off: send_action succeeds but the servos don't move.
    # Force-enable to guarantee motion.
    try:
        robot.bus.enable_torque()
        print("Torque enabled on all motors")
    except Exception as e:
        print(f"enable_torque failed: {e}")
    print(f"Connected to SO-101 on {args.port}")

    cmd_queue = queue.Queue()
    cancel_event = threading.Event()

    def read_pose():
        obs = robot.get_observation()
        return {k: float(obs[k]) for k in POS_KEYS}

    def publish_state(pose):
        client.publish(state_topic, json.dumps({
            "positions": pose,
            "ts": time.time(),
        }), retain=True)

    def publish_result(cid, ok, elapsed_s, error=None):
        msg = {"id": cid, "ok": ok, "elapsed_s": round(elapsed_s, 3)}
        if error is not None:
            msg["error"] = error
        client.publish(result_topic, json.dumps(msg))

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

    def on_connect(c, _u, _f, _rc, _p=None):
        c.subscribe(cmd_topic)
        c.publish(health_topic, json.dumps({"bus_connected": True, "ts": time.time()}), retain=True)
        print(f"MQTT connected; subscribed to {cmd_topic}")

    def on_message(_c, _u, msg):
        try:
            payload = json.loads(msg.payload)
        except Exception as e:
            print(f"Bad command JSON: {e}")
            return
        op = payload.get("op")
        cid = payload.get("id") or str(uuid.uuid4())
        if op == "stop":
            cancel_event.set()
            publish_result(cid, True, 0.0)
        elif op in ("move", "play"):
            cmd_queue.put((cid, op, payload))
        else:
            publish_result(cid, False, 0.0, f"unknown_op:{op}")

    client.on_connect = on_connect
    client.on_message = on_message
    print(f"Username: {args.username}")
    client.username_pw_set(args.username)
    client.connect(args.broker, 1883)
    client.loop_start()

    def run_move(target, duration_s, fps):
        cancel_event.clear()
        n = max(1, int(duration_s * fps))
        period = 1.0 / fps
        start = read_pose()
        delta = {k: float(target.get(k, start[k])) - start[k] for k in POS_KEYS}
        t = time.monotonic()
        for i in range(1, n + 1):
            if cancel_event.is_set():
                return False, "cancelled"
            frac = i / n
            frame = {k: start[k] + delta[k] * frac for k in POS_KEYS}
            robot.send_action(frame)
            publish_state(frame)
            t += period
            sleep_for = t - time.monotonic()
            if sleep_for > 0:
                time.sleep(sleep_for)
        return True, None

    def run_play(frames, fps):
        cancel_event.clear()
        if not frames:
            return True, None
        period = 1.0 / fps
        last = read_pose()
        t = time.monotonic()
        for frame_in in frames:
            if cancel_event.is_set():
                return False, "cancelled"
            frame = {k: float(frame_in.get(k, last[k])) for k in POS_KEYS}
            robot.send_action(frame)
            publish_state(frame)
            last = frame
            t += period
            sleep_for = t - time.monotonic()
            if sleep_for > 0:
                time.sleep(sleep_for)
        return True, None

    print(f"arm_bus ready. broker={args.broker} prefix={args.topic_prefix}")
    idle_period = 1.0 / IDLE_FPS
    try:
        while True:
            try:
                cid, op, payload = cmd_queue.get(timeout=idle_period)
            except queue.Empty:
                try:
                    publish_state(read_pose())
                except Exception as e:
                    print(f"Idle state read failed: {e}")
                continue
            t0 = time.monotonic()
            try:
                if op == "move":
                    target = payload.get("target", {})
                    duration_s = float(payload.get("duration_s", 0.5))
                    fps = int(payload.get("fps", DEFAULT_FPS))
                    ok, err = run_move(target, duration_s, fps)
                else:  # play
                    frames = payload.get("frames", [])
                    fps = int(payload.get("fps", DEFAULT_FPS))
                    ok, err = run_play(frames, fps)
            except Exception as e:
                ok, err = False, f"exception:{type(e).__name__}:{e}"
            elapsed = time.monotonic() - t0
            publish_result(cid, ok, elapsed, err)
            # Publish actual pose right after the motion so clients reading
            # arm/state for grip-settle / completion checks get a fresh value.
            try:
                publish_state(read_pose())
            except Exception as e:
                print(f"Post-motion state read failed: {e}")
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        client.publish(health_topic, json.dumps({"bus_connected": False, "ts": time.time()}), retain=True)
        client.loop_stop()
        robot.disconnect()


if __name__ == "__main__":
    main()
