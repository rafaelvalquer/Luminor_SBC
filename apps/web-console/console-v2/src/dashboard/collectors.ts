import { useEffect, useState } from "react";
import { APIError, request } from "../../../src/api";
import type { Access } from "../../../src/resources";

const interval = 15_000;
const limit = 12;
type Point<T> = { data: T; observed: string };
type Sample<T> = { points: Point<T>[]; pending?: boolean; status: "loading" | "ready" | "unauthorized" | "unavailable" };
type Loader<T> = (token: string, signal: AbortSignal) => Promise<T>;

export function useSample<T>({ token, expire }: Access, loader: Loader<T>, refresh: number, enabled = true, intervalMs = interval, retained = limit): Sample<T> {
  const [sample, setSample] = useState<Sample<T>>({ points: [], status: "loading" });

  useEffect(() => {
    if (!enabled) return;
    let controller: AbortController | undefined;
    let timer: number | undefined;
    let disposed = false;
    let authorized = true;

    function suspend() {
      controller?.abort();
      controller = undefined;
      window.clearTimeout(timer);
    }

    async function collect() {
      if (document.hidden || disposed || controller || !authorized) return;
      const current = new AbortController();
      controller = current;
      if (retained === 1) setSample((sample) => ({ ...sample, pending: true }));
      let retry = true;
      try {
        const data = await loader(token, current.signal);
        if (!current.signal.aborted) {
          const point = { data, observed: new Date().toISOString() };
          setSample(({ points }) => ({ points: [...points, point].slice(-retained), status: "ready" }));
        }
      } catch (error) {
        if (current.signal.aborted) return;
        if (error instanceof APIError && error.status === 401) {
          retry = false;
          expire();
        } else if (error instanceof APIError && error.status === 403) {
          retry = false;
          authorized = false;
          setSample({ points: [], status: "unauthorized" });
        } else {
          setSample(({ points }) => ({ points, status: "unavailable" }));
        }
      } finally {
        if (controller === current) {
          controller = undefined;
          if (retry && !document.hidden && !disposed) timer = window.setTimeout(collect, intervalMs);
        }
      }
    }

    function visibility() {
      if (document.hidden) suspend();
      else void collect();
    }

    void collect();
    document.addEventListener("visibilitychange", visibility);
    return () => { disposed = true; suspend(); document.removeEventListener("visibilitychange", visibility); };
  }, [token, expire, loader, refresh, enabled, intervalMs, retained]);

  return enabled ? sample : { points: [], status: "unauthorized" };
}

async function metrics(path: "/media/metrics" | "/system/metrics" | "/sip/metrics", token: string, signal: AbortSignal) {
  const response = await fetch(`/api/v1${path}`, {
    headers: { Accept: "text/plain", Authorization: `Bearer ${token}` },
    signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]), cache: "no-store", credentials: "omit", redirect: "error",
  });
  if (!response.ok) throw new APIError(response.status);
  if (!response.headers.get("content-type")?.startsWith("text/plain")) throw new Error("Formato de métricas inválido");
  const body = await response.text();
  if (body.length > 65_536) throw new Error("Amostra muito grande");
  const values = new Map<string, number>();
  for (const line of body.split(/\r?\n/)) {
    const parsed = /^(luminor_sbc_[a-zA-Z0-9_]+(?:\{.*\})?)\s+([0-9]+)$/.exec(line);
    if (!parsed) continue;
    const [, name, value] = parsed;
    const count = Number(value);
    if (values.has(name)) throw new Error("Série duplicada");
    if (Number.isSafeInteger(count)) values.set(name, count);
  }
  return values;
}

export async function collectMedia(token: string, signal: AbortSignal) {
  try {
    const values = await metrics("/media/metrics", token, signal);
    const sessions = values.get("luminor_sbc_rtpengine_sessions");
    if (sessions === undefined) throw new Error("Contagem RTP ausente");
    return { source: "Métricas RTPengine", sessions, partial: false, transcoding: values.get("luminor_sbc_rtpengine_transcoded_media"),
      packetsPerSecond: values.get("luminor_sbc_rtpengine_packets_per_second") };
  } catch (error) {
    if (!(error instanceof APIError) || ![404, 503].includes(error.status)) throw error;
    const results = await request<{ calls: string[]; limit: number; limit_reached: boolean }>("/media/sessions", { token, signal });
    if (!Array.isArray(results.calls) || !Number.isSafeInteger(results.limit) || results.limit <= 0 ||
        results.calls.length > results.limit || typeof results.limit_reached !== "boolean") {
      throw new Error("Lista de sessões inválida");
    }
    return { source: "Inventário RTPengine", sessions: results.calls.length, partial: results.limit_reached, transcoding: undefined, packetsPerSecond: undefined };
  }
}

const cpuModes = ["user", "nice", "system", "idle", "irq", "softirq", "steal"];

export async function collectLinux(token: string, signal: AbortSignal) {
  const values = await metrics("/system/metrics", token, signal);
  const total = values.get("luminor_sbc_linux_memory_total_bytes");
  const available = values.get("luminor_sbc_linux_memory_available_bytes");
  if (total === undefined || available === undefined || total <= 0 || available > total) throw new Error("Memória inválida");
  const cpu = cpuModes.map((mode) => values.get(`luminor_sbc_linux_cpu_ticks_total{mode="${mode}"}`));
  return { used: total - available, total, cpu: cpu.every((n): n is number => n !== undefined) ? cpu : null };
}

export function cpuUsage(previous: number[] | null | undefined, current: number[] | null | undefined) {
  if (!previous || !current) return null;
  const deltas = current.map((value, index) => value - previous[index]);
  if (deltas.some((delta) => delta < 0)) return null;
  const total = deltas.reduce((sum, value) => sum + value, 0);
  return total > 0 ? Math.round((1 - deltas[3] / total) * 100) : null;
}

export async function collectSIP(token: string, signal: AbortSignal) {
  const values = await metrics("/sip/metrics", token, signal);
  return [2, 3, 4, 5, 6].map((category) => {
    const count = values.get(`luminor_sbc_sip_tm_transactions_${category}xx_total`);
    if (count === undefined) throw new Error("Categorias SIP incompletas");
    return { label: `${category}xx`, count };
  });
}
