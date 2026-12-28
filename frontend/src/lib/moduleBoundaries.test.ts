import fs from "fs";
import path from "path";

const SRC = path.join(__dirname, "..");
const ROOTS = ["components", "views", "hooks", "lib", "analysis", "dashboard", "content"];

function walk(dir: string, files: string[] = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, files);
    else if (/\.(ts|tsx)$/.test(entry.name) && !entry.name.includes(".test.")) files.push(full);
  }
  return files;
}

describe("modulgrenser", () => {
  it("gjenbrukbare moduler importerer ikke fra app-ruter", () => {
    const offenders: string[] = [];
    for (const root of ROOTS) {
      for (const file of walk(path.join(SRC, root))) {
        const text = fs.readFileSync(file, "utf8");
        if (/from\s+['"]@\/app\//.test(text)) offenders.push(path.relative(SRC, file));
      }
    }
    expect(offenders).toEqual([]);
  });

  it("visninger kaller ikke Garmin direkte", () => {
    const offenders: string[] = [];
    for (const file of walk(path.join(SRC, "views"))) {
      const text = fs.readFileSync(file, "utf8");
      if (/garminconnect|connect\.garmin|\/api\/heart-rate|get_garmin/i.test(text)) {
        offenders.push(path.relative(SRC, file));
      }
    }
    expect(offenders).toEqual([]);
  });
});
