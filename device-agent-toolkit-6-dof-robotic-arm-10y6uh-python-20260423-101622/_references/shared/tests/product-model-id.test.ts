import { describe, expect, test } from "bun:test";
import { buildProductModelId } from "../src/product-model-id";

type ProductModelIdInput = Parameters<typeof buildProductModelId>[0];

const BASE_PRODUCT: ProductModelIdInput = {
  properties: [
    {
      name: "temperature",
      type: "float",
      defaultValue: { unit: "c", thresholds: { high: 30, low: 10 } },
    },
    {
      name: "status",
      type: "enum",
      enum: ["offline", "online", "idle"],
    },
  ],
  commands: [
    {
      name: "setMode",
      params: [
        {
          name: "mode",
          type: "string",
          default: { retries: 3, options: { safe: true, level: 2 } },
        },
        {
          name: "delay",
          type: "int",
        },
      ],
    },
  ],
  events: [
    {
      name: "overheat",
      eventType: "alert",
      outputData: [
        {
          name: "temperature",
          type: "float",
        },
        {
          name: "message",
          type: "string",
        },
      ],
    },
  ],
};

const BASE_MODEL_ID = buildProductModelId(BASE_PRODUCT);

function cloneBaseProduct(): ProductModelIdInput {
  return structuredClone(BASE_PRODUCT);
}

describe("buildProductModelId", () => {
  test("returns a stable model id", () => {
    expect(BASE_MODEL_ID).toMatch(/^model_[0-9a-f]{32}$/);
  });

  test("ignores schema ordering differences", () => {
    const reordered = cloneBaseProduct();
    reordered.properties?.reverse();
    if (reordered.properties?.[0]) {
      reordered.properties[0].enum = ["idle", "online", "offline"];
    }
    if (reordered.properties?.[1]) {
      reordered.properties[1].defaultValue = { thresholds: { low: 10, high: 30 }, unit: "c" };
    }
    reordered.commands?.[0]?.params?.reverse();
    if (reordered.commands?.[0]?.params?.[1]) {
      reordered.commands[0].params[1].default = { options: { level: 2, safe: true }, retries: 3 };
    }
    reordered.events?.[0]?.outputData?.reverse();

    expect(buildProductModelId(reordered)).toBe(BASE_MODEL_ID);
  });

  test("ignores human-readable description changes", () => {
    const described = cloneBaseProduct() as Record<string, any>;
    described.properties?.[0] && (described.properties[0].description = "Ambient temperature");
    described.properties?.[1] && (described.properties[1].description = "Current mode label");
    described.commands?.[0] && (described.commands[0].description = "Switch device mode");
    described.commands?.[0]?.params?.[0] &&
      (described.commands[0].params[0].description = "Requested mode");
    described.commands?.[0]?.params?.[1] &&
      (described.commands[0].params[1].description = "Apply delay");
    described.events?.[0] && (described.events[0].description = "Overheat alert");
    described.events?.[0]?.outputData?.[0] &&
      (described.events[0].outputData[0].description = "Measured temperature");
    described.events?.[0]?.outputData?.[1] &&
      (described.events[0].outputData[1].description = "Alert message");

    expect(buildProductModelId(described)).toBe(BASE_MODEL_ID);
  });

  test("changes when runtime schema changes", () => {
    expect(
      buildProductModelId({
        ...BASE_PRODUCT,
        properties: [...(BASE_PRODUCT.properties ?? []), { name: "humidity", type: "int" }],
      }),
    ).not.toBe(BASE_MODEL_ID);
  });

  test("changes when schema identifiers change", () => {
    expect(
      buildProductModelId({
        ...BASE_PRODUCT,
        properties: [
          { ...(BASE_PRODUCT.properties?.[0] ?? { type: "float" }), name: "temp" },
          ...(BASE_PRODUCT.properties?.slice(1) ?? []),
        ],
      }),
    ).not.toBe(BASE_MODEL_ID);
  });
});
