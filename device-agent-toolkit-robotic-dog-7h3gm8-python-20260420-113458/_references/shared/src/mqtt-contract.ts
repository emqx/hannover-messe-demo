import type { VisionFrameRef } from "./vision-contract";

export interface AgentStatusPayload {
  type: "start" | "thinking" | "text_block" | "tool_start" | "tool_end" | "complete" | "error";
  text?: string;
  toolName?: string;
  toolInput?: unknown;
  toolOutput?: unknown;
  toolError?: string;
  toolSummary?: string;
  error?: string;
  data?: unknown;
}

export interface TimerExecutionMetadata {
  timerId: string;
  originSessionId?: string;
  executionSessionId?: string;
  scheduleKind: string;
  scheduleExpr: string;
  timezone?: string;
  triggeredAt: string;
}

export interface MqttStatusMessage {
  sessionId: string;
  text: "";
  metadata: {
    status: AgentStatusPayload;
    replyTo: string;
    timestamp: string;
    timer?: TimerExecutionMetadata;
  };
}

export interface MqttCompleteMessage {
  sessionId: string;
  text: string;
  metadata?: {
    replyTo?: string;
    timestamp?: string;
    timer?: TimerExecutionMetadata;
  };
}

export type MqttOutMessage = MqttStatusMessage | MqttCompleteMessage;

export interface MqttInMessage {
  prompt: string;
  id?: string;
  sessionId?: string;
  visionRefs?: VisionFrameRef[];
  metadata?: Record<string, unknown>;
  timestamp?: string;
}

export type DeviceConnectionStatus = "online" | "offline" | "error";

export interface DeviceCommandMessage {
  cmd: string;
  params?: Record<string, unknown>;
  requestId: string;
  ts?: number;
  metadata?: Record<string, unknown>;
}

export interface DeviceResponseMessage {
  code: number;
  msg: string;
  requestId: string;
  data?: unknown;
  ts?: number;
  metadata?: Record<string, unknown>;
}

export interface DeviceTelemetryMessage {
  type: string;
  data: Record<string, unknown>;
  ts?: number;
  metadata?: Record<string, unknown>;
}

export interface NtpRequestMessage {
  deviceSendTime: number;
}

export interface NtpResponseMessage {
  deviceSendTime: number;
  serverRecvTime: number;
  serverSendTime: number;
}

export interface DeviceStatusData extends Record<string, unknown> {
  status: DeviceConnectionStatus;
  state?: Record<string, unknown>;
}

/**
 * @deprecated Legacy single-topic envelope shape. Runtime uses split topics now.
 */
export interface DeviceEnvelope {
  type?: "data" | "status" | "response" | "command";
  payload?: any;
  metadata?: Record<string, any>;
}

export type DeviceRealtimeEventKind =
  | "telemetry"
  | "device_event"
  | "status"
  | "command_response"
  | "validation_error";

export interface DeviceRealtimeEvent {
  eventId: string;
  kind: DeviceRealtimeEventKind;
  namespace: string;
  deviceId: string;
  productId?: string;
  occurredAt: string;
  source?: string;
  summary: string;
  eventName?: string;
  eventType?: "info" | "alert" | "error";
  payload?: unknown;
  metadata?: Record<string, unknown>;
  reportedState?: Record<string, unknown>;
  deviceStatus?: "online" | "offline" | "error";
  lastSeenAt?: string;
}
