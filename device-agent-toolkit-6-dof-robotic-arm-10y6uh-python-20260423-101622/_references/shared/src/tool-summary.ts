function truncate(value: string, max = 60): string {
  if (value.length <= max) return value;
  return `${value.slice(0, max)}…`;
}

function shortPath(p: string): string {
  const parts = p.split("/");
  return parts.length <= 3 ? p : `…/${parts.slice(-2).join("/")}`;
}

type Args = Record<string, unknown>;

function sendCommandHint(args: Args): string {
  const deviceId = String(args.deviceId ?? "").trim();
  const command = String(args.command ?? "").trim();
  const parts = [deviceId, command].filter(Boolean);
  const params =
    args.params && typeof args.params === "object" && Object.keys(args.params as Args).length > 0
      ? truncate(JSON.stringify(args.params), 36)
      : "";
  if (params) parts.push(params);
  return parts.join(" · ");
}

function scheduleTaskHint(args: Args): string {
  const instructionSummary = String(args.instructionSummary ?? args.instruction ?? "").trim();
  const scheduleKind = String(args.scheduleKind ?? "").trim();
  const scheduleExpr = String(args.scheduleExpr ?? "").trim();
  const nextRunAt = String(args.nextRunAt ?? "").trim();
  const parts = [instructionSummary, scheduleKind, scheduleExpr].filter(Boolean);
  if (nextRunAt) parts.push(nextRunAt);
  return parts.join(" · ");
}

function listScheduledTasksHint(args: Args): string {
  const status = String(args.status ?? "").trim();
  const count = String(args.count ?? "").trim();
  return [status, count ? `${count} timers` : ""].filter(Boolean).join(" · ");
}

function cancelScheduledTaskHint(args: Args): string {
  return String(args.timerId ?? "").trim();
}

function mqttPublishHint(args: Args): string {
  const topic = String(args.topic ?? "").trim();
  const payload =
    typeof args.payload === "string" && args.payload.length > 0 ? truncate(args.payload, 36) : "";
  const parts = [topic, payload].filter(Boolean);
  return parts.join(" · ");
}
/** Per-tool start summaries — show what the tool is about to do. */
function startHint(toolName: string, args: Args): string {
  switch (toolName) {
    case "read_file":
      return shortPath(String(args.path ?? ""));
    case "write_file":
      return shortPath(String(args.path ?? ""));
    case "list_directory":
      return shortPath(String(args.path ?? ""));
    case "execute_command":
      return truncate(String(args.command ?? ""));
    case "use_skill":
      return String(args.name ?? "");
    case "send_command":
      return sendCommandHint(args);
    case "schedule_task":
      return scheduleTaskHint(args);
    case "list_scheduled_tasks":
      return listScheduledTasksHint(args);
    case "cancel_scheduled_task":
      return cancelScheduledTaskHint(args);
    case "mqtt_publish":
      return mqttPublishHint(args);
    default: {
      // Generic: pick first short string arg
      for (const v of Object.values(args)) {
        if (typeof v === "string" && v.length > 0 && v.length < 80) {
          return truncate(v);
        }
      }
      return "";
    }
  }
}

/** Per-tool end summaries — show what happened. */
function endHint(toolName: string, details: Record<string, unknown>): string {
  switch (toolName) {
    case "read_file":
      return `${shortPath(String(details.path ?? ""))} (${details.size ?? "?"} bytes)`;
    case "write_file":
      return `${shortPath(String(details.path ?? ""))} (${details.size ?? "?"} bytes)`;
    case "list_directory":
      return `${shortPath(String(details.path ?? ""))} (${details.entries ?? "?"} entries)`;
    case "execute_command":
      return `${truncate(String(details.command ?? ""))} → exit ${details.exitCode ?? "?"}`;
    case "use_skill":
      return String(details.skill ?? details.name ?? "");
    case "send_command":
      return sendCommandHint(details);
    case "schedule_task":
      return scheduleTaskHint(details);
    case "list_scheduled_tasks":
      return listScheduledTasksHint(details);
    case "cancel_scheduled_task":
      return cancelScheduledTaskHint(details);
    case "mqtt_publish":
      return mqttPublishHint(details);
    default:
      return "";
  }
}

/** Generate a short hint for a tool call that just started (no result yet). */
export function formatToolStart(toolName: string, args: unknown): string {
  const a = (args && typeof args === "object" ? args : {}) as Args;
  return startHint(toolName, a);
}

/** Generate a short hint for a tool call that finished. */
export function formatToolEnd(toolName: string, result: unknown, error?: string): string {
  if (error) return truncate(error);

  if (result && typeof result === "object") {
    const r = result as Record<string, any>;
    if (r.details && typeof r.details === "object") {
      const hint = endHint(toolName, r.details);
      if (hint) return hint;
    }
  }

  return "done";
}

function summarize(payload: unknown, max = 80): string {
  const text = typeof payload === "string" ? payload : JSON.stringify(payload);
  if (!text) return "";
  return text.length > max ? `${text.slice(0, max)}...` : text;
}

export interface AgentStatusLike {
  type?: string;
  toolName?: string;
  toolInput?: unknown;
  toolOutput?: unknown;
  toolError?: string;
  toolSummary?: string;
  error?: string;
  text?: string;
  data?: unknown;
}

export interface FormattedStatus {
  icon: string;
  name: string;
  detail: string;
}

/**
 * Format an agent status event into structured parts (icon, name, detail).
 * UI layers add their own styling on top.
 */
export function formatAgentStatus(status: AgentStatusLike): FormattedStatus {
  const type = typeof status.type === "string" ? status.type : "status";
  switch (type) {
    case "tool_start": {
      const detail = status.toolSummary || summarize(status.toolInput);
      return { icon: "▶", name: status.toolName ?? "", detail };
    }
    case "tool_end": {
      const icon = status.toolError ? "✗" : "✓";
      const detail =
        status.toolSummary ||
        (status.toolError ? summarize(status.toolError) : summarize(status.toolOutput));
      return { icon, name: status.toolName ?? "", detail };
    }
    case "error":
      return { icon: "✗", name: "error", detail: summarize(status.error ?? status.data) };
    case "text_block":
      return { icon: "", name: "text", detail: summarize(status.text) };
    default:
      return { icon: "", name: type, detail: summarize(status.data) };
  }
}
