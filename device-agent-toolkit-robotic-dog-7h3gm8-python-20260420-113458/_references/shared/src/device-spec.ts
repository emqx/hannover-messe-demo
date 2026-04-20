export const DEVICE_SPEC_TYPES = ["string", "int", "float", "bool", "json", "array"] as const;
export type DeviceSpecType = (typeof DEVICE_SPEC_TYPES)[number];

export const DEVICE_SPEC_EVENT_TYPES = ["info", "alert", "error"] as const;
export type DeviceSpecEventType = (typeof DEVICE_SPEC_EVENT_TYPES)[number];

export interface DeviceSpecParameter {
  type: DeviceSpecType;
  description: string;
  required: boolean;
}

export interface DeviceSpecEventField {
  type: DeviceSpecType;
  description: string;
  required: boolean;
}

export interface DeviceSpecCommand {
  description: string;
  parameters: Record<string, DeviceSpecParameter>;
}

export interface DeviceSpecTelemetry {
  type: DeviceSpecType;
  description: string;
  defaultValue?: unknown;
}

export interface DeviceSpecEvent {
  description: string;
  eventType: DeviceSpecEventType;
  outputData: Record<string, DeviceSpecEventField>;
}

export interface DeviceSpec {
  name: string;
  description: string;
  commands: Record<string, DeviceSpecCommand>;
  telemetry: Record<string, DeviceSpecTelemetry>;
  events: Record<string, DeviceSpecEvent>;
}

export type NormalizedTelemetryType = "boolean" | "number" | "string" | "object" | "array";

export interface DeviceCommandShape {
  description: string;
  parameters: Record<
    string,
    {
      type: NormalizedTelemetryType;
      required: boolean;
      description: string;
    }
  >;
}

export interface DeviceCommandValidationResult {
  valid: boolean;
  errors: string[];
  allowedCommands: string[];
  expectedCommand: DeviceCommandShape | null;
}

export interface DeviceEventShape {
  description: string;
  eventType: DeviceSpecEventType;
  outputData: Record<
    string,
    {
      type: NormalizedTelemetryType;
      required: boolean;
      description: string;
    }
  >;
}

export interface DeviceEventValidationResult {
  valid: boolean;
  errors: string[];
  allowedEvents: string[];
  expectedEvent: DeviceEventShape | null;
}

interface ValidationMessageBuilder {
  missing: (fieldName: string) => string;
  invalidType: (fieldName: string, expectedType: string) => string;
  unknown: (fieldName: string) => string;
}

export function normalizeTelemetryType(type: string): NormalizedTelemetryType {
  switch (type.trim().toLowerCase()) {
    case "boolean":
    case "bool":
      return "boolean";
    case "number":
    case "integer":
    case "int":
    case "float":
    case "double":
      return "number";
    case "object":
    case "json":
      return "object";
    case "array":
    case "list":
      return "array";
    default:
      return "string";
  }
}

export function normalizeDeviceEventType(type: string): DeviceSpecEventType {
  switch (type.trim().toLowerCase()) {
    case "alert":
    case "warning":
      return "alert";
    case "error":
    case "fault":
      return "error";
    default:
      return "info";
  }
}

export function buildInitialState(spec: DeviceSpec): Record<string, unknown> {
  const state: Record<string, unknown> = {};
  for (const [name, telemetry] of Object.entries(spec.telemetry)) {
    if (
      (name === "online" || name === "connected") &&
      normalizeTelemetryType(telemetry.type) === "boolean"
    ) {
      state[name] = false;
      continue;
    }
    if (telemetry.defaultValue !== undefined) {
      state[name] = telemetry.defaultValue;
      continue;
    }

    switch (normalizeTelemetryType(telemetry.type)) {
      case "boolean":
        state[name] = false;
        break;
      case "number":
        state[name] = 0;
        break;
      case "object":
        state[name] = {};
        break;
      case "array":
        state[name] = [];
        break;
      default:
        state[name] = name === "status" ? "idle" : "";
    }
  }
  return state;
}

export function validateCommandAgainstSpec(
  spec: DeviceSpec,
  command: string,
  params: Record<string, unknown>,
): DeviceCommandValidationResult {
  const commandSpec = spec.commands[command];
  const allowedCommands = Object.keys(spec.commands);
  if (!commandSpec) {
    return {
      valid: false,
      errors: [`Unknown command "${command}". Use a command name defined in spec.commands.`],
      allowedCommands,
      expectedCommand: null,
    };
  }

  const errors = validateSpecFields(commandSpec.parameters ?? {}, params, {
    missing: (parameterName) => `Missing required parameter "${parameterName}".`,
    invalidType: (parameterName, expectedType) =>
      `Parameter "${parameterName}" has invalid type. Expected ${expectedType}.`,
    unknown: (parameterName) => `Unknown parameter "${parameterName}".`,
  });

  return {
    valid: errors.length === 0,
    errors,
    allowedCommands,
    expectedCommand: describeCommandShape(commandSpec),
  };
}

export function validateEventAgainstSpec(
  spec: DeviceSpec,
  eventName: string,
  payload: Record<string, unknown>,
): DeviceEventValidationResult {
  const eventSpec = spec.events?.[eventName];
  const allowedEvents = Object.keys(spec.events ?? {});
  if (!eventSpec) {
    return {
      valid: false,
      errors: [`Unknown event "${eventName}". Use an event name defined in spec.events.`],
      allowedEvents,
      expectedEvent: null,
    };
  }

  const errors = validateSpecFields(eventSpec.outputData ?? {}, payload, {
    missing: (fieldName) => `Missing required event field "${fieldName}".`,
    invalidType: (fieldName, expectedType) =>
      `Event field "${fieldName}" has invalid type. Expected ${expectedType}.`,
    unknown: (fieldName) => `Unknown event field "${fieldName}".`,
  });

  return {
    valid: errors.length === 0,
    errors,
    allowedEvents,
    expectedEvent: describeEventShape(eventSpec),
  };
}

export function applyCommandToState(
  spec: DeviceSpec,
  state: Record<string, unknown>,
  command: string,
  params: Record<string, unknown>,
): Record<string, unknown> {
  const next = { ...state };
  const setIfPresent = (key: string, value: unknown) => {
    if (key in next) next[key] = value;
  };

  for (const [key, value] of Object.entries(params)) {
    if (key in next) {
      next[key] = value;
      continue;
    }

    const matchedField = findBestTelemetryField(spec, command, key, value, params);
    if (matchedField) {
      next[matchedField] = value;
    }
  }

  const firstParamValue = Object.values(params)[0];
  setIfPresent("online", true);
  setIfPresent("connected", true);

  if (command in next && firstParamValue !== undefined) {
    next[command] = firstParamValue;
  }

  if (
    Object.keys(params).length > 0 &&
    spec.telemetry[command] &&
    normalizeTelemetryType(spec.telemetry[command].type) === "object"
  ) {
    next[command] = params;
  }

  if ("last_command" in next) {
    next.last_command = command;
  }

  if ("updated_at" in next) {
    next.updated_at = new Date().toISOString();
  }

  return next;
}

function formatExpectedType(type: DeviceSpecType): string {
  switch (normalizeTelemetryType(type)) {
    case "boolean":
      return "boolean";
    case "number":
      return "number";
    case "object":
      return "object";
    case "array":
      return "array";
    default:
      return "string";
  }
}

export function isValueCompatibleWithDeviceSpecType(type: DeviceSpecType, value: unknown): boolean {
  return valueTypeOf(value) === normalizeTelemetryType(type);
}

function validateSpecFields(
  fields: Record<string, DeviceSpecParameter | DeviceSpecEventField>,
  payload: Record<string, unknown>,
  messages: ValidationMessageBuilder,
): string[] {
  const errors: string[] = [];
  const fieldEntries = Object.entries(fields);

  for (const [fieldName, fieldSpec] of fieldEntries) {
    const value = payload[fieldName];
    if (value === undefined) {
      if (fieldSpec.required) {
        errors.push(messages.missing(fieldName));
      }
      continue;
    }

    if (!isValueCompatibleWithDeviceSpecType(fieldSpec.type, value)) {
      errors.push(messages.invalidType(fieldName, formatExpectedType(fieldSpec.type)));
    }
  }

  const knownFields = new Set(fieldEntries.map(([fieldName]) => fieldName));
  for (const fieldName of Object.keys(payload)) {
    if (!knownFields.has(fieldName)) {
      errors.push(messages.unknown(fieldName));
    }
  }

  return errors;
}

function describeSpecFields(fields: Record<string, DeviceSpecParameter | DeviceSpecEventField>) {
  return Object.fromEntries(
    Object.entries(fields).map(([fieldName, fieldSpec]) => [
      fieldName,
      {
        type: normalizeTelemetryType(fieldSpec.type),
        required: Boolean(fieldSpec.required),
        description: fieldSpec.description,
      },
    ]),
  );
}

function describeCommandShape(commandSpec: DeviceSpec["commands"][string] | undefined) {
  if (!commandSpec) return null;

  return {
    description: commandSpec.description,
    parameters: describeSpecFields(commandSpec.parameters ?? {}),
  };
}

function describeEventShape(eventSpec: DeviceSpec["events"][string] | undefined) {
  if (!eventSpec) return null;

  return {
    description: eventSpec.description,
    eventType: normalizeDeviceEventType(eventSpec.eventType),
    outputData: describeSpecFields(eventSpec.outputData ?? {}),
  };
}

function normalizeWord(word: string): string {
  return word.toLowerCase().replace(/(ing|ion|ed|es|s)$/g, "");
}

function tokenizeSignal(value: string): string[] {
  return value
    .split(/[^a-z0-9]+/i)
    .map((token) => normalizeWord(token.trim()))
    .filter(Boolean);
}

function commonPrefixLength(a: string, b: string): number {
  let length = 0;
  const max = Math.min(a.length, b.length);
  while (length < max && a[length] === b[length]) length++;
  return length;
}

function valueTypeOf(value: unknown): NormalizedTelemetryType | null {
  if (typeof value === "boolean") return "boolean";
  if (typeof value === "number") return "number";
  if (typeof value === "string") return "string";
  if (Array.isArray(value)) return "array";
  if (typeof value === "object" && value != null && !Array.isArray(value)) return "object";
  return null;
}

function findBestTelemetryField(
  spec: DeviceSpec,
  command: string,
  paramName: string,
  value: unknown,
  params: Record<string, unknown>,
): string | null {
  const valueType = valueTypeOf(value);
  if (!valueType) return null;

  const commandSpec = spec.commands[command];
  const parameterSpec = commandSpec?.parameters?.[paramName];
  const signalTokens = new Set([
    ...tokenizeSignal(command),
    ...tokenizeSignal(paramName),
    ...tokenizeSignal(commandSpec?.description ?? ""),
    ...tokenizeSignal(parameterSpec?.description ?? ""),
    ...Object.values(params).flatMap((paramValue) =>
      typeof paramValue === "string" ? tokenizeSignal(paramValue) : [],
    ),
  ]);

  let bestKey: string | null = null;
  let bestScore = 0;

  for (const [fieldName, telemetry] of Object.entries(spec.telemetry)) {
    if (normalizeTelemetryType(telemetry.type) !== valueType) continue;

    const normalizedField = fieldName.toLowerCase();
    const normalizedCommand = command.toLowerCase();
    const normalizedParam = paramName.toLowerCase();
    const fieldTokens = new Set([
      ...tokenizeSignal(fieldName),
      ...tokenizeSignal(telemetry.description ?? ""),
    ]);
    let score = 0;

    if (normalizedField === normalizedParam) score += 12;
    if (normalizedField === normalizedCommand) score += 10;
    if (normalizedField.includes(normalizedParam) || normalizedParam.includes(normalizedField)) {
      score += 6;
    }
    if (
      normalizedField.includes(normalizedCommand) ||
      normalizedCommand.includes(normalizedField)
    ) {
      score += 5;
    }

    for (const fieldToken of fieldTokens) {
      for (const signalToken of signalTokens) {
        if (fieldToken === signalToken) {
          score += 3;
          continue;
        }
        if (commonPrefixLength(fieldToken, signalToken) >= 5) {
          score += 2;
        }
      }
    }

    if (score > bestScore) {
      bestScore = score;
      bestKey = fieldName;
    }
  }

  return bestScore >= 5 ? bestKey : null;
}
