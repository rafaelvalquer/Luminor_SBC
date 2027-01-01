import { request } from "../../../src/api";

export const hourMs = 60 * 60_000;
export const sampleIntervalMs = 15_000;

export type Metric = "active_calls" | "cpu_percent" | "memory_percent" | "rx_mbps" | "tx_mbps";
type Point = Partial<Record<Metric, number>> & { at: string };
type HealthRow = { id: string; label: string; process: string; probe: string; health: string };
type TrunkRow = { name: string; status: string; probe_revision?: number; sessions?: number; asr?: number };

export type Overview = {
  sampled_at?: string;
  window_start: string;
  points: Point[];
  disk?: { mount: string; used_bytes: number; total_bytes: number };
  interface?: string;
  health: HealthRow[];
  trunks: TrunkRow[];
};

export function measurement(value: unknown, max = Number.MAX_VALUE): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= max;
}

export async function collectOverview(token: string, signal: AbortSignal): Promise<Overview> {
  const report = await request<Overview>("/system/overview", { token, signal });
  if (!report || !Number.isFinite(Date.parse(report.window_start)) ||
      (report.sampled_at !== undefined && !Number.isFinite(Date.parse(report.sampled_at))) ||
      !Array.isArray(report.points) || !Array.isArray(report.health) || !Array.isArray(report.trunks)) {
    throw new Error("Resumo operacional inválido");
  }
  const start = Date.parse(report.window_start);
  const end = start + hourMs;
  const points = report.points.filter((point) => {
    const at = Date.parse(point?.at);
    return at >= start && at <= end;
  }).sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
  return { ...report, points };
}

export function metricValue(point: Point | undefined, metric: Metric): number | undefined {
  const value = point?.[metric];
  return measurement(value, metric.endsWith("_percent") ? 100 : undefined) ? value : undefined;
}

export function lastPoint(report: Overview | undefined) {
  if (!report?.sampled_at) return undefined;
  const sampledAt = Date.parse(report.sampled_at);
  return report.points.find(({ at }) => Date.parse(at) === sampledAt);
}

export function metricHistory(report: Overview | undefined, metric: Metric) {
  if (!report) return [];
  const segments: { offset: number; value: number }[][] = [];
  const start = Date.parse(report.window_start);
  let previous: number | undefined;
  for (const point of report.points) {
    const value = metricValue(point, metric);
    if (value === undefined) {
      previous = undefined;
      continue;
    }
    const offset = Date.parse(point.at) - start;
    if (previous === undefined || offset - previous > sampleIntervalMs * 2) segments.push([]);
    segments.at(-1)?.push({ offset, value });
    previous = offset;
  }
  return segments;
}
