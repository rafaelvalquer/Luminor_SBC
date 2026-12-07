import { useEffect, useState } from "react";
import type { Access } from "./resources";

const fields = [
  ["sessions", "Total de sessões no relay"],
  ["transcoded_media", "Mídias em transcodificação"],
  ["packets_per_second", "Pacotes por segundo"],
  ["bytes_per_second", "Bytes por segundo"],
  ["relayed_packets", "Pacotes encaminhados"],
  ["relay_errors", "Erros de encaminhamento"],
  ["rejected_sessions", "Sessões recusadas"],
] as const;

type Statistics = Record<(typeof fields)[number][0], number>;
type Status = "waiting" | "paused" | "unavailable" | "forbidden";
type Telemetry = { status: Status } | { status: "live"; statistics: Statistics };
const number = new Intl.NumberFormat("pt-BR");
const pause = 1000;
const maxRetry = 15000;
const maxEventLength = 4096;

function readStatistics(data: string): Statistics {
  const value: unknown = JSON.parse(data);
  if (!value || typeof value !== "object" || !fields.every(([key]) => {
    const metric = (value as Record<string, unknown>)[key];
    return typeof metric === "number" && Number.isSafeInteger(metric) && metric >= 0;
  })) throw new Error("Invalid media statistics");
  return value as Statistics;
}

async function* telemetryEvents(body: ReadableStream<Uint8Array>) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      for (let boundary = /\r?\n\r?\n/.exec(buffer); boundary; boundary = /\r?\n\r?\n/.exec(buffer)) {
        if (boundary.index > maxEventLength) throw new Error("Media statistics event too large");
        let event = "";
        const data: string[] = [];
        for (const line of buffer.slice(0, boundary.index).split(/\r?\n/)) {
          if (line.startsWith("event:")) event = line.slice(6).replace(/^ /, "");
          if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
        }
        buffer = buffer.slice(boundary.index + boundary[0].length);
        if (event && data.length) yield { event, data: data.join("\n") };
      }
      if (buffer.length > maxEventLength) throw new Error("Media statistics event too large");
    }
  } finally {
    reader.releaseLock();
  }
}

function useMediaTelemetry({ token, expire }: Access) {
  const [telemetry, setTelemetry] = useState<Telemetry>({ status: "waiting" });

  useEffect(() => {
    let connection: AbortController | undefined;
    let scheduled: number | undefined;
    let terminal = false;
    let retry = pause;

    function stop() {
      window.clearTimeout(scheduled);
      connection?.abort();
      connection = undefined;
    }

    async function connect() {
      const stream = new AbortController();
      connection = stream;
      let hasSample = false;

      function authorize(status: number) {
        if (status !== 401 && status !== 403) return true;
        terminal = true;
        if (status === 401) expire();
        else setTelemetry({ status: "forbidden" });
        return false;
      }

      try {
        const response = await fetch("/api/v1/media/metrics/stream", {
          headers: { Accept: "text/event-stream", Authorization: `Bearer ${token}` },
          signal: AbortSignal.any([stream.signal, AbortSignal.timeout(45000)]),
          cache: "no-store",
          credentials: "omit",
          redirect: "error",
        });
        if (stream.signal.aborted || !authorize(response.status)) return;
        if (!response.ok || !response.headers.get("content-type")?.startsWith("text/event-stream") || !response.body) {
          throw new Error("Media statistics stream unavailable");
        }

        for await (const { event, data } of telemetryEvents(response.body)) {
          if (stream.signal.aborted) return;
          if (event === "unauthorized" || event === "forbidden") {
            authorize(event === "unauthorized" ? 401 : 403);
            return;
          }
          if (event === "statistics") {
            setTelemetry({ status: "live", statistics: readStatistics(data) });
            hasSample = true;
            retry = pause;
          } else if (event === "unavailable") {
            setTelemetry({ status: "unavailable" });
            hasSample = false;
          }
        }
      } catch {
        hasSample = false;
      } finally {
        if (!stream.signal.aborted && !terminal) {
          if (!hasSample) setTelemetry({ status: "unavailable" });
          scheduled = window.setTimeout(() => { void connect(); }, retry);
          if (!hasSample) retry = Math.min(retry * 2, maxRetry);
        }
        stream.abort();
      }
    }

    function visibilityChanged() {
      stop();
      if (terminal) return;
      if (document.hidden) setTelemetry({ status: "paused" });
      else {
        setTelemetry({ status: "waiting" });
        void connect();
      }
    }

    document.addEventListener("visibilitychange", visibilityChanged);
    visibilityChanged();
    return () => {
      stop();
      document.removeEventListener("visibilitychange", visibilityChanged);
    };
  }, [token, expire]);

  return telemetry;
}

const messages: Record<Status, string> = {
  waiting: "Aguardando a primeira amostra…",
  paused: "Atualização pausada enquanto a aba está oculta.",
  unavailable: "Telemetria de mídia indisponível. A conexão será restabelecida automaticamente.",
  forbidden: "Sua sessão perdeu a permissão de leitura de mídia.",
};

export function MediaTelemetry({ access }: { access: Access }) {
  const telemetry = useMediaTelemetry(access);
  return (
    <section className="panel telemetry" aria-labelledby="metrics-title">
      <h2 id="metrics-title">Telemetria de mídia</h2>
      {telemetry.status === "live" ? (
        <dl>{fields.map(([key, label]) => (
          <div key={key}>
            <dt>{label}</dt>
            <dd>{number.format(telemetry.statistics[key])}</dd>
          </div>
        ))}</dl>
      ) : <p className="muted" role="status">{messages[telemetry.status]}</p>}
    </section>
  );
}
