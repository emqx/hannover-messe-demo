import { describe, expect, test } from "bun:test";
import {
  type AgentStatusLike,
  formatAgentStatus,
  formatToolEnd,
  formatToolStart,
} from "../src/tool-summary";

describe("formatToolStart", () => {
  test("read_file returns short path", () => {
    expect(formatToolStart("read_file", { path: "/a/b/c/d.ts" })).toBe("\u2026/c/d.ts");
  });

  test("read_file returns full short path", () => {
    expect(formatToolStart("read_file", { path: "a/b" })).toBe("a/b");
  });

  test("write_file returns short path", () => {
    expect(formatToolStart("write_file", { path: "/x/y/z.json" })).toBe("\u2026/y/z.json");
  });

  test("list_directory returns short path", () => {
    expect(formatToolStart("list_directory", { path: "/a/b/c" })).toBe("\u2026/b/c");
  });

  test("execute_command returns truncated command", () => {
    expect(formatToolStart("execute_command", { command: "echo hello" })).toBe("echo hello");
  });

  test("execute_command truncates long command", () => {
    const longCmd = "x".repeat(100);
    const result = formatToolStart("execute_command", { command: longCmd });
    expect(result.length).toBeLessThanOrEqual(61); // 60 + ellipsis
  });

  test("use_skill returns skill name", () => {
    expect(formatToolStart("use_skill", { name: "mqtt-debug" })).toBe("mqtt-debug");
  });

  test("send_command returns device and command info", () => {
    const result = formatToolStart("send_command", {
      deviceId: "sensor-001",
      command: "turnOn",
    });
    expect(result).toContain("sensor-001");
    expect(result).toContain("turnOn");
  });

  test("unknown tool picks first short string arg", () => {
    expect(formatToolStart("custom_tool", { query: "SELECT *" })).toBe("SELECT *");
  });

  test("null args returns empty string", () => {
    expect(formatToolStart("custom_tool", null)).toBe("");
  });
});

describe("formatToolEnd", () => {
  test("returns truncated error when provided", () => {
    expect(formatToolEnd("any_tool", {}, "Something went wrong")).toBe("Something went wrong");
  });

  test("returns done for empty result", () => {
    expect(formatToolEnd("any_tool", {})).toBe("done");
  });

  test("read_file with details returns path and size", () => {
    const result = formatToolEnd("read_file", {
      details: { path: "/a/b/c.ts", size: 1234 },
    });
    expect(result).toContain("c.ts");
    expect(result).toContain("1234");
  });

  test("execute_command with details returns command and exit code", () => {
    const result = formatToolEnd("execute_command", {
      details: { command: "echo hi", exitCode: 0 },
    });
    expect(result).toContain("echo hi");
    expect(result).toContain("0");
  });

  test("unknown tool with details falls through to done", () => {
    expect(formatToolEnd("unknown", { details: { foo: "bar" } })).toBe("done");
  });
});

describe("formatAgentStatus", () => {
  test("tool_start with toolSummary", () => {
    const status: AgentStatusLike = {
      type: "tool_start",
      toolName: "read_file",
      toolSummary: "reading config",
    };
    const result = formatAgentStatus(status);
    expect(result.icon).toBe("\u25B6");
    expect(result.name).toBe("read_file");
    expect(result.detail).toBe("reading config");
  });

  test("tool_start without toolSummary uses toolInput", () => {
    const status: AgentStatusLike = {
      type: "tool_start",
      toolName: "db_query",
      toolInput: "SELECT 1",
    };
    const result = formatAgentStatus(status);
    expect(result.detail).toBe("SELECT 1");
  });

  test("tool_end success", () => {
    const status: AgentStatusLike = {
      type: "tool_end",
      toolName: "write_file",
      toolOutput: "written",
    };
    const result = formatAgentStatus(status);
    expect(result.icon).toBe("\u2713");
    expect(result.detail).toContain("written");
  });

  test("tool_end with error", () => {
    const status: AgentStatusLike = {
      type: "tool_end",
      toolName: "execute_command",
      toolError: "Permission denied",
    };
    const result = formatAgentStatus(status);
    expect(result.icon).toBe("\u2717");
    expect(result.detail).toContain("Permission denied");
  });

  test("error type", () => {
    const status: AgentStatusLike = { type: "error", error: "Network failure" };
    const result = formatAgentStatus(status);
    expect(result.icon).toBe("\u2717");
    expect(result.name).toBe("error");
    expect(result.detail).toContain("Network failure");
  });

  test("text_block type", () => {
    const status: AgentStatusLike = { type: "text_block", text: "Hello world" };
    const result = formatAgentStatus(status);
    expect(result.icon).toBe("");
    expect(result.name).toBe("text");
    expect(result.detail).toContain("Hello world");
  });

  test("unknown type", () => {
    const status: AgentStatusLike = { type: "thinking" };
    const result = formatAgentStatus(status);
    expect(result.name).toBe("thinking");
  });

  test("missing type defaults to status", () => {
    const status: AgentStatusLike = {};
    const result = formatAgentStatus(status);
    expect(result.name).toBe("status");
  });
});
