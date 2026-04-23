# @device-agent/device-sdk

Device-side SDK for Device Agent.

## Features

- Connect to MQTT broker
- Receive commands on `.../commands`
- Send telemetry on `.../telemetry` and modeled device events on `.../event`
- Send command responses on `.../responses`
- Extend `BaseDevice` for simulated or real devices
- Default MQTT `clientId` starts with `<namespace>/...` for tenant-scoped brokers

## Quick Example

```ts
import { BaseDevice } from "@device-agent/device-sdk";

class LightDevice extends BaseDevice<{ power: boolean }> {
  protected override async handleCommand(command) {
    if (command.cmd !== "power") return { code: 1, msg: "unknown command" };
    const on = Boolean(command.params?.on);
    this.patchState({ power: on });
    await this.publishStateSnapshot();
    return { msg: on ? "power ON" : "power OFF" };
  }
}
```

## Event Reporting

Use `sendEvent(eventName, payload)` when the product model defines structured `events`.

```ts
await this.sendEvent("memory_pressure_high", {
  pressure_percent: 91,
  free_percent: 6.4,
});
```

Event messages publish to the device events topic (`v1/{productId}/{deviceId}/event`), with payloads shaped like:

```json
{
  "type": "event",
  "data": {
    "event": "memory_pressure_high",
    "pressure_percent": 91,
    "free_percent": 6.4
  }
}
```

The gateway validates the event name and fields against the bound product model. Valid events are stored as `device_event` records and do not merge into reported shadow state.

## Voice Chat

Use `VoiceClient` to start a voice conversation with the AI agent over WebSocket. The client implements the xiaozhi-esp32 binary protocol v3 and handles the full lifecycle: hello handshake, audio streaming, ASR, agent reply, and TTS playback.

```ts
import { VoiceClient } from "@device-agent/device-sdk";

const voice = new VoiceClient({
  wsUrl: "ws://127.0.0.1:3001/ws/voice",
  namespace: "namespace-001",
  deviceId: "sensor-001",
  productId: "sensor-v1",
  schemaContext: {
    productId: "sensor-v1",
    deviceId: "sensor-001",
    deviceName: "Living Room Sensor",
    commands: {
      setMode: {
        description: "Set operating mode",
        parameters: { mode: { type: "string", enum: ["auto", "manual"] } },
      },
    },
    telemetry: { temperature: { type: "float" } },
    events: {},
  },
});

// Listen for events
voice.on("asr", (text, definite) => console.log(`ASR: ${text} (${definite ? "final" : "partial"})`));
voice.on("agentReply", (text, streaming) => console.log(`Agent: ${text}`));
voice.on("ttsAudio", (pcm) => { /* Int16Array PCM samples — play or save */ });
voice.on("ttsComplete", () => console.log("TTS done"));

// Connect and start a conversation round
await voice.connect();
const taskId = voice.startListening("manual");

// Stream PCM audio (16 kHz, mono, Int16LE)
voice.sendAudio(pcmChunk);

// Stop listening — triggers ASR finalization + agent processing
voice.stopListening();

// Barge-in: abort current reply and start new round
voice.abort(true);

// Disconnect
await voice.disconnect();
```

### Audio Format

| Direction | Format | Sample Rate | Channels | Encoding |
|-----------|--------|-------------|----------|----------|
| Input (mic → server) | PCM | 16 kHz | Mono | Int16LE |
| Output (TTS → client) | PCM | 24 kHz* | Mono | Int16LE |

\* TTS sample rate depends on provider configuration.

See `examples/voice-chat.ts` for a complete runnable example.
