export const DEFAULT_TOPIC_PREFIX = "device-agent";
export const DEFAULT_DEVICE_DATA_TOPIC_PREFIX = "v1";
export const UNKNOWN_PRODUCT_TOPIC_SEGMENT = "_";

const TOPIC_PLACEHOLDER = /\{([a-zA-Z0-9_]+)\}/g;

export interface MqttTopicTemplates {
  chatIn: string;
  chatOut: string;
  deviceCommands: string;
  deviceResponses: string;
  deviceTelemetry: string;
  deviceEvent: string;
  deviceNtpRequest: string;
  deviceNtpResponse: string;
}

export const DEFAULT_MQTT_TOPIC_TEMPLATES: Readonly<MqttTopicTemplates> = Object.freeze({
  chatIn: `${DEFAULT_TOPIC_PREFIX}/in`,
  chatOut: `${DEFAULT_TOPIC_PREFIX}/out`,
  deviceCommands: `${DEFAULT_TOPIC_PREFIX}/device/{deviceId}/commands`,
  deviceResponses: `${DEFAULT_TOPIC_PREFIX}/device/{deviceId}/responses`,
  deviceTelemetry: `${DEFAULT_DEVICE_DATA_TOPIC_PREFIX}/{productId}/{deviceId}/telemetry`,
  deviceEvent: `${DEFAULT_DEVICE_DATA_TOPIC_PREFIX}/{productId}/{deviceId}/event`,
  deviceNtpRequest: `${DEFAULT_TOPIC_PREFIX}/device/{deviceId}/ntp/request`,
  deviceNtpResponse: `${DEFAULT_TOPIC_PREFIX}/device/{deviceId}/ntp/response`,
});

function normalizeTopicTemplate(template: string): string {
  const normalized = template.trim().replace(/^\/+|\/+$/g, "");
  if (normalized.length === 0) {
    throw new Error("MQTT topic template cannot be empty");
  }
  return normalized;
}

function normalizeTopicSegment(segment: string, placeholder: string): string {
  const normalized = segment.trim();
  if (normalized.length === 0) {
    throw new Error(`Missing MQTT topic value for placeholder {${placeholder}}`);
  }
  if (normalized.includes("/")) {
    throw new Error(
      `Invalid MQTT topic value for placeholder {${placeholder}}: "${segment}" contains "/"`,
    );
  }
  return normalized;
}

function normalizeProductTopicSegment(productId: string): string {
  const trimmed = productId.trim();
  return trimmed.length > 0 ? trimmed : UNKNOWN_PRODUCT_TOPIC_SEGMENT;
}

export function resolveMqttTopicTemplates(
  overrides?: Partial<MqttTopicTemplates>,
): MqttTopicTemplates {
  return {
    chatIn: normalizeTopicTemplate(overrides?.chatIn ?? DEFAULT_MQTT_TOPIC_TEMPLATES.chatIn),
    chatOut: normalizeTopicTemplate(overrides?.chatOut ?? DEFAULT_MQTT_TOPIC_TEMPLATES.chatOut),
    deviceCommands: normalizeTopicTemplate(
      overrides?.deviceCommands ?? DEFAULT_MQTT_TOPIC_TEMPLATES.deviceCommands,
    ),
    deviceResponses: normalizeTopicTemplate(
      overrides?.deviceResponses ?? DEFAULT_MQTT_TOPIC_TEMPLATES.deviceResponses,
    ),
    deviceTelemetry: normalizeTopicTemplate(
      overrides?.deviceTelemetry ?? DEFAULT_MQTT_TOPIC_TEMPLATES.deviceTelemetry,
    ),
    deviceEvent: normalizeTopicTemplate(
      overrides?.deviceEvent ?? DEFAULT_MQTT_TOPIC_TEMPLATES.deviceEvent,
    ),
    deviceNtpRequest: normalizeTopicTemplate(
      overrides?.deviceNtpRequest ?? DEFAULT_MQTT_TOPIC_TEMPLATES.deviceNtpRequest,
    ),
    deviceNtpResponse: normalizeTopicTemplate(
      overrides?.deviceNtpResponse ?? DEFAULT_MQTT_TOPIC_TEMPLATES.deviceNtpResponse,
    ),
  };
}

export function renderTopicTemplate(
  template: string,
  values: Record<string, string>,
  options?: { wildcardForMissing?: boolean },
): string {
  return normalizeTopicTemplate(template).replace(TOPIC_PLACEHOLDER, (_full, key: string) => {
    const raw = values[key];
    if (typeof raw === "string" && raw.trim().length > 0) {
      return normalizeTopicSegment(raw, key);
    }
    if (options?.wildcardForMissing) {
      return "+";
    }
    throw new Error(`Missing MQTT topic placeholder value: ${key}`);
  });
}

export function matchTopicTemplate(template: string, topic: string): Record<string, string> | null {
  const templateSegments = normalizeTopicTemplate(template).split("/");
  const topicSegments = normalizeTopicTemplate(topic).split("/");

  if (templateSegments.length !== topicSegments.length) {
    return null;
  }

  const captured: Record<string, string> = {};
  for (let index = 0; index < templateSegments.length; index++) {
    const templateSegment = templateSegments[index] ?? "";
    const topicSegment = topicSegments[index] ?? "";
    const placeholderMatch = templateSegment.match(/^\{([a-zA-Z0-9_]+)\}$/);
    if (placeholderMatch) {
      captured[placeholderMatch[1]] = topicSegment;
      continue;
    }
    if (templateSegment !== topicSegment) {
      return null;
    }
  }

  return captured;
}

export function toWildcardTopic(template: string): string {
  return renderTopicTemplate(template, {}, { wildcardForMissing: true });
}

export function buildChatInTopic(templates = DEFAULT_MQTT_TOPIC_TEMPLATES): string {
  return renderTopicTemplate(templates.chatIn, {});
}

export function buildChatOutTopic(templates = DEFAULT_MQTT_TOPIC_TEMPLATES): string {
  return renderTopicTemplate(templates.chatOut, {});
}

export function buildDeviceBaseTopic(
  deviceId: string,
  templates = DEFAULT_MQTT_TOPIC_TEMPLATES,
  productId?: string,
): string {
  return buildDeviceCommandsTopic(deviceId, templates, productId).replace(/\/commands$/, "");
}

export function buildDeviceCommandsTopic(
  deviceId: string,
  templates = DEFAULT_MQTT_TOPIC_TEMPLATES,
  productId?: string,
): string {
  return renderTopicTemplate(templates.deviceCommands, {
    productId: normalizeProductTopicSegment(productId ?? UNKNOWN_PRODUCT_TOPIC_SEGMENT),
    deviceId,
  });
}

export function buildDeviceTelemetryTopic(
  productId: string,
  deviceId: string,
  templates = DEFAULT_MQTT_TOPIC_TEMPLATES,
): string {
  return renderTopicTemplate(templates.deviceTelemetry, {
    productId: normalizeProductTopicSegment(productId),
    deviceId,
  });
}

export function buildDeviceResponsesTopic(
  deviceId: string,
  templates = DEFAULT_MQTT_TOPIC_TEMPLATES,
  productId?: string,
): string {
  return renderTopicTemplate(templates.deviceResponses, {
    productId: normalizeProductTopicSegment(productId ?? UNKNOWN_PRODUCT_TOPIC_SEGMENT),
    deviceId,
  });
}

export function buildDeviceEventTopic(
  productId: string,
  deviceId: string,
  templates = DEFAULT_MQTT_TOPIC_TEMPLATES,
): string {
  return renderTopicTemplate(templates.deviceEvent, {
    productId: normalizeProductTopicSegment(productId),
    deviceId,
  });
}

export function buildDeviceNtpRequestTopic(
  deviceId: string,
  templates = DEFAULT_MQTT_TOPIC_TEMPLATES,
  productId?: string,
): string {
  return renderTopicTemplate(templates.deviceNtpRequest, {
    productId: normalizeProductTopicSegment(productId ?? UNKNOWN_PRODUCT_TOPIC_SEGMENT),
    deviceId,
  });
}

export function buildDeviceNtpResponseTopic(
  deviceId: string,
  templates = DEFAULT_MQTT_TOPIC_TEMPLATES,
  productId?: string,
): string {
  return renderTopicTemplate(templates.deviceNtpResponse, {
    productId: normalizeProductTopicSegment(productId ?? UNKNOWN_PRODUCT_TOPIC_SEGMENT),
    deviceId,
  });
}

export function buildAllDeviceTelemetryTopic(templates = DEFAULT_MQTT_TOPIC_TEMPLATES): string {
  return toWildcardTopic(templates.deviceTelemetry);
}

export function buildAllDeviceResponsesTopic(templates = DEFAULT_MQTT_TOPIC_TEMPLATES): string {
  return toWildcardTopic(templates.deviceResponses);
}

export function buildAllDeviceEventsTopic(templates = DEFAULT_MQTT_TOPIC_TEMPLATES): string {
  return toWildcardTopic(templates.deviceEvent);
}

export function buildAllDeviceNtpRequestTopic(templates = DEFAULT_MQTT_TOPIC_TEMPLATES): string {
  return toWildcardTopic(templates.deviceNtpRequest);
}

function buildLegacyTemplateOverrides(
  topicPrefix = DEFAULT_TOPIC_PREFIX,
  deviceDataPrefix = DEFAULT_DEVICE_DATA_TOPIC_PREFIX,
): MqttTopicTemplates {
  return resolveMqttTopicTemplates({
    chatIn: `${topicPrefix}/in`,
    chatOut: `${topicPrefix}/out`,
    deviceCommands: `${topicPrefix}/device/{deviceId}/commands`,
    deviceResponses: `${topicPrefix}/device/{deviceId}/responses`,
    deviceTelemetry: `${deviceDataPrefix}/{productId}/{deviceId}/telemetry`,
    deviceEvent: `${deviceDataPrefix}/{productId}/{deviceId}/event`,
    deviceNtpRequest: `${topicPrefix}/device/{deviceId}/ntp/request`,
    deviceNtpResponse: `${topicPrefix}/device/{deviceId}/ntp/response`,
  });
}

// Legacy compatibility wrappers (namespace is ignored).

export function buildNamespaceInTopic(
  _namespace: string,
  topicPrefix = DEFAULT_TOPIC_PREFIX,
): string {
  return buildChatInTopic(buildLegacyTemplateOverrides(topicPrefix));
}

export function buildNamespaceOutTopic(
  _namespace: string,
  topicPrefix = DEFAULT_TOPIC_PREFIX,
): string {
  return buildChatOutTopic(buildLegacyTemplateOverrides(topicPrefix));
}

export function buildNamespaceDeviceBaseTopic(
  _namespace: string,
  deviceId: string,
  topicPrefix = DEFAULT_TOPIC_PREFIX,
): string {
  return buildDeviceBaseTopic(deviceId, buildLegacyTemplateOverrides(topicPrefix));
}

export function buildNamespaceDeviceTopic(
  namespace: string,
  deviceId: string,
  topicPrefix = DEFAULT_TOPIC_PREFIX,
): string {
  return buildNamespaceDeviceBaseTopic(namespace, deviceId, topicPrefix);
}

export function buildNamespaceDeviceCommandsTopic(
  _namespace: string,
  deviceId: string,
  topicPrefix = DEFAULT_TOPIC_PREFIX,
): string {
  return buildDeviceCommandsTopic(deviceId, buildLegacyTemplateOverrides(topicPrefix));
}

export function buildNamespaceDeviceTelemetryTopic(
  _namespace: string,
  productId: string,
  deviceId: string,
  topicPrefix = DEFAULT_DEVICE_DATA_TOPIC_PREFIX,
): string {
  return buildDeviceTelemetryTopic(
    productId,
    deviceId,
    buildLegacyTemplateOverrides(DEFAULT_TOPIC_PREFIX, topicPrefix),
  );
}

export function buildNamespaceDeviceResponsesTopic(
  _namespace: string,
  deviceId: string,
  topicPrefix = DEFAULT_TOPIC_PREFIX,
): string {
  return buildDeviceResponsesTopic(deviceId, buildLegacyTemplateOverrides(topicPrefix));
}

export function buildNamespaceAllDevicesTopic(
  _namespace: string,
  topicPrefix = DEFAULT_TOPIC_PREFIX,
): string {
  return `${topicPrefix}/device/+/#`;
}

export function buildNamespaceAllDeviceTelemetryTopic(
  _namespace: string,
  topicPrefix = DEFAULT_DEVICE_DATA_TOPIC_PREFIX,
): string {
  return buildAllDeviceTelemetryTopic(
    buildLegacyTemplateOverrides(DEFAULT_TOPIC_PREFIX, topicPrefix),
  );
}

export function buildNamespaceAllDeviceResponsesTopic(
  _namespace: string,
  topicPrefix = DEFAULT_TOPIC_PREFIX,
): string {
  return buildAllDeviceResponsesTopic(buildLegacyTemplateOverrides(topicPrefix));
}

export function buildNamespaceDeviceEventsTopic(
  _namespace: string,
  productId: string,
  deviceId: string,
  topicPrefix = DEFAULT_DEVICE_DATA_TOPIC_PREFIX,
): string {
  return buildDeviceEventTopic(
    productId,
    deviceId,
    buildLegacyTemplateOverrides(DEFAULT_TOPIC_PREFIX, topicPrefix),
  );
}

export function buildNamespaceAllDeviceEventsTopic(
  _namespace: string,
  topicPrefix = DEFAULT_DEVICE_DATA_TOPIC_PREFIX,
): string {
  return buildAllDeviceEventsTopic(buildLegacyTemplateOverrides(DEFAULT_TOPIC_PREFIX, topicPrefix));
}

export function buildNamespaceDeviceNtpRequestTopic(
  _namespace: string,
  deviceId: string,
  topicPrefix = DEFAULT_TOPIC_PREFIX,
): string {
  return buildDeviceNtpRequestTopic(deviceId, buildLegacyTemplateOverrides(topicPrefix));
}

export function buildNamespaceDeviceNtpResponseTopic(
  _namespace: string,
  deviceId: string,
  topicPrefix = DEFAULT_TOPIC_PREFIX,
): string {
  return buildDeviceNtpResponseTopic(deviceId, buildLegacyTemplateOverrides(topicPrefix));
}

export function buildNamespaceAllDeviceNtpRequestTopic(
  _namespace: string,
  topicPrefix = DEFAULT_TOPIC_PREFIX,
): string {
  return buildAllDeviceNtpRequestTopic(buildLegacyTemplateOverrides(topicPrefix));
}
