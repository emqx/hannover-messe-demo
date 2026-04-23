/**
 * Voice Chat Example — Device SDK
 *
 * Interactive push-to-talk voice conversation with the AI agent.
 * Uses `sox` (rec/play) for real microphone capture and speaker playback.
 *
 * Requirements:
 *   - agent-gateway running with voice channel enabled
 *   - sox installed: `brew install sox` (macOS) / `apt install sox` (Linux)
 *   - Node.js >= 21 or Bun (for global WebSocket)
 *
 * Usage:
 *   bun run examples/voice-chat.ts
 *   # or
 *   node --experimental-websocket examples/voice-chat.ts
 *
 * Controls:
 *   [Enter]  Start / stop recording
 *   [q]      Quit
 *
 * Known limitation:
 *   TTS audio is buffered in memory and played after the server finishes
 *   synthesis (ttsComplete), rather than streamed in real-time. This is
 *   because Bun's child_process stdin silently drops data when multiple
 *   small writes are issued in quick succession (backpressure not handled
 *   correctly). A single stdin.end(fullBuffer) call works reliably.
 *   If you need true real-time streaming playback, consider using a native
 *   audio library (e.g. portaudio bindings) instead of piping to sox.
 */

import { type ChildProcess, spawn } from "node:child_process";
import { VoiceClient } from "../src";

// ---------------------------------------------------------------------------
// Configuration — adjust to match your setup
// ---------------------------------------------------------------------------

const WS_URL = process.env.VOICE_WS_URL ?? "ws://127.0.0.1:3001/ws/voice";
const NAMESPACE = process.env.NAMESPACE ?? "namespace-001";
const DEVICE_ID = process.env.DEVICE_ID ?? "sensor-001";
const PRODUCT_ID = process.env.PRODUCT_ID ?? "sensor-v1";

/** TTS playback sample rate — change to 24000 if your provider outputs 24 kHz */
const TTS_SAMPLE_RATE = Number(process.env.TTS_SAMPLE_RATE ?? "16000");

// ---------------------------------------------------------------------------
// Microphone (rec) and Speaker (play) via sox
// ---------------------------------------------------------------------------

function startRecording(): ChildProcess {
  // rec outputs raw PCM Int16LE, 16 kHz, mono to stdout
  const proc = spawn(
    "rec",
    ["-r", "16000", "-b", "16", "-c", "1", "-e", "signed-integer", "-t", "raw", "-q", "-"],
    {
      stdio: ["ignore", "pipe", "ignore"],
    },
  );
  return proc;
}

function createPlayer(sampleRate: number): ChildProcess {
  // play reads raw PCM Int16LE from stdin
  const proc = spawn(
    "play",
    [
      "-r",
      String(sampleRate),
      "-b",
      "16",
      "-c",
      "1",
      "-e",
      "signed-integer",
      "-t",
      "raw",
      "-q",
      "-",
    ],
    { stdio: ["pipe", "ignore", "ignore"] },
  );
  return proc;
}

// ---------------------------------------------------------------------------
// Voice client setup
// ---------------------------------------------------------------------------

const voice = new VoiceClient({
  wsUrl: WS_URL,
  namespace: NAMESPACE,
  deviceId: DEVICE_ID,
  productId: PRODUCT_ID,
  schemaContext: {
    productId: PRODUCT_ID,
    deviceId: DEVICE_ID,
    deviceName: "Example Device",
    commands: {},
    telemetry: {},
    events: {},
  },
});

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------

let recProc: ChildProcess | null = null;
let isRecording = false;
const ttsChunks: Buffer[] = [];

// ---------------------------------------------------------------------------
// Event handlers
// ---------------------------------------------------------------------------

voice.on("connected", (sessionId) => {
  console.log(`Connected (session: ${sessionId})`);
  promptUser();
});

voice.on("asr", (text, definite) => {
  // Clear line and overwrite with latest ASR text; only newline on final result
  process.stdout.write(`\r\x1b[K  ASR ${definite ? "✓" : "…"} ${text}`);
  if (definite) process.stdout.write("\n");
});

voice.on("agentReply", (text, streaming) => {
  if (!streaming) {
    console.log(`  Agent: ${text}`);
  }
});

voice.on("ttsAudio", (pcmSamples) => {
  // Buffer audio chunks — we'll play them all at once after ttsComplete
  ttsChunks.push(Buffer.from(pcmSamples.buffer, pcmSamples.byteOffset, pcmSamples.byteLength));
});

voice.on("ttsComplete", () => {
  const audio = Buffer.concat(ttsChunks);
  ttsChunks.length = 0;

  if (audio.length === 0) {
    promptUser();
    return;
  }

  // Spawn play, write all audio at once, then wait for it to finish
  const player = createPlayer(TTS_SAMPLE_RATE);
  player.on("error", () => {
    console.error("Error: `play` command not found. Install sox: brew install sox");
    promptUser();
  });
  player.on("close", () => {
    console.log("  (playback done)");
    promptUser();
  });
  player.stdin?.end(audio);
});

voice.on("error", (err) => {
  console.error(`  Error: ${err.message}`);
});

voice.on("disconnected", (reason) => {
  console.log(`Disconnected: ${reason}`);
  cleanup();
  process.exit(0);
});

// ---------------------------------------------------------------------------
// Push-to-talk keyboard control
// ---------------------------------------------------------------------------

function promptUser() {
  process.stdout.write("\n[Enter] to speak, [q] to quit > ");
}

function setupKeyboard() {
  if (process.stdin.isTTY) {
    process.stdin.setRawMode(true);
  }
  process.stdin.resume();
  process.stdin.setEncoding("utf8");

  process.stdin.on("data", (key: string) => {
    // q or Ctrl-C to quit
    if (key === "q" || key === "\u0003") {
      console.log("\nGoodbye!");
      cleanup();
      return;
    }

    // Enter toggles recording
    if (key === "\r" || key === "\n") {
      if (isRecording) {
        stopRecording();
      } else {
        startRecordingRound();
      }
    }
  });
}

function startRecordingRound() {
  isRecording = true;
  console.log("\n  🎤 Recording... (press Enter to stop)");

  voice.startListening("manual");

  recProc = startRecording();
  recProc.on("error", () => {
    console.error("Error: `rec` command not found. Install sox: brew install sox");
    isRecording = false;
  });

  recProc.stdout?.on("data", (chunk: Buffer) => {
    try {
      voice.sendAudio(new Uint8Array(chunk));
    } catch {
      // ignore send errors during teardown
    }
  });
}

function stopRecording() {
  isRecording = false;
  console.log("  ⏹  Stopped recording, processing...");

  // Kill rec process
  recProc?.kill("SIGTERM");
  recProc = null;

  // Tell server to finalize ASR and invoke agent
  voice.stopListening();
}

// ---------------------------------------------------------------------------
// Lifecycle
// ---------------------------------------------------------------------------

function cleanup() {
  recProc?.kill("SIGTERM");
  voice.disconnect().catch(() => {});
  setTimeout(() => process.exit(0), 500);
}

process.on("SIGINT", cleanup);
process.on("SIGTERM", cleanup);

async function main() {
  console.log("Voice Chat Example");
  console.log("==================");
  console.log(`Server:      ${WS_URL}`);
  console.log(`Namespace:   ${NAMESPACE}`);
  console.log(`Product:     ${PRODUCT_ID}`);
  console.log(`Device:      ${DEVICE_ID}`);
  console.log(`TTS rate:    ${TTS_SAMPLE_RATE} Hz`);
  console.log();
  console.log("Connecting...");

  await voice.connect();
  setupKeyboard();
}

main().catch((err) => {
  console.error("Failed to start:", err.message);
  process.exit(1);
});
