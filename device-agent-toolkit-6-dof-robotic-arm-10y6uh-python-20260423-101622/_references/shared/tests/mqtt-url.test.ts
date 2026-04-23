import { describe, expect, test } from "bun:test";
import { normalizeBrokerUrl } from "../src/mqtt-url";

describe("normalizeBrokerUrl", () => {
  test("replaces localhost with 127.0.0.1", () => {
    const result = normalizeBrokerUrl("mqtt://localhost:1883");
    expect(result).toContain("127.0.0.1");
    expect(result).not.toContain("localhost");
  });

  test("preserves non-localhost hostnames", () => {
    const result = normalizeBrokerUrl("mqtt://broker.example.com:1883");
    expect(result).toContain("broker.example.com");
  });

  test("preserves 127.0.0.1 as-is", () => {
    const result = normalizeBrokerUrl("mqtt://127.0.0.1:1883");
    expect(result).toContain("127.0.0.1:1883");
  });

  test("handles ws protocol", () => {
    const result = normalizeBrokerUrl("ws://localhost:8083");
    expect(result).toContain("127.0.0.1");
    expect(result).toMatch(/^ws:\/\//);
  });

  test("handles wss protocol with path", () => {
    const result = normalizeBrokerUrl("wss://localhost:8084/mqtt");
    expect(result).toContain("127.0.0.1");
    expect(result).toContain("/mqtt");
  });

  test("returns invalid string unchanged", () => {
    const invalid = "not-a-url";
    expect(normalizeBrokerUrl(invalid)).toBe(invalid);
  });

  test("returns empty string unchanged", () => {
    expect(normalizeBrokerUrl("")).toBe("");
  });
});
