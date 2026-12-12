import { ReactNode, useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle, Ban, Check, CheckCircle2, ChevronLeft, ChevronRight, CircleDashed, Clock, Copy, Hand, Loader2, MinusCircle,
  PencilLine, X, XCircle, Search as SearchIcon, Info as InfoIcon,
} from "lucide-react";
import { blobUrl } from "./api";
import { t, useLang } from "./i18n";

// ---------------------------------------------------------------- async data
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | undefined>();
  const [error, setError] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const seq = useRef(0);
  const reload = useCallback(async (quiet = false) => {
    const n = ++seq.current;
    if (!quiet) setLoading(true);
    try {
      const d = await fn();
      if (n === seq.current) {
        setData(d);
        setError("");
      }
    } catch (e: any) {
      if (n === seq.current) setError(e.message || String(e));
    } finally {
      if (n === seq.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    reload();
  }, [reload]);
  return { data, error, loading, reload, setData };
}

/** Re-run `fn` when the server reports a change of one of these kinds (see /v1/events). */
export function useLive(kinds: string[], fn: () => void) {
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    const h = (e: Event) => {
      const d = (e as CustomEvent).detail;
      if (kinds.includes(d.event) || kinds.includes("*")) ref.current();
    };
    window.addEventListener("wm:event", h);
    return () => window.removeEventListener("wm:event", h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kinds.join(",")]);
}

// ---------------------------------------------------------------- toasts
type Toast = { id: number; text: string; err?: boolean };
let pushToast: (t: Toast) => void = () => {};
let toastId = 0;
export const toast = (text: string, err = false) => pushToast({ id: ++toastId, text, err });
export const fail = (e: any) => toast(e?.message || String(e), true);

export function Toasts() {
  const [items, setItems] = useState<Toast[]>([]);
  useEffect(() => {
    pushToast = (x) => {
      setItems((a) => [...a.slice(-3), x]);
      setTimeout(() => setItems((a) => a.filter((y) => y.id !== x.id)), x.err ? 9000 : 4000);
    };
  }, []);
  return (
    <div className="toasts" role="status" aria-live="polite">
      {items.map((x) => (
        <div key={x.id} className={"toast" + (x.err ? " err" : "")}>
          {x.err ? <AlertTriangle size={15} color="var(--critical)" /> : <Check size={15} color="var(--good)" />}
          <span className="grow">{x.text}</span>
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- state badge
const STATE: Record<string, [string, any]> = {
  succeeded: ["good", CheckCircle2], ok: ["good", CheckCircle2], approved: ["good", CheckCircle2], published: ["good", CheckCircle2],
  active: ["good", CheckCircle2], changed: ["warning", AlertTriangle],
  failed: ["critical", XCircle], error: ["critical", XCircle], rejected: ["critical", XCircle], missed: ["serious", AlertTriangle],
  needs_approval: ["warning", Clock], pending: ["warning", Clock], queued: ["neutral", CircleDashed], needs_human: ["warning", Hand], needs_agent: ["warning", Hand],
  running: ["accent", Loader2], draft: ["neutral", PencilLine], cancelled: ["neutral", Ban], expired: ["neutral", MinusCircle],
  used: ["neutral", Check], disabled: ["neutral", Ban], skipped: ["neutral", MinusCircle], superseded: ["neutral", MinusCircle],
  closed: ["neutral", Check],
};
const STATE_WORD: Record<string, string> = {
  closed: "已結束", succeeded: "成功", ok: "正常", approved: "已批准", published: "已發布", active: "進行中", changed: "有變更", failed: "失敗", error: "出錯",
  rejected: "已拒絕", missed: "已錯過", needs_approval: "待審批", pending: "待審批", queued: "排隊中", needs_human: "待人工處理", needs_agent: "等 agent 處理",
  running: "運行中", draft: "草稿", cancelled: "已取消", expired: "已過期", used: "已使用", disabled: "已停用", skipped: "已跳過",
  superseded: "已被取代",
};
export function Badge({ status, label }: { status: string; label?: string }) {
  useLang();
  const key = (status || "").split(":")[0].trim();
  const [tone, Icon] = STATE[key] || ["neutral", CircleDashed];
  return (
    <span className={"badge " + tone} title={status}>
      <Icon size={13} className={key === "running" ? "spin" : ""} />
      {label || t(STATE_WORD[key] || key || "—")}
    </span>
  );
}

// ---------------------------------------------------------------- small pieces
export function Btn(p: {
  children?: ReactNode; onClick?: () => void | Promise<void>; kind?: "primary" | "danger" | "ghost"; sm?: boolean; icon?: boolean;
  disabled?: boolean; title?: string; type?: "button" | "submit"; "aria-label"?: string;
}) {
  const [busy, setBusy] = useState(false);
  const click = async () => {
    if (!p.onClick) return;
    try {
      setBusy(true);
      await p.onClick();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <button type={p.type || "button"} className={["btn", p.kind, p.sm && "sm", p.icon && "icon"].filter(Boolean).join(" ")}
      disabled={p.disabled || busy} onClick={p.type === "submit" ? undefined : click} title={p.title} aria-label={p["aria-label"] || p.title}>
      {busy ? <Loader2 size={14} className="spin" /> : p.children}
    </button>
  );
}

// Explanations live behind a small "i": the page shows what there is to do, the reasons are one hover away.
export function Hint({ text }: { text: string }) {
  return (
    <span className="info" tabIndex={0} role="note" aria-label={text}>
      <InfoIcon size={13} />
      <span className="info-pop">{text}</span>
    </span>
  );
}

export function Panel({ title, actions, children, flush, hint }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; flush?: boolean; hint?: string }) {
  return (
    <section className="panel">
      {(title || actions) && (
        <div className="panel-head">
          <h2>{title}{hint && <Hint text={hint} />}</h2>
          {actions}
        </div>
      )}
      {flush ? children : <div className="panel-body">{children}</div>}
    </section>
  );
}

export function Empty({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="empty">
      <b>{title}</b>
      {hint}
    </div>
  );
}

export function Loading({ error }: { error?: string }) {
  if (error) return <div className="empty"><b>{t("加載失敗")}</b>{error}</div>;
  return <div className="empty"><Loader2 size={16} className="spin" /></div>;
}

const pad = (n: number) => String(n).padStart(2, "0");
export function fmtTime(ts?: number | null): string {
  if (!ts) return "—";
  const d = new Date(ts * 1000), now = new Date();
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if (d.toDateString() === now.toDateString()) return `${t("今天")} ${hm}`;
  const md = `${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  return d.getFullYear() === now.getFullYear() ? `${md} ${hm}` : `${d.getFullYear()}-${md} ${hm}`;
}
export function fmtDur(sec?: number | null): string {
  if (sec == null) return "—";
  if (sec < 1) return `${Math.round(sec * 1000)} ms`;
  if (sec < 60) return `${sec.toFixed(1)} s`;
  return `${Math.floor(sec / 60)} m ${Math.round(sec % 60)} s`;
}
export function Time({ ts }: { ts?: number | null }) {
  useLang();
  return <span className="num muted" title={ts ? new Date(ts * 1000).toLocaleString() : ""}>{fmtTime(ts)}</span>;
}

export function Json({ value }: { value: unknown }) {
  return <pre>{typeof value === "string" ? value : JSON.stringify(value, null, 2)}</pre>;
}

export function CopyBtn({ text }: { text: string }) {
  return (
    <Btn sm icon kind="ghost" title={t("複製")} onClick={async () => {
      await navigator.clipboard.writeText(text);
      toast(t("已複製"));
    }}>
      <Copy size={13} />
    </Btn>
  );
}

export function Pager({ total, limit, offset, onChange }: { total: number; limit: number; offset: number; onChange: (o: number) => void }) {
  if (total <= limit && offset === 0) return null;
  const from = total ? offset + 1 : 0, to = Math.min(total, offset + limit);
  return (
    <div className="row" style={{ padding: "10px 16px", borderTop: "1px solid var(--line)" }}>
      <span className="muted num grow">{from}–{to} / {total}</span>
      <Btn sm icon title={t("上一頁")} disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}><ChevronLeft size={14} /></Btn>
      <Btn sm icon title={t("下一頁")} disabled={to >= total} onClick={() => onChange(offset + limit)}><ChevronRight size={14} /></Btn>
    </div>
  );
}

export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: [T, string][] }) {
  return (
    <div className="tabs" role="tablist">
      {items.map(([k, label]) => (
        <button key={k} role="tab" aria-selected={value === k} onClick={() => onChange(k)}>{label}</button>
      ))}
    </div>
  );
}

function useEscape(onClose: () => void) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
}

export function Drawer({ title, onClose, children, wide, actions }: { title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean; actions?: ReactNode }) {
  useEscape(onClose);
  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside className={"drawer" + (wide ? " wide" : "")} role="dialog" aria-modal="true">
        <div className="sheet-head">
          <h2 className="truncate">{title}</h2>
          {actions}
          <Btn icon kind="ghost" title={t("關閉")} onClick={onClose}><X size={16} /></Btn>
        </div>
        <div className="sheet-body">{children}</div>
      </aside>
    </div>
  );
}

export function Modal({ title, onClose, children, footer, wide }: { title: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  useEscape(onClose);
  return (
    <div className="scrim center" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={"modal" + (wide ? " wide" : "")} role="dialog" aria-modal="true">
        <div className="sheet-head">
          <h2 className="truncate">{title}</h2>
          <Btn icon kind="ghost" title={t("關閉")} onClick={onClose}><X size={16} /></Btn>
        </div>
        <div className="sheet-body">{children}</div>
        {footer && <div className="sheet-foot">{footer}</div>}
      </div>
    </div>
  );
}

/** An image behind the API key: fetched with the Authorization header, shown from an object URL. */
export function AuthImg({ src, alt, className, onClick, refreshKey }: { src: string | null; alt: string; className?: string; onClick?: (e: React.MouseEvent<HTMLImageElement>) => void; refreshKey?: unknown }) {
  const [url, setUrl] = useState("");
  const [missing, setMissing] = useState(false);
  useEffect(() => {
    let alive = true, made = "";
    if (!src) {
      setUrl("");
      setMissing(true);
      return;
    }
    blobUrl(src).then((u) => {
      made = u;
      if (alive) {
        setUrl((old) => {
          if (old) setTimeout(() => URL.revokeObjectURL(old), 500);
          return u;
        });
        setMissing(false);
      } else URL.revokeObjectURL(u);
    }).catch(() => alive && setMissing(true));
    return () => {
      alive = false;
      void made;
    };
  }, [src, refreshKey]);
  if (!url) return <div className="none">{missing ? t("沒有截圖") : <Loader2 size={16} className="spin" />}</div>;
  return <img src={url} alt={alt} className={className} onClick={onClick} draggable={false} />;
}

export function Field({ label, children, wide }: { label: string; children: ReactNode; wide?: boolean }) {
  return <label className={"field" + (wide ? " wide" : "")}>{label}{children}</label>;
}

export async function confirmDo(message: string, fn: () => Promise<unknown>) {
  if (window.confirm(message)) await fn();
}


// ---- one site at a time -------------------------------------------------------------------------------------------
// Nearly everything in the console is about some website. The switch in the top bar narrows every list to one site.
let siteNow = "";
try { siteNow = sessionStorage.getItem("wm.site") || ""; } catch { /* storage is not available: the choice lasts until reload */ }
const siteSubs = new Set<() => void>();
export function useSite(): [string, (s: string) => void] {
  const [, tick] = useState(0);
  useEffect(() => {
    const h = () => tick((x) => x + 1);
    siteSubs.add(h);
    return () => { siteSubs.delete(h); };
  }, []);
  return [siteNow, (v: string) => {
    siteNow = v;
    try { sessionStorage.setItem("wm.site", v); } catch { /* see above */ }
    siteSubs.forEach((h) => h());
  }];
}
export function hostOf(url?: string | null): string {
  try { const u = new URL(url || ""); return u.host; } catch { return ""; }
}

// ---- the filter row every list shares ------------------------------------------------------------------------------
export type Flt = { q: string; status: string; user: string; range: string };
export const noFlt: Flt = { q: "", status: "", user: "", range: "" };
const RANGES: [string, string, number][] = [["", "全部時間", 0], ["1d", "最近 24 小時", 86400], ["7d", "最近 7 天", 7 * 86400], ["30d", "最近 30 天", 30 * 86400]];
export function sinceOf(range: string): number | null {
  const sec = RANGES.find((r) => r[0] === range)?.[2] || 0;
  return sec ? Math.floor(Date.now() / 1000) - sec : null;
}
export function FilterBar({ value, onChange, statuses, people, placeholder, children }: {
  value: Flt; onChange: (f: Flt) => void; statuses?: [string, string][]; people?: string[]; placeholder: string; children?: ReactNode;
}) {
  const [q, setQ] = useState(value.q);
  const [site] = useSite();
  const active = !!(value.q || value.status || value.user || value.range);
  return (
    <form className="row filters" data-filters onSubmit={(e) => { e.preventDefault(); onChange({ ...value, q: q.trim() }); }}>
      <div className="row nowrap" style={{ position: "relative" }}>
        <SearchIcon size={14} style={{ position: "absolute", left: 10, color: "var(--ink-3)" }} />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={placeholder} style={{ paddingLeft: 30, width: 240 }} aria-label={t("搜索")} />
      </div>
      {statuses && (
        <select value={value.status} onChange={(e) => onChange({ ...value, status: e.target.value })} aria-label={t("狀態")}>
          {statuses.map(([k, label]) => <option key={k} value={k}>{t(label)}</option>)}
        </select>
      )}
      {people && people.length > 1 && (
        <select value={value.user} onChange={(e) => onChange({ ...value, user: e.target.value })} aria-label={t("發起人")}>
          <option value="">{t("所有人")}</option>
          {people.map((u) => <option key={u} value={u}>{u.replace(/\(u_\w+\)$/, "")}</option>)}
        </select>
      )}
      <select value={value.range} onChange={(e) => onChange({ ...value, range: e.target.value })} aria-label={t("時間")}>
        {RANGES.map(([k, label]) => <option key={k} value={k}>{t(label)}</option>)}
      </select>
      {children}
      {site && <span className="tag" title={t("頂部的站點切換正在生效")}>{site}</span>}
      {active && <Btn sm kind="ghost" onClick={() => { setQ(""); onChange(noFlt); }}>{t("清除篩選")}</Btn>}
    </form>
  );
}

// ---- picking rows to delete -----------------------------------------------------------------------------------------
export function usePicked() {
  const [ids, setIds] = useState<Set<string>>(new Set());
  return {
    ids, clear: () => setIds(new Set()),
    has: (id: string) => ids.has(id),
    toggle: (id: string) => setIds((old) => { const n = new Set(old); if (n.has(id)) n.delete(id); else n.add(id); return n; }),
    all: (list: string[]) => setIds((old) => (list.every((i) => old.has(i)) ? new Set() : new Set(list))),
  };
}
export function Pick({ checked, onChange, label }: { checked: boolean; onChange: () => void; label: string }) {
  return <input type="checkbox" checked={checked} aria-label={label} onClick={(e) => e.stopPropagation()} onChange={onChange} />;
}


// A clock that counts up from a moment in the past (how long a session or a run has been going).
export function Elapsed({ since, until }: { since?: number | null; until?: number | null }) {
  const [, tick] = useState(0);
  useEffect(() => {
    if (until) return;
    const h = setInterval(() => tick((x) => x + 1), 1000);
    return () => clearInterval(h);
  }, [until]);
  if (!since) return <span className="num">—</span>;
  const sec = Math.max(0, Math.floor((until || Date.now() / 1000) - since));
  const p = (n: number) => String(n).padStart(2, "0");
  return <span className="num" data-elapsed>{sec >= 3600 ? `${Math.floor(sec / 3600)}:${p(Math.floor(sec / 60) % 60)}:${p(sec % 60)}` : `${p(Math.floor(sec / 60))}:${p(sec % 60)}`}</span>;
}
