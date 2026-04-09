#!/usr/bin/env python3
"""AI inspection analyzer - receives dog camera images via MQTT, runs YOLO, publishes results.

Runs on the Mac Mini. Collects camera frames from the dog, then classifies on
inspection_complete (or after a timeout if no status message arrives).
"""
import argparse
import os
import json
import time
import threading
import numpy as np
import cv2
import paho.mqtt.client as mqtt

# --- CLI + env config ---
parser = argparse.ArgumentParser(description="AI inspection analyzer (runs on Mac Mini)")
parser.add_argument("--broker", default=os.environ.get("MQTT_BROKER", "broker.emqx.io"),
                    help="MQTT broker address")
parser.add_argument("--topic-prefix", default=os.environ.get("TOPIC_PREFIX", "emqx/hannover/demo"),
                    help="MQTT topic prefix")
parser.add_argument("--model", default=os.environ.get("YOLO_MODEL", "hannover-best.pt"),
                    help="Path to YOLO model")
parser.add_argument("--device", default=os.environ.get("INFERENCE_DEVICE", "mps"),
                    help="Inference device: mps, cpu, cuda")
parser.add_argument("--auto-resume", action="store_true",
                    help="Automatically resume arm after classification")
parser.add_argument("--resume-delay", type=float, default=5.0,
                    help="Seconds to wait before auto-resume (gives audience time to read)")
parser.add_argument("--mock", action="store_true",
                    help="Mock classification without YOLO (for pipeline testing)")
parser.add_argument("--save-images", default=None,
                    help="Directory to save received images (for collecting training data)")
parser.add_argument("--timeout", type=float, default=5.0,
                    help="Seconds to wait for inspection_complete before classifying anyway")
args = parser.parse_args()

DOG_CAMERA_TOPIC = f"{args.topic_prefix}/dog/camera"
DOG_STATUS_TOPIC = f"{args.topic_prefix}/dog/status"
RESULT_TOPIC = f"{args.topic_prefix}/inspection/result"
OPERATOR_TOPIC = f"{args.topic_prefix}/operator/alert"
RESUME_TOPIC = f"{args.topic_prefix}/arm/resume"

# Load YOLO model (skip in mock mode)
model = None
if not args.mock:
    from ultralytics import YOLO
    model = YOLO(args.model)
    print(f"Loaded YOLO model: {args.model} (device: {args.device})")

RECOMMENDATIONS = {
    "empty_bin": "Source bin is empty. Refill required before resuming production.",
    "wrong_item": "Incorrect items in source bin. Remove foreign objects and restock correct parts.",
    "clear": "Source bin looks normal. Possible transient fault -- safe to resume.",
}

# Frame collection state
pending_frames = []
pending_lock = threading.Lock()
classify_timer = None


def classify(frame):
    """Run YOLO on a frame. Returns (class_name, confidence, inference_ms)."""
    if args.mock:
        import random
        time.sleep(0.05)
        cls = random.choice(["empty_bin", "wrong_item", "clear"])
        return cls, round(random.uniform(0.85, 0.99), 3), 50.0

    t0 = time.time()
    results = model(frame, device=args.device, verbose=False)
    inference_ms = (time.time() - t0) * 1000

    r = results[0]
    # Classification model (single-label)
    if hasattr(r, "probs") and r.probs is not None:
        class_id = r.probs.top1
        return r.names[class_id], float(r.probs.top1conf), inference_ms
    # Detection model -- take highest confidence box
    if r.boxes is not None and len(r.boxes) > 0:
        best = r.boxes.conf.argmax()
        class_id = int(r.boxes.cls[best])
        return r.names[class_id], float(r.boxes.conf[best]), inference_ms
    # Nothing detected
    return "clear", 0.0, inference_ms


def do_classify(client):
    """Classify the last collected frame and publish results."""
    global pending_frames, classify_timer
    with pending_lock:
        if classify_timer is not None:
            classify_timer.cancel()
            classify_timer = None
        if not pending_frames:
            return
        frames = pending_frames
        pending_frames = []

    frame = frames[-1]  # use last (most recent) frame
    print(f"Classifying (best of {len(frames)} frame(s))...")

    class_name, confidence, inference_ms = classify(frame)
    recommendation = RECOMMENDATIONS.get(class_name, f"Unknown classification: {class_name}")

    print(f"Classification: {class_name} ({confidence:.1%}) in {inference_ms:.0f}ms")
    print(f"Recommendation: {recommendation}")

    # Publish inspection result
    client.publish(RESULT_TOPIC, json.dumps({
        "source": "analyzer",
        "type": "inspection_result",
        "classification": class_name,
        "confidence": round(confidence, 3),
        "inference_ms": round(inference_ms, 1),
        "recommendation": recommendation,
        "frames_received": len(frames),
        "timestamp": time.time()
    }))

    # Publish operator alert
    client.publish(OPERATOR_TOPIC, json.dumps({
        "source": "analyzer",
        "type": "operator_recommendation",
        "classification": class_name,
        "recommendation": recommendation,
        "timestamp": time.time()
    }))

    # Auto-resume after a delay (separate thread to not block MQTT)
    if args.auto_resume:
        def delayed_resume():
            print(f"Auto-resuming arm in {args.resume_delay}s...")
            time.sleep(args.resume_delay)
            client.publish(RESUME_TOPIC, json.dumps({
                "source": "analyzer",
                "classification": class_name,
                "timestamp": time.time()
            }))
            print("Resume published")
        threading.Thread(target=delayed_resume, daemon=True).start()


def reset_timeout(client):
    """Reset the fallback timer -- if no inspection_complete arrives, classify anyway."""
    global classify_timer
    with pending_lock:
        if classify_timer is not None:
            classify_timer.cancel()
        classify_timer = threading.Timer(args.timeout, do_classify, args=[client])
        classify_timer.start()


def on_connect(client, userdata, flags, rc, properties=None):
    client.subscribe(DOG_CAMERA_TOPIC)
    client.subscribe(DOG_STATUS_TOPIC)
    print(f"Subscribed to {DOG_CAMERA_TOPIC} and {DOG_STATUS_TOPIC}")


def on_message(client, userdata, msg):
    global pending_frames

    if msg.topic == DOG_CAMERA_TOPIC:
        # Decode and collect frame
        img_array = np.frombuffer(msg.payload, dtype=np.uint8)
        frame = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        if frame is None:
            print("ERROR: failed to decode image")
            return

        with pending_lock:
            pending_frames.append(frame)
            count = len(pending_frames)
        print(f"Collected frame {count} ({len(msg.payload)} bytes)")

        # Save if requested (for YOLO training data)
        if args.save_images:
            os.makedirs(args.save_images, exist_ok=True)
            filename = os.path.join(args.save_images, f"{int(time.time() * 1000)}.jpg")
            cv2.imwrite(filename, frame)
            print(f"Saved: {filename}")

        # Start/reset fallback timeout
        reset_timeout(client)
        return

    if msg.topic == DOG_STATUS_TOPIC:
        try:
            status = json.loads(msg.payload)
        except Exception:
            return
        status_type = status.get("type")
        print(f"Dog status: {status_type}")

        # Classify when dog signals inspection is done
        if status_type == "inspection_complete":
            do_classify(client)
        return


def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.broker, 1883)

    mode = "MOCK" if args.mock else args.model
    print(f"Analyzer running ({mode}), waiting for dog camera images...")
    client.loop_forever()


if __name__ == "__main__":
    main()
