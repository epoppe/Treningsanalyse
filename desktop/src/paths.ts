import { app } from "electron";
import path from "path";
import fs from "fs";
import {
  packagedBackendExe,
  packagedBundledNode,
  packagedFrontendDir,
  packagedFrontendServer,
} from "./packaged-paths";
import { ensureDesktopConfigEnv } from "./config-env";
import {
  persistLocalBackendPointer,
  resolveDataLayout,
  secretsFromEnvFiles,
  type DataSource,
} from "./local-data";

export type AppPaths = {
  userData: string;
  dataRoot: string;
  dataSource: DataSource;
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
  resourcesRoot: string;
  backendExe: string;
  frontendDir: string;
  frontendServer: string;
  bundledNode: string | null;
};

export {
  PACKAGED_BACKEND_DIR,
  PACKAGED_BACKEND_EXE,
  packagedBackendExe,
  packagedBundledNode,
  packagedFrontendDir,
  packagedFrontendServer,
} from "./packaged-paths";

export function isDev(): boolean {
  return !app.isPackaged;
}

/**
 * Fail fast if packaged resources are missing (avoids 120s health timeout).
 * No-op in development.
 */
export function assertPackagedResources(paths: AppPaths): void {
  if (isDev()) return;

  const required: Array<{ label: string; filePath: string }> = [
    { label: "Backend executable", filePath: paths.backendExe },
    { label: "Frontend server", filePath: paths.frontendServer },
  ];

  // Windows CI bundles node.exe; Electron-as-Node is a fallback but node.exe is expected in packages.
  if (process.platform === "win32") {
    required.push({
      label: "Bundled Node runtime (node.exe)",
      filePath: paths.bundledNode ?? packagedBundledNode(paths.frontendDir),
    });
  }

  const missing = required.filter(({ filePath }) => !fs.existsSync(filePath));
  if (missing.length === 0) return;

  const detail = missing
    .map(({ label, filePath }) => `- ${label}:\n  ${filePath}`)
    .join("\n");
  throw new Error(
    `Packaged resources missing (installer/build layout broken):\n${detail}`,
  );
}

export function resolveAppPaths(): AppPaths {
  const userData = app.getPath("userData");
  const layout = resolveDataLayout({ userData });
  const {
    dataRoot,
    dataDir,
    tokenDir,
    fitDir,
    cacheDir,
    logDir,
    backupDir,
    exportDir,
    configDir,
    databaseFile,
    extraEnvFiles,
  } = layout;

  for (const dir of [
    dataDir,
    tokenDir,
    fitDir,
    cacheDir,
    logDir,
    backupDir,
    exportDir,
    configDir,
    path.join(userData, "config"),
    path.join(userData, "logs"),
  ]) {
    fs.mkdirSync(dir, { recursive: true });
  }

  persistLocalBackendPointer(userData, layout);

  // AppData-oppsett får en tom mal første gang. Eksisterende lokal backend-.env overskrives aldri.
  const configEnvFile = fs.existsSync(layout.configEnvFile)
    ? layout.configEnvFile
    : ensureDesktopConfigEnv(
        layout.source === "appdata" ? configDir : path.join(userData, "config"),
      );

  const resourcesRoot = isDev()
    ? path.resolve(__dirname, "..", "..", "dist", "desktop")
    : process.resourcesPath;

  const backendExe = isDev()
    ? path.resolve(__dirname, "..", "..", "backend")
    : packagedBackendExe(resourcesRoot);

  const frontendDir = isDev()
    ? path.resolve(__dirname, "..", "..", "frontend")
    : packagedFrontendDir(resourcesRoot);

  const frontendServer = isDev()
    ? path.join(frontendDir, "node_modules", "next", "dist", "bin", "next")
    : packagedFrontendServer(frontendDir);

  const bundledNodePath = packagedBundledNode(frontendDir);
  const bundledNode =
    !isDev() && process.platform === "win32" && fs.existsSync(bundledNodePath)
      ? bundledNodePath
      : null;

  return {
    userData,
    dataRoot,
    dataSource: layout.source,
    dataDir,
    tokenDir,
    fitDir,
    cacheDir,
    logDir,
    backupDir,
    exportDir,
    configDir,
    configEnvFile,
    extraEnvFiles,
    databaseFile,
    resourcesRoot,
    backendExe,
    frontendDir,
    frontendServer,
    bundledNode,
  };
}

export function sqliteUrlForFile(dbPath: string): string {
  return "sqlite:///" + path.resolve(dbPath).replace(/\\/g, "/");
}

export function buildBackendEnv(paths: AppPaths, apiPort: number): NodeJS.ProcessEnv {
  const secrets = secretsFromEnvFiles([
    ...paths.extraEnvFiles,
    paths.configEnvFile,
    path.join(paths.userData, "config", ".env"),
  ]);
  const merged: NodeJS.ProcessEnv = { ...process.env };
  for (const [key, value] of Object.entries(secrets)) {
    if (!merged[key]) merged[key] = value;
  }
  return {
    ...merged,
    TRAININGSANALYSE_DATA_DIR: paths.dataRoot,
    TRAININGSANALYSE_ENV_FILE: paths.configEnvFile,
    DATABASE_URL: sqliteUrlForFile(paths.databaseFile),
    TOKEN_DIR: paths.tokenDir,
    DATA_DIR: paths.dataDir,
    FIT_DATA_DIR: paths.fitDir,
    CACHE_DIR: paths.cacheDir,
    LOG_DIR: paths.logDir,
    BACKUP_DIR: paths.backupDir,
    EXPORT_DIR: paths.exportDir,
    DESKTOP_MODE: "true",
    SKIP_GARMIN_INIT: "true",
    ENVIRONMENT: "desktop",
    BACKEND_HOST: "127.0.0.1",
    BACKEND_PORT: String(apiPort),
    CORS_ORIGINS: `http://127.0.0.1:${apiPort},http://localhost:${apiPort}`,
    PYTHONUNBUFFERED: "1",
  };
}
