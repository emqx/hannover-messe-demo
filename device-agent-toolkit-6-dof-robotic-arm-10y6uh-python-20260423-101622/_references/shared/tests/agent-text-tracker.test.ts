import { beforeEach, describe, expect, test } from "bun:test";
import { AgentTextTracker } from "../src/agent-text-tracker";

describe("AgentTextTracker", () => {
  let tracker: AgentTextTracker;

  beforeEach(() => {
    tracker = new AgentTextTracker();
  });

  test("shouldRenderReply returns true when no text_block received", () => {
    expect(tracker.shouldRenderReply()).toBe(true);
  });

  test("shouldRenderReply returns false after onTextBlock", () => {
    tracker.onTextBlock();
    expect(tracker.shouldRenderReply()).toBe(false);
  });

  test("shouldRenderReply resets state after call", () => {
    tracker.onTextBlock();
    tracker.shouldRenderReply(); // consumes state
    expect(tracker.shouldRenderReply()).toBe(true);
  });

  test("multiple onTextBlock calls still return false", () => {
    tracker.onTextBlock();
    tracker.onTextBlock();
    tracker.onTextBlock();
    expect(tracker.shouldRenderReply()).toBe(false);
  });

  test("second turn after reset works correctly", () => {
    // First turn with text_block
    tracker.onTextBlock();
    expect(tracker.shouldRenderReply()).toBe(false);

    // Second turn without text_block
    expect(tracker.shouldRenderReply()).toBe(true);

    // Third turn with text_block again
    tracker.onTextBlock();
    expect(tracker.shouldRenderReply()).toBe(false);
  });
});
