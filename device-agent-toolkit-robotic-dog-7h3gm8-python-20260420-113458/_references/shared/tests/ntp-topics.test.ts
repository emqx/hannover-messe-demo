import { describe, expect, test } from "bun:test";
import {
  buildAllDeviceNtpRequestTopic,
  buildDeviceNtpRequestTopic,
  buildDeviceNtpResponseTopic,
  buildNamespaceAllDeviceNtpRequestTopic,
  buildNamespaceDeviceNtpRequestTopic,
  buildNamespaceDeviceNtpResponseTopic,
  resolveMqttTopicTemplates,
} from "../src/mqtt-topics";

describe("NTP topic builders", () => {
  test("buildNamespaceDeviceNtpRequestTopic returns correct topic", () => {
    expect(buildNamespaceDeviceNtpRequestTopic("default", "sensor-001", "nexhub")).toBe(
      "nexhub/device/sensor-001/ntp/request",
    );
  });

  test("buildNamespaceDeviceNtpRequestTopic uses default prefix", () => {
    expect(buildNamespaceDeviceNtpRequestTopic("default", "sensor-001")).toBe(
      "device-agent/device/sensor-001/ntp/request",
    );
  });

  test("buildNamespaceDeviceNtpResponseTopic returns correct topic", () => {
    expect(buildNamespaceDeviceNtpResponseTopic("default", "sensor-001", "nexhub")).toBe(
      "nexhub/device/sensor-001/ntp/response",
    );
  });

  test("buildNamespaceDeviceNtpResponseTopic uses default prefix", () => {
    expect(buildNamespaceDeviceNtpResponseTopic("default", "sensor-001")).toBe(
      "device-agent/device/sensor-001/ntp/response",
    );
  });

  test("buildNamespaceAllDeviceNtpRequestTopic with wildcard namespace", () => {
    expect(buildNamespaceAllDeviceNtpRequestTopic("+", "nexhub")).toBe(
      "nexhub/device/+/ntp/request",
    );
  });

  test("buildNamespaceAllDeviceNtpRequestTopic with specific namespace", () => {
    expect(buildNamespaceAllDeviceNtpRequestTopic("default", "nexhub")).toBe(
      "nexhub/device/+/ntp/request",
    );
  });

  test("buildNamespaceAllDeviceNtpRequestTopic uses default prefix", () => {
    expect(buildNamespaceAllDeviceNtpRequestTopic("+")).toBe("device-agent/device/+/ntp/request");
  });

  test("buildDeviceNtpRequestTopic uses default template", () => {
    expect(buildDeviceNtpRequestTopic("sensor-001")).toBe(
      "device-agent/device/sensor-001/ntp/request",
    );
  });

  test("buildDeviceNtpResponseTopic uses default template", () => {
    expect(buildDeviceNtpResponseTopic("sensor-001")).toBe(
      "device-agent/device/sensor-001/ntp/response",
    );
  });

  test("buildAllDeviceNtpRequestTopic uses wildcard with default template", () => {
    expect(buildAllDeviceNtpRequestTopic()).toBe("device-agent/device/+/ntp/request");
  });

  test("template-based NTP builders honor custom templates", () => {
    const templates = resolveMqttTopicTemplates({
      deviceNtpRequest: "custom/{deviceId}/req",
      deviceNtpResponse: "custom/{deviceId}/resp",
    });
    expect(buildDeviceNtpRequestTopic("sensor-001", templates)).toBe("custom/sensor-001/req");
    expect(buildDeviceNtpResponseTopic("sensor-001", templates)).toBe("custom/sensor-001/resp");
    expect(buildAllDeviceNtpRequestTopic(templates)).toBe("custom/+/req");
  });
});
