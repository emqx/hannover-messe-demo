import { describe, expect, test } from "bun:test";
import {
  applyCommandToState,
  buildInitialState,
  type DeviceSpec,
  isValueCompatibleWithDeviceSpecType,
  normalizeDeviceEventType,
  normalizeTelemetryType,
  validateCommandAgainstSpec,
  validateEventAgainstSpec,
} from "../src/device-spec";

const testSpec: DeviceSpec = {
  name: "Smart Light",
  description: "A smart light bulb",
  commands: {
    turnOn: {
      description: "Turn the light on",
      parameters: {
        brightness: {
          type: "float",
          description: "Brightness level",
          required: true,
        },
        color: {
          type: "string",
          description: "Light color",
          required: false,
        },
      },
    },
    reboot: {
      description: "Reboot the device",
      parameters: {},
    },
  },
  telemetry: {
    brightness: { type: "float", description: "Current brightness" },
    online: { type: "bool", description: "Online status" },
    status: { type: "string", description: "Device status" },
    config: { type: "json", description: "Device config" },
    temperature: {
      type: "float",
      description: "Sensor temperature",
      defaultValue: 22.5,
    },
  },
  events: {
    overheat: {
      description: "Device is overheating",
      eventType: "alert",
      outputData: {
        temp: {
          type: "float",
          description: "Temperature in C",
          required: true,
        },
        zone: {
          type: "string",
          description: "Sensor zone",
          required: false,
        },
      },
    },
  },
};

describe("normalizeTelemetryType", () => {
  test("maps boolean/bool to boolean", () => {
    expect(normalizeTelemetryType("boolean")).toBe("boolean");
    expect(normalizeTelemetryType("bool")).toBe("boolean");
    expect(normalizeTelemetryType("BOOL")).toBe("boolean");
  });

  test("maps number types to number", () => {
    expect(normalizeTelemetryType("number")).toBe("number");
    expect(normalizeTelemetryType("integer")).toBe("number");
    expect(normalizeTelemetryType("int")).toBe("number");
    expect(normalizeTelemetryType("float")).toBe("number");
    expect(normalizeTelemetryType("double")).toBe("number");
  });

  test("maps object types to object", () => {
    expect(normalizeTelemetryType("object")).toBe("object");
    expect(normalizeTelemetryType("json")).toBe("object");
  });

  test("maps unknown to string", () => {
    expect(normalizeTelemetryType("unknown")).toBe("string");
    expect(normalizeTelemetryType("text")).toBe("string");
  });
});

describe("normalizeDeviceEventType", () => {
  test("normalizes alert/warning to alert", () => {
    expect(normalizeDeviceEventType("alert")).toBe("alert");
    expect(normalizeDeviceEventType("warning")).toBe("alert");
  });

  test("normalizes error/fault to error", () => {
    expect(normalizeDeviceEventType("error")).toBe("error");
    expect(normalizeDeviceEventType("fault")).toBe("error");
  });

  test("defaults to info", () => {
    expect(normalizeDeviceEventType("info")).toBe("info");
    expect(normalizeDeviceEventType("other")).toBe("info");
  });
});

describe("buildInitialState", () => {
  test("creates state from telemetry spec", () => {
    const state = buildInitialState(testSpec);
    expect(state.brightness).toBe(0); // number default
    expect(state.online).toBe(false); // boolean + special "online" key
    expect(state.status).toBe("idle"); // string + special "status" key
    expect(state.config).toEqual({}); // object default
    expect(state.temperature).toBe(22.5); // custom defaultValue
  });

  test("handles empty telemetry", () => {
    const emptySpec: DeviceSpec = {
      name: "Empty",
      description: "",
      commands: {},
      telemetry: {},
      events: {},
    };
    expect(buildInitialState(emptySpec)).toEqual({});
  });
});

describe("validateCommandAgainstSpec", () => {
  test("valid command with all params", () => {
    const result = validateCommandAgainstSpec(testSpec, "turnOn", {
      brightness: 80,
      color: "red",
    });
    expect(result.valid).toBe(true);
    expect(result.errors).toHaveLength(0);
    expect(result.allowedCommands).toContain("turnOn");
  });

  test("valid command with only required params", () => {
    const result = validateCommandAgainstSpec(testSpec, "turnOn", { brightness: 50 });
    expect(result.valid).toBe(true);
  });

  test("valid command with no params", () => {
    const result = validateCommandAgainstSpec(testSpec, "reboot", {});
    expect(result.valid).toBe(true);
  });

  test("unknown command", () => {
    const result = validateCommandAgainstSpec(testSpec, "fly", {});
    expect(result.valid).toBe(false);
    expect(result.errors[0]).toContain("fly");
    expect(result.expectedCommand).toBeNull();
  });

  test("missing required param", () => {
    const result = validateCommandAgainstSpec(testSpec, "turnOn", { color: "blue" });
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.includes("brightness"))).toBe(true);
  });

  test("wrong param type", () => {
    const result = validateCommandAgainstSpec(testSpec, "turnOn", {
      brightness: "very bright",
    });
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.includes("brightness"))).toBe(true);
  });

  test("unknown param", () => {
    const result = validateCommandAgainstSpec(testSpec, "turnOn", {
      brightness: 50,
      unknown: 1,
    });
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.includes("unknown"))).toBe(true);
  });

  test("provides expected command shape", () => {
    const result = validateCommandAgainstSpec(testSpec, "turnOn", { brightness: 50 });
    expect(result.expectedCommand).toBeDefined();
    expect(result.expectedCommand?.description).toBe("Turn the light on");
  });
});

describe("validateEventAgainstSpec", () => {
  test("valid event with all fields", () => {
    const result = validateEventAgainstSpec(testSpec, "overheat", {
      temp: 95,
      zone: "CPU",
    });
    expect(result.valid).toBe(true);
    expect(result.errors).toHaveLength(0);
  });

  test("valid event with only required fields", () => {
    const result = validateEventAgainstSpec(testSpec, "overheat", { temp: 95 });
    expect(result.valid).toBe(true);
  });

  test("unknown event", () => {
    const result = validateEventAgainstSpec(testSpec, "crash", {});
    expect(result.valid).toBe(false);
    expect(result.errors[0]).toContain("crash");
    expect(result.expectedEvent).toBeNull();
  });

  test("missing required field", () => {
    const result = validateEventAgainstSpec(testSpec, "overheat", { zone: "GPU" });
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.includes("temp"))).toBe(true);
  });

  test("wrong field type", () => {
    const result = validateEventAgainstSpec(testSpec, "overheat", { temp: "hot" });
    expect(result.valid).toBe(false);
  });

  test("unknown field rejected", () => {
    const result = validateEventAgainstSpec(testSpec, "overheat", { temp: 90, rogue: true });
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.includes("rogue"))).toBe(true);
  });

  test("provides expected event shape", () => {
    const result = validateEventAgainstSpec(testSpec, "overheat", { temp: 90 });
    expect(result.expectedEvent).toBeDefined();
    expect(result.expectedEvent?.eventType).toBe("alert");
  });
});

describe("isValueCompatibleWithDeviceSpecType", () => {
  test("validates canonical runtime values", () => {
    expect(isValueCompatibleWithDeviceSpecType("float", 22.5)).toBe(true);
    expect(isValueCompatibleWithDeviceSpecType("float", "22.5")).toBe(false);
    expect(isValueCompatibleWithDeviceSpecType("array", ["a", "b"])).toBe(true);
    expect(isValueCompatibleWithDeviceSpecType("json", { enabled: true })).toBe(true);
  });
});

describe("applyCommandToState", () => {
  test("applies matching param to existing state key", () => {
    const state = { brightness: 0, online: false };
    const next = applyCommandToState(testSpec, state, "turnOn", { brightness: 80 });
    expect(next.brightness).toBe(80);
    expect(next.online).toBe(true); // auto-set online
    expect(next).not.toBe(state); // immutable: new object
  });

  test("does not mutate original state", () => {
    const state = { brightness: 0, online: false };
    const original = { ...state };
    applyCommandToState(testSpec, state, "turnOn", { brightness: 80 });
    expect(state).toEqual(original);
  });

  test("sets last_command when present in state", () => {
    const state = { brightness: 0, last_command: "" };
    const next = applyCommandToState(testSpec, state, "turnOn", { brightness: 80 });
    expect(next.last_command).toBe("turnOn");
  });
});
