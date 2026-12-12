// Thin client for the webmodel REST API. The API key lives in sessionStorage for this tab only.
const KEY = "wm.key";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export const auth = {
  get: () => sessionStorage.getItem(KEY) || "",
  set: (k: string) => sessionStorage.setItem(KEY, k.trim()),
  clear: () => sessionStorage.removeItem(KEY),
};

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const r = await fetch(path, { ...init, headers: { Authorization: "Bearer " + auth.get(), ...(init.headers || {}) } });
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const j = await r.json();
      msg = j.error || j.detail || msg;
    } catch {
      /* not JSON */
    }
    if (r.status === 401) window.dispatchEvent(new Event("wm:unauthorized"));
    throw new ApiError(r.status, typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return r;
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await request(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return (await r.json()).result as T;
}

/** Agent-level tools (also readable by viewers where the tool allows it). */
export const call = <T = any>(name: string, args: Record<string, unknown> = {}) => post<T>("/v1/call", { name, arguments: args });
/** Console / admin tools. */
export const admin = <T = any>(name: string, args: Record<string, unknown> = {}) => post<T>("/v1/admin/call", { name, arguments: args });

export async function me(): Promise<{ user: string; user_id: string; tenant: string; role: "admin" | "operator" | "viewer" }> {
  return (await request("/v1/me")).json();
}

export async function health(): Promise<any> {
  return (await fetch("/health")).json();
}

/** Authenticated binary fetch (screenshots, traces, datasets) as an object URL. Caller revokes it. */
export async function blobUrl(path: string): Promise<string> {
  const r = await request(path);
  return URL.createObjectURL(await r.blob());
}

// A live picture of a session, with where its window is on the page ("y,pageHeight,windowHeight" in page pixels).
export async function shotOf(path: string): Promise<{ url: string; scroll: [number, number, number] | null }> {
  const r = await request(path);
  const p = (r.headers.get("X-Wm-Scroll") || "").split(",").map(Number);
  return { url: URL.createObjectURL(await r.blob()), scroll: p.length === 3 && p.every((n) => Number.isFinite(n)) ? [p[0], p[1], p[2]] : null };
}

export async function download(path: string, filename: string) {
  const url = await blobUrl(path);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

export type WmEvent = { event: string; ts: number; [k: string]: any };

/** Server-sent events over fetch (EventSource cannot send the Authorization header). Reconnects by itself. */
export function subscribe(onEvent: (e: WmEvent) => void, onState?: (connected: boolean) => void): () => void {
  let stopped = false;
  let ctl: AbortController | null = null;
  const run = async () => {
    while (!stopped) {
      ctl = new AbortController();
      try {
        const r = await request("/v1/events", { signal: ctl.signal });
        onState?.(true);
        const reader = r.body!.getReader();
        const dec = new TextDecoder();
        let buf = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          let i: number;
          while ((i = buf.indexOf("\n\n")) >= 0) {
            const chunk = buf.slice(0, i);
            buf = buf.slice(i + 2);
            for (const line of chunk.split("\n")) {
              if (line.startsWith("data: ")) {
                try {
                  onEvent(JSON.parse(line.slice(6)));
                } catch {
                  /* ignore malformed frame */
                }
              }
            }
          }
        }
      } catch (e) {
        if (stopped || (e instanceof ApiError && e.status === 401)) return;
      }
      onState?.(false);
      await new Promise((res) => setTimeout(res, 3000));
    }
  };
  run();
  return () => {
    stopped = true;
    ctl?.abort();
  };
}
