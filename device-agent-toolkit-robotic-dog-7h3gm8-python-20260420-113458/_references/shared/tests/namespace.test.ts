import { describe, expect, test } from "bun:test";
import {
  inferNamespaceFromUsername,
  normalizeNamespace,
  normalizeOptionalValue,
  resolveNamespaceFromOptions,
} from "../src/namespace";

describe("normalizeOptionalValue", () => {
  test("trims non-empty values", () => {
    expect(normalizeOptionalValue("  tenant-a  ")).toBe("tenant-a");
  });

  test("returns undefined for empty strings", () => {
    expect(normalizeOptionalValue("   ")).toBeUndefined();
  });
});

describe("normalizeNamespace", () => {
  test("trims surrounding slashes", () => {
    expect(normalizeNamespace(" /tenant-a/ ")).toBe("tenant-a");
  });

  test("returns undefined when only slashes are provided", () => {
    expect(normalizeNamespace("///")).toBeUndefined();
  });
});

describe("inferNamespaceFromUsername", () => {
  test("infers namespace from mqtt username suffix", () => {
    expect(inferNamespaceFromUsername("tenant-a-mqtt")).toBe("tenant-a");
  });

  test("returns undefined for non-mqtt usernames", () => {
    expect(inferNamespaceFromUsername("tenant-a-user")).toBeUndefined();
  });
});

describe("resolveNamespaceFromOptions", () => {
  test("prefers explicit non-default namespace", () => {
    expect(
      resolveNamespaceFromOptions({
        namespace: "tenant-explicit",
        username: "tenant-from-user-mqtt",
      }),
    ).toBe("tenant-explicit");
  });

  test("infers namespace from username when explicit is default", () => {
    expect(
      resolveNamespaceFromOptions({
        namespace: "default",
        username: "tenant-a-mqtt",
      }),
    ).toBe("tenant-a");
  });

  test("falls back to default namespace", () => {
    expect(resolveNamespaceFromOptions({})).toBe("default");
  });
});
