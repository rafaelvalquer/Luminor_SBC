import type { TranscodingEngine } from "./routing-v2-model";

export type Session = {
  access_token: string;
  expires_at: string;
  user: { username: string; role: string };
  password_change_required?: boolean;
};

export type EngineReport = {
  healthy: boolean;
  rtpengine_ng?: string;
  units: { unit: string; load_state?: string; active_state?: string; sub_state?: string }[];
};

export type Revision = {
  id: number;
  description: string;
  created_at: string;
  profile_sha256: string;
  opensips_sha256: string;
};

export type NetworkInventory = {
  interfaces: {
    index: number;
    name: string;
    mtu: number;
    hardware_address?: string;
    flags: string[];
    addresses: { family: string; address: string; prefix_length: number }[];
    vlan?: { id: number; parent?: string };
  }[];
};

export type Simulation = {
  revision_id: number;
  decision: {
    requested_transcoding_engine?: TranscodingEngine;
    original_number: string;
    normalized_number: string;
    ingress_normalization?: { remove_characters: string; number: string; e164?: string | null };
    selected: {
      outbound: string;
      uri: string;
      call_direction?: string;
      manipulation?: {
        replace_prefix?: { from: string; to: string };
        regex_replace?: { pattern: string; replacement: string };
        applied?: boolean;
      };
    } | null;
    discarded: { outbound: string; reason: string }[];
  };
};

export type HeaderChange = {
  header: string;
  before: string[];
  after: string[];
  rule: string | null;
};

export type HeaderSimulation = {
  revision_id: number;
  decision: {
    original: string;
    result: string;
    added: HeaderChange[];
    removed: HeaderChange[];
    changed: HeaderChange[];
    status_mapping?: { before: number; after: number };
    profile_sha256: string;
    artifact_sha256: string;
  };
};

export type CompilerDiagnostic = { field: string; code: string; message: string };

function isCompilerDiagnostic(value: unknown): value is CompilerDiagnostic {
  return !!value && typeof value === "object" &&
    "field" in value && typeof value.field === "string" &&
    "code" in value && typeof value.code === "string" &&
    "message" in value && typeof value.message === "string";
}

export class APIError extends Error {
  constructor(
    readonly status: number,
    readonly details: string[] = [],
    readonly diagnostics: CompilerDiagnostic[] = [],
  ) {
    super(
      {
        400: "Confira os dados informados.",
        401: "Credenciais inválidas ou sessão expirada.",
        403: "Seu papel não tem permissão para esta operação.",
        404: "O registro solicitado não foi encontrado.",
        409: "A revisão diverge da configuração compilada.",
        410: "Esta captura expirou pela política de retenção.",
        422: "A API rejeitou os dados informados.",
        429: "Aguarde um instante antes de tentar novamente.",
        503: "O serviço solicitado está indisponível.",
      }[status] ?? "A requisição não pôde ser concluída.",
    );
  }
}

type RequestOptions = {
  token?: string;
  body?: object;
  method?: "POST" | "PUT";
  signal?: AbortSignal;
  timeoutMs?: number;
  validationDetails?: boolean;
  includeErrorReason?: boolean;
};

async function requestResponse(path: string, options: RequestOptions, accept = "application/json"): Promise<Response> {
  const headers = new Headers({ Accept: accept });
  if (options.token) headers.set("Authorization", `Bearer ${options.token}`);
  if (options.body) headers.set("Content-Type", "application/json");
  const timeout = AbortSignal.timeout(options.timeoutMs ?? 8000);
  const response = await fetch(`/api/v1${path}`, {
    method: options.method,
    headers,
    body: options.body ? JSON.stringify(options.body) : undefined,
    signal: options.signal
      ? AbortSignal.any([options.signal, timeout])
      : timeout,
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
  });
  if (!response.ok) {
    const details: string[] = [];
    let diagnostics: CompilerDiagnostic[] = [];
    if ((response.status === 422 && options.validationDetails) || (options.includeErrorReason &&
        [400, 409, 422, 503].includes(response.status))) {
      const payload: unknown = await response.json().catch(() => null);
      if (payload && typeof payload === "object" && "errors" in payload && Array.isArray(payload.errors)) {
        details.push(...payload.errors.filter((entry): entry is string => typeof entry === "string"));
      }
      if (payload && typeof payload === "object" && "diagnostics" in payload && Array.isArray(payload.diagnostics)) {
        diagnostics = payload.diagnostics.filter(isCompilerDiagnostic).slice(0, 8);
      }
      if (options.includeErrorReason && payload && typeof payload === "object" &&
          "error" in payload && typeof payload.error === "string") {
        details.push(payload.error.slice(0, 512));
      }
    }
    throw new APIError(response.status, details, diagnostics);
  }
  return response;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await requestResponse(path, options);
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

type FileRequestOptions = { token: string; signal?: AbortSignal };

async function requestFile(path: string, options: FileRequestOptions, mimeType: string): Promise<Blob> {
  const response = await requestResponse(path, options, mimeType);
  if (response.status !== 200 || response.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== mimeType) {
    throw new Error("Unexpected export response");
  }
  return response.blob();
}

export function requestJSONFile(path: string, options: FileRequestOptions): Promise<Blob> {
  return requestFile(path, options, "application/json");
}

export function requestCSVFile(path: string, options: FileRequestOptions): Promise<Blob> {
  return requestFile(path, options, "text/csv");
}
