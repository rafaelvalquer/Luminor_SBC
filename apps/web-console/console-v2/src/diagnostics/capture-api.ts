import { APIError, request } from "../../../src/api";

export const capturePath = "/packet-captures";
const pcapType = "application/vnd.tcpdump.pcap";

export type CaptureOptions = {
  node: string;
  interfaces: { name: string; addresses: string[]; up: boolean }[];
  profiles: string[];
  allow_full: boolean;
  limits: {
    default_seconds: number; max_seconds: number; default_bytes: number; max_bytes: number;
    retention_seconds: number; total_bytes: number;
  };
};

export type CaptureFilters = {
  source_ip?: string; destination_ip?: string; host_ip?: string; cidr?: string;
  source_port?: number; destination_port?: number; port_from?: number; port_to?: number; protocol?: string;
};

export type CaptureInput = {
  node: string; interface: string; profile: string; duration_seconds: number; max_bytes: number; filters: CaptureFilters;
};

export type Capture = CaptureInput & {
  id: string; owner_id: number; status: string; created_at: string; started_at?: string; ended_at?: string; expires_at?: string;
  size_bytes: number; packets?: number; dropped?: number; reason?: string; downloadable?: boolean;
};

export function captureResource(id: string) {
  if (!/^[a-f0-9]{32}$/.test(id)) throw new Error("Identificador da captura inválido.");
  return `${capturePath}/${id}`;
}

export function collectHistory(token: string, signal: AbortSignal) {
  return request<{ captures: Capture[] | null }>(capturePath, { token, signal });
}

async function captureFetch(path: string, token: string, signal: AbortSignal, method: "GET" | "DELETE", accept: string) {
  const response = await fetch(`/api/v1${path}`, {
    method, headers: { Authorization: `Bearer ${token}`, Accept: accept }, signal,
    cache: "no-store", credentials: "omit", redirect: "error",
  });
  if (!response.ok) {
    await response.body?.cancel().catch(() => {});
    throw new APIError(response.status);
  }
  return response;
}

export async function removeCapture(id: string, token: string, signal: AbortSignal) {
  await captureFetch(captureResource(id), token, AbortSignal.any([signal, AbortSignal.timeout(8000)]), "DELETE", "application/json");
}

type SavePicker = (options: { suggestedName: string }) => Promise<FileSystemFileHandle>;

export async function downloadCapture(capture: Capture, token: string, signal: AbortSignal) {
  const path = `${captureResource(capture.id)}/download`;
  const filename = `luminor-${capture.id}.pcap`;
  const browser = window as Window & { showSaveFilePicker?: SavePicker };
  let file: FileSystemFileHandle | undefined;
  if (browser.showSaveFilePicker) {
    try {
      file = await browser.showSaveFilePicker({ suggestedName: filename });
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return false;
      if (!(error instanceof DOMException && error.name === "SecurityError")) throw error;
    }
  }
  const response = await captureFetch(path, token, signal, "GET", `${pcapType}, application/octet-stream`);
  const type = response.headers.get("Content-Type")?.split(";")[0];
  const expected = capture.size_bytes;
  if (!response.body || (type !== pcapType && type !== "application/octet-stream") || !Number.isSafeInteger(expected) || expected < 24) {
    await response.body?.cancel();
    throw new Error("A API não retornou um PCAP válido para download.");
  }
  let received = 0;
  const checked = response.body.pipeThrough(new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, controller) {
      received += chunk.byteLength;
      if (received > expected) throw new Error("O tamanho do PCAP diverge do histórico.");
      controller.enqueue(chunk);
    },
    flush() {
      if (received !== expected) throw new Error("O download do PCAP foi interrompido.");
    },
  }));
  if (file) {
    await checked.pipeTo(await file.createWritable(), { signal });
    return true;
  }
  const blob = await new Response(checked, { headers: { "Content-Type": pcapType } }).blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  return true;
}
