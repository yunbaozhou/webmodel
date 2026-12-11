import { useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowLeft, ArrowUp, RefreshCw, Search } from "lucide-react";
import { admin, blobUrl, call } from "../api";
import { t, useLang } from "../i18n";
import { Badge, Btn, Empty, fmtDur, Loading, Pager, Panel, Tabs, Time, toast, useAsync, useLive, confirmDo, fail } from "../ui";
import type { Me } from "../App";
import { RunDetail } from "./Runs";

function Live({ id, me }: { id: string; me: Me }) {
  const [url, setUrl] = useState("");
  const [gone, setGone] = useState(false);
  const [ping, setPing] = useState<{ x: number; y: number; k: number } | null>(null);
  const [text, setText] = useState("");
  const [dest, setDest] = useState("");
  const [model, setModel] = useState<any>(null);
  const info = useAsync<any[]>(() => call("list_sessions"), [id]);
  const s = info.data?.find((x) => x.session_id === id);
  const busy = useRef(false);
  const canDrive = me.role === "admin";

  const shot = async () => {
    if (busy.current || document.hidden) return;
    busy.current = true;
    try {
      const u = await blobUrl(`/v1/sessions/${id}/screenshot.jpg?quality=55`);
      setUrl((old) => { if (old) setTimeout(() => URL.revokeObjectURL(old), 300); return u; });
      setGone(false);
    } catch {
      setGone(true);
    } finally {
      busy.current = false;
    }
  };
  useEffect(() => {
    shot();
    const h = setInterval(shot, 1200);
    return () => clearInterval(h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);
  useLive(["session"], () => info.reload(true));

  const rc = async (op: string, extra: Record<string, unknown> = {}) => {
    try {
      const r = await admin("remote_control", { session_id: id, op, ...extra });
      if (op === "done") toast(t("已交回給 agent"));
      setTimeout(shot, 250);
      info.reload(true);
      return r;
    } catch (e) {
      fail(e);
    }
  };
  const click = (e: React.MouseEvent<HTMLImageElement>) => {
    if (!canDrive) return;
    const img = e.currentTarget, r = img.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width) * img.naturalWidth, y = ((e.clientY - r.top) / r.height) * img.naturalHeight;
    setPing({ x: e.clientX - r.left, y: e.clientY - r.top, k: Date.now() });
    rc("click", { x: Math.round(x), y: Math.round(y) });
  };

  return (
    <div className="page">
      <div className="row"><a className="btn ghost sm" href="#/sessions"><ArrowLeft size={14} />{t("全部會話")}</a></div>
      {gone && !url ? <div className="panel"><Empty title={t("這個會話已經關閉")} hint={t("會話空閒超時或被關閉後不能再查看。")} /></div> : (
        <div className="grid cols-main" style={{ gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1fr)", alignItems: "start" }}>
          <Panel title={<span className="row nowrap"><span className="truncate" style={{ maxWidth: 520 }}>{s?.url || t("實時畫面")}</span>{s && <Badge status={s.status} />}</span>}
            actions={<Btn sm icon kind="ghost" title={t("立即刷新畫面")} onClick={shot}><RefreshCw size={13} /></Btn>}>
            <div className="col gap16">
              <div className="live" style={{ cursor: canDrive ? "crosshair" : "default" }}>
                {url ? <img src={url} alt={t("會話的實時畫面")} onClick={click} draggable={false} /> : <Loading />}
                {ping && <span key={ping.k} className="ping" style={{ left: ping.x, top: ping.y }} />}
              </div>
              {canDrive ? (
                <>
                  <span className="faint" style={{ fontSize: 12 }}>{t("點擊畫面就是點擊頁面。畫面約每秒刷新一次。你在這裡的操作不經過風險審批，並會記入審計日誌。")}</span>
                  <form className="row" onSubmit={(e) => { e.preventDefault(); if (text) rc("type", { text }).then(() => setText("")); }}>
                    <input className="grow" value={text} onChange={(e) => setText(e.target.value)} placeholder={t("先點擊頁面上的輸入框，再在這裡輸入文字（例如驗證碼）")} aria-label={t("要輸入的文字")} />
                    <Btn type="submit">{t("輸入")}</Btn>
                    {["Enter", "Tab", "Escape", "Backspace"].map((k) => <Btn key={k} onClick={() => { rc("key", { text: k }); }}>{k}</Btn>)}
                    <Btn icon title={t("向上滾動")} onClick={() => { rc("scroll", { y: -600 }); }}><ArrowUp size={14} /></Btn>
                    <Btn icon title={t("向下滾動")} onClick={() => { rc("scroll", { y: 600 }); }}><ArrowDown size={14} /></Btn>
                  </form>
                  <form className="row" onSubmit={(e) => { e.preventDefault(); if (dest) rc("goto", { text: dest }); }}>
                    <input className="grow" value={dest} onChange={(e) => setDest(e.target.value)} placeholder={t("打開網址（必須在白名單內）")} aria-label={t("網址")} />
                    <Btn type="submit">{t("打開")}</Btn>
                  </form>
                </>
              ) : <span className="muted">{t("只有管理員可以接管會話。")}</span>}
            </div>
          </Panel>
          <div className="col gap16">
            <Panel title={t("會話")}>
              <dl className="kv">
                <dt>{t("發起人")}</dt><dd>{s?.owner || "—"}</dd>
                <dt>{t("狀態")}</dt><dd>{s ? <Badge status={s.status} /> : "—"}</dd>
                <dt>{t("空閒")}</dt><dd className="num">{s ? s.idle_s + " s" : "—"}</dd>
                <dt>{t("已記錄步驟")}</dt><dd className="num">{s?.steps_recorded ?? "—"}</dd>
                {s?.run_id && <><dt>{t("運行")}</dt><dd><a className="link mono" href={"#/runs/" + s.run_id}>{s.run_id}</a></dd></>}
              </dl>
              <div className="row" style={{ marginTop: 16 }}>
                {canDrive && s?.status === "needs_human" && <Btn kind="primary" onClick={() => { rc("done"); }}>{t("處理完成，交回 agent")}</Btn>}
                {s?.run_id && s?.status !== "active" && <a className="btn" href={"#/runs/" + s.run_id}>{t("去繼續運行")}</a>}
                {me.role !== "viewer" && <Btn kind="danger" onClick={() => confirmDo(t("關閉這個會話？正在進行的操作會中斷。"), async () => { await call("close_session", { session_id: id }); location.hash = "#/sessions"; })}>{t("關閉會話")}</Btn>}
              </div>
            </Panel>
            {me.role !== "viewer" && (
              <Panel title={t("頁面模型")} actions={<Btn sm onClick={async () => setModel(await call("observe", { session_id: id }))}>{model ? t("刷新") : t("讀取")}</Btn>}>
                {model ? <pre style={{ maxHeight: 420 }}>{model.model}</pre> : <span className="muted">{t("agent 看到的是這個結構化模型，而不是截圖。")}</span>}
              </Panel>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

const tabs = (): ["open" | "history", string][] => [["open", t("進行中")], ["history", t("歷史")]];
const go = (v: string) => (location.hash = v === "history" ? "#/sessions/history" : "#/sessions");

// What agents did in ad-hoc sessions, kept after the session is gone. Everyone sees their own; admins see all.
function History({ me }: { me: Me }) {
  useLang();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 25;
  const { data, error, reload } = useAsync<any>(() => admin("search_sessions", { q: query || null, limit, offset }), [query, offset]);
  useLive(["session", "run"], () => reload(true));
  return (
    <div className="page">
      <div className="row">
        <Tabs value="history" onChange={go} items={tabs()} />
        <span className="grow" />
        <form className="row nowrap" style={{ position: "relative" }} onSubmit={(e) => { e.preventDefault(); setOffset(0); setQuery(q.trim()); }}>
          <Search size={14} style={{ position: "absolute", left: 10, color: "var(--ink-3)" }} />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={me.role === "admin" ? t("搜索網址或用戶") : t("搜索網址")} style={{ paddingLeft: 30, width: 260 }} aria-label={t("搜索")} />
        </form>
      </div>
      <Panel flush>
        {!data ? <Loading error={error} /> : data.items.length === 0 ? (
          <Empty title={query ? t("沒有符合條件的會話") : t("還沒有會話記錄")}
            hint={query ? t("換一個關鍵詞試試。") : me.role === "admin" ? t("agent 每次用 open_session 打開的會話都會記在這裡，包括每一步的動作、結果和截圖。") : t("你的 agent 每次用 open_session 打開的會話都會記在這裡，包括每一步的動作、結果和截圖。只有你和管理員能看到。")} />
        ) : (
          <>
            <div className="table-wrap"><table data-session-history>
              <thead><tr><th>{t("頁面")}</th><th>{t("狀態")}</th>{me.role === "admin" && <th>{t("發起人")}</th>}<th>{t("步驟")}</th><th>{t("開始")}</th><th>{t("時長")}</th></tr></thead>
              <tbody>{data.items.map((r: any) => (
                <tr key={r.id} className="click" onClick={() => (location.hash = "#/sessions/history/" + r.id)}>
                  <td><div className="truncate" style={{ maxWidth: 520 }}>{r.url}</div>{r.error && <div className="muted truncate" style={{ maxWidth: 520 }}>{r.error}</div>}</td>
                  <td><Badge status={r.open ? "active" : r.status === "running" ? "closed" : r.status} /></td>
                  {me.role === "admin" && <td className="muted">{r.user}</td>}
                  <td className="num">{r.steps}{r.failed > 0 && <span style={{ color: "var(--critical-ink)" }}> · {r.failed} {t("步出錯")}</span>}</td>
                  <td><Time ts={r.created} /></td>
                  <td className="num muted">{r.finished ? fmtDur(r.finished - r.created) : "—"}</td>
                </tr>
              ))}</tbody>
            </table></div>
            <Pager total={data.total} limit={limit} offset={offset} onChange={setOffset} />
          </>
        )}
      </Panel>
    </div>
  );
}

export function Sessions({ me, sessionId, historyId }: { me: Me; sessionId?: string; historyId?: string }) {
  useLang();
  const isHistory = sessionId === "history";
  const { data, error, reload } = useAsync<any[]>(() => call("list_sessions"), []);
  useLive(["session", "needs_human"], () => reload(true));
  useEffect(() => {
    const h = setInterval(() => !sessionId && reload(true), 5000);
    return () => clearInterval(h);
  }, [sessionId, reload]);
  if (isHistory) return historyId ? <RunDetail id={historyId} me={me} /> : <History me={me} />;
  if (sessionId) return <Live id={sessionId} me={me} />;
  return (
    <div className="page">
      <div className="row"><Tabs value="open" onChange={go} items={tabs()} /></div>
      <Panel flush>
        {!data ? <Loading error={error} /> : data.length === 0 ? (
          <Empty title={t("沒有打開的瀏覽器會話")} hint={t("agent 調用 open_session 或運行工作流時，會話會出現在這裡，可以實時查看和接管。已經結束的會話在「歷史」裡。")} />
        ) : (
          <div className="table-wrap"><table>
            <thead><tr><th>{t("頁面")}</th><th>{t("狀態")}</th><th>{t("發起人")}</th><th>{t("運行")}</th><th>{t("空閒")}</th></tr></thead>
            <tbody>{data.map((s) => (
              <tr key={s.session_id} className="click" onClick={() => (location.hash = "#/sessions/" + s.session_id)}>
                <td><div className="truncate" style={{ maxWidth: 560 }}>{s.url}</div><div className="faint mono">{s.session_id.slice(0, 18)}…</div></td>
                <td><Badge status={s.status} /></td><td className="muted">{s.owner}</td>
                <td className="mono muted">{s.run_id || "—"}</td><td className="num muted">{s.idle_s} s</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Panel>
    </div>
  );
}
