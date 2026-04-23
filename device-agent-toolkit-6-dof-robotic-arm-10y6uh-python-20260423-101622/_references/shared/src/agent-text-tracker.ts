/**
 * Tracks whether a `text_block` status was received during the current agent
 * turn so that the final `agent_reply` message can be skipped (it would be
 * a duplicate).
 *
 * Both TUI and Web share this dedup logic.
 */
export class AgentTextTracker {
  private hasTextBlock = false;

  /** Call when a `text_block` status is received. */
  onTextBlock(): void {
    this.hasTextBlock = true;
  }

  /**
   * Call when the final `agent_reply` arrives.
   * Returns `true` if the reply text should be rendered (no text_block was
   * received during this turn), `false` if it should be skipped.
   * Resets internal state for the next turn.
   */
  shouldRenderReply(): boolean {
    const render = !this.hasTextBlock;
    this.hasTextBlock = false;
    return render;
  }
}
