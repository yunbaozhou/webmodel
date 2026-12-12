import { useEffect, useMemo, useRef, useState } from "react";
import { Activity, Bell, CalendarClock, Database, FileSearch, KeyRound, LayoutDashboard, LogOut, Menu, MonitorPlay, Moon, ScrollText, Settings2, ShieldCheck, Sun, Users, Workflow, Languages, PanelsTopLeft, Bot } from "lucide-react";
import { admin, auth, me as fetchMe, subscribe, WmEvent } from "./api";
import { LANGS, setLang, t, useLang } from "./i18n";
import { Btn, fmtTime, Toasts, toast, useAsync, useSite } from "./ui";
import { Overview } from "./pages/Overview";
import { Approvals } from "./pages/Approvals";
import { Runs } from "./pages/Runs";
import { Sessions } from "./pages/Sessions";
import { Workflows } from "./pages/Workflows";
import { PagesView } from "./pages/Pages";
import { Audit } from "./pages/Audit";
import { DataView } from "./pages/Datasets";
import { Schedules } from "./pages/Schedules";
import { Secrets } from "./pages/Secrets";
import { SystemView } from "./pages/System";
import { UsersView } from "./pages/Users";
import { AgentsView } from "./pages/Agents";

export type Me = { user: string; user_id: string; tenant: string; role: "admin" | "operator" | "viewer" | "agent"; owner?: string | null };

// ---------------------------------------------------------------- hash router
export function useRoute(): [string[], Record<string, string>] {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const h = () => setHash(location.hash);
    window.addEventListener("hashchange", h);
    return () => window.removeEventListener("hashchange", h);
  }, []);
  return useMemo(() => {
    const [path, query = ""] = hash.replace(/^#\/?/, "").split("?");
    const params: Record<string, string> = {};
    new URLSearchParams(query).forEach((v, k) => (params[k] = v));
    return [path.split("/").filter(Boolean).map(decodeURIComponent), params];
  }, [hash]);
}
export const go = (path: string) => {
  location.hash = path.startsWith("#") ? path : "#/" + path.replace(/^\//, "");
};

const NAV: { group: string; items: [string, string, any, ("admin" | "operator" | "viewer")?][] }[] = [
  { group: "工作", items: [["", "總覽", LayoutDashboard], ["approvals", "審批", ShieldCheck], ["runs", "運行", Activity], ["sessions", "會話", MonitorPlay], ["agents", "我的 agent", Bot, "operator"]] },
  { group: "資產", items: [["workflows", "工作流", Workflow], ["pages", "頁面模型", PanelsTopLeft], ["data", "數據集", Database]] },
  { group: "自動化", items: [["schedules", "定時任務", CalendarClock], ["secrets", "密鑰與站點", KeyRound, "admin"]] },
  { group: "管理", items: [["audit", "審計日誌", ScrollText, "admin"], ["users", "用戶", Users, "admin"], ["system", "系統", Settings2, "admin"]] },
];
const TITLES: Record<string, string> = Object.fromEntries(NAV.flatMap((g) => g.items.map((i) => [i[0], i[1]])));

function SignIn({ onDone }: { onDone: () => void }) {
  useLang();
  const [key, setKey] = useState("");
  const [err, setErr] = useState("");
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    auth.set(key);
    try {
      await fetchMe();
      onDone();
    } catch (x: any) {
      auth.clear();
      setErr(x.status === 401 ? t("這個 key 無效。請粘貼完整的 key（以 wm_ 開頭）。") : x.message);
    }
  };
  return (
    <div className="signin">
      <form onSubmit={submit}>
        <div className="brand" style={{ padding: 0 }}><span className="brand-mark" />webmodel</div>
        <div className="col">
          <h1>{t("登錄管理台")}</h1>
          <p className="muted">{t("粘貼你的 API key。它只保存在這個瀏覽器標籤頁裡，關閉標籤頁後需要重新輸入。")}</p>
        </div>
        <label className="field">
          API key
          <input type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder="wm_…" autoFocus autoComplete="off" />
        </label>
        {err && <p style={{ color: "var(--critical-ink)" }}>{err}</p>}
        <button className="btn primary" type="submit" disabled={!key.trim()} style={{ justifyContent: "center", height: 34 }}>{t("登錄")}</button>
      </form>
    </div>
  );
}

const EVENT_TEXT: Record<string, string> = {
  approval_requested: "有新的審批申請", needs_human: "有會話需要人工處理", run_failed: "運行失敗", page_changed: "頁面有變更",
  schedule_failed: "定時任務沒有成功",
};
const EVENT_LINK: Record<string, (e: WmEvent) => string> = {
  approval_requested: () => "approvals", needs_human: (e) => (e.session_id ? `sessions/${e.session_id}` : "sessions"),
  run_failed: (e) => (e.run_id ? `runs/${e.run_id}` : "runs"), page_changed: () => "pages", schedule_failed: () => "schedules",
};

// Narrows every list to one website. The list comes from the pages and workflows the signed-in person can see.
function SiteSwitch() {
  useLang();
  const [site, setSite] = useSite();
  const sites = useAsync<any[]>(() => admin("site_index"), []);
  const list = sites.data || [];
  if (!list.length && !site) return null;
  return (
    <select className="site-switch" data-site-switch value={site} aria-label={t("站點")} title={t("只看一個站點的數據")}
      onFocus={() => sites.reload(true)} onChange={(e) => setSite(e.target.value)}>
      <option value="">{t("全部站點")}</option>
      {site && !list.some((x) => x.site === site) && <option value={site}>{site}</option>}
      {list.map((x) => <option key={x.site} value={x.site}>{x.site}</option>)}
    </select>
  );
}

export function App() {
  const lang = useLang();
  const [who, setWho] = useState<Me | null>(null);
  const [checked, setChecked] = useState(false);
  const [theme, setTheme] = useState(() => localStorage.getItem("wm.theme") || "dark");
  const [route, params] = useRoute();
  const [pending, setPending] = useState(0);
  const [feed, setFeed] = useState<WmEvent[]>([]);
  const [unseen, setUnseen] = useState(0);
  const [bell, setBell] = useState(false);
  const [menu, setMenu] = useState(false);
  const [online, setOnline] = useState(false);
  const [langMenu, setLangMenu] = useState(false);
  const bellRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("wm.theme", theme);
  }, [theme]);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const load = async () => {
    if (!auth.get()) {
      setWho(null);
      setChecked(true);
      return;
    }
    try {
      setWho(await fetchMe());
    } catch {
      auth.clear();
      setWho(null);
    }
    setChecked(true);
  };
  useEffect(() => {
    load();
    const out = () => {
      auth.clear();
      setWho(null);
    };
    window.addEventListener("wm:unauthorized", out);
    return () => window.removeEventListener("wm:unauthorized", out);
  }, []);

  const refreshPending = () => admin("search_approvals", { status: "pending", limit: 1 }).then((r) => setPending(r.total)).catch(() => {});
  useEffect(() => {
    if (!who) return;
    refreshPending();
    const stop = subscribe((e) => {
      window.dispatchEvent(new CustomEvent("wm:event", { detail: e }));
      if (e.event === "approval" || e.event === "approval_requested") refreshPending();
      if (EVENT_TEXT[e.event]) {
        setFeed((f) => [e, ...f].slice(0, 30));
        setUnseen((n) => n + 1);
        toast(t(EVENT_TEXT[e.event]));
      }
    }, setOnline);
    return stop;
  }, [who?.user_id]);
  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (bellRef.current && !bellRef.current.contains(e.target as Node)) {
        setBell(false);
        setLangMenu(false);
      }
    };
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, []);
  useEffect(() => setMenu(false), [route.join("/")]);

  if (!checked) return null;
  if (!who) return <><SignIn onDone={load} /><Toasts /></>;

  const section = route[0] || "";
  if (section === "sessions" && params.pop && route[1]) {
    // a session in a window of its own: only the page and its progress, nothing of the console around it
    return <div className="pop-page"><Sessions me={who} sessionId={route[1]} pop /><Toasts /></div>;
  }
  const allowed = (need?: string) => !need || who.role === "admin" || (need === "operator" && who.role === "operator");
  const page = (() => {
    switch (section) {
      case "": return <Overview me={who} />;
      case "approvals": return <Approvals me={who} />;
      case "runs": return <Runs me={who} runId={route[1]} />;
      case "sessions": return <Sessions me={who} sessionId={route[1]} historyId={route[2]} />;
      case "workflows": return <Workflows me={who} name={route[1]} />;
      case "pages": return <PagesView me={who} pageId={route[1]} />;
      case "data": return <DataView me={who} />;
      case "schedules": return <Schedules me={who} />;
      case "secrets": return <Secrets me={who} />;
      case "audit": return <Audit me={who} />;
      case "users": return <UsersView me={who} />;
      case "agents": return <AgentsView me={who} />;
      case "system": return <SystemView me={who} />;
      default: return <div className="empty"><b>{t("沒有這個頁面")}</b></div>;
    }
  })();

  return (
    <div className="shell">
      <aside className={"side" + (menu ? " open" : "")}>
        <div className="brand"><span className="brand-mark" />webmodel</div>
        <nav className="nav" aria-label={t("主導航")}>
          {NAV.map((g) => {
            const items = g.items.filter((i) => allowed(i[3]));
            if (!items.length) return null;
            return (
              <div key={g.group}>
                <div className="nav-group">{t(g.group)}</div>
                {items.map(([path, label, Icon]) => (
                  <a key={path} href={"#/" + path} aria-current={section === path ? "page" : undefined}>
                    <Icon size={15} />
                    {t(label)}
                    {path === "approvals" && pending > 0 && <span className="count num">{pending}</span>}
                  </a>
                ))}
              </div>
            );
          })}
        </nav>
        <div className="side-foot">
          <span className={"dot" + (online ? " live" : "")} title={online ? t("實時連接正常") : t("實時連接已斷開，正在重連")} />
          <span className="grow truncate" title={`${who.user} (${who.role}) / ${who.tenant}`}>{who.user}<span className="faint"> {t(who.role)}</span></span>
          <Btn sm icon kind="ghost" title={t("退出登錄")} onClick={() => { auth.clear(); setWho(null); }}><LogOut size={14} /></Btn>
        </div>
      </aside>
      <div className="main">
        <header className="top">
          <button className="btn icon ghost menu-btn" aria-label={t("打開導航")} onClick={() => setMenu((m) => !m)}><Menu size={16} /></button>
          <h1><span className="truncate">{t(TITLES[section] || "")}</span></h1>
          <SiteSwitch />
          <div ref={bellRef} className="row nowrap" style={{ position: "relative" }}>
            <Btn icon kind="ghost" title={t("語言")} onClick={() => { setLangMenu((v) => !v); setBell(false); }}><Languages size={16} /></Btn>
            {langMenu && (
              <div className="pop" style={{ width: 160 }}>
                {LANGS.map(([code, name]) => (
                  <div key={code} className="pop-item" onClick={() => { setLang(code); setLangMenu(false); }}>
                    <span className="grow">{name}</span>{lang === code && "✓"}
                  </div>
                ))}
              </div>
            )}
            <Btn icon kind="ghost" title={theme === "dark" ? t("切換到淺色") : t("切換到深色")} onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
              {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
            </Btn>
            <Btn icon kind="ghost" title={t("通知")} onClick={() => { setBell((b) => !b); setUnseen(0); setLangMenu(false); }}>
              <span style={{ position: "relative", display: "grid" }}>
                <Bell size={16} />
                {unseen > 0 && <span className="dot" style={{ position: "absolute", right: -2, top: -2, background: "var(--accent)" }} />}
              </span>
            </Btn>
            {bell && (
              <div className="pop" role="menu">
                {feed.length === 0 && <div className="empty">{t("還沒有通知。審批申請、失敗的運行和需要人工處理的會話會出現在這裡。")}</div>}
                {feed.map((e, i) => (
                  <div key={i} className="pop-item" onClick={() => { go(EVENT_LINK[e.event]?.(e) || ""); setBell(false); }}>
                    <FileSearch size={14} style={{ marginTop: 2, flex: "none" }} />
                    <div className="col" style={{ gap: 2 }}>
                      <span>{t(EVENT_TEXT[e.event])}</span>
                      <span className="faint" style={{ fontSize: 12 }}>{fmtTime(e.ts)} {e.reason || e.workflow || e.page_id || e.schedule || ""}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </header>
        <main className="content" key={section}>{page}</main>
      </div>
      <Toasts />
    </div>
  );
}
