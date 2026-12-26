const TYPE_LABELS: Record<string, string> = {
  running: "Løping",
  trail_running: "Terrengløping",
  treadmill_running: "Tredemølle",
  treadmill: "Tredemølle",
  walking: "Gange",
  hiking: "Fottur",
  cycling: "Sykling",
  road_biking: "Landeveissykling",
  indoor_cycling: "Innesykling",
  virtual_ride: "Virtuell sykling",
  swimming: "Svømming",
  lap_swimming: "Bassengsvømming",
  open_water_swimming: "Åpent vann",
  strength_training: "Styrketrening",
  indoor_rowing: "Romaskin",
  rowing: "Roing",
  yoga: "Yoga",
  hiit: "HIIT",
  other: "Annen aktivitet",
};

export function formatActivityType(typeKey?: string | null, fallback = "Økt"): string {
  if (!typeKey) return fallback;
  const key = typeKey.trim().toLowerCase();
  if (TYPE_LABELS[key]) return TYPE_LABELS[key];
  if (key.includes("trail")) return "Terrengløping";
  if (key.includes("treadmill")) return "Tredemølle";
  if (key.includes("run")) return "Løping";
  if (key.includes("cycl") || key.includes("bik")) return "Sykling";
  if (key.includes("swim")) return "Svømming";
  if (key.includes("walk")) return "Gange";
  if (key.includes("strength")) return "Styrketrening";
  return fallback;
}

export function activityDisplayName(
  activityName?: string | null,
  typeKey?: string | null,
): string {
  const name = (activityName || "").trim();
  if (name && name.toLowerCase() !== (typeKey || "").toLowerCase()) return name;
  return formatActivityType(typeKey, name || "Økt");
}
