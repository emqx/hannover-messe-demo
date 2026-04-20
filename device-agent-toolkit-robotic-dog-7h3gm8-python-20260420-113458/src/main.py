from __future__ import annotations

import json
import os

from dotenv import load_dotenv

from device import GeneratedDevice


def parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def parse_optional_bool(value: str | None) -> bool | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return None


def main() -> None:
    # override=True so the local .env wins over whatever the container shell
    # inherited; on the PuppyPi image MQTT_BROKER_URL was pre-exported to an
    # unrelated dev broker, which silently shadowed our configured tenant URL.
    load_dotenv(override=True)

    broker_url = os.getenv("MQTT_BROKER_URL") or "mqtts://tenant-a.localdev.com:8883"
    namespace = os.getenv("NAMESPACE") or "tenant-a"
    product_id = os.getenv("PRODUCT_ID") or "robotic-dog-7h3gm8"
    device_id = os.getenv("DEVICE_ID") or "robotic-dog-7h3gm8-local-20260420113451"
    # Always append a per-process suffix so two processes (or a stale broker
    # session) can't fight over the same client_id and kick each other off
    # in a reconnect loop. Matches the reference TS SDK's Date.now() suffix.
    import time as _t
    base_client_id = (
        os.getenv("MQTT_CLIENT_ID")
        or f"tenant-a/dev/{device_id}"
    )
    client_id = f"{base_client_id}/{int(_t.time() * 1000)}"
    print(f"[device-toolkit] using MQTT client_id={client_id}")
    username = os.getenv("MQTT_USERNAME") or None
    password = os.getenv("MQTT_PASSWORD") or None

    topic_templates = {
        "deviceCommands": os.getenv("MQTT_TOPIC_DEVICE_COMMAND") or "device-agent/{productId}/device/{deviceId}/commands",
        "deviceResponses": os.getenv("MQTT_TOPIC_DEVICE_RESPONSE") or "device-agent/{productId}/device/{deviceId}/responses",
        "deviceTelemetry": os.getenv("MQTT_TOPIC_TELEMETRY") or "v1/{productId}/{deviceId}/telemetry",
        "deviceEvent": os.getenv("MQTT_TOPIC_EVENT") or "v1/{productId}/{deviceId}/event",
    }

    mqtt_tls_insecure = parse_bool(os.getenv("MQTT_TLS_INSECURE"), False)
    mqtt_tls_ca_file = os.getenv("MQTT_TLS_CA_FILE") or None
    mqtt_tls_cert_file = os.getenv("MQTT_TLS_CERT_FILE") or None
    mqtt_tls_key_file = os.getenv("MQTT_TLS_KEY_FILE") or None
    mqtt_tls_reject_unauthorized = parse_optional_bool(os.getenv("MQTT_TLS_REJECT_UNAUTHORIZED"))
    mqtt_debug = parse_bool(os.getenv("MQTT_DEBUG"), True)

    device = GeneratedDevice(
        broker_url=broker_url,
        namespace=namespace,
        product_id=product_id,
        device_id=device_id,
        topic_templates=topic_templates,
        client_id=client_id,
        username=username,
        password=password,
        mqtt_debug=mqtt_debug,
        mqtt_tls_insecure=mqtt_tls_insecure,
        mqtt_tls_ca_file=mqtt_tls_ca_file,
        mqtt_tls_cert_file=mqtt_tls_cert_file,
        mqtt_tls_key_file=mqtt_tls_key_file,
        mqtt_tls_reject_unauthorized=mqtt_tls_reject_unauthorized,
    )

    import signal
    import time

    stopped = False

    def stop_handler(sig: int, frame: object) -> None:
        del sig, frame
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGINT, stop_handler)
    signal.signal(signal.SIGTERM, stop_handler)

    device.start()
    print(
        f"[device-toolkit] device started: namespace={namespace} product={product_id} device={device_id}"
    )

    # Quick connection check: warn if we haven't reached CONNECTED within a few
    # seconds. Catches silent TLS/auth failures that only show up in paho's
    # on_connect callback (which runs on the network thread).
    warn_at = time.monotonic() + 5.0
    last_status = None
    try:
        while not stopped:
            connected = device.is_connected
            if connected != last_status:
                print(f"[device-toolkit] mqtt connected={connected}")
                last_status = connected
            if not connected and time.monotonic() > warn_at:
                print(
                    "[device-toolkit] WARN still not connected after 5s -- "
                    "check broker URL / credentials / TLS settings in .env"
                )
                warn_at = time.monotonic() + 30.0  # re-warn every 30s
            time.sleep(0.5)
    finally:
        device.stop()
        print("[device-toolkit] device stopped")


if __name__ == "__main__":
    main()
