import { useEffect, useState, type ReactNode } from "react";
import { APIError, request } from "./api";

type Resource<T> = { data: T } | { error: string; status?: number } | null;
export type Access = { token: string; expire: () => void };

export function errorMessage(error: unknown) {
  return error instanceof APIError ? error.message : "Não foi possível acessar a Management API.";
}

export function useResource<T>({ token, expire }: Access, path: string | null, refresh = 0) {
  const [result, setResult] = useState<{ path: string; refresh: number; resource: Resource<T> } | null>(null);
  useEffect(() => {
    setResult(null);
    if (path === null) return;
    const controller = new AbortController();
    request<T>(path, { token, signal: controller.signal }).then(
      (data) => { if (!controller.signal.aborted) setResult({ path, refresh, resource: { data } }); },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        if (error instanceof APIError && error.status === 401) expire();
        else setResult({ path, refresh, resource: { error: errorMessage(error), status: error instanceof APIError ? error.status : undefined } });
      },
    );
    return () => controller.abort();
  }, [token, expire, path, refresh]);
  return result?.path === path && result.refresh === refresh ? result.resource : null;
}

export function Data<T>({ resource, children }: { resource: Resource<T>; children: (data: T) => ReactNode }) {
  if (!resource) return <p className="muted" role="status">Carregando…</p>;
  if ("error" in resource) return <p className="error" role="alert">{resource.error}</p>;
  return children(resource.data);
}
