// A2A Agent Card types aligned with emqx_a2a_registry JSON schema.
// See: ~/dev/emqx/apps/emqx_a2a_registry/priv/agent_card_schema.json

export interface AgentCardProvider {
  organization: string;
  url: string;
}

export interface AgentCardCapabilities {
  streaming?: boolean;
  pushNotifications?: boolean;
  extendedAgentCard?: boolean;
}

export interface AgentSkill {
  id: string;
  name: string;
  description: string;
  tags: string[];
  examples?: string[];
  inputModes?: string[];
  outputModes?: string[];
}

export interface AgentCardSupportedInterface {
  url: string;
  protocolBinding: string;
  protocolVersion: string;
  tenant?: string;
}

export interface AgentCard {
  name: string;
  description: string;
  version: string;
  supportedInterfaces: AgentCardSupportedInterface[];
  capabilities: AgentCardCapabilities;
  defaultInputModes: string[];
  defaultOutputModes: string[];
  skills: AgentSkill[];
  provider?: AgentCardProvider;
  documentationUrl?: string;
  iconUrl?: string;
}

export type A2AAgentStatus = "online" | "offline";

export interface DiscoveredAgentCard {
  orgId: string;
  unitId: string;
  agentId: string;
  status: A2AAgentStatus;
  card: AgentCard;
}

export interface A2AIdentity {
  orgId: string;
  unitId: string;
  agentId: string;
}

export interface A2AConfig {
  enabled: boolean;
  orgId: string;
  unitId: string;
  agentId: string;
  agentUrl: string;
}
