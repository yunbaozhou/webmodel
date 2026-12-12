import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ChevronLeft, Maximize2, Minimize2, RefreshCw, RotateCw, Trash2 } from "lucide-react";
import { admin, blobUrl, call } from "../api";
import { t, useLang } from "../i18n";
import { Badge, Btn, Empty, FilterBar, Loading, Pager, Panel, Pick, Tabs, Time, confirmDo, fail, fmtDur, noFlt, sinceOf, toast, useAsync, useLive, usePicked, useSite } from "../ui";
import type { Flt } from "../ui";
import type { Me } from "../App";
import { RunDetail } from "./Runs";

function Live({ id, me }: { id: string; me: Me }) {
  const [url, setUrl] = useState("");
  const [gone, setGone] = useState(false);
  const [ping, setPing] = useState<{ x: number; y: number; k: number } | null>(null);
  const [dest, setDest] = useState<string | null>(null);
  const [full, setFull] = useState(false);
  const [keys, setKeys] = useState(false);
  const frame = useRef<HTMLDivElement>(null);
  const catcher = useRef<HTMLTextAreaElement>(null);
  const typed = useRef({ text: "", timer: 0 as any });
  const wheel = useRef({ y: 0, x: 0, px: 0, py: 0, timer: 0 as any });
  const [model, setModel] = useState<any>(null);
  const info = useAsync<any[]>(() => call("list_sessions"), [id]);
  const s = info.data?.find((x) => x.session_id === id);
  const busy = useRef(false);
  const canDrive = !!s?.can_take_over;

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
  // The picture is not the page: clicks, the wheel and the keyboard are sent to the page behind it.
  const at = (e: { clientX: number; clientY: number }, img: HTMLImageElement) => {
    const r = img.getBoundingClientRect();
    return { x: Math.round(((e.clientX - r.left) / r.width) * img.naturalWidth), y: Math.round(((e.clientY - r.top) / r.height) * img.naturalHeight), r };
  };
  const click = (e: React.MouseEvent<HTMLImageElement>) => {
    if (!canDrive) return;
    const p = at(e, e.currentTarget), box = frame.current!.getBoundingClientRect();
    setPing({ x: e.clientX - box.left, y: e.clientY - box.top, k: Date.now() });
    rc("click", { x: p.x, y: p.y });
    catcher.current?.focus({ preventScroll: true });
  };
  const onWheel = (e: React.WheelEvent<HTMLImageElement>) => {
    if (!canDrive) return;
    const w = wheel.current, p = at(e, e.currentTarget);
    w.y += e.deltaY; w.x += e.deltaX; w.px = p.x; w.py = p.y;
    clearTimeout(w.timer);
    w.timer = setTimeout(() => { rc("scroll", { x: w.px, y: w.py, text: `${Math.round(w.x)},${Math.round(w.y)}` }); w.x = 0; w.y = 0; }, 120);
  };
  const flushTyped = () => { const b = typed.current; clearTimeout(b.timer); if (b.text) { const text = b.text; b.text = ""; rc("type", { text }); } };
  const SPECIAL = new Set(["Enter", "Tab", "Escape", "Backspace", "Delete", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown"]);
  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.nativeEvent.isComposing) return;
    const combo = (e.ctrlKey || e.metaKey) && /^[acxz]$/i.test(e.key) ? "Control+" + e.key.toUpperCase() : SPECIAL.has(e.key) ? e.key : "";
    if (!combo || (e.key === "Escape" && document.fullscreenElement)) return;
    e.preventDefault();
    flushTyped();
    rc("key", { text: combo });
  };
  const onTyped = (e: React.FormEvent<HTMLTextAreaElement>) => {
    if ((e.nativeEvent as InputEvent).isComposing) return;        // an input method is still composing the text
    const el = e.currentTarget, b = typed.current;
    b.text += el.value; el.value = "";
    clearTimeout(b.timer);
    b.timer = setTimeout(flushTyped, 250);
  };
  const toggleFull = () => { if (document.fullscreenElement) document.exitFullscreen(); else frame.current?.requestFullscreen?.().catch(() => setFull((v) => !v)); };
  useEffect(() => {
    const h = () => setFull(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", h);
    return () => document.removeEventListener("fullscreenchange", h);
  }, []);
  useEffect(() => { if (me.role !== "viewer") call("observe", { session_id: id }).then(setModel).catch(() => {}); }, [id, me.role]);

  return (
    <div className="page">
      <div className="row"><a className="btn ghost sm" href="#/sessions"><ArrowLeft size={14} />{t("全部會話")}</a></div>
      {gone && !url ? <div className="panel"><Empty title={t("這個會話已經關閉")} hint={t("會話空閒超時或被關閉後不能再查看。")} /></div> : (
        <div className="grid cols-main" style={{ gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1fr)", alignItems: "start" }}>
          <Panel title={<span className="row nowrap"><span className="truncate" style={{ maxWidth: 520 }}>{s?.url || t("實時畫面")}</span>{s && <Badge status={s.status} label={s.status === "approved" ? t("已批准，等待繼續") : undefined} />}</span>}
            actions={<Btn sm icon kind="ghost" title={t("立即刷新畫面")} onClick={shot}><RefreshCw size={13} /></Btn>}>
            <div className="col gap16">
              <div className={"live" + (full ? " full" : "") + (keys ? " keys" : "")} ref={frame} data-live>
                <form className="live-bar" onSubmit={(e) => { e.preventDefault(); if (canDrive && dest) rc("goto", { text: dest }).then(() => setDest(null)); }}>
                  {canDrive && <Btn sm icon kind="ghost" title={t("後退")} onClick={() => { rc("back"); }}><ChevronLeft size={14} /></Btn>}
                  {canDrive && <Btn sm icon kind="ghost" title={t("重新載入頁面")} onClick={() => { rc("reload"); }}><RotateCw size={13} /></Btn>}
                  <input className="grow mono" value={dest ?? s?.url ?? ""} readOnly={!canDrive} spellCheck={false} aria-label={t("網址")}
                    onChange={(e) => setDest(e.target.value)} onBlur={() => setDest(null)} />
                  <Btn sm icon kind="ghost" title={full ? t("退出全屏") : t("全屏查看")} onClick={toggleFull}>{full ? <Minimize2 size={13} /> : <Maximize2 size={13} />}</Btn>
                </form>
                <div className="live-view" style={{ cursor: canDrive ? "crosshair" : "default" }}>
                  {url ? <img src={url} alt={t("會話的實時畫面")} onClick={click} onWheel={onWheel} draggable={false} /> : <Loading />}
                </div>
                {ping && <span key={ping.k} className="ping" style={{ left: ping.x, top: ping.y }} />}
                {canDrive && <textarea ref={catcher} className="live-keys" aria-label={t("輸入到頁面的鍵盤")} autoComplete="off" autoCorrect="off" autoCapitalize="off" spellCheck={false}
                  onKeyDown={onKeyDown} onInput={onTyped} onCompositionEnd={onTyped} onFocus={() => setKeys(true)} onBlur={() => { setKeys(false); flushTyped(); }} />}
              </div>
              <span className="faint" style={{ fontSize: 12 }}>
                {canDrive ? (keys ? t("鍵盤已接到頁面：直接打字、粘貼，滾輪滾動頁面。點畫面以外的地方結束輸入。") : t("點擊畫面就是點擊頁面，之後可以直接用鍵盤輸入、用滾輪滾動。你在這裡的操作不經過風險審批，並會記入審計日誌。"))
                  : t("只有這個 agent 的主人或管理員可以接管會話。")}
              </span>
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
              <Panel title={t("頁面模型")} actions={<Btn sm icon kind="ghost" title={t("刷新")} onClick={async () => setModel(await call("observe", { session_id: id }))}><RefreshCw size={13} /></Btn>}>
                {model ? <pre style={{ maxHeight: 420 }}>{model.model}</pre> : <Loading />}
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
  const [flt, setFlt] = useState<Flt>(noFlt);
  const [offset, setOffset] = useState(0);
  const [site] = useSite();
  const picked = usePicked();
  const limit = 25;
  const query = flt.q;
  const { data, error, reload } = useAsync<any>(() => admin("search_sessions", {
    q: flt.q || null, status: flt.status || null, user: flt.user || null, site: site || null, since: sinceOf(flt.range), limit, offset,
  }), [flt, site, offset]);
  useLive(["session", "run"], () => reload(true));
  const narrowed = !!(flt.q || flt.status || flt.user || flt.range || site);
  const canDelete = me.role !== "viewer" && me.role !== "agent";
  const closed = (data?.items || []).filter((r: any) => !r.open).map((r: any) => r.id as string);
  const remove = () => confirmDo(`${t("刪除選中的")} ${picked.ids.size} ${t("條會話記錄和它們的截圖？刪除後不能恢復。")}`, async () => {
    const r = await admin("delete_runs", { run_ids: [...picked.ids] });
    toast(`${t("已刪除")} ${r.deleted} ${t("條")}` + (Object.keys(r.kept).length ? `，${Object.keys(r.kept).length} ${t("條仍在進行，沒有刪")}` : ""));
    picked.clear(); reload(true);
  });
  return (
    <div className="page">
      <div className="row">
        <Tabs value="history" onChange={go} items={tabs()} />
        <span className="grow" />
        {canDelete && picked.ids.size > 0 && <Btn sm kind="danger" onClick={remove}><Trash2 size={13} />{t("刪除所選")}（{picked.ids.size}）</Btn>}
      </div>
      <FilterBar value={flt} onChange={(f) => { setFlt(f); setOffset(0); picked.clear(); }} people={data?.people}
        placeholder={t("搜索網址")}
        statuses={[["", "全部狀態"], ["running", "進行中"], ["closed", "已結束"], ["failed", "失敗"], ["failed_steps", "有步驟出錯"]]} />
      <Panel flush>
        {!data ? <Loading error={error} /> : data.items.length === 0 ? (
          <Empty title={narrowed ? t("沒有符合條件的會話") : t("還沒有會話記錄")}
            hint={narrowed ? t("放寬篩選條件，或切換頂部的站點。") : me.role === "admin" ? t("agent 每次用 open_session 打開的會話都會記在這裡，包括每一步的動作、結果和截圖。") : t("你的 agent 每次用 open_session 打開的會話都會記在這裡，包括每一步的動作、結果和截圖。只有你和管理員能看到。")} />
        ) : (
          <>
            <div className="table-wrap"><table data-session-history>
              <thead><tr>{canDelete && <th style={{ width: 28 }}><Pick label={t("全選")} checked={closed.length > 0 && closed.every((i: string) => picked.has(i))} onChange={() => picked.all(closed)} /></th>}
                <th>{t("頁面")}</th><th>{t("狀態")}</th>{(data.people || []).length > 1 && <th>{t("發起人")}</th>}<th>{t("步驟")}</th><th>{t("開始")}</th><th>{t("時長")}</th></tr></thead>
              <tbody>{data.items.map((r: any) => (
                <tr key={r.id} className="click" onClick={() => (location.hash = "#/sessions/history/" + r.id)}>
                  {canDelete && <td>{!r.open && <Pick label={t("選擇")} checked={picked.has(r.id)} onChange={() => picked.toggle(r.id)} />}</td>}
                  <td><div className="truncate" style={{ maxWidth: 520 }}>{r.url}</div>{r.error && <div className="muted truncate" style={{ maxWidth: 520 }}>{r.error}</div>}</td>
                  <td><Badge status={r.open ? "active" : r.status === "running" ? "closed" : r.status} /></td>
                  {(data.people || []).length > 1 && <td className="muted">{r.user}</td>}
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
