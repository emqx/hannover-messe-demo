// A2A topic builders aligned with EMQX EIP-0033 topic structure.
// Discovery: $a2a/v1/discovery/{org_id}/{unit_id}/{agent_id}
// Request:   $a2a/v1/request/{org_id}/{unit_id}/{agent_id}
// Reply:     $a2a/v1/reply/{org_id}/{unit_id}/{agent_id}/{suffix}
// Event:     $a2a/v1/event/{org_id}/{unit_id}/{agent_id}

const A2A_PREFIX = "$a2a/v1";

// --- Identifier validation ---

const A2A_ID_PATTERN = /^[A-Za-z0-9._-]+$/;

export function isValidA2AId(id: string): boolean {
  return A2A_ID_PATTERN.test(id);
}

// --- Discovery topics ---

export function buildA2ADiscoveryTopic(orgId: string, unitId: string, agentId: string): string {
  return `${A2A_PREFIX}/discovery/${orgId}/${unitId}/${agentId}`;
}

export function buildA2AOrgDiscoveryWildcard(orgId: string): string {
  return `${A2A_PREFIX}/discovery/${orgId}/+/+`;
}

export function buildA2AAllDiscoveryWildcard(): string {
  return `${A2A_PREFIX}/discovery/+/+/+`;
}

// --- Interaction topics ---

export function buildA2ARequestTopic(orgId: string, unitId: string, agentId: string): string {
  return `${A2A_PREFIX}/request/${orgId}/${unitId}/${agentId}`;
}

export function buildA2AReplyTopic(
  orgId: string,
  unitId: string,
  agentId: string,
  suffix: string,
): string {
  return `${A2A_PREFIX}/reply/${orgId}/${unitId}/${agentId}/${suffix}`;
}

export function buildA2AEventTopic(orgId: string, unitId: string, agentId: string): string {
  return `${A2A_PREFIX}/event/${orgId}/${unitId}/${agentId}`;
}

// --- Client ID ---

export function buildA2AClientId(orgId: string, unitId: string, agentId: string): string {
  return `${orgId}/${unitId}/${agentId}`;
}

// --- Topic parsing ---

export interface ParsedA2ADiscoveryTopic {
  orgId: string;
  unitId: string;
  agentId: string;
}

export function parseA2ADiscoveryTopic(topic: string): ParsedA2ADiscoveryTopic | null {
  const parts = topic.split("/");
  // $a2a / v1 / discovery / {orgId} / {unitId} / {agentId}
  if (parts.length !== 6) return null;
  if (parts[0] !== "$a2a" || parts[1] !== "v1" || parts[2] !== "discovery") return null;
  return { orgId: parts[3], unitId: parts[4], agentId: parts[5] };
}
