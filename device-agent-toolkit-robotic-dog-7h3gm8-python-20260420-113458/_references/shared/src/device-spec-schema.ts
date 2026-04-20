import { z } from "zod";
import {
  DEVICE_SPEC_EVENT_TYPES,
  DEVICE_SPEC_TYPES,
  type DeviceSpec,
  isValueCompatibleWithDeviceSpecType,
} from "./device-spec";

const DeviceSpecTypeSchema = z.enum(DEVICE_SPEC_TYPES);
const DeviceSpecEventTypeSchema = z.enum(DEVICE_SPEC_EVENT_TYPES);

const DeviceSpecParameterSchema = z
  .object({
    type: DeviceSpecTypeSchema,
    description: z.string(),
    required: z.boolean(),
  })
  .strict();

const DeviceSpecCommandSchema = z
  .object({
    description: z.string(),
    parameters: z.record(z.string(), DeviceSpecParameterSchema),
  })
  .strict();

const DeviceSpecTelemetrySchema = z
  .object({
    type: DeviceSpecTypeSchema,
    description: z.string(),
    defaultValue: z.unknown().optional(),
  })
  .strict()
  .superRefine((telemetry, ctx) => {
    if (
      telemetry.defaultValue !== undefined &&
      !isValueCompatibleWithDeviceSpecType(telemetry.type, telemetry.defaultValue)
    ) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["defaultValue"],
        message: `defaultValue must match field type "${telemetry.type}"`,
      });
    }
  });

const DeviceSpecEventFieldSchema = z
  .object({
    type: DeviceSpecTypeSchema,
    description: z.string(),
    required: z.boolean(),
  })
  .strict();

const DeviceSpecEventSchema = z
  .object({
    description: z.string(),
    eventType: DeviceSpecEventTypeSchema,
    outputData: z.record(z.string(), DeviceSpecEventFieldSchema),
  })
  .strict();

export const DeviceSpecSchema: z.ZodType<DeviceSpec> = z
  .object({
    name: z.string().min(1),
    description: z.string(),
    commands: z.record(z.string(), DeviceSpecCommandSchema),
    telemetry: z.record(z.string(), DeviceSpecTelemetrySchema),
    events: z.record(z.string(), DeviceSpecEventSchema),
  })
  .strict();

export function validateDeviceSpec(value: unknown): {
  data: DeviceSpec | null;
  issues: Array<{ path: string; message: string }>;
} {
  const result = DeviceSpecSchema.safeParse(value);
  if (result.success) {
    return {
      data: result.data,
      issues: [],
    };
  }

  return {
    data: null,
    issues: result.error.issues.map((issue) => ({
      path: issue.path.join("."),
      message: issue.message,
    })),
  };
}

export function parseDeviceSpec(value: unknown): DeviceSpec | null {
  return validateDeviceSpec(value).data;
}
