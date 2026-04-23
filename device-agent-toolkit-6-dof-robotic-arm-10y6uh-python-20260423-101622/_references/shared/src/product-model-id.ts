import { createHash } from "node:crypto";

type Named = { name: string };
type Typed = Named & { type: string; required?: boolean };

type ProductModelIdInput = {
  properties?: Array<
    Typed & {
      unit?: string;
      defaultValue?: unknown;
      enum?: string[];
      min?: number;
      max?: number;
    }
  >;
  commands?: Array<
    Named & {
      params?: Array<
        Typed & {
          default?: unknown;
        }
      >;
    }
  >;
  events?: Array<
    Named & {
      eventType: string;
      outputData?: Typed[];
    }
  >;
};

function canonicalizeValue(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map((item) => canonicalizeValue(item));
  }

  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value)
        .sort(([leftKey], [rightKey]) => compareStrings(leftKey, rightKey))
        .map(([key, nestedValue]) => [key, canonicalizeValue(nestedValue)]),
    );
  }

  return value;
}

function compareStrings(left: string, right: string): number {
  if (left < right) return -1;
  if (left > right) return 1;
  return 0;
}

function byName<T extends Named>(left: T, right: T): number {
  return compareStrings(left.name, right.name);
}

function canonicalizeNamedArray<T extends Named, R>(
  items: readonly T[] | undefined,
  mapItem: (item: T) => R,
): R[] {
  return [...(items ?? [])].sort(byName).map((item) => mapItem(item));
}

/**
 * Build a stable product model id from the runtime schema only.
 *
 * Canonicalization rules:
 * - Only `properties`, `commands`, and `events` participate.
 * - `properties`, `commands`, `events`, `params`, and `outputData` are sorted by `name`.
 * - `enum` values are sorted.
 * - Nested object key order does not matter; object keys are canonicalized.
 * - Arrays inside `defaultValue` and `default` keep their original order.
 * - Human-readable copy such as descriptions does not participate.
 */
export function buildProductModelId(product: ProductModelIdInput): string {
  const runtimeModel = {
    properties: canonicalizeNamedArray(product.properties, (property) => ({
      name: property.name,
      type: property.type,
      unit: property.unit?.trim() || undefined,
      required: property.required || undefined,
      defaultValue: canonicalizeValue(property.defaultValue),
      enum: property.enum ? [...property.enum].sort() : undefined,
      min: property.min,
      max: property.max,
    })),
    commands: canonicalizeNamedArray(product.commands, (command) => ({
      name: command.name,
      params: canonicalizeNamedArray(command.params, (parameter) => ({
        name: parameter.name,
        type: parameter.type,
        required: parameter.required || undefined,
        default: canonicalizeValue(parameter.default),
      })),
    })),
    events: canonicalizeNamedArray(product.events, (event) => ({
      name: event.name,
      eventType: event.eventType,
      outputData: canonicalizeNamedArray(event.outputData, (field) => ({
        name: field.name,
        type: field.type,
        required: field.required || undefined,
      })),
    })),
  };

  const digest = createHash("sha256").update(JSON.stringify(runtimeModel)).digest("hex");
  return `model_${digest.slice(0, 32)}`;
}
