#!/usr/bin/env python3
"""PuppyPi MQTT fault responder - runs inside the ROS2 Humble container on the PuppyPi.

Movement uses timed cmd_vel (Twist) messages via rclpy. The PuppyPi's gait controller
translates velocity commands into leg movements. Action groups handle stand/sit/nod.

Sequence: stand → walk forward → turn right → capture photos → nod → turn left → walk back → sit
"""
import argparse
import os
import json
import time
import threading
import paho.mqtt.client as mqtt

from action_group_control import runActionGroup, stopActionGroup

# --- CLI + env config ---
parser = argparse.ArgumentParser(description="PuppyPi fault responder")
parser.add_argument("--broker", default=os.environ.get("MQTT_BROKER", "broker.emqx.io"),
                    help="MQTT broker address")
parser.add_argument("--topic-prefix", default=os.environ.get("TOPIC_PREFIX", "emqx/hannover/demo"),
                    help="MQTT topic prefix")
parser.add_argument("--camera", default=os.environ.get("CAMERA_DEVICE", "0"),
                    help="Camera device index or path (default: 0)")
parser.add_argument("--no-camera", action="store_true",
                    help="Skip camera capture (nod-only inspection)")
parser.add_argument("--num-photos", type=int, default=3,
                    help="Number of photos to capture at inspection point")
parser.add_argument("--walk-speed", type=float, default=0.10,
                    help="Forward walk speed in m/s (default: 0.10)")
parser.add_argument("--walk-duration", type=float, default=2.5,
                    help="Walk forward duration in seconds (default: 2.5 ≈ one body length)")
parser.add_argument("--turn-speed", type=float, default=0.5,
                    help="Turn speed in rad/s (default: 0.5)")
parser.add_argument("--turn-duration", type=float, default=3.0,
                    help="Turn duration in seconds for ~90 degrees (default: 3.0)")
parser.add_argument("--no-walk", action="store_true",
                    help="Disable cmd_vel walking (stand/nod/sit only, like original)")
args = parser.parse_args()

FAULT_TOPIC = f"{args.topic_prefix}/arm/fault"
TELEMETRY_TOPIC = f"{args.topic_prefix}/arm/telemetry"
DOG_STATUS_TOPIC = f"{args.topic_prefix}/dog/status"
DOG_CAMERA_TOPIC = f"{args.topic_prefix}/dog/camera"

busy = False

# --- ROS2 cmd_vel setup ---
_ros_node = None
_cmd_vel_pub = None

if not args.no_walk:
    try:
        import rclpy
        from rclpy.node import Node
        from geometry_msgs.msg import Twist

        rclpy.init()
        _ros_node = rclpy.create_node('puppy_responder')
        _cmd_vel_pub = _ros_node.create_publisher(Twist, '/cmd_vel', 10)
        time.sleep(0.5)
        print("ROS2 cmd_vel publisher ready")
    except Exception as e:
        print(f"WARNING: ROS2 cmd_vel not available ({e})")
        print("  Walking disabled -- will use action groups only")
        print("  Use --no-walk to suppress this warning")


def send_velocity(linear_x, angular_z, duration):
    """Publish cmd_vel at ~20Hz for the given duration, then stop."""
    if _cmd_vel_pub is None:
        return
    from geometry_msgs.msg import Twist
    twist = Twist()
    twist.linear.x = float(linear_x)
    twist.angular.z = float(angular_z)
    end_time = time.time() + duration
    while time.time() < end_time:
        _cmd_vel_pub.publish(twist)
        time.sleep(0.05)  # 20 Hz
    # Stop
    _cmd_vel_pub.publish(Twist())
    time.sleep(0.3)


def capture_frames(num_frames, interval=0.5):
    """Open camera, capture multiple JPEG frames, close camera."""
    import cv2
    device = int(args.camera) if args.camera.isdigit() else args.camera
    cap = cv2.VideoCapture(device)
    if not cap.isOpened():
        print(f"ERROR: cannot open camera {args.camera}")
        return []
    # Discard initial frames to let auto-exposure settle
    for _ in range(5):
        cap.read()
    frames = []
    for i in range(num_frames):
        ret, frame = cap.read()
        if ret:
            _, jpeg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            frames.append(jpeg.tobytes())
        if i < num_frames - 1:
            time.sleep(interval)
    cap.release()
    return frames


def on_connect(client, userdata, flags, rc, properties=None):
    print(f"Connected to MQTT broker (rc={rc})")
    client.subscribe(FAULT_TOPIC)
    client.subscribe(TELEMETRY_TOPIC)
    print(f"Subscribed on {FAULT_TOPIC} and {TELEMETRY_TOPIC}")


def on_message(client, userdata, msg):
    print(f"received message on {msg.topic}")
    if msg.topic == TELEMETRY_TOPIC:
        return
    global busy
    if busy:
        print("Already responding, skipping")
        return

    payload = json.loads(msg.payload)
    print(f"Fault received: {payload}")
    threading.Thread(target=respond, args=(client, payload), daemon=True).start()


def respond(client, fault):
    global busy
    busy = True

    # Acknowledge dispatch
    client.publish(DOG_STATUS_TOPIC, json.dumps({
        "source": "puppypi",
        "type": "dispatch_started",
        "cycle": fault.get("cycle"),
        "timestamp": time.time()
    }))

    # Stand up
    print("Standing up...")
    runActionGroup("stand.d6ac", wait=True)
    time.sleep(0.5)

    if _cmd_vel_pub is not None:
        # Walk forward (about one body length)
        print("Walking to inspection point...")
        send_velocity(args.walk_speed, 0, args.walk_duration)

        # Turn right to face the source bin
        print("Turning to face source bin...")
        send_velocity(0, -args.turn_speed, args.turn_duration)
    else:
        # Fallback: use spacewalk action group
        print("Walking to inspection point (action group)...")
        runActionGroup("spacewalk.d6ac", wait=True)
        time.sleep(0.5)

    # Capture and publish camera frames
    if not args.no_camera:
        print(f"Capturing {args.num_photos} inspection photo(s)...")
        frames = capture_frames(args.num_photos)
        for i, jpeg in enumerate(frames):
            client.publish(DOG_CAMERA_TOPIC, jpeg, qos=0)
            print(f"  Photo {i+1}/{args.num_photos} ({len(jpeg)} bytes)")
        if not frames:
            print("Camera capture failed, continuing without images")

    # Nod to acknowledge inspection
    print("Inspecting...")
    runActionGroup("nod.d6ac", wait=True)
    time.sleep(0.5)

    # Publish inspection complete (diagnosis comes from analyzer)
    client.publish(DOG_STATUS_TOPIC, json.dumps({
        "source": "puppypi",
        "type": "inspection_complete",
        "num_photos": len(frames) if not args.no_camera else 0,
        "cycle": fault.get("cycle"),
        "timestamp": time.time()
    }))
    print("Inspection complete, status published")

    if _cmd_vel_pub is not None:
        # Turn left (undo the right turn)
        print("Returning to station...")
        send_velocity(0, args.turn_speed, args.turn_duration)

        # Walk backward to starting position
        send_velocity(-args.walk_speed, 0, args.walk_duration)

    # Sit down
    runActionGroup("sit.d6ac", wait=True)
    print("Back at station")

    busy = False


def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.broker, 1883)

    camera_status = "disabled" if args.no_camera else f"device {args.camera}"
    walk_status = "cmd_vel" if _cmd_vel_pub else "action groups only"
    print(f"PuppyPi fault responder running (camera: {camera_status}, walk: {walk_status})...")
    client.loop_forever()


if __name__ == "__main__":
    main()
