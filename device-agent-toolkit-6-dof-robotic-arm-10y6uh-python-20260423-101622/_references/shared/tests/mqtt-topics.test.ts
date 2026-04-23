import { describe, expect, test } from "bun:test";
import {
  buildDeviceCommandsTopic,
  buildDeviceNtpRequestTopic,
  buildDeviceNtpResponseTopic,
  buildDeviceResponsesTopic,
  buildNamespaceAllDeviceEventsTopic,
  buildNamespaceAllDeviceNtpRequestTopic,
  buildNamespaceAllDeviceResponsesTopic,
  buildNamespaceAllDevicesTopic,
  buildNamespaceAllDeviceTelemetryTopic,
  buildNamespaceDeviceBaseTopic,
  buildNamespaceDeviceCommandsTopic,
  buildNamespaceDeviceEventsTopic,
  buildNamespaceDeviceNtpRequestTopic,
  buildNamespaceDeviceNtpResponseTopic,
  buildNamespaceDeviceResponsesTopic,
  buildNamespaceDeviceTelemetryTopic,
  buildNamespaceDeviceTopic,
  buildNamespaceInTopic,
  buildNamespaceOutTopic,
  DEFAULT_DEVICE_DATA_TOPIC_PREFIX,
  DEFAULT_TOPIC_PREFIX,
  resolveMqttTopicTemplates,
} from "../src/mqtt-topics";

describe("mqtt-topics", () => {
  const namespace = "namespace-001";
  const productId = "smart-fan";
  const deviceId = "sensor-001";

  test("DEFAULT_TOPIC_PREFIX is device-agent", () => {
    expect(DEFAULT_TOPIC_PREFIX).toBe("device-agent");
  });

  test("DEFAULT_DEVICE_DATA_TOPIC_PREFIX is v1", () => {
    expect(DEFAULT_DEVICE_DATA_TOPIC_PREFIX).toBe("v1");
  });

  test("buildNamespaceInTopic uses default prefix", () => {
    expect(buildNamespaceInTopic(namespace)).toBe("device-agent/in");
  });

  test("buildNamespaceInTopic uses custom prefix", () => {
    expect(buildNamespaceInTopic(namespace, "custom")).toBe("custom/in");
  });

  test("buildNamespaceOutTopic uses default prefix", () => {
    expect(buildNamespaceOutTopic(namespace)).toBe("device-agent/out");
  });

  test("buildNamespaceOutTopic uses custom prefix", () => {
    expect(buildNamespaceOutTopic(namespace, "x")).toBe("x/out");
  });

  test("buildNamespaceDeviceBaseTopic", () => {
    expect(buildNamespaceDeviceBaseTopic(namespace, deviceId)).toBe(
      "device-agent/device/sensor-001",
    );
  });

  test("buildNamespaceDeviceTopic delegates to base", () => {
    expect(buildNamespaceDeviceTopic(namespace, deviceId)).toBe(
      buildNamespaceDeviceBaseTopic(namespace, deviceId),
    );
  });

  test("buildNamespaceDeviceCommandsTopic", () => {
    expect(buildNamespaceDeviceCommandsTopic(namespace, deviceId)).toBe(
      "device-agent/device/sensor-001/commands",
    );
  });

  test("buildNamespaceDeviceTelemetryTopic", () => {
    expect(buildNamespaceDeviceTelemetryTopic(namespace, productId, deviceId)).toBe(
      "v1/smart-fan/sensor-001/telemetry",
    );
  });

  test("buildNamespaceDeviceResponsesTopic", () => {
    expect(buildNamespaceDeviceResponsesTopic(namespace, deviceId)).toBe(
      "device-agent/device/sensor-001/responses",
    );
  });

  test("buildNamespaceAllDevicesTopic", () => {
    expect(buildNamespaceAllDevicesTopic(namespace)).toBe("device-agent/device/+/#");
  });

  test("buildNamespaceAllDeviceTelemetryTopic", () => {
    expect(buildNamespaceAllDeviceTelemetryTopic(namespace)).toBe("v1/+/+/telemetry");
  });

  test("buildNamespaceAllDeviceResponsesTopic", () => {
    expect(buildNamespaceAllDeviceResponsesTopic(namespace)).toBe(
      "device-agent/device/+/responses",
    );
  });

  test("buildNamespaceDeviceEventsTopic", () => {
    expect(buildNamespaceDeviceEventsTopic(namespace, productId, deviceId)).toBe(
      "v1/smart-fan/sensor-001/event",
    );
  });

  test("buildNamespaceAllDeviceEventsTopic", () => {
    expect(buildNamespaceAllDeviceEventsTopic(namespace)).toBe("v1/+/+/event");
  });

  test("buildNamespaceDeviceNtpRequestTopic", () => {
    expect(buildNamespaceDeviceNtpRequestTopic(namespace, deviceId)).toBe(
      "device-agent/device/sensor-001/ntp/request",
    );
  });

  test("buildNamespaceDeviceNtpResponseTopic", () => {
    expect(buildNamespaceDeviceNtpResponseTopic(namespace, deviceId)).toBe(
      "device-agent/device/sensor-001/ntp/response",
    );
  });

  test("buildNamespaceAllDeviceNtpRequestTopic", () => {
    expect(buildNamespaceAllDeviceNtpRequestTopic(namespace)).toBe(
      "device-agent/device/+/ntp/request",
    );
  });

  test("custom prefix propagates through device topics", () => {
    const prefix = "iot";
    expect(buildNamespaceDeviceCommandsTopic(namespace, deviceId, prefix)).toBe(
      "iot/device/sensor-001/commands",
    );
    expect(buildNamespaceDeviceTelemetryTopic(namespace, productId, deviceId, prefix)).toBe(
      "iot/smart-fan/sensor-001/telemetry",
    );
  });

  test("template builders support product-scoped command/response/ntp templates", () => {
    const templates = resolveMqttTopicTemplates({
      deviceCommands: "device-agent/{productId}/device/{deviceId}/commands",
      deviceResponses: "device-agent/{productId}/device/{deviceId}/responses",
      deviceNtpRequest: "device-agent/{productId}/device/{deviceId}/ntp/request",
      deviceNtpResponse: "device-agent/{productId}/device/{deviceId}/ntp/response",
    });

    expect(buildDeviceCommandsTopic(deviceId, templates, productId)).toBe(
      "device-agent/smart-fan/device/sensor-001/commands",
    );
    expect(buildDeviceResponsesTopic(deviceId, templates, productId)).toBe(
      "device-agent/smart-fan/device/sensor-001/responses",
    );
    expect(buildDeviceNtpRequestTopic(deviceId, templates, productId)).toBe(
      "device-agent/smart-fan/device/sensor-001/ntp/request",
    );
    expect(buildDeviceNtpResponseTopic(deviceId, templates, productId)).toBe(
      "device-agent/smart-fan/device/sensor-001/ntp/response",
    );
  });
});
