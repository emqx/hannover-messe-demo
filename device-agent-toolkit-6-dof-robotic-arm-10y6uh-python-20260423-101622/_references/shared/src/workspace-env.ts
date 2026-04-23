import { existsSync, readFileSync } from "node:fs";
import * as path from "node:path";
import { config as dotenvConfig } from "dotenv";

const workspaceRootCache = new Map<string, string>();

function isWorkspaceRoot(dir: string): boolean {
  const packageJsonPath = path.join(dir, "package.json");
  if (!existsSync(packageJsonPath)) return false;

  try {
    const packageJson = JSON.parse(readFileSync(packageJsonPath, "utf-8")) as {
      workspaces?: unknown;
    };
    return Array.isArray(packageJson.workspaces);
  } catch {
    return false;
  }
}

export function resolveWorkspaceRoot(fromDir: string): string {
  let currentDir = path.resolve(fromDir);
  const visited: string[] = [];

  while (true) {
    const cached = workspaceRootCache.get(currentDir);
    if (cached) {
      for (const dir of visited) workspaceRootCache.set(dir, cached);
      return cached;
    }

    visited.push(currentDir);
    if (isWorkspaceRoot(currentDir)) {
      for (const dir of visited) workspaceRootCache.set(dir, currentDir);
      return currentDir;
    }

    const parentDir = path.dirname(currentDir);
    if (parentDir === currentDir) {
      throw new Error(`Workspace root not found from: ${fromDir}`);
    }
    currentDir = parentDir;
  }
}

export function resolveWorkspacePath(fromDir: string, ...segments: string[]): string {
  return path.resolve(resolveWorkspaceRoot(fromDir), ...segments);
}

export function resolveWorkspaceEnvPath(fromDir: string): string {
  return resolveWorkspacePath(fromDir, ".env");
}

export function loadWorkspaceEnv(
  fromDir: string,
  options: { override?: boolean } = {},
): string | null {
  const envPath = resolveWorkspaceEnvPath(fromDir);
  if (!existsSync(envPath)) return null;

  dotenvConfig({
    path: envPath,
    override: options.override ?? false,
  });
  return envPath;
}
