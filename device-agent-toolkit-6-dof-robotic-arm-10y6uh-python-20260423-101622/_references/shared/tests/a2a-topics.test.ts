import { describe, expect, test } from "bun:test";
import {
  buildA2AAllDiscoveryWildcard,
  buildA2AClientId,
  buildA2ADiscoveryTopic,
  buildA2AEventTopic,
  buildA2AOrgDiscoveryWildcard,
  buildA2AReplyTopic,
  buildA2ARequestTopic,
  isValidA2AId,
  parseA2ADiscoveryTopic,
} from "../src/a2a-topics";

describe("a2a-topics", () => {
  const orgId = "org-001";
  const unitId = "unit-001";
  const agentId = "agent-001";

  describe("isValidA2AId", () => {
    test("accepts alphanumeric with dots, hyphens, underscores", () => {
      expect(isValidA2AId("abc-123")).toBe(true);
      expect(isValidA2AId("my.agent_v2")).toBe(true);
      expect(isValidA2AId("A")).toBe(true);
    });

    test("rejects empty string", () => {
      expect(isValidA2AId("")).toBe(false);
    });

    test("rejects strings with spaces", () => {
      expect(isValidA2AId("my agent")).toBe(false);
    });

    test("rejects strings with slashes", () => {
      expect(isValidA2AId("a/b")).toBe(false);
    });

    test("rejects strings with special characters", () => {
      expect(isValidA2AId("a@b")).toBe(false);
      expect(isValidA2AId("a#b")).toBe(false);
    });
  });

  describe("discovery topics", () => {
    test("buildA2ADiscoveryTopic", () => {
      expect(buildA2ADiscoveryTopic(orgId, unitId, agentId)).toBe(
        "$a2a/v1/discovery/org-001/unit-001/agent-001",
      );
    });

    test("buildA2AOrgDiscoveryWildcard", () => {
      expect(buildA2AOrgDiscoveryWildcard(orgId)).toBe("$a2a/v1/discovery/org-001/+/+");
    });

    test("buildA2AAllDiscoveryWildcard", () => {
      expect(buildA2AAllDiscoveryWildcard()).toBe("$a2a/v1/discovery/+/+/+");
    });
  });

  describe("interaction topics", () => {
    test("buildA2ARequestTopic", () => {
      expect(buildA2ARequestTopic(orgId, unitId, agentId)).toBe(
        "$a2a/v1/request/org-001/unit-001/agent-001",
      );
    });

    test("buildA2AReplyTopic", () => {
      expect(buildA2AReplyTopic(orgId, unitId, agentId, "req-123")).toBe(
        "$a2a/v1/reply/org-001/unit-001/agent-001/req-123",
      );
    });

    test("buildA2AEventTopic", () => {
      expect(buildA2AEventTopic(orgId, unitId, agentId)).toBe(
        "$a2a/v1/event/org-001/unit-001/agent-001",
      );
    });
  });

  describe("buildA2AClientId", () => {
    test("returns slash-separated id", () => {
      expect(buildA2AClientId(orgId, unitId, agentId)).toBe("org-001/unit-001/agent-001");
    });
  });

  describe("parseA2ADiscoveryTopic", () => {
    test("parses valid discovery topic", () => {
      const result = parseA2ADiscoveryTopic("$a2a/v1/discovery/org-001/unit-001/agent-001");
      expect(result).toEqual({ orgId: "org-001", unitId: "unit-001", agentId: "agent-001" });
    });

    test("returns null for wrong prefix", () => {
      expect(parseA2ADiscoveryTopic("mqtt/v1/discovery/a/b/c")).toBeNull();
    });

    test("returns null for wrong version", () => {
      expect(parseA2ADiscoveryTopic("$a2a/v2/discovery/a/b/c")).toBeNull();
    });

    test("returns null for wrong channel", () => {
      expect(parseA2ADiscoveryTopic("$a2a/v1/request/a/b/c")).toBeNull();
    });

    test("returns null for wrong part count", () => {
      expect(parseA2ADiscoveryTopic("$a2a/v1/discovery/a/b")).toBeNull();
      expect(parseA2ADiscoveryTopic("$a2a/v1/discovery/a/b/c/d")).toBeNull();
    });
  });
});
