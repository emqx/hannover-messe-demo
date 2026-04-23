const CODEX_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann";
const CODEX_TOKEN_URL = "https://auth.openai.com/oauth/token";
const CODEX_JWT_AUTH_CLAIM = "https://api.openai.com/auth";
const REFRESH_SKEW_MS = 5 * 60 * 1000;

/**
 * Refresh an OpenAI Codex access token using a refresh token.
 * Compatible with the `refreshToken` option of `resolveOpenAICodexAuth`.
 */
export async function refreshOpenAICodexToken(
  refreshToken: string,
): Promise<{ access: string; refresh: string }> {
  const response = await fetch(CODEX_TOKEN_URL, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "refresh_token",
      refresh_token: refreshToken,
      client_id: CODEX_CLIENT_ID,
    }),
  });

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`Codex token refresh failed (${response.status}): ${text}`);
  }

  const json = (await response.json()) as Record<string, unknown>;
  if (typeof json.access_token !== "string" || typeof json.refresh_token !== "string") {
    throw new Error("Codex token refresh response missing required fields");
  }

  return { access: json.access_token, refresh: json.refresh_token };
}

interface OpenAICodexAuthFile {
  auth_mode?: unknown;
  tokens?: {
    access_token?: unknown;
    refresh_token?: unknown;
    account_id?: unknown;
  };
  last_refresh?: unknown;
}

interface DecodedCodexToken {
  accountId: string;
  planType?: string;
  expiresAtMs?: number;
}

interface LoadedCodexAuthFile {
  authFilePath: string;
  authFile: OpenAICodexAuthFile;
  accessToken: string;
  decodedToken: DecodedCodexToken;
}

export interface OpenAICodexAuthInfo {
  source: string;
  planType?: string;
}

export interface ResolvedProviderAuth {
  apiKey?: string;
  authInfo?: OpenAICodexAuthInfo;
}

export interface ResolveOpenAICodexAuthOptions {
  readTextFile?: (filePath: string) => Promise<string>;
  writeTextFile?: (filePath: string, content: string) => Promise<void>;
  now?: () => number;
  refreshToken?: (refreshToken: string) => Promise<{ access: string; refresh: string }>;
}

function getHomeDir(): string {
  return Bun.env.HOME || process.env.HOME || process.env.USERPROFILE || ".";
}

function trimTrailingSeparators(value: string): string {
  return value.replace(/[\\/]+$/, "");
}

function trimEdgeSeparators(value: string): string {
  return value.replace(/^[\\/]+|[\\/]+$/g, "");
}

function isAbsolutePath(value: string): boolean {
  return value.startsWith("/") || value.startsWith("\\\\") || /^[A-Za-z]:[\\/]/.test(value);
}

function joinPath(base: string, ...segments: string[]): string {
  const cleanedBase = trimTrailingSeparators(base);
  const cleanedSegments = segments.map(trimEdgeSeparators).filter(Boolean);
  return [cleanedBase, ...cleanedSegments].join("/");
}

function resolvePath(value: string, base = process.cwd()): string {
  return isAbsolutePath(value) ? value : joinPath(base, value);
}

function getDefaultAuthFilePath(): string {
  return joinPath(getHomeDir(), ".codex", "auth.json");
}

async function readTextFile(filePath: string): Promise<string> {
  return Bun.file(filePath).text();
}

async function writeTextFile(filePath: string, content: string): Promise<void> {
  await Bun.write(filePath, content);
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : null;
}

function getString(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

function getNumber(value: unknown): number | undefined {
  return typeof value === "number" ? value : undefined;
}

function buildResolvedAuth(
  apiKey: string,
  source: string,
  token: DecodedCodexToken,
): ResolvedProviderAuth {
  return {
    apiKey,
    authInfo: {
      source,
      planType: token.planType,
    },
  };
}

function decodeToken(token: string): DecodedCodexToken | null {
  const parts = token.split(".");
  if (parts.length !== 3) return null;

  try {
    const payload = JSON.parse(Buffer.from(parts[1], "base64url").toString("utf8")) as Record<
      string,
      unknown
    >;
    const auth = asRecord(payload[CODEX_JWT_AUTH_CLAIM]);
    const accountId = getString(auth?.chatgpt_account_id);

    if (!accountId) return null;

    return {
      accountId,
      planType: getString(auth?.chatgpt_plan_type),
      expiresAtMs: getNumber(payload.exp) ? getNumber(payload.exp)! * 1000 : undefined,
    };
  } catch {
    return null;
  }
}

function getConfiguredAuthFilePath(): string {
  const configured = process.env.OPENAI_CODEX_AUTH_FILE?.trim();
  return configured ? resolvePath(configured) : getDefaultAuthFilePath();
}

function getExplicitAccessToken():
  | { accessToken: string; source: "OPENAI_CODEX_ACCESS_TOKEN" | "OPENAI_API_KEY (JWT)" }
  | undefined {
  const explicitToken = process.env.OPENAI_CODEX_ACCESS_TOKEN?.trim();
  if (explicitToken) {
    return { accessToken: explicitToken, source: "OPENAI_CODEX_ACCESS_TOKEN" };
  }

  const openaiApiKey = process.env.OPENAI_API_KEY?.trim();
  if (openaiApiKey?.split(".").length === 3) {
    return { accessToken: openaiApiKey, source: "OPENAI_API_KEY (JWT)" };
  }

  return undefined;
}

function shouldRefreshToken(
  token: DecodedCodexToken,
  now: number,
  autoRefreshEnabled: boolean,
): boolean {
  return autoRefreshEnabled && !!token.expiresAtMs && token.expiresAtMs - REFRESH_SKEW_MS <= now;
}

function isExpired(token: DecodedCodexToken, now: number): boolean {
  return token.expiresAtMs !== undefined && token.expiresAtMs <= now;
}

function warnInvalidToken(source: string, warn: (message: string) => void): ResolvedProviderAuth {
  warn(`[config] ${source} does not contain a valid ChatGPT/Codex access token.`);
  return {};
}

async function persistRefreshedAuthFile(
  authFilePath: string,
  existing: OpenAICodexAuthFile,
  accessToken: string,
  refreshToken: string,
  accountId: string,
  writeTextFile: (filePath: string, content: string) => Promise<void>,
): Promise<void> {
  const nextAuthFile: OpenAICodexAuthFile = {
    ...existing,
    auth_mode: "chatgpt",
    tokens: {
      ...existing.tokens,
      access_token: accessToken,
      refresh_token: refreshToken,
      account_id: accountId,
    },
    last_refresh: new Date().toISOString(),
  };

  await writeTextFile(authFilePath, `${JSON.stringify(nextAuthFile, null, 2)}\n`);
}

async function loadAuthFile(
  readTextFile: (filePath: string) => Promise<string>,
  warn: (message: string) => void,
): Promise<LoadedCodexAuthFile | null> {
  const authFilePath = getConfiguredAuthFilePath();
  let authFile: OpenAICodexAuthFile;

  try {
    authFile = JSON.parse(await readTextFile(authFilePath)) as OpenAICodexAuthFile;
  } catch (error) {
    const errorRecord = asRecord(error);
    const code = getString(errorRecord?.code);
    if (process.env.OPENAI_CODEX_AUTH_FILE?.trim() || code !== "ENOENT") {
      warn(`[config] Failed to read OPENAI_CODEX_AUTH_FILE at "${authFilePath}".`);
    }
    return null;
  }

  if (authFile.auth_mode && authFile.auth_mode !== "chatgpt") {
    warn(`[config] OPENAI_CODEX_AUTH_FILE must use auth_mode=chatgpt.`);
    return null;
  }

  const accessToken = getString(authFile.tokens?.access_token);
  if (!accessToken) {
    warn(`[config] OPENAI_CODEX_AUTH_FILE does not contain tokens.access_token.`);
    return null;
  }

  const decodedToken = decodeToken(accessToken);
  if (!decodedToken) {
    warnInvalidToken(`OPENAI_CODEX_AUTH_FILE "${authFilePath}"`, warn);
    return null;
  }

  return {
    authFilePath,
    authFile,
    accessToken,
    decodedToken,
  };
}

function getFallbackAuth(
  accessToken: string,
  decodedToken: DecodedCodexToken,
  source = "Codex CLI auth",
): ResolvedProviderAuth {
  return buildResolvedAuth(accessToken, source, decodedToken);
}

async function refreshAuthFileToken(
  loadedAuthFile: LoadedCodexAuthFile,
  currentTime: number,
  refreshTokenFn: (refreshToken: string) => Promise<{ access: string; refresh: string }>,
  writeTextFile: (filePath: string, content: string) => Promise<void>,
  warn: (message: string) => void,
): Promise<ResolvedProviderAuth> {
  const { authFilePath, authFile, accessToken, decodedToken } = loadedAuthFile;
  const savedRefreshToken = getString(authFile.tokens?.refresh_token);

  if (!savedRefreshToken) {
    if (isExpired(decodedToken, currentTime)) {
      warn(`[config] Codex auth token has expired and no refresh token is available.`);
      return {};
    }

    warn(`[config] Codex auth token is close to expiry and cannot be refreshed automatically.`);
    return getFallbackAuth(accessToken, decodedToken);
  }

  try {
    const refreshed = await refreshTokenFn(savedRefreshToken);
    const refreshedToken = decodeToken(refreshed.access);

    if (!refreshedToken) {
      warn(`[config] Refreshed Codex token is invalid; keeping existing token.`);
      return isExpired(decodedToken, currentTime) ? {} : getFallbackAuth(accessToken, decodedToken);
    }

    try {
      await persistRefreshedAuthFile(
        authFilePath,
        authFile,
        refreshed.access,
        refreshed.refresh,
        refreshedToken.accountId,
        writeTextFile,
      );
    } catch {
      warn(`[config] Refreshed Codex token but failed to persist "${authFilePath}".`);
    }

    return buildResolvedAuth(refreshed.access, "Codex CLI auth (refreshed)", refreshedToken);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);

    if (!isExpired(decodedToken, currentTime)) {
      warn(
        `[config] Failed to refresh Codex auth token, using current token until expiry: ${message}`,
      );
      return getFallbackAuth(accessToken, decodedToken);
    }

    warn(`[config] Failed to refresh expired Codex auth token: ${message}`);
    return {};
  }
}

export async function resolveOpenAICodexAuth(
  warn: (message: string) => void = console.warn,
  options: ResolveOpenAICodexAuthOptions = {},
): Promise<ResolvedProviderAuth> {
  const readText = options.readTextFile ?? readTextFile;
  const writeText = options.writeTextFile ?? writeTextFile;
  const now = options.now ?? (() => Date.now());
  const autoRefreshEnabled = process.env.OPENAI_CODEX_AUTO_REFRESH !== "false";

  const explicitAuth = getExplicitAccessToken();
  if (explicitAuth) {
    const decodedToken = decodeToken(explicitAuth.accessToken);
    return decodedToken
      ? buildResolvedAuth(explicitAuth.accessToken, explicitAuth.source, decodedToken)
      : warnInvalidToken("OPENAI_CODEX_ACCESS_TOKEN/OPENAI_API_KEY", warn);
  }

  const loadedAuthFile = await loadAuthFile(readText, warn);
  if (!loadedAuthFile) {
    return {};
  }

  const currentTime = now();
  if (!shouldRefreshToken(loadedAuthFile.decodedToken, currentTime, autoRefreshEnabled)) {
    return getFallbackAuth(loadedAuthFile.accessToken, loadedAuthFile.decodedToken);
  }

  if (!options.refreshToken) {
    warn(`[config] Codex auth token is close to expiry and automatic refresh is unavailable.`);
    return isExpired(loadedAuthFile.decodedToken, currentTime)
      ? {}
      : getFallbackAuth(loadedAuthFile.accessToken, loadedAuthFile.decodedToken);
  }

  return refreshAuthFileToken(loadedAuthFile, currentTime, options.refreshToken, writeText, warn);
}
