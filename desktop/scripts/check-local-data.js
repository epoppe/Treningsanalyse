/**
 * Unit tests for local database / .env discovery (runs against compiled dist/).
 * Usage (from desktop/): npm run build && node scripts/check-local-data.js
 */
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const {
  appDataLayout,
  isLocalBackendRoot,
  localBackendLayout,
  parseEnvFile,
  resolveDataLayout,
  secretsFromEnvFiles,
} = require("../dist/local-data");

function withTempDir(fn) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ta-local-data-"));
  try {
    return fn(dir);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

function writeUsableDb(filePath) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, Buffer.alloc(2048, 1));
}

function testParseEnvFile() {
  const parsed = parseEnvFile(`
# comment
GARMIN_EMAIL=runner@example.com
FROST_CLIENT_ID="abc"
EMPTY=
`);
  assert.strictEqual(parsed.GARMIN_EMAIL, "runner@example.com");
  assert.strictEqual(parsed.FROST_CLIENT_ID, "abc");
  assert.strictEqual(parsed.EMPTY, "");
}

function testPrefersLocalBackendOverAppData() {
  withTempDir((tmp) => {
    const userData = path.join(tmp, "appdata");
    const backend = path.join(tmp, "backend");
    writeUsableDb(path.join(userData, "data", "treningsanalyse.db"));
    writeUsableDb(path.join(backend, "data", "treningsanalyse.db"));
    fs.writeFileSync(path.join(backend, ".env"), "GARMIN_EMAIL=local@example.com\nDATABASE_URL=sqlite:///ignore.db\n");

    const layout = resolveDataLayout({
      userData,
      env: {},
      homeDir: tmp,
    });
    // homeDir candidates do not match tmp/backend; pointer/local path unused.
    assert.strictEqual(layout.source, "appdata");

    const pointed = resolveDataLayout({
      userData,
      env: { TRAININGSANALYSE_LOCAL_BACKEND: backend },
      homeDir: tmp,
    });
    assert.strictEqual(pointed.source, "env");
    assert.strictEqual(pointed.databaseFile, path.join(backend, "data", "treningsanalyse.db"));
    assert.strictEqual(pointed.configEnvFile, path.join(backend, ".env"));
    assert.strictEqual(pointed.tokenDir, path.join(backend, "tokens"));
    assert.ok(isLocalBackendRoot(backend));
  });
}

function testKnownHomeCandidate() {
  withTempDir((tmp) => {
    const userData = path.join(tmp, "appdata");
    const backend = path.join(tmp, "AI_Projects", "Treningsanalyse", "Treningsanalyse", "backend");
    writeUsableDb(path.join(userData, "data", "treningsanalyse.db"));
    writeUsableDb(path.join(backend, "data", "treningsanalyse.db"));
    const layout = resolveDataLayout({ userData, env: {}, homeDir: tmp });
    assert.strictEqual(layout.source, "local-backend");
    assert.strictEqual(layout.dataRoot, backend);
  });
}

function testSecretsSkipPathKeys() {
  withTempDir((tmp) => {
    const envFile = path.join(tmp, ".env");
    fs.writeFileSync(
      envFile,
      "GARMIN_EMAIL=a@example.com\nDATABASE_URL=sqlite:///nope.db\nFROST_CLIENT_ID=frost\n",
    );
    const secrets = secretsFromEnvFiles([envFile]);
    assert.strictEqual(secrets.GARMIN_EMAIL, "a@example.com");
    assert.strictEqual(secrets.FROST_CLIENT_ID, "frost");
    assert.strictEqual(secrets.DATABASE_URL, undefined);
  });
}

function testLayouts() {
  const appdata = appDataLayout("C:/data/app");
  assert.ok(appdata.databaseFile.endsWith(path.join("data", "treningsanalyse.db")));
  const backend = localBackendLayout("C:/repo/backend", "local-backend");
  assert.ok(backend.fitDir.endsWith(path.join("data", "fit")));
}

testParseEnvFile();
testPrefersLocalBackendOverAppData();
testKnownHomeCandidate();
testSecretsSkipPathKeys();
testLayouts();
console.log("check-local-data.js: OK");
