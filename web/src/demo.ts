import snapshot from "./demo-snapshot.json";

export const demo = import.meta.env.MODE === "demo" ? snapshot : undefined;

export function demoData(data: typeof snapshot, path: string) {
  switch (path) {
    case "/metrics/summary": return data.summary;
    case "/alerts?status=open": return data.alerts;
    case "/stations": return data.health.map(({ station }) => station);
    case "/quality/latest": return data.quality;
  }
  const match = /^\/stations\/([^/]+)\/health$/.exec(path);
  const health = match && data.health.find(({ station }) => station.station_id === decodeURIComponent(match[1]));
  if (health) return health;
  throw new Error(match ? "Station not found." : "No data available in the demo.");
}
