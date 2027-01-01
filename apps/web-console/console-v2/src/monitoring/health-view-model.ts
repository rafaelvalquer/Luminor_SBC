import type { HealthSnapshot } from "../../../src/health-intelligence";
import { hourMs, sampleIntervalMs, type Overview } from "../dashboard/overview-data";

export type History = HealthSnapshot;
export type HealthEvent = History["history"][number];
export type HealthService = Overview["health"][number];
export type HealthOverall = "healthy" | "warning" | "danger" | "partial" | "unknown";

const freshnessMs = 2 * sampleIntervalMs;
const overviewServices = ["opensips", "standard", "w2", "api", "agent", "postgresql"];
const incidentUnits = new Map([
  ["opensips", "luminor-sbc-signaling.service"],
  ["media", "luminor-sbc-media.service"],
  ["w2", "luminor-sbc-media.service"],
  ["standard", "luminor-sbc-media-standard.service"],
  ["api", "luminor-sbc-api.service"],
  ["agent", "luminor-sbc-agent.service"],
  ["postgresql", "postgresql@17-main.service"],
]);

export const healthPeriods = [
  { value: 1, label: "Última hora" },
  { value: 24, label: "Últimas 24 horas" },
  { value: 168, label: "Últimos 7 dias" },
  { value: 720, label: "Últimos 30 dias" },
] as const;

function timestamp(value?: string) {
  return value && !value.startsWith("0001-") ? Date.parse(value) : NaN;
}

function freshAt(sample: number, now: number) {
  const age = now - sample;
  return age >= 0 && age <= freshnessMs;
}

export function isHealthFailure(service: HealthService) {
  return service.health === "degraded" || service.health === "unavailable";
}

export function healthSummary(overview: Overview | undefined, history: History | undefined, now: number) {
  const sample = timestamp(overview?.sampled_at);
  const fresh = freshAt(sample, now);
  const sampledAt = Number.isFinite(sample) && sample <= now ? overview?.sampled_at : undefined;
  const rows = Array.isArray(overview?.health) ? overview.health : [];
  const healthy = rows.filter((row) => row.health === "healthy").length;
  const failed = rows.filter(isHealthFailure);
  const disabled = rows.filter((row) => row.health === "disabled").length;
  const unknown = rows.length - healthy - failed.length - disabled;
  let overall: HealthOverall = "unknown";
  if (fresh && rows.length) {
    if (failed.some((row) => row.health === "unavailable")) overall = "danger";
    else if (failed.length) overall = "warning";
    else if (healthy) overall = unknown || !overviewServices.every((id) => rows.some((row) => row.id === id)) ? "partial" : "healthy";
  }
  const incidents = history?.operations?.incidents;
  const openIncidents = Array.isArray(incidents) ? incidents.filter((item) => item.status === "open").length : undefined;
  return {
    overall, fresh, rows, healthy, failed, disabled, unknown, sampledAt, openIncidents,
    historyStale: history?.stale === true,
    storageUnavailable: history?.operations?.storage_available === false,
    historyTruncated: history?.operations?.incidents_truncated === true,
  };
}

export function failureSince(service: HealthService, history: History | undefined, sampledAt?: string): string | undefined {
  if (!isHealthFailure(service) || !history || history.stale) return undefined;
  const unit = incidentUnits.get(service.id) ?? service.id;
  const sample = timestamp(sampledAt);
  const observation = timestamp(history.observed_at);
  if (!(Math.abs(sample - observation) <= freshnessMs) || !Array.isArray(history.operations?.incidents)) return undefined;
  const matches = history.operations.incidents.filter((item) => {
    if (item.unit !== unit || item.status !== "open") return false;
    const started = timestamp(item.started_at);
    const last = timestamp(item.last_occurrence_at);
    return started <= sample && started <= last && freshAt(last, observation) &&
      Math.abs(last - sample) <= freshnessMs;
  });
  return matches.length === 1 ? matches[0].started_at : undefined;
}

export function healthEventKey(event: HealthEvent): string {
  // Preserve the precision of the timestamps sent by the server.
  return JSON.stringify([event.kind, event.unit ?? "", event.observed_at, event.previous_observed_at ?? "",
    event.previous ?? "", event.current ?? "", event.reason, event.assessment?.state ?? "", event.assessment?.phase ?? ""]);
}

export function healthTimeline(history: History | undefined, periodHours: number, now: number) {
  const from = now - periodHours * hourMs;
  const series = history ? [history, history.standard_media, history.transcoding].filter((item) => item !== undefined) : [];
  const seen = new Set<string>();
  const events = series.flatMap((item) => Array.isArray(item.history) ? item.history : []).filter((event) => {
    const observed = timestamp(event.observed_at);
    if (!(observed >= from && observed <= now)) return false;
    const key = healthEventKey(event);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  }).sort((left, right) => timestamp(right.observed_at) - timestamp(left.observed_at));

  const truncated = series.some((item) => item.history_truncated);
  const stale = history?.stale === true;
  const storageUnavailable = series.some((item) => item.storage_available === false);
  const availability = history?.operations?.availability;
  const observedUnits = new Set(series.flatMap((item) => item.components ?? []).map((item) => item.unit));
  // Event retention alone cannot prove continuous observations across the requested window.
  const fullWindow = observedUnits.size > 0 && Array.isArray(availability) && [...observedUnits].every((unit) =>
    availability.some((entry) => entry.unit === unit && timestamp(entry.from) <= from &&
      freshAt(timestamp(entry.through), now) && entry.unknown_ms === 0)
  );
  const partial = !fullWindow || truncated || stale || storageUnavailable ||
    events.some((event) => event.kind === "observation_gap");
  return { events, partial, truncated, stale, storageUnavailable };
}
