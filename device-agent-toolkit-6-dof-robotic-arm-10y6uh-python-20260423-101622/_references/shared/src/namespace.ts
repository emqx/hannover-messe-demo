export const DEFAULT_NAMESPACE = "default";

export function normalizeOptionalValue(value: string | undefined): string | undefined {
  const trimmed = value?.trim();
  return trimmed ? trimmed : undefined;
}

export function normalizeNamespace(value: string | undefined): string | undefined {
  const normalized = normalizeOptionalValue(value);
  if (!normalized) return undefined;
  const withoutSlashes = normalized.replace(/^\/+|\/+$/g, "");
  return withoutSlashes || undefined;
}

export function inferNamespaceFromUsername(username: string | undefined): string | undefined {
  const normalizedUsername = normalizeOptionalValue(username);
  if (!normalizedUsername) return undefined;
  const match = normalizedUsername.match(/^(.+)-mqtt$/i);
  if (!match?.[1]) return undefined;
  return normalizeNamespace(match[1]);
}

export function resolveNamespaceFromOptions(options: {
  namespace?: string;
  username?: string;
}): string {
  const explicit = normalizeNamespace(options.namespace);
  if (explicit && explicit !== DEFAULT_NAMESPACE) return explicit;
  return inferNamespaceFromUsername(options.username) ?? explicit ?? DEFAULT_NAMESPACE;
}
