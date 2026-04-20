import type {
  DeviceCommandMessage,
  DeviceConnectionStatus,
  DeviceResponseMessage,
  MqttTopicTemplates,
} from "@device-agent/shared";
import type { IClientOptions } from "mqtt";

export type MaybePromise<T> = T | Promise<T>;

export interface DeviceMessageOptions {
  metadata?: Record<string, unknown>;
  ts?: number;
}

export interface DeviceClientOptions {
  brokerUrl: string;
  namespace?: string;
  deviceId: string;
  topicTemplates?: Partial<MqttTopicTemplates>;
  username?: string;
  password?: string;
  productId?: string;
  source?: string;
  clientId?: string;
  heartbeatIntervalMs?: number;
  mqttDebug?: boolean;
  defaultMetadata?: Record<string, unknown>;
  metadataProvider?: DeviceMetadataProvider;
  mqttOptions?: Omit<IClientOptions, "clientId" | "username" | "password">;
}

export interface DeviceResponseInit extends DeviceMessageOptions {
  code?: number;
  msg?: string;
  data?: unknown;
}

export interface DeviceStatusOptions extends DeviceMessageOptions {
  state?: Record<string, unknown>;
}

export type DeviceStateProvider = () => Record<string, unknown> | undefined;
export type DeviceMetadataProvider = () => Record<string, unknown> | undefined;

export type DeviceCommandHandler = (
  command: DeviceCommandMessage,
) => MaybePromise<undefined | DeviceResponseInit | DeviceResponseMessage>;

export interface DeviceConnectionListeners {
  onConnect?: () => void;
  onDisconnect?: (reason?: unknown) => void;
  onError?: (error: Error) => void;
}

export interface BaseDeviceOptions<State extends Record<string, unknown>>
  extends DeviceClientOptions,
    DeviceConnectionListeners {
  initialState: State;
}

export interface DeviceTopics {
  base: string;
  commands: string;
  telemetry: string;
  events: string;
  responses: string;
}

export type { DeviceCommandMessage, DeviceConnectionStatus, DeviceResponseMessage };

// ---------------------------------------------------------------------------
// Voice client types
// ---------------------------------------------------------------------------

export type VoiceClientState =
  | "disconnected"
  | "connecting"
  | "connected"
  | "listening"
  | "processing"
  | "playing";

export interface VoiceClientOptions {
  /** WebSocket URL, e.g. "ws://127.0.0.1:3001/ws/voice" */
  wsUrl: string;
  /** Deprecated legacy scope id (ignored by protocol) */
  namespace?: string;
  /** Device ID */
  deviceId?: string;
  /** Product ID */
  productId?: string;
  /** Preferred TTS voice ID (provider-specific) */
  voiceType?: string;
  /** Preferred ASR/TTS provider */
  provider?: "volcengine" | "aliyun" | "aws" | "elevenlabs";
  /** Device schema context for LLM */
  schemaContext?: import("@device-agent/shared").VoiceSchemaContext;
  /** Additional metadata */
  metadata?: Record<string, unknown>;
  /** Audio input sample rate (default: 16000) */
  sampleRate?: number;
  /** Audio input channels (default: 1) */
  channels?: number;
  /** Frame duration in ms (default: 200) */
  frameDuration?: number;
}

export interface VoiceClientEvents {
  [key: string]: (...args: any[]) => void;
  /** WebSocket connected and hello exchanged */
  connected: (sessionId: string) => void;
  /** WebSocket disconnected */
  disconnected: (reason?: string) => void;
  /** State machine transition */
  stateChange: (state: VoiceClientState) => void;
  /** Real-time ASR text (partial or final) */
  asr: (text: string, definite: boolean, taskId?: string) => void;
  /** Agent reply text (streaming or final) */
  agentReply: (text: string, streaming: boolean, taskId?: string) => void;
  /** TTS audio data (PCM Int16LE) */
  ttsAudio: (audio: Int16Array, taskId?: string) => void;
  /** TTS playback finished for a task */
  ttsComplete: (taskId?: string) => void;
  /** Error occurred */
  error: (error: Error) => void;
}
