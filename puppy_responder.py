#!/usr/bin/env python3
"""PuppyPi MQTT fault responder - runs inside the ROS1 Noetic container on the PuppyPi.

Movement uses timed puppy_control/Velocity messages on /puppy_control/velocity/autogait.
Units are Hiwonder's: x in cm/s (positive = forward), yaw_rate in rad/s
(positive = counterclockwise = left turn). A stand Pose is published at startup to
arm the gait engine. Action groups handle stand/sit/nod postures.
Camera frames are pulled from /usb_cam/image_raw (already published by usb_cam_node)
to avoid fighting the existing ROS camera driver for /dev/video0.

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
parser.add_argument("--image-topic", default=os.environ.get("IMAGE_TOPIC", "/usb_cam/image_raw"),
                    help="ROS image topic to subscribe to (default: /usb_cam/image_raw)")
parser.add_argument("--no-camera", action="store_true",
                    help="Skip camera capture (nod-only inspection)")
parser.add_argument("--num-photos", type=int, default=3,
                    help="Number of photos to capture at inspection point")
parser.add_argument("--walk-speed", type=float, default=8.0,
                    help="Forward walk speed in cm/s (Hiwonder Velocity.x, default: 8.0)")
parser.add_argument("--walk-duration", type=float, default=2.5,
                    help="Walk forward duration in seconds (default: 2.5 ≈ one body length at 8 cm/s)")
parser.add_argument("--turn-speed", type=float, default=0.5,
                    help="Turn speed in rad/s, counterclockwise positive (default: 0.5)")
parser.add_argument("--turn-duration", type=float, default=2.0,
                    help="Turn duration in seconds (~90 degrees at 0.5 rad/s, tuned empirically)")
parser.add_argument("--stand-height", type=float, default=-10.0,
                    help="Stand pose height in cm (Hiwonder convention: negative, default: -10)")
parser.add_argument("--x-shift", type=float, default=-0.5,
                    help="Stand pose x_shift in cm (balance trim, default: -0.5)")
parser.add_argument("--no-walk", action="store_true",
                    help="Disable puppy_control walking (stand/nod/sit only)")
args = parser.parse_args()

FAULT_TOPIC = f"{args.topic_prefix}/arm/fault"
TELEMETRY_TOPIC = f"{args.topic_prefix}/arm/telemetry"
DOG_STATUS_TOPIC = f"{args.topic_prefix}/dog/status"
DOG_CAMERA_TOPIC = f"{args.topic_prefix}/dog/camera"

busy = False

# --- ROS1 rospy setup (puppy_control velocity publisher + image subscriber) ---
# cv_bridge is decoupled from core rospy init so a broken cv_bridge_boost
# (common Python ABI mismatch on Hiwonder images) doesn't kill walking too.
_vel_pub = None
_pose_pub = None
_Velocity = None
_ros_ready = False
_bridge = None

try:
    import rospy
    from sensor_msgs.msg import Image
    from puppy_control.msg import Velocity, Pose
    import numpy as np
    import cv2

    _Velocity = Velocity
    rospy.init_node('puppy_responder', anonymous=True, disable_signals=True)

    if not args.no_walk:
        _vel_pub = rospy.Publisher('/puppy_control/velocity/autogait', Velocity, queue_size=1)
        _pose_pub = rospy.Publisher('/puppy_control/pose', Pose, queue_size=1)
        time.sleep(0.5)
        # Arm the stand pose so the gait engine has a posture to work from
        _pose_pub.publish(
            roll=0.0, pitch=0.0, yaw=0.0,
            height=float(args.stand_height),
            x_shift=float(args.x_shift),
            stance_x=0.0, stance_y=0.0,
            run_time=500,
        )
        time.sleep(0.3)
        print(f"ROS1 puppy_control ready (velocity -> /puppy_control/velocity/autogait)")
    _ros_ready = True

    # cv_bridge is optional -- fall back to numpy decode if it fails to load
    try:
        from cv_bridge import CvBridge
        _bridge = CvBridge()
        print("cv_bridge available")
    except Exception as e:
        print(f"cv_bridge unavailable ({e}); will decode Image messages with numpy")
except Exception as e:
    print(f"WARNING: ROS1 rospy not available ({e})")
    print("  Walking disabled; camera capture will fail unless --no-camera is set")


def send_velocity(x_cms, yaw_rate_rads, duration):
    """Publish puppy_control/Velocity at ~20Hz for the given duration, then stop.

    x_cms: forward speed in cm/s (positive = forward)
    yaw_rate_rads: angular speed in rad/s (positive = counterclockwise / left turn)
    """
    if _vel_pub is None or _Velocity is None:
        return
    msg = _Velocity(x=float(x_cms), y=0.0, yaw_rate=float(yaw_rate_rads))
    end_time = time.time() + duration
    while time.time() < end_time:
        _vel_pub.publish(msg)
        time.sleep(0.05)  # 20 Hz
    _vel_pub.publish(_Velocity(x=0.0, y=0.0, yaw_rate=0.0))
    time.sleep(0.3)


def _image_msg_to_bgr(msg):
    """Convert sensor_msgs/Image to a BGR8 numpy array, with or without cv_bridge."""
    if _bridge is not None:
        return _bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
    # Manual decode -- handles the common usb_cam encodings
    enc = msg.encoding.lower()
    buf = np.frombuffer(msg.data, dtype=np.uint8)
    if enc in ('bgr8', 'rgb8'):
        img = buf.reshape(msg.height, msg.width, 3)
        if enc == 'rgb8':
            img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
        return img
    if enc == 'mono8':
        return cv2.cvtColor(buf.reshape(msg.height, msg.width), cv2.COLOR_GRAY2BGR)
    if enc in ('yuyv', 'yuv422'):
        yuyv = buf.reshape(msg.height, msg.width, 2)
        return cv2.cvtColor(yuyv, cv2.COLOR_YUV2BGR_YUYV)
    raise ValueError(f"unsupported image encoding: {msg.encoding}")


def capture_frames(num_frames, interval=0.5, timeout=3.0):
    """Grab N frames from the usb_cam image topic. No direct /dev/video0 access."""
    if not _ros_ready:
        print("ERROR: ROS1 not available, cannot subscribe to image topic")
        return []
    frames = []
    for i in range(num_frames):
        try:
            msg = rospy.wait_for_message(args.image_topic, Image, timeout=timeout)
        except rospy.ROSException as e:
            print(f"ERROR: no frame on {args.image_topic} within {timeout}s ({e})")
            break
        try:
            cv_img = _image_msg_to_bgr(msg)
        except Exception as e:
            print(f"ERROR: image decode failed ({e})")
            continue
        ok, jpeg = cv2.imencode('.jpg', cv_img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if ok:
            frames.append(jpeg.tobytes())
        if i < num_frames - 1:
            time.sleep(interval)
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

    if _vel_pub is not None:
        # Walk forward (about one body length)
        print(f"Walking to inspection point ({args.walk_speed} cm/s for {args.walk_duration}s)...")
        send_velocity(args.walk_speed, 0, args.walk_duration)

        # Turn right to face the source bin (right = clockwise = NEGATIVE yaw_rate in Hiwonder)
        print(f"Turning right to face source bin ({args.turn_speed} rad/s for {args.turn_duration}s)...")
        send_velocity(0, -args.turn_speed, args.turn_duration)
    else:
        print("Walking disabled -- nodding in place at station")

    # Capture and publish camera frames
    frames = []
    if not args.no_camera:
        print(f"Capturing {args.num_photos} inspection photo(s) from {args.image_topic}...")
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
        "num_photos": len(frames),
        "cycle": fault.get("cycle"),
        "timestamp": time.time()
    }))
    print("Inspection complete, status published")

    if _vel_pub is not None:
        # Turn left (undo the right turn -- left = counterclockwise = positive yaw_rate)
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

    camera_status = "disabled" if args.no_camera else f"topic {args.image_topic}"
    walk_status = "puppy_control velocity" if _vel_pub else "stand/nod/sit only"
    print(f"PuppyPi fault responder running (camera: {camera_status}, walk: {walk_status})...")
    client.loop_forever()


if __name__ == "__main__":
    main()
