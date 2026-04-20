import type { MqttTopicTemplates } from "./mqtt-topics";
import type { SpeechProvider } from "./voice-contract";

export interface RuntimeConfigVoiceProvider {
  provider: SpeechProvider;
  voices: string[];
  isEligible: boolean;
}

export interface RuntimePublicConfig {
  tenant: {
    defaultNamespace: string;
  };
  mqtt: {
    wsUrl: string;
    username?: string;
    password?: string;
    topics: MqttTopicTemplates;
  };
  voice: {
    wsUrl: string;
    asrSampleRate: number;
    providers: RuntimeConfigVoiceProvider[];
  };
  vision: {
    analysisEnabled: boolean;
  };
}

export interface RuntimeConfigResponse {
  tenant: RuntimePublicConfig["tenant"];
  mqtt: RuntimePublicConfig["mqtt"];
  voice: RuntimePublicConfig["voice"];
  vision: RuntimePublicConfig["vision"];
}
