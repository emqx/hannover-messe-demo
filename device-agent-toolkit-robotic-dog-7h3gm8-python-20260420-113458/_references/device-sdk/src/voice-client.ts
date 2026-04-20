import type {
  AgentReplyMessage,
  AsrTextMessage,
  ClientHelloMessage,
  ServerHelloMessage,
  ServerMessage,
  TtsCompleteMessage,
} from "@device-agent/shared";
import type { VoiceClientEvents, VoiceClientOptions, VoiceClientState } from "./types";

// ---------------------------------------------------------------------------
// Binary Protocol v3 helpers (matches agent-gateway ws-voice/protocol.ts)
// ---------------------------------------------------------------------------

const HEADER_SIZE = 4;
const TYPE_AUDIO = 0;
const TYPE_JSON = 1;

function buildBinaryFrame(type: number, payload: Uint8Array): ArrayBuffer {
  const buffer = new ArrayBuffer(HEADER_SIZE + payload.length);
  const view = new DataView(buffer);
  const arr = new Uint8Array(buffer);
  view.setUint8(0, type);
  view.setUint8(1, 0); // reserved
  view.setUint16(2, payload.length, false); // big-endian
  arr.set(payload, HEADER_SIZE);
  return buffer;
}

function parseBinaryFrame(data: ArrayBuffer): { type: number; payload: Uint8Array } {
  if (data.byteLength < HEADER_SIZE) {
    throw new Error(`Binary frame too short: ${data.byteLength} bytes`);
  }
  const view = new DataView(data);
  const type = view.getUint8(0);
  const payloadSize = view.getUint16(2, false);
  if (data.byteLength !== HEADER_SIZE + payloadSize) {
    throw new Error(
      `Binary frame size mismatch: expected ${HEADER_SIZE + payloadSize}, got ${data.byteLength}`,
    );
  }
  return { type, payload: new Uint8Array(data, HEADER_SIZE, payloadSize) };
}

// ---------------------------------------------------------------------------
// Tiny typed event emitter
// ---------------------------------------------------------------------------

type Listener = (...args: any[]) => void;

class Emitter<Events extends Record<string, Listener>> {
  private listeners = new Map<string, Set<Listener>>();

  on<K extends keyof Events & string>(event: K, fn: Events[K]): this {
    let set = this.listeners.get(event);
    if (!set) {
      set = new Set();
      this.listeners.set(event, set);
    }
    set.add(fn as Listener);
    return this;
  }

  off<K extends keyof Events & string>(event: K, fn: Events[K]): this {
    this.listeners.get(event)?.delete(fn as Listener);
    return this;
  }

  protected emit<K extends keyof Events & string>(event: K, ...args: Parameters<Events[K]>): void {
    const set = this.listeners.get(event);
    if (!set) return;
    for (const fn of set) {
      try {
        fn(...args);
      } catch {
        // swallow listener errors
      }
    }
  }

  removeAllListeners(): void {
    this.listeners.clear();
  }
}

// ---------------------------------------------------------------------------
// VoiceClient
// ---------------------------------------------------------------------------

/**
 * WebSocket voice client for the Device SDK.
 *
 * Connects to the agent-gateway voice endpoint using the xiaozhi-esp32
 * binary protocol v3 and exposes an event-driven API for sending/receiving
 * audio and interacting with the AI agent via voice.
 *
 * Requires the global `WebSocket` API (Node.js >= 21, Bun, Deno).
 */
export class VoiceClient extends Emitter<VoiceClientEvents> {
  private ws: WebSocket | null = null;
  private sessionId: string | null = null;
  private currentTaskId: string | null = null;
  private _state: VoiceClientState = "disconnected";

  readonly options: VoiceClientOptions;

  constructor(options: VoiceClientOptions) {
    super();
    this.options = options;
  }

  /** Current connection/session state. */
  get state(): VoiceClientState {
    return this._state;
  }

  /** Session ID assigned by the server after hello handshake. */
  get currentSessionId(): string | null {
    return this.sessionId;
  }

  // -----------------------------------------------------------------------
  // Lifecycle
  // -----------------------------------------------------------------------

  /**
   * Open WebSocket, perform hello handshake.
   * Resolves with the server-assigned `session_id`.
   */
  async connect(): Promise<string> {
    if (this.ws) {
      throw new Error("Already connected — call disconnect() first");
    }

    this.setState("connecting");

    return new Promise<string>((resolve, reject) => {
      const ws = new WebSocket(this.options.wsUrl);
      ws.binaryType = "arraybuffer";

      let helloSettled = false;

      ws.onopen = () => {
        // Send client hello
        const hello = this.buildHelloMessage();
        ws.send(JSON.stringify(hello));
      };

      ws.onmessage = (event: MessageEvent) => {
        // Handle server hello first
        if (!helloSettled && typeof event.data === "string") {
          try {
            const msg = JSON.parse(event.data) as ServerHelloMessage;
            if (msg.type === "hello" && msg.session_id) {
              helloSettled = true;
              this.sessionId = msg.session_id;
              this.setState("connected");
              this.emit("connected", msg.session_id);
              resolve(msg.session_id);
              return;
            }
          } catch {
            // fall through to normal handling
          }
        }

        this.handleMessage(event);
      };

      ws.onerror = () => {
        const err = new Error("WebSocket error");
        this.emit("error", err);
        if (!helloSettled) {
          helloSettled = true;
          reject(err);
        }
      };

      ws.onclose = (ev: CloseEvent) => {
        this.cleanup();
        const reason = ev.reason || `code ${ev.code}`;
        this.emit("disconnected", reason);
        if (!helloSettled) {
          helloSettled = true;
          reject(new Error(`WebSocket closed before hello: ${reason}`));
        }
      };

      this.ws = ws;
    });
  }

  /** Send goodbye and close the WebSocket. */
  async disconnect(): Promise<void> {
    const ws = this.ws;
    if (!ws) return;

    if (this.sessionId && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "goodbye", session_id: this.sessionId }));
    }

    ws.close(1000, "client disconnect");
    this.cleanup();
  }

  // -----------------------------------------------------------------------
  // Conversation round
  // -----------------------------------------------------------------------

  /**
   * Start a listening round. Returns the `taskId` for this round.
   *
   * @param mode - `"auto"` (server detects speech end) or `"manual"` (client calls `stopListening`).
   */
  startListening(mode: "auto" | "manual" = "manual"): string {
    this.requireConnected();
    const taskId = randomId();
    this.currentTaskId = taskId;
    this.setState("listening");
    this.sendJson({ type: "listen", mode, taskId });
    return taskId;
  }

  /**
   * Send a chunk of PCM audio to the server.
   *
   * @param pcm - Int16 PCM samples (16 kHz mono by default).
   *              Accepts `Int16Array`, `Buffer`, or `Uint8Array` of Int16LE bytes.
   */
  sendAudio(pcm: Int16Array | Uint8Array | Buffer): void {
    this.requireConnected();
    const bytes =
      pcm instanceof Int16Array ? new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength) : pcm;
    const frame = buildBinaryFrame(
      TYPE_AUDIO,
      bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes),
    );
    this.ws!.send(frame);
  }

  /**
   * Stop listening and let the server finalize ASR + start agent processing.
   */
  stopListening(): void {
    this.requireConnected();
    this.setState("processing");
    this.sendJson({ type: "stop", taskId: this.currentTaskId ?? undefined });
  }

  /**
   * Abort the current agent reply / TTS playback and optionally
   * start a new listening round (barge-in).
   *
   * @returns The new `taskId` if `startNewRound` is true, otherwise `undefined`.
   */
  abort(startNewRound = false): string | undefined {
    this.requireConnected();
    this.sendJson({ type: "abort", taskId: this.currentTaskId ?? undefined });

    if (startNewRound) {
      return this.startListening();
    }

    this.currentTaskId = null;
    this.setState("connected");
    return undefined;
  }

  // -----------------------------------------------------------------------
  // Internals
  // -----------------------------------------------------------------------

  private buildHelloMessage(): ClientHelloMessage {
    const o = this.options;
    return {
      type: "hello",
      version: 3,
      audio_params: {
        format: "pcm",
        sample_rate: o.sampleRate ?? 16000,
        channels: o.channels ?? 1,
      },
      ...(o.voiceType ? { voice_type: o.voiceType } : {}),
      ...(o.provider ? { provider: o.provider } : {}),
      ...(o.deviceId ? { deviceId: o.deviceId } : {}),
      ...(o.productId ? { productId: o.productId } : {}),
      ...(o.schemaContext ? { schemaContext: o.schemaContext } : {}),
      ...(o.metadata ? { metadata: o.metadata } : {}),
    };
  }

  private handleMessage(event: MessageEvent): void {
    if (typeof event.data === "string") {
      this.handleJsonMessage(event.data);
    } else if (event.data instanceof ArrayBuffer) {
      this.handleBinaryMessage(event.data);
    }
  }

  private handleJsonMessage(raw: string): void {
    let msg: ServerMessage;
    try {
      msg = JSON.parse(raw);
    } catch {
      return;
    }

    switch (msg.type) {
      case "asr": {
        const asr = msg as AsrTextMessage;
        this.emit("asr", asr.text, asr.definite, asr.taskId);
        break;
      }
      case "agent_reply": {
        const reply = msg as AgentReplyMessage;
        this.emit("agentReply", reply.text, !!reply.streaming, reply.taskId);
        if (!reply.streaming) {
          this.setState("playing");
        }
        break;
      }
      case "tts_complete": {
        const complete = msg as TtsCompleteMessage;
        this.emit("ttsComplete", complete.taskId);
        this.setState("connected");
        break;
      }
      default:
        break;
    }
  }

  private handleBinaryMessage(data: ArrayBuffer): void {
    try {
      const frame = parseBinaryFrame(data);
      if (frame.type === TYPE_AUDIO) {
        // Copy payload so consumers are not affected if the WebSocket reuses the ArrayBuffer
        const copy = new Int16Array(frame.payload.byteLength / 2);
        copy.set(new Int16Array(frame.payload.buffer, frame.payload.byteOffset, copy.length));
        this.emit("ttsAudio", copy, this.currentTaskId ?? undefined);
      } else if (frame.type === TYPE_JSON) {
        const text = new TextDecoder().decode(frame.payload);
        this.handleJsonMessage(text);
      }
    } catch (err) {
      this.emit("error", err instanceof Error ? err : new Error(String(err)));
    }
  }

  private sendJson(msg: Record<string, unknown>): void {
    this.ws!.send(JSON.stringify(msg));
  }

  private setState(next: VoiceClientState): void {
    if (next === this._state) return;
    this._state = next;
    this.emit("stateChange", next);
  }

  private requireConnected(): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      throw new Error("VoiceClient is not connected");
    }
  }

  private cleanup(): void {
    this.ws = null;
    this.sessionId = null;
    this.currentTaskId = null;
    this._state = "disconnected";
  }
}

function randomId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}
