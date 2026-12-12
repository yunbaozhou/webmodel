import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ChevronLeft, ExternalLink, RotateCw, Trash2 } from "lucide-react";
import { admin, call, shotOf } from "../api";
import { t, useLang } from "../i18n";
import { Badge, Btn, Elapsed, Empty, Hint, FilterBar, Loading, Pager, Panel, Pick, Tabs, Time, confirmDo, fail, fmtDur, noFlt, sinceOf, toast, useAsync, useLive, usePicked, useSite } from "../ui";
import type { Flt } from "../ui";
import type { Me } from "../App";
import { RunDetail } from "./Runs";

// One live session as a workbench: the page as large as the window allows on the left (click, type, scroll it), what the
// agent has done so far on the right. `pop` = shown alone in its own window, without the console around it.
function Live({ id, me, pop }: { id: string; me: Me; pop?: boolean }) {
  const [url, setUrl] = useState("");
  const [pos, setPos] = useState<[number, number, number] | null>(null);     // window top, page height, window height (page px)
  const [gone, setGone] = useState(false);
  const [ping, setPing] = useState<{ x: number; y: number; k: number } | null>(null);
  const [dest, setDest] = useState<string | null>(null);
  const [keys, setKeys] = useState(false);
  const [model, setModel] = useState<any>(null);
  const frame = useRef<HTMLDivElement>(null);
  const catcher = useRef<HTMLTextAreaElement>(null);
  const stepsBox = useRef<HTMLDivElement>(null);
  const typed = useRef({ text: "", timer: 0 as any });
  const wheel = useRef({ y: 0, x: 0, px: 0, py: 0, timer: 0 as any });
  const drag = useRef({ on: false, timer: 0 as any });
  const busy = useRef(false);
  const info = useAsync<any[]>(() => call("list_sessions"), [id]);
  const s = info.data?.find((x) => x.session_id === id);
  const canDrive = !!s?.can_take_over;
  const recId: string | undefined = s?.run_id || s?.history_id || undefined;
  const rec = useAsync<any>(() => (recId ? call("get_run", { run_id: recId }) : Promise.resolve(null)), [recId]);
  const steps: any[] = rec.data?.result?.steps || [];
  const wfRef: string = s?.run_id && rec.data?.ref ? rec.data.ref : "";
  const wf = useAsync<any>(() => {
    const m = /^(.+)@v(\d+)$/.exec(wfRef);
    return m ? call("get_workflow", { name: m[1], version: Number(m[2]) }) : Promise.resolve(null);
  }, [wfRef]);
  const total: number = wf.data ? wf.data.steps.filter((x: any) => !x.auto).length : 0;
  const done = steps.filter((x) => x.status === "ok").length;

  const shot = async () => {
    if (busy.current || document.hidden) return;
    busy.current = true;
    try {
      const r = await shotOf(`/v1/sessions/${id}/screenshot.jpg?quality=60`);
      setUrl((old) => { if (old) setTimeout(() => URL.revokeObjectURL(old), 300); return r.url; });
      if (!drag.current.on) setPos(r.scroll);
      setGone(false);
    } catch {
      setGone(true);
    } finally {
      busy.current = false;
    }
  };
  useEffect(() => {
    shot();
    const h = setInterval(shot, 1000);
    const h2 = setInterval(() => rec.reload(true), 1500);
    return () => { clearInterval(h); clearInterval(h2); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, recId]);
  useLive(["session", "run"], () => { info.reload(true); rec.reload(true); });
  useEffect(() => { const el = stepsBox.current; if (el) el.scrollTop = el.scrollHeight; }, [steps.length]);
  useEffect(() => { if (pop) document.title = (s?.url || "webmodel") + " · webmodel"; }, [pop, s?.url]);

  const rc = async (op: string, extra: Record<string, unknown> = {}) => {
    try {
      const r = await admin("remote_control", { session_id: id, op, ...extra });
      if (op === "done") toast(t("已交回給 agent"));
      setTimeout(shot, 200);
      return r;
    } catch (e) {
      fail(e);
    }
  };
  // The picture is not the page: clicks, the wheel and the keyboard are sent to the page behind it.
  const at = (e: { clientX: number; clientY: number }, img: HTMLImageElement) => {
    const r = img.getBoundingClientRect();
    return { x: Math.round(((e.clientX - r.left) / r.width) * img.naturalWidth), y: Math.round(((e.clientY - r.top) / r.height) * img.naturalHeight) };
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
  // The scrollbar beside the picture is the page's own: it shows where the window is on the page and moves it.
  const scrollTo = (e: { clientY: number }, track: HTMLElement) => {
    if (!pos || !canDrive) return;
    const r = track.getBoundingClientRect(), [, h, vh] = pos;
    const y = Math.max(0, Math.min(h - vh, ((e.clientY - r.top) / r.height) * h - vh / 2));
    setPos([y, h, vh]);
    clearTimeout(drag.current.timer);
    drag.current.timer = setTimeout(() => rc("scroll_to", { y: Math.round(y) }), 80);
  };
  const flushTyped = () => { const b = typed.current; clearTimeout(b.timer); if (b.text) { const text = b.text; b.text = ""; rc("type", { text }); } };
  const SPECIAL = new Set(["Enter", "Tab", "Escape", "Backspace", "Delete", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown"]);
  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.nativeEvent.isComposing) return;
    const combo = (e.ctrlKey || e.metaKey) && /^[acxz]$/i.test(e.key) ? "Control+" + e.key.toUpperCase() : SPECIAL.has(e.key) ? e.key : "";
    if (!combo) return;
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
  const popOut = () => { window.open(`${location.pathname}#/sessions/${id}?pop=1`, "wm-" + id.slice(-8), "popup,width=1560,height=980"); };

  if (gone && !s) {
    return (
      <div className="page">
        {!pop && <div className="row"><a className="btn ghost sm" href="#/sessions"><ArrowLeft size={14} />{t("全部會話")}</a></div>}
        <div className="panel"><Empty title={t("這個會話已經結束")} hint={t("會話在空閒超時、被關閉或工作流運行結束後會自動釋放。它做過的每一步在「歷史」裡。")} /></div>
      </div>
    );
  }
  const scrollable = !!pos && pos[1] > pos[2] + 2;
  return (
    <div className="page" data-bench>
      <div className="bench-head">
        {!pop && <a className="btn ghost sm" href="#/sessions"><ArrowLeft size={14} />{t("全部會話")}</a>}
        <h1 className="truncate" style={{ maxWidth: "40%" }}>{s?.url ? s.url.replace(/^https?:\/\//, "") : id}</h1>
        {s && <Badge status={s.status} label={s.status === "approved" ? t("已批准，等待繼續") : undefined} />}
        <span className="grow" />
        <div className="stat"><small>{t("總耗時")}</small><b><Elapsed since={s?.opened} /></b></div>
        <div className="stat"><small>{t("步驟")}</small><b>{total ? `${done} / ${total}` : steps.length}</b></div>
        <div className="stat"><small>{t("發起人")}</small><b style={{ fontSize: 13, fontWeight: 500 }}>{s?.owner || "—"}</b></div>
        {canDrive && s?.status === "needs_human" && <Btn kind="primary" onClick={() => { rc("done"); }}>{t("處理完成，交回 agent")}</Btn>}
        {s?.status === "needs_approval" && <a className="btn" href="#/approvals" target={pop ? "_blank" : undefined} rel="noreferrer">{t("去審批")}</a>}
        {!pop && <Btn title={t("在單獨的窗口裡打開，畫面更大")} onClick={popOut}><ExternalLink size={14} />{t("新窗口")}</Btn>}
        {me.role !== "viewer" && <Btn kind="danger" onClick={() => confirmDo(t("關閉這個會話？正在進行的操作會中斷。"), async () => { await call("close_session", { session_id: id }); if (pop) window.close(); else location.hash = "#/sessions"; })}>{t("關閉會話")}</Btn>}
      </div>
      <div className="bench">
        <div className={"live" + (keys ? " keys" : "")} ref={frame} data-live>
          <form className="live-bar" onSubmit={(e) => { e.preventDefault(); if (canDrive && dest) rc("goto", { text: dest }).then(() => setDest(null)); }}>
            {canDrive && <Btn sm icon kind="ghost" title={t("後退")} onClick={() => { rc("back"); }}><ChevronLeft size={14} /></Btn>}
            {canDrive && <Btn sm icon kind="ghost" title={t("重新載入頁面")} onClick={() => { rc("reload"); }}><RotateCw size={13} /></Btn>}
            <input className="grow mono" value={dest ?? s?.url ?? ""} readOnly={!canDrive} spellCheck={false} aria-label={t("網址")}
              onChange={(e) => setDest(e.target.value)} onBlur={() => setDest(null)} />
            <Hint text={canDrive ? t("點擊畫面就是點擊頁面，之後可以直接用鍵盤輸入、用滾輪或右側滾動條滾動。你在這裡的操作不經過風險審批，並會記入審計日誌。") : t("只有這個 agent 的主人或管理員可以接管會話。")} />
          </form>
          <div className="live-wrap">
            <div className="live-view" style={{ cursor: canDrive ? "crosshair" : "default" }}>
              {url ? <img src={url} alt={t("會話的實時畫面")} onClick={click} onWheel={onWheel} draggable={false} /> : <Loading />}
            </div>
            {scrollable && (
              <div className={"live-scroll" + (drag.current.on ? " drag" : "")} data-live-scroll title={t("頁面的滾動條")}
                onPointerDown={(e) => { drag.current.on = true; e.currentTarget.setPointerCapture(e.pointerId); scrollTo(e, e.currentTarget); }}
                onPointerMove={(e) => { if (drag.current.on) scrollTo(e, e.currentTarget); }}
                onPointerUp={() => { drag.current.on = false; }}>
                <i style={{ top: `${(pos![0] / pos![1]) * 100}%`, height: `${(pos![2] / pos![1]) * 100}%` }} />
              </div>
            )}
          </div>
          {ping && <span key={ping.k} className="ping" style={{ left: ping.x, top: ping.y }} />}
          {canDrive && <textarea ref={catcher} className="live-keys" aria-label={t("輸入到頁面的鍵盤")} autoComplete="off" autoCorrect="off" autoCapitalize="off" spellCheck={false}
            onKeyDown={onKeyDown} onInput={onTyped} onCompositionEnd={onTyped} onFocus={() => setKeys(true)} onBlur={() => { setKeys(false); flushTyped(); }} />}
        </div>
        <aside className="bench-side">
          <section className="panel" data-progress>
            <div className="panel-head">
              <h2>{t("步驟進度")}</h2>
              <span className="muted num">{total ? `${done} / ${total}` : steps.length}</span>
              {recId && <a className="btn ghost sm" href={(s?.run_id ? "#/runs/" : "#/sessions/history/") + recId} target={pop ? "_blank" : undefined} rel="noreferrer" title={t("每一步的截圖和詳情")}>{t("詳情")}</a>}
            </div>
            {total > 0 && <div className="prog"><i style={{ width: `${Math.min(100, (done / total) * 100)}%` }} /></div>}
            <div className="steps" ref={stepsBox}>
              {steps.length === 0 ? <div className="muted" style={{ padding: 12 }}>{t("agent 每做一步，這裡就多一條。")}</div> : steps.map((x, i) => (
                <div key={i} className={"mini-step " + (x.status === "error" ? "error" : "") + (i === steps.length - 1 && s?.status === "active" ? " now" : "")}>
                  <span className="n">{x.i}</span>
                  <span className="truncate"><b>{x.action}</b> {x.name || ""}</span>
                  <span className="ms">{x.status === "ok" ? (x.ms != null ? fmtDur(x.ms / 1000) : "") : t({ error: "失敗", needs_approval: "待審批", needs_human: "待人工處理", skipped: "跳過" }[x.status as string] || x.status || "")}</span>
                  {x.error && <span className="err">{x.error}</span>}
                </div>
              ))}
            </div>
          </section>
          {me.role !== "viewer" && (
            <details className="panel fold" onToggle={(e) => { if ((e.currentTarget as HTMLDetailsElement).open) call("observe", { session_id: id }).then(setModel).catch(() => {}); }}>
              <summary>{t("頁面模型")}<Hint text={t("agent 看到的是這個結構化模型，而不是截圖。")} /></summary>
              <div className="panel-body">{model ? <pre style={{ maxHeight: 360, margin: 0 }}>{model.model}</pre> : <Loading />}</div>
            </details>
          )}
        </aside>
      </div>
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

export function Sessions({ me, sessionId, historyId, pop }: { me: Me; sessionId?: string; historyId?: string; pop?: boolean }) {
  useLang();
  const isHistory = sessionId === "history";
  const { data, error, reload } = useAsync<any[]>(() => call("list_sessions"), []);
  useLive(["session", "needs_human"], () => reload(true));
  useEffect(() => {
    const h = setInterval(() => !sessionId && reload(true), 5000);
    return () => clearInterval(h);
  }, [sessionId, reload]);
  if (isHistory) return historyId ? <RunDetail id={historyId} me={me} /> : <History me={me} />;
  if (sessionId) return <Live id={sessionId} me={me} pop={pop} />;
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
