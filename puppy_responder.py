#!/usr/bin/env python3
"""PuppyPi MQTT fault responder - runs inside the ROS1 Noetic container on the PuppyPi.

Movement uses timed puppy_control/Velocity messages on /puppy_control/velocity/autogait.
Units are Hiwonder's: x in cm/s (positive = forward), yaw_rate in rad/s
(positive = counterclockwise = left turn). A stand Pose is published at startup to
arm the gait engine. Action groups handle stand/sit/nod postures.
Camera frames are pulled from /usb_cam/image_raw (already published by usb_cam_node)
to avoid fighting the existing ROS camera driver for /dev/video0.

Sequence: stand → walk → turn right → 3 photos (look right, direct, look left, all standing) →
turn right → walk forward back to station → turn 180° to original orientation → sit.
"""
import argparse
import math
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
                    help="Skip camera capture (pose-only inspection)")
parser.add_argument("--look-turn-duration", type=float, default=0.5,
                    help="Seconds to turn at --turn-speed for each look view (right and left). "
                         "Hiwonder's Pose.yaw is a no-op (rejected by their validator), so we use "
                         "the gait yaw_rate for a small in-place rotation. Default: 0.5s")
parser.add_argument("--inspection-pitch", type=float, default=0.0,
                    help="Pitch angle in degrees held across all 3 look views so the camera aims "
                         "at the bin instead of the wall (negative = head down). Reset to 0 after "
                         "the inspection. Default: 0 (disabled). Set negative to enable the bow.")
parser.add_argument("--walk-speed", type=float, default=8.0,
                    help="Forward walk speed in cm/s (Hiwonder Velocity.x, default: 8.0)")
parser.add_argument("--walk-duration", type=float, default=5.0,
                    help="Walk forward duration in seconds (default: 5.0 ≈ 40 cm at 8 cm/s)")
parser.add_argument("--approach-duration", type=float, default=1.0,
                    help="After turning toward the bin, step forward this many seconds before "
                         "photographing, then back up the same duration before returning. "
                         "Keeps the return geometry symmetric. Default: 1.0 (~8 cm at 8 cm/s). "
                         "Set to 0 to disable.")
parser.add_argument("--turn-speed", type=float, default=0.5,
                    help="Turn speed in rad/s, counterclockwise positive (default: 0.5)")
parser.add_argument("--turn-duration", type=float, default=2.0,
                    help="Turn duration in seconds (~90 degrees at 0.5 rad/s, tuned empirically)")
parser.add_argument("--return-turn-duration", type=float, default=1.76,
                    help="Duration of the 90° turn that faces the dog back toward the station "
                         "(shorter than --turn-duration to compensate for drift after the sit/stand cycle)")
parser.add_argument("--aboutface-duration", type=float, default=None,
                    help="Duration of the final 180° turn at the station "
                         "(defaults to 2 × --return-turn-duration so both post-inspection turns share "
                         "the same bias correction)")
parser.add_argument("--stand-height", type=float, default=-10.0,
                    help="Stand pose height in cm (Hiwonder convention: negative, default: -10)")
parser.add_argument("--x-shift", type=float, default=-0.5,
                    help="Stand pose x_shift in cm (balance trim, default: -0.5)")
parser.add_argument("--no-walk", action="store_true",
                    help="Disable puppy_control walking (stand/nod/sit only)")
parser.add_argument("--capture-loop", action="store_true",
                    help="Training-data mode: stand in place and repeat the 3-view inspection on "
                         "each Enter press. No MQTT fault subscription, no walking. Publishes frames "
                         "to dog/camera so analyzer --save-images can collect them.")
parser.add_argument("--capture-count", type=int, default=0,
                    help="Capture-loop: stop after N cycles (0 = loop until Ctrl+C)")
parser.add_argument("--battery-interval", type=float, default=10.0,
                    help="Seconds between battery telemetry publishes on <prefix>/dog/battery "
                         "(default: 10, set 0 to disable)")
args = parser.parse_args()

FAULT_TOPIC = f"{args.topic_prefix}/arm/fault"
TELEMETRY_TOPIC = f"{args.topic_prefix}/arm/telemetry"
DOG_STATUS_TOPIC = f"{args.topic_prefix}/dog/status"
DOG_CAMERA_TOPIC = f"{args.topic_prefix}/dog/camera"
DOG_BATTERY_TOPIC = f"{args.topic_prefix}/dog/battery"
DOG_COMMAND_TOPIC = f"{args.topic_prefix}/dog/command"

# Action groups exposed via dashboard command topic. Anything not on this list is rejected
# so a compromised dashboard can't feed arbitrary filenames into runActionGroup.
ALLOWED_ACTIONS = {
    "stand.d6ac", "sit.d6ac", "lie_down.d6ac",
    "bow.d6ac", "nod.d6ac", "shake_head.d6ac",
    "wave.d6ac", "shake_hands.d6ac", "stretch.d6ac",
    "push-up.d6ac", "press-up.d6ac", "jump.d6ac",
    "moonwalk.d6ac", "spacewalk.d6ac", "pee.d6ac",
    "boxing.d6ac", "boxing2.d6ac",
    "kick_ball_left.d6ac", "kick_ball_right.d6ac",
}

# 2S LiPo voltage-to-percent mapping (millivolts)
BATTERY_FULL_MV = 8400
BATTERY_EMPTY_MV = 6600

busy = False

# --- ROS1 rospy setup (puppy_control velocity publisher + image subscriber) ---
# cv_bridge is decoupled from core rospy init so a broken cv_bridge_boost
# (common Python ABI mismatch on Hiwonder images) doesn't kill walking too.
_vel_pub = None
_pose_pub = None
_Velocity = None
_ros_ready = False
_bridge = None

_go_home_srv = None
_battery_mv = None
_battery_lock = threading.Lock()

try:
    import rospy
    from std_srvs.srv import Empty
    from sensor_msgs.msg import Image
    from std_msgs.msg import UInt16
    from puppy_control.msg import Velocity, Pose
    import numpy as np
    import cv2

    _Velocity = Velocity
    rospy.init_node('puppy_responder', anonymous=True, disable_signals=True)

    def _on_battery(msg):
        global _battery_mv
        with _battery_lock:
            _battery_mv = int(msg.data)
    rospy.Subscriber('/ros_robot_controller/battery', UInt16, _on_battery)

    # /puppy_control/go_home resets the internal pose state to a canonical stand --
    # calling it before sit action groups keeps the legs from starting out of alignment.
    try:
        rospy.wait_for_service('/puppy_control/go_home', timeout=3.0)
        _go_home_srv = rospy.ServiceProxy('/puppy_control/go_home', Empty)
        print("go_home service available")
    except Exception as e:
        print(f"go_home service unavailable ({e}); sit may look ragged after walking")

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


def _battery_percent(mv):
    """Map 2S LiPo millivolts to a clamped 0-100 percent."""
    pct = (mv - BATTERY_EMPTY_MV) / (BATTERY_FULL_MV - BATTERY_EMPTY_MV) * 100
    return max(0, min(100, int(round(pct))))


def battery_publisher(client):
    """Background loop: publish battery telemetry every --battery-interval seconds."""
    if args.battery_interval <= 0:
        return
    while True:
        time.sleep(args.battery_interval)
        with _battery_lock:
            mv = _battery_mv
        if mv is None:
            continue
        client.publish(DOG_BATTERY_TOPIC, json.dumps({
            "source": "puppypi",
            "type": "battery",
            "mv": mv,
            "voltage": round(mv / 1000, 2),
            "percent": _battery_percent(mv),
            "timestamp": time.time(),
        }))


def reset_to_sit(settle=0.8):
    """Reset the puppy to a clean sitting position.

    Calls /puppy_control/go_home (if available) to put the servos through the canonical
    stand configuration, then plays sit.d6ac. Starting the sit action group from a
    consistent stand pose avoids the ragged-leg issue that happens when sit is triggered
    mid-gait or from an arbitrary posture.
    """
    if _go_home_srv is not None:
        try:
            _go_home_srv()
            time.sleep(settle)
        except Exception as e:
            print(f"go_home call failed ({e}); continuing")
    runActionGroup("sit.d6ac", wait=True)
    time.sleep(0.3)


def publish_pose(pitch_deg=0.0, height=None, x_shift=None, run_time=500, settle=0.8):
    """Publish a Pose and sleep long enough for the motion to complete.

    Note: Hiwonder's PoseFun rejects messages with non-zero yaw, so we never set it.
    """
    if _pose_pub is None:
        return
    _pose_pub.publish(
        roll=0.0,
        pitch=math.radians(pitch_deg),
        yaw=0.0,
        height=float(height if height is not None else args.stand_height),
        x_shift=float(x_shift if x_shift is not None else args.x_shift),
        stance_x=0.0, stance_y=0.0,
        run_time=run_time,
    )
    time.sleep(settle)


def capture_one(timeout=3.0):
    """Grab a single JPEG from the image topic. Returns bytes or None."""
    if not _ros_ready:
        print("ERROR: ROS1 not available, cannot subscribe to image topic")
        return None
    try:
        msg = rospy.wait_for_message(args.image_topic, Image, timeout=timeout)
    except rospy.ROSException as e:
        print(f"ERROR: no frame on {args.image_topic} within {timeout}s ({e})")
        return None
    try:
        cv_img = _image_msg_to_bgr(msg)
    except Exception as e:
        print(f"ERROR: image decode failed ({e})")
        return None
    ok, jpeg = cv2.imencode('.jpg', cv_img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return jpeg.tobytes() if ok else None


def capture_frames(num_frames, interval=0.5, timeout=3.0):
    """Grab N consecutive frames from the image topic."""
    frames = []
    for i in range(num_frames):
        f = capture_one(timeout=timeout)
        if f is None:
            break
        frames.append(f)
        if i < num_frames - 1:
            time.sleep(interval)
    return frames


def do_inspection(client, cycle):
    """Capture right / direct / left views, publish frames + inspection_complete.

    Hiwonder's Pose.yaw field is rejected by puppy_control's validator, so we use the gait
    yaw_rate via send_velocity for a small real turn at each view. The four micro-turns net
    out to zero rotation so the dog ends facing the same direction it started.

    Returns the dog at neutral facing so the caller can walk away or loop.
    """
    frames = []
    if not args.no_camera:
        print(f"Capturing 3 photos from {args.image_topic}...")
        dur = args.look_turn_duration
        rate = args.turn_speed
        pitch = args.inspection_pitch
        can_turn = _vel_pub is not None
        if not can_turn:
            print("  WARNING: --no-walk is set, look turns disabled -- 3 photos will be identical")

        # Aim the camera at the bin before any captures
        if pitch != 0:
            print(f"  aiming camera down (pitch {pitch}°)")
            publish_pose(pitch_deg=pitch)

        print(f"  [1/3] looking right (turn -{rate} rad/s for {dur}s)")
        if can_turn: send_velocity(0, -rate, dur)
        f = capture_one()
        if f: frames.append(f)

        print(f"  [2/3] direct view (returning to center)")
        if can_turn: send_velocity(0, +rate, dur)
        f = capture_one()
        if f: frames.append(f)

        print(f"  [3/3] looking left (turn +{rate} rad/s for {dur}s)")
        if can_turn: send_velocity(0, +rate, dur)
        f = capture_one()
        if f: frames.append(f)

        # Return to original facing so net rotation across the cycle is zero
        if can_turn: send_velocity(0, -rate, dur)

        # Level the body again before any walking / next cycle
        if pitch != 0:
            publish_pose()

        for i, jpeg in enumerate(frames):
            client.publish(DOG_CAMERA_TOPIC, jpeg, qos=0)
            print(f"  published photo {i+1}/{len(frames)} ({len(jpeg)} bytes)")
        if not frames:
            print("Camera capture failed, continuing without images")

    client.publish(DOG_STATUS_TOPIC, json.dumps({
        "source": "puppypi",
        "type": "inspection_complete",
        "num_photos": len(frames),
        "cycle": cycle,
        "timestamp": time.time()
    }))
    return frames


def capture_loop(client):
    """Training-data collection mode: dog stays put, user stages bin between presses."""
    print("")
    print("=== Capture-loop mode (training data collection) ===")
    print("Position the dog at the inspection point, facing the bin.")
    print("Stage the bin scene, then press Enter to capture. Ctrl+C to quit.")
    print("")

    # Bring the dog to a neutral stand before the first cycle
    runActionGroup("stand.d6ac", wait=True)
    time.sleep(0.5)
    publish_pose()

    cycle = 0
    while args.capture_count == 0 or cycle < args.capture_count:
        cycle += 1
        try:
            input(f"[cycle {cycle}] stage scene, press Enter to capture > ")
        except EOFError:
            break
        do_inspection(client, cycle)


def on_connect(client, userdata, flags, rc, properties=None):
    print(f"Connected to MQTT broker (rc={rc})")
    if args.capture_loop:
        return
    client.subscribe(FAULT_TOPIC)
    client.subscribe(TELEMETRY_TOPIC)
    client.subscribe(DOG_COMMAND_TOPIC)
    print(f"Subscribed on {FAULT_TOPIC}, {TELEMETRY_TOPIC}, and {DOG_COMMAND_TOPIC}")


def run_action(name):
    """Play a whitelisted action group, logging any rejection."""
    if name not in ALLOWED_ACTIONS:
        print(f"Command rejected: action '{name}' not in allowlist")
        return
    print(f"Running action: {name}")
    runActionGroup(name, wait=True)


def on_message(client, userdata, msg):
    # Ignore retained messages -- faults and commands are events, not state.
    # A retained payload left over from a previous session must not trigger dispatch
    # the moment we reconnect.
    if getattr(msg, "retain", False):
        print(f"ignoring retained message on {msg.topic}")
        return

    print(f"received message on {msg.topic}")
    if msg.topic == TELEMETRY_TOPIC:
        return

    global busy

    if msg.topic == DOG_COMMAND_TOPIC:
        try:
            payload = json.loads(msg.payload)
        except Exception as e:
            print(f"Malformed command: {e}")
            return
        cmd = payload.get("type")
        if busy:
            print(f"Busy, skipping command: {cmd}")
            return
        if cmd == "action":
            threading.Thread(target=run_action, args=(payload.get("name", ""),), daemon=True).start()
        elif cmd == "inspect":
            # Route through respond() as if a fault arrived, so the full walk+photograph
            # flow runs -- same code path as a real arm fault.
            threading.Thread(target=respond, args=(client, payload), daemon=True).start()
        else:
            print(f"Unknown command type: {cmd}")
        return

    # Default path: arm/fault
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

        # Step toward the bin before photographing
        if args.approach_duration > 0:
            print(f"Approaching bin ({args.walk_speed} cm/s for {args.approach_duration}s)...")
            send_velocity(args.walk_speed, 0, args.approach_duration)
    else:
        print("Walking disabled -- nodding in place at station")

    frames = do_inspection(client, fault.get("cycle"))
    print(f"Inspection complete, status published ({len(frames)} photo(s))")

    if _vel_pub is not None:
        # Back up the same distance we approached so the return turn happens from the
        # same spot as the first turn -- keeps the walk-back geometry symmetric.
        if args.approach_duration > 0:
            print(f"Backing up ({args.approach_duration}s)...")
            send_velocity(-args.walk_speed, 0, args.approach_duration)

        # Currently facing the arm (90° right of start). Station is behind-left.
        # Turn right another 90° so we face back toward the station, then walk forward.
        print(f"Turning to face station ({args.return_turn_duration}s)...")
        send_velocity(0, -args.turn_speed, args.return_turn_duration)

        print("Walking back to station...")
        send_velocity(args.walk_speed, 0, args.walk_duration)

        # Now at the station but facing 180° from start. About-face to the original orientation.
        aboutface = args.aboutface_duration if args.aboutface_duration is not None else args.return_turn_duration * 2
        print(f"Restoring initial orientation (180° turn, {aboutface}s)...")
        send_velocity(0, -args.turn_speed, aboutface)

    # Sit down cleanly (go_home first so the legs start from a known stand config)
    print("Back at station, sitting down")
    reset_to_sit()

    busy = False


def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.broker, 1883)

    # Periodic battery telemetry (runs in both production and capture-loop modes)
    threading.Thread(target=battery_publisher, args=(client,), daemon=True).start()

    if args.capture_loop:
        # Training-data mode: run the MQTT loop in the background so publishes flush while
        # we block on input() in the main thread.
        client.loop_start()
        try:
            capture_loop(client)
        except KeyboardInterrupt:
            print("\nCapture loop interrupted")
        finally:
            client.loop_stop()
        return

    # Production fault-response mode
    print("Resetting to sitting position at station...")
    reset_to_sit()

    camera_status = "disabled" if args.no_camera else f"topic {args.image_topic}"
    walk_status = "puppy_control velocity" if _vel_pub else "stand/nod/sit only"
    print(f"PuppyPi fault responder running (camera: {camera_status}, walk: {walk_status})...")
    client.loop_forever()


if __name__ == "__main__":
    main()
