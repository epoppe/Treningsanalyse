import fs from "fs";
import os from "os";
import path from "path";

export type DataSource = "env" | "pointer" | "local-backend" | "appdata";

export type ResolvedDataLayout = {
  source: DataSource;
  dataRoot: string;
  dataDir: string;
  tokenDir: string;
  fitDir: string;
  cacheDir: string;
  logDir: string;
  backupDir: string;
  exportDir: string;
  configDir: string;
  configEnvFile: string;
  extraEnvFiles: string[];
  databaseFile: string;
};

const POINTER_FILENAME = "local-backend.path";
const MIN_DATABASE_BYTES = 1024;

export function parseEnvFile(contents: string): Record<string, string> {
  const parsed: Record<string, string> = {};
  for (const rawLine of contents.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith("#")) continue;
    const separator = line.indexOf("=");
    if (separator <= 0) continue;
    const key = line.slice(0, separator).trim();
    if (!key) continue;
    let value = line.slice(separator + 1).trim();
    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      value = value.slice(1, -1);
    }
    parsed[key] = value;
  }
  return parsed;
}

export function readEnvFile(filePath: string): Record<string, string> {
  if (!fs.existsSync(filePath)) return {};
  return parseEnvFile(fs.readFileSync(filePath, { encoding: "utf-8" }));
}

export function isUsableDatabase(filePath: string): boolean {
  try {
    const stat = fs.statSync(filePath);
    return stat.isFile() && stat.size >= MIN_DATABASE_BYTES;
  } catch {
    return false;
  }
}

export function isLocalBackendRoot(dirPath: string): boolean {
  return isUsableDatabase(path.join(dirPath, "data", "treningsanalyse.db"));
}

export function appDataLayout(userData: string): ResolvedDataLayout {
  const dataDir = path.join(userData, "data");
  return {
    source: "appdata",
    dataRoot: userData,
    dataDir,
    tokenDir: path.join(userData, "tokens"),
    fitDir: path.join(userData, "fit"),
    cacheDir: path.join(userData, "cache"),
    logDir: path.join(userData, "logs"),
    backupDir: path.join(userData, "backups"),
    exportDir: path.join(userData, "exports"),
    configDir: path.join(userData, "config"),
    configEnvFile: path.join(userData, "config", ".env"),
    extraEnvFiles: [],
    databaseFile: path.join(dataDir, "treningsanalyse.db"),
  };
}

export function localBackendLayout(backendRoot: string, source: DataSource): ResolvedDataLayout {
  const dataDir = path.join(backendRoot, "data");
  const envFile = path.join(backendRoot, ".env");
  return {
    source,
    dataRoot: backendRoot,
    dataDir,
    tokenDir: path.join(backendRoot, "tokens"),
    fitDir: path.join(dataDir, "fit"),
    cacheDir: path.join(dataDir, "cache"),
    logDir: path.join(dataDir, "logs"),
    backupDir: path.join(dataDir, "backups"),
    exportDir: path.join(dataDir, "exports"),
    configDir: backendRoot,
    configEnvFile: envFile,
    extraEnvFiles: fs.existsSync(envFile) ? [envFile] : [],
    databaseFile: path.join(dataDir, "treningsanalyse.db"),
  };
}

function existingDir(candidate: string | undefined | null): string | null {
  if (!candidate) return null;
  const resolved = path.resolve(candidate);
  try {
    return fs.statSync(resolved).isDirectory() ? resolved : null;
  } catch {
    return null;
  }
}

function readPointer(userData: string): string | null {
  const pointerPath = path.join(userData, "config", POINTER_FILENAME);
  if (!fs.existsSync(pointerPath)) return null;
  const raw = fs.readFileSync(pointerPath, { encoding: "utf-8" }).trim();
  return raw || null;
}

export function defaultLocalBackendCandidates(homeDir = os.homedir()): string[] {
  return [
    path.join(homeDir, "AI_Projects", "Treningsanalyse", "Treningsanalyse", "backend"),
    path.join(homeDir, "AI_Projects", "Treningsanalyse", "backend"),
  ];
}

export function resolveDataLayout(options: {
  userData: string;
  env?: NodeJS.ProcessEnv;
  homeDir?: string;
}): ResolvedDataLayout {
  const env = options.env ?? process.env;
  const explicitRoot = existingDir(env.TRAININGSANALYSE_DATA_DIR);
  if (explicitRoot) {
    if (isLocalBackendRoot(explicitRoot)) {
      return localBackendLayout(explicitRoot, "env");
    }
    return { ...appDataLayout(explicitRoot), source: "env" };
  }

  const explicitBackend = existingDir(env.TRAININGSANALYSE_LOCAL_BACKEND);
  if (explicitBackend && isLocalBackendRoot(explicitBackend)) {
    return localBackendLayout(explicitBackend, "env");
  }

  const pointer = existingDir(readPointer(options.userData));
  if (pointer && isLocalBackendRoot(pointer)) {
    return localBackendLayout(pointer, "pointer");
  }

  for (const candidate of defaultLocalBackendCandidates(options.homeDir)) {
    const backendRoot = existingDir(candidate);
    if (backendRoot && isLocalBackendRoot(backendRoot)) {
      return localBackendLayout(backendRoot, "local-backend");
    }
  }

  return appDataLayout(options.userData);
}

export function persistLocalBackendPointer(userData: string, layout: ResolvedDataLayout): void {
  if (layout.source === "appdata") return;
  if (!isLocalBackendRoot(layout.dataRoot)) return;
  const configDir = path.join(userData, "config");
  fs.mkdirSync(configDir, { recursive: true });
  fs.writeFileSync(path.join(configDir, POINTER_FILENAME), `${layout.dataRoot}\n`, {
    encoding: "utf-8",
  });
}

const PATH_ENV_KEYS = new Set([
  "TRAININGSANALYSE_DATA_DIR",
  "TRAININGSANALYSE_ENV_FILE",
  "TRAININGSANALYSE_LOCAL_BACKEND",
  "DATABASE_URL",
  "DATA_DIR",
  "TOKEN_DIR",
  "FIT_DATA_DIR",
  "CACHE_DIR",
  "LOG_DIR",
  "BACKUP_DIR",
  "EXPORT_DIR",
  "DESKTOP_MODE",
  "SKIP_GARMIN_INIT",
  "ENVIRONMENT",
  "BACKEND_HOST",
  "BACKEND_PORT",
  "CORS_ORIGINS",
]);

export function secretsFromEnvFiles(files: string[]): Record<string, string> {
  const merged: Record<string, string> = {};
  for (const filePath of files) {
    const parsed = readEnvFile(filePath);
    for (const [key, value] of Object.entries(parsed)) {
      if (!value || PATH_ENV_KEYS.has(key)) continue;
      if (!(key in merged)) merged[key] = value;
    }
  }
  return merged;
}
