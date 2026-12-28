const LOAD_METRICS = ["fitness.ctl", "fitness.atl", "fitness.tsb"];
const RECOVERY_METRICS = ["cardio.hrv", "cardio.rhr", "sleep.", "cardio.hrv_7d", "cardio.rhr_7d"];

function first(value: string | string[] | undefined): string {
  if (Array.isArray(value)) return value[0] || "";
  return value || "";
}

function appendParams(path: string, params: URLSearchParams, hash = ""): string {
  const mapped = new URL(path, "http://local.test");
  params.forEach((value, key) => {
    if (!mapped.searchParams.has(key)) mapped.searchParams.set(key, value);
  });
  const anchor = hash.startsWith("#") ? hash : hash ? `#${hash}` : "";
  return `${mapped.pathname}${mapped.search}${anchor}`;
}

function copyExcept(source: URLSearchParams, skip: string[]): URLSearchParams {
  const next = new URLSearchParams();
  source.forEach((value, key) => {
    if (!skip.includes(key) && value) next.set(key, value);
  });
  return next;
}

export const LEGACY_PATH_MAP: Record<string, string> = {
  "/formutvikling": "/analyse/form?visning=formutvikling",
  "/vo2max": "/analyse/form?visning=vo2max",
  "/ukesanalyse": "/analyse/form?visning=lopsokonomi",
  "/analyse/lopsokonomi": "/analyse/form?visning=lopsokonomi",
  "/rekorder": "/analyse/form?visning=rekorder",
  "/training-stress": "/analyse/belastning?visning=training-stress",
  "/statistikk": "/analyse/belastning?visning=statistikk",
  "/analytics": "/analyse/belastning?visning=avansert",
  "/training-status": "/analyse/belastning?visning=treningsstatus",
  "/hrv": "/analyse/restitusjon?visning=hrv",
  "/sovn": "/analyse/restitusjon?visning=sovn",
  "/body-battery": "/analyse/restitusjon?visning=body-battery",
  "/stress": "/analyse/restitusjon?visning=stress",
  "/daglig-readiness": "/analyse/restitusjon?visning=dagsform",
  "/sammenhenger": "/analyse/sammenhenger?visning=faktorer",
};

export function mapLegacyPath(pathname: string, search = ""): string | null {
  const target = LEGACY_PATH_MAP[pathname];
  if (!target) return null;
  const incoming = new URLSearchParams(search.startsWith("?") ? search.slice(1) : search);
  const mapped = new URL(target, "http://local.test");
  incoming.forEach((value, key) => {
    if (!mapped.searchParams.has(key)) mapped.searchParams.set(key, value);
  });
  return `${mapped.pathname}${mapped.search}`;
}

export function mapLegacyAnalyseQuery(
  searchParams: Record<string, string | string[] | undefined> | URLSearchParams,
  hash = "",
): string | null {
  const get = (key: string) => {
    if (searchParams instanceof URLSearchParams) return searchParams.get(key) || "";
    return first(searchParams[key]);
  };
  const tab = get("tab");
  if (!tab) return null;

  const source = searchParams instanceof URLSearchParams
    ? searchParams
    : new URLSearchParams(
      Object.entries(searchParams).flatMap(([key, value]) => {
        const item = first(value);
        return item ? [[key, item]] : [];
      }),
    );
  const rest = copyExcept(source, ["tab"]);
  const metrics = get("metrics");

  if (tab === "datakvalitet") return appendParams("/data/kvalitet", rest, hash);
  if (tab === "coaching") return appendParams("/analyse/coaching", rest, hash);
  if (tab === "sammenhenger") return appendParams("/analyse/sammenhenger", rest, hash);
  if (tab === "personlig") return appendParams("/analyse/form", rest, hash);
  if (tab === "historikk") return appendParams("/analyse/belastning?visning=historikk", rest, hash);
  if (tab === "utvikling") {
    const metricList = metrics.split(",").map((item) => item.trim()).filter(Boolean);
    const load = metricList.some((metric) => LOAD_METRICS.some((key) => metric.startsWith(key)));
    const recovery = metricList.some((metric) => RECOVERY_METRICS.some((key) => metric.startsWith(key) || metric.includes(key)));
    if (recovery) return appendParams("/analyse/restitusjon", rest, hash);
    if (load) return appendParams("/analyse/belastning", rest, hash);
    rest.set("visning", "utvikling");
    return appendParams("/analyse/form", rest, hash);
  }
  return hash ? `/analyse${hash.startsWith("#") ? hash : `#${hash}`}` : "/analyse";
}

export function isLegacyLoop(from: string, to: string): boolean {
  return from === to || Boolean(LEGACY_PATH_MAP[to.split("?")[0]]);
}
