import {
  buildDeviceBaseTopic,
  buildDeviceCommandsTopic,
  buildDeviceEventTopic,
  buildDeviceResponsesTopic,
  buildDeviceTelemetryTopic,
  type DeviceCommandMessage,
  type DeviceConnectionStatus,
  type DeviceResponseMessage,
  type DeviceStatusData,
  type DeviceTelemetryMessage,
  type MqttTopicTemplates,
  resolveMqttTopicTemplates,
  resolveNamespaceFromOptions,
  UNKNOWN_PRODUCT_TOPIC_SEGMENT,
} from "@device-agent/shared";
import mqtt from "mqtt";
import type {
  DeviceClientOptions,
  DeviceCommandHandler,
  DeviceConnectionListeners,
  DeviceMessageOptions,
  DeviceMetadataProvider,
  DeviceResponseInit,
  DeviceStateProvider,
  DeviceStatusOptions,
  DeviceTopics,
} from "./types";

const DEFAULT_HEARTBEAT_INTERVAL_MS = 30_000;

type ResolvedDeviceClientOptions = Omit<DeviceClientOptions, "topicTemplates"> & {
  topicTemplates: MqttTopicTemplates;
};

function resolveClientNamespace(options: DeviceClientOptions): string {
  return resolveNamespaceFromOptions({
    namespace: options.namespace,
    username: options.username,
  });
}

export class DeviceClient {
  readonly options: ResolvedDeviceClientOptions;
  readonly topics: DeviceTopics;

  private client: mqtt.MqttClient | null = null;
  private commandHandler: DeviceCommandHandler | null = null;
  private statusProvider: DeviceStateProvider | null = null;
  private metadataProvider: DeviceMetadataProvider | null = null;
  private heartbeatTimer: ReturnType<typeof setInterval> | null = null;
  private listeners: DeviceConnectionListeners = {};
  private connectPromise: Promise<void> | null = null;

  constructor(options: DeviceClientOptions) {
    const topicTemplates = resolveMqttTopicTemplates(options.topicTemplates);

    this.options = {
      ...options,
      topicTemplates,
    };
    this.metadataProvider = options.metadataProvider ?? null;
    const topicProductId = this.resolveTopicProductId();
    this.topics = {
      base: buildDeviceBaseTopic(options.deviceId, topicTemplates, topicProductId),
      commands: buildDeviceCommandsTopic(options.deviceId, topicTemplates, topicProductId),
      telemetry: buildDeviceTelemetryTopic(topicProductId, options.deviceId, topicTemplates),
      events: buildDeviceEventTopic(topicProductId, options.deviceId, topicTemplates),
      responses: buildDeviceResponsesTopic(options.deviceId, topicTemplates, topicProductId),
    };
  }

  get commandsTopic(): string {
    return this.topics.commands;
  }

  get telemetryTopic(): string {
    return this.topics.telemetry;
  }

  get eventsTopic(): string {
    return this.topics.events;
  }

  get responsesTopic(): string {
    return this.topics.responses;
  }

  get mqttClient(): mqtt.MqttClient | null {
    return this.client;
  }

  onCommand(handler: DeviceCommandHandler): DeviceCommandHandler {
    this.commandHandler = handler;
    return handler;
  }

  setCommandHandler(handler: DeviceCommandHandler): void {
    this.commandHandler = handler;
  }

  setStatusProvider(provider: DeviceStateProvider | null): void {
    this.statusProvider = provider;
  }

  setMetadataProvider(provider: DeviceMetadataProvider | null): void {
    this.metadataProvider = provider;
  }

  setConnectionListeners(listeners: DeviceConnectionListeners): void {
    this.listeners = listeners;
  }

  private logMqtt(direction: "tx" | "rx", topic: string, payload: string): void {
    if (!this.options.mqttDebug) return;
    console.log(`[device-sdk][mqtt][${direction}] topic=${topic} payload=${payload}`);
  }

  private logDebug(message: string): void {
    if (!this.options.mqttDebug) return;
    console.log(`[device-sdk][mqtt][debug] ${message}`);
  }

  async connect(): Promise<void> {
    if (this.client?.connected) return;
    if (this.connectPromise) return this.connectPromise;

    this.connectPromise = new Promise<void>((resolve, reject) => {
      let settled = false;
      const client = mqtt.connect(this.options.brokerUrl, {
        protocolVersion: 5,
        reconnectPeriod: 3000,
        clean: true,
        ...this.options.mqttOptions,
        will: this.options.mqttOptions?.will ?? this.buildOfflineWillMessage(),
        clientId:
          this.options.clientId ??
          `${resolveClientNamespace(this.options)}/${this.options.deviceId}/${Date.now()}`,
        username: this.options.username,
        password: this.options.password,
      });

      const handleConnect = async () => {
        try {
          this.logDebug(`subscribe request topic=${this.topics.commands} qos=1`);
          const granted = await subscribeAsync(client, this.topics.commands);
          this.logDebug(
            `subscribe ack topic=${this.topics.commands} granted=${JSON.stringify(granted.map((item) => ({ topic: item.topic, qos: item.qos })))}`,
          );
          await this.publishConnectionStatus("online");
          this.startHeartbeat();
          this.listeners.onConnect?.();
          if (!settled) {
            settled = true;
            resolve();
          }
        } catch (error) {
          const nextError = normalizeError(error);
          this.listeners.onError?.(nextError);
          if (!settled) {
            settled = true;
            reject(nextError);
          }
        } finally {
          this.connectPromise = null;
        }
      };

      client.on("connect", () => {
        this.logDebug("connect ack");
        void handleConnect();
      });
      client.on("message", (topic, payload) => {
        const message = payloadToString(payload);
        this.logMqtt("rx", topic, message);
        if (topic !== this.topics.commands) return;
        void this.handleCommandMessage(message);
      });
      client.on("close", () => {
        this.logDebug("connection closed");
        this.stopHeartbeat();
        this.listeners.onDisconnect?.("close");
      });
      client.on("error", (error) => {
        const nextError = normalizeError(error);
        this.logDebug(`connection error reason=${nextError.message}`);
        this.listeners.onError?.(nextError);
        if (!client.connected && !settled) {
          settled = true;
          this.connectPromise = null;
          reject(nextError);
        }
      });

      this.client = client;
    });

    return this.connectPromise;
  }

  async disconnect(): Promise<void> {
    const client = this.client;
    this.stopHeartbeat();
    if (!client) return;

    if (client.connected) {
      await this.publishConnectionStatus("offline");
    }

    await endAsync(client);
    this.client = null;
    this.connectPromise = null;
  }

  async sendTelemetry(
    type: string,
    data: Record<string, unknown>,
    options: DeviceMessageOptions = {},
  ): Promise<void> {
    await this.sendTelemetryMessage({
      type,
      data,
      ts: options.ts ?? Date.now(),
      metadata: this.withMetadata(options.metadata),
    });
  }

  async sendEvent(eventName: string, extraData: Record<string, unknown> = {}): Promise<void> {
    await this.publishEventMessage({
      type: "event",
      data: {
        event: eventName,
        ...extraData,
      },
      ts: Date.now(),
      metadata: this.withMetadata(undefined),
    });
  }

  async sendStatus(
    status: DeviceConnectionStatus,
    state?: Record<string, unknown>,
    options: DeviceStatusOptions = {},
  ): Promise<void> {
    const data: DeviceStatusData = {
      status,
      state: state ?? options.state ?? this.statusProvider?.() ?? undefined,
    };

    await this.sendTelemetryMessage({
      type: "status",
      data,
      ts: options.ts ?? Date.now(),
      metadata: this.withMetadata(options.metadata),
    });
  }

  async sendTelemetryMessage(payload: DeviceTelemetryMessage): Promise<void> {
    await this.publishTelemetry(payload);
  }

  async sendResponse(
    requestId: string,
    response: DeviceResponseInit | DeviceResponseMessage,
  ): Promise<void> {
    const payload: DeviceResponseMessage = {
      code: response.code ?? 0,
      msg: response.msg ?? "ok",
      data: response.data,
      requestId,
      ts: response.ts ?? Date.now(),
      metadata: this.withMetadata(response.metadata),
    };
    await this.sendResponseMessage(payload);
  }

  async sendResponseMessage(payload: DeviceResponseMessage): Promise<void> {
    await this.publishResponse({
      ...payload,
      metadata: this.withMetadata(payload.metadata),
    });
  }

  private async handleCommandMessage(payload: string): Promise<void> {
    let command: DeviceCommandMessage | null = null;

    try {
      const parsed = JSON.parse(payload);
      if (!isDeviceCommandMessage(parsed)) {
        throw new Error("Invalid command payload");
      }

      command = parsed;
      if (!this.commandHandler) {
        await this.sendResponse(command.requestId, {
          code: 500,
          msg: "no command handler registered",
        });
        return;
      }

      const result = await this.commandHandler(command);
      await this.sendResponse(command.requestId, result ?? {});
    } catch (error) {
      if (!command?.requestId) {
        this.listeners.onError?.(normalizeError(error));
        return;
      }
      await this.sendResponse(command.requestId, {
        code: 500,
        msg: normalizeError(error).message,
      });
    }
  }

  private async publishConnectionStatus(status: DeviceConnectionStatus): Promise<void> {
    await this.sendStatus(status);
  }

  private buildOfflineWillMessage(): mqtt.IClientOptions["will"] {
    const payload: DeviceTelemetryMessage = {
      type: "status",
      data: {
        status: "offline",
      },
      ts: Date.now(),
      metadata: this.withMetadata(undefined),
    };

    return {
      topic: this.topics.telemetry,
      payload: JSON.stringify(payload),
      qos: 1,
      retain: false,
    };
  }

  private startHeartbeat(): void {
    this.stopHeartbeat();
    const interval = this.options.heartbeatIntervalMs ?? DEFAULT_HEARTBEAT_INTERVAL_MS;
    if (interval <= 0) return;

    this.heartbeatTimer = setInterval(() => {
      void this.publishConnectionStatus("online");
    }, interval);
  }

  private stopHeartbeat(): void {
    if (!this.heartbeatTimer) return;
    clearInterval(this.heartbeatTimer);
    this.heartbeatTimer = null;
  }

  private async publishTelemetry(payload: DeviceTelemetryMessage): Promise<void> {
    const client = this.requireClient();
    const topic = buildDeviceTelemetryTopic(
      this.resolveTopicProductId(payload),
      this.options.deviceId,
      this.options.topicTemplates,
    );
    const serialized = JSON.stringify(payload);
    this.logMqtt("tx", topic, serialized);
    await publishAsync(client, topic, serialized);
  }

  private async publishEventMessage(payload: DeviceTelemetryMessage): Promise<void> {
    const client = this.requireClient();
    const topic = buildDeviceEventTopic(
      this.resolveTopicProductId(payload),
      this.options.deviceId,
      this.options.topicTemplates,
    );
    const serialized = JSON.stringify(payload);
    this.logMqtt("tx", topic, serialized);
    await publishAsync(client, topic, serialized);
  }

  private async publishResponse(payload: DeviceResponseMessage): Promise<void> {
    const client = this.requireClient();
    const serialized = JSON.stringify(payload);
    this.logMqtt("tx", this.topics.responses, serialized);
    await publishAsync(client, this.topics.responses, serialized);
  }

  private requireClient(): mqtt.MqttClient {
    if (!this.client) {
      throw new Error("Device client is not connected");
    }
    return this.client;
  }

  private withMetadata(
    metadata: Record<string, unknown> | undefined,
  ): Record<string, unknown> | undefined {
    const next = {
      ...(this.options.defaultMetadata ?? {}),
      ...(this.options.productId ? { productId: this.options.productId } : {}),
      ...(this.options.source ? { source: this.options.source } : {}),
      ...(this.metadataProvider?.() ?? {}),
      ...(metadata ?? {}),
    };

    return Object.keys(next).length > 0 ? next : undefined;
  }

  private resolveTopicProductId(payload?: DeviceTelemetryMessage): string {
    const payloadProductId =
      typeof payload?.metadata?.productId === "string" ? payload.metadata.productId : undefined;
    const metadataProductId =
      typeof this.options.defaultMetadata?.productId === "string"
        ? this.options.defaultMetadata.productId
        : undefined;
    const providerMetadata = this.metadataProvider?.();
    const providerProductId =
      typeof providerMetadata?.productId === "string" ? providerMetadata.productId : undefined;

    return (
      normalizeProductId(payloadProductId) ??
      normalizeProductId(this.options.productId) ??
      normalizeProductId(metadataProductId) ??
      normalizeProductId(providerProductId) ??
      UNKNOWN_PRODUCT_TOPIC_SEGMENT
    );
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value != null && !Array.isArray(value);
}

function isDeviceCommandMessage(value: unknown): value is DeviceCommandMessage {
  return (
    isRecord(value) &&
    typeof value.cmd === "string" &&
    typeof value.requestId === "string" &&
    (value.params === undefined || isRecord(value.params)) &&
    (value.ts === undefined || typeof value.ts === "number")
  );
}

function payloadToString(payload: Buffer | Uint8Array): string {
  if (typeof (payload as Buffer).toString === "function") {
    return (payload as Buffer).toString();
  }
  return new TextDecoder().decode(payload);
}

function normalizeError(error: unknown): Error {
  return error instanceof Error ? error : new Error(String(error));
}

function normalizeProductId(value: string | undefined): string | undefined {
  if (typeof value !== "string") return undefined;
  const trimmed = value.trim();
  if (trimmed.length === 0 || trimmed === UNKNOWN_PRODUCT_TOPIC_SEGMENT) {
    return undefined;
  }
  return trimmed;
}

function subscribeAsync(
  client: mqtt.MqttClient,
  topic: string,
): Promise<mqtt.ISubscriptionGrant[]> {
  return new Promise((resolve, reject) => {
    client.subscribe(topic, { qos: 1 }, (error, granted) => {
      const grantedList = Array.isArray(granted) ? granted : [];
      if (!error) {
        resolve(grantedList);
        return;
      }

      const baseMessage = error instanceof Error ? error.message : String(error);
      const packet = (error as { packet?: { granted?: number[]; messageId?: number } }).packet;
      const packetGranted =
        packet && Array.isArray(packet.granted)
          ? ` packetGranted=${JSON.stringify(packet.granted)}`
          : "";
      const packetMessageId =
        packet && typeof packet.messageId === "number" ? ` messageId=${packet.messageId}` : "";

      reject(
        new Error(
          `Subscribe failed topic=${topic} qos=1 reason=${baseMessage} granted=${JSON.stringify(grantedList.map((item) => ({ topic: item.topic, qos: item.qos })))}${packetGranted}${packetMessageId}`,
        ),
      );
    });
  });
}

function publishAsync(client: mqtt.MqttClient, topic: string, payload: string): Promise<void> {
  return new Promise((resolve, reject) => {
    client.publish(topic, payload, { qos: 1 }, (error) => (error ? reject(error) : resolve()));
  });
}

function endAsync(client: mqtt.MqttClient): Promise<void> {
  return new Promise((resolve) => {
    client.end(false, {}, () => resolve());
  });
}
