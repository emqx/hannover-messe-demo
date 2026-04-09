#!/usr/bin/env python3
"""PuppyPi MQTT fault responder - runs inside the Noetic container."""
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
args = parser.parse_args()

FAULT_TOPIC = f"{args.topic_prefix}/arm/fault"
TELEMETRY_TOPIC = f"{args.topic_prefix}/arm/telemetry"
DOG_STATUS_TOPIC = f"{args.topic_prefix}/dog/status"

busy = False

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

    # Walk forward (use spacewalk or moonwalk for visual flair)
    print("Walking to inspection point...")
    runActionGroup("spacewalk.d6ac", wait=True)
    time.sleep(0.5)

    # Nod to acknowledge inspection
    print("Inspecting...")
    runActionGroup("nod.d6ac", wait=True)
    time.sleep(0.5)

    # Publish diagnosis
    client.publish(DOG_STATUS_TOPIC, json.dumps({
        "source": "puppypi",
        "type": "inspection_complete",
        "diagnosis": "source_bin_empty",
        "cycle": fault.get("cycle"),
        "timestamp": time.time()
    }))
    print("Inspection complete, diagnosis published")

    # Return to rest
    runActionGroup("sit.d6ac", wait=True)

    busy = False

def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.broker, 1883)

    print("PuppyPi fault responder running...")
    client.loop_forever()

if __name__ == "__main__":
    main()
