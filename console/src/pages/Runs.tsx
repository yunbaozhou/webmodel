import { useEffect, useState } from "react";
import { ArrowLeft, Check, ChevronLeft, ChevronRight, Download, Hand, Minus, Pause, Play, Search, X as XIcon, Clock } from "lucide-react";
import { admin, call, download } from "../api";
import { t, useLang } from "../i18n";
import { AuthImg, Badge, Btn, Empty, fmtDur, Json, Loading, Pager, Panel, Time, toast, useAsync, useLive, confirmDo } from "../ui";
import type { Me } from "../App";

const STATUSES = ["", "running", "needs_approval", "needs_human", "succeeded", "failed", "cancelled", "queued"];
const STEP_ICON: Record<string, any> = { ok: Check, error: XIcon, needs_approval: Clock, needs_human: Hand, skipped: Minus };

// Timeline of a workflow run, and of an ad-hoc session's history (a run record of kind "session").
export function RunDetail({ id, me }: { id: string; me: Me }) {
  const { data: run, error, reload } = useAsync<any>(() => call("get_run", { run_id: id }), [id]);
  useLive(["run", "approval"], () => reload(true));
  const steps: any[] = run?.result?.steps || [];
  const [sel, setSel] = useState(0);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    if (steps.length) setSel((s) => Math.min(s, steps.length - 1));
  }, [steps.length]);
  useEffect(() => {
    // open on the step that explains the outcome: the first one that did not succeed, else the last
    const bad = steps.findIndex((s) => s.status && s.status !== "ok" && s.status !== "skipped");
    setSel(bad >= 0 ? bad : Math.max(0, steps.length - 1));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, run?.status]);
  useEffect(() => {
    if (!playing) return;
    const h = setInterval(() => setSel((s) => {
      if (s >= steps.length - 1) {
        setPlaying(false);
        return s;
      }
      return s + 1;
    }), 1100);
    return () => clearInterval(h);
  }, [playing, steps.length]);
  if (!run) return <Loading error={error} />;
  const cur = steps[sel];
  // a step that only read the page (extract a table, read a text) has no picture of its own: the page still looks
  // the way the last step that could change it left it
  const pic = cur?.shot ? cur : steps.slice(0, sel).reverse().find((x: any) => x.shot);
  const isSession = run.kind === "session";
  const paused = !isSession && ["needs_approval", "needs_human"].includes(run.status);
  const live = !isSession && (["queued", "running"].includes(run.status) || paused);
  const canAct = me.role !== "viewer";
  const outputs = run.result?.outputs || {};
  return (
    <div className="page">
      <div className="row">
        {isSession ? <a className="btn ghost sm" href="#/sessions/history"><ArrowLeft size={14} />{t("會話歷史")}</a>
          : <a className="btn ghost sm" href="#/runs"><ArrowLeft size={14} />{t("全部運行")}</a>}
      </div>
      <div className="panel">
        <div className="panel-body row" style={{ gap: 16 }}>
          <div className="col grow" style={{ gap: 4 }}>
            <div className="row"><h1 className="truncate">{run.ref}</h1><Badge status={run.status} /></div>
            <div className="row muted" style={{ gap: 16 }}>
              <span className="mono">{run.id}</span><span>{run.user}</span><Time ts={run.created} />
              <span className="num">{run.started ? fmtDur((run.finished || Date.now() / 1000) - run.started) : "—"}</span>
            </div>
          </div>
          {paused && canAct && <Btn kind="primary" onClick={async () => { const r = await call("resume_run", { run_id: id }); toast(t("運行已繼續") + "：" + r.status); reload(true); }}><Play size={14} />{t("繼續運行")}</Btn>}
          {isSession && run.session_id && <a className="btn" href={"#/sessions/" + run.session_id}>{t("查看實時畫面")}</a>}
          {run.status === "needs_approval" && <a className="btn" href="#/approvals">{t("去審批")}</a>}
          {run.status === "needs_human" && run.session_id && <a className="btn" href={"#/sessions/" + run.session_id}>{t("接管會話")}</a>}
          {live && canAct && <Btn kind="danger" onClick={() => confirmDo(t("取消這次運行？瀏覽器會話會被關閉。"), async () => { await call("cancel_run", { run_id: id }); toast(t("已取消")); reload(true); })}>{t("取消運行")}</Btn>}
          {run.trace && <Btn onClick={() => download(`/v1/runs/${id}/trace.zip`, id + ".zip")} title={t("用 npx playwright show-trace 打開")}><Download size={14} />Trace</Btn>}
        </div>
        {run.error && <div className="panel-body" style={{ borderTop: "1px solid var(--line)", color: "var(--critical-ink)" }}>{run.error}</div>}
      </div>
      <div className="grid cols-main" style={{ gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1.25fr)", alignItems: "start" }}>
        <Panel title={`${t("步驟")}（${steps.length}）`}>
          {steps.length === 0 ? <Empty title={t("還沒有步驟記錄")} hint={live ? t("運行開始後，步驟會逐條出現在這裡。") : isSession ? t("agent 在這個會話裡每做一步，這裡就多一條。只打開頁面、沒有操作的會話沒有步驟。") : undefined} /> : (
            <div className="rail">
              {steps.map((s, i) => {
                const Icon = STEP_ICON[s.status] || Minus;
                return (
                  <div key={i} className={"step " + (s.status || "")} aria-selected={sel === i} onClick={() => { setSel(i); setPlaying(false); }}>
                    <span className="node"><Icon size={11} strokeWidth={3} /></span>
                    <div className="step-title">
                      <span className="idx">{s.i}</span>
                      <b>{s.action}</b>
                      <span className="truncate">{s.name || (typeof s.output === "string" ? "" : "")}</span>
                      {s.ms != null && <span className="ms">{fmtDur(s.ms / 1000)}</span>}
                    </div>
                    <div className="step-meta">
                      {s.risk && s.risk !== "read" && s.risk !== "input" && <span className="tag">{t(s.risk === "risky" ? "高風險" : "寫操作")}</span>}
                      {s.healed && <span className="tag">{t("已自動修復定位")}</span>}
                      {s.dismissed_overlays && <span className="tag">{t("關閉了彈窗")}</span>}
                      {s.auto_clicked && <span className="tag">{t("自動展開")}</span>}
                      {s.approval_id && <span className="tag">{t("經審批")}</span>}
                      {s.status === "skipped" && <span>{s.reason}</span>}
                    </div>
                    {s.error && <div className="step-err">{s.error}</div>}
                  </div>
                );
              })}
            </div>
          )}
        </Panel>
        <div className="viewer">
          <Panel title={cur ? `${t("第")} ${cur.i} ${t("步之後的頁面")}` : t("頁面")} actions={steps.length > 1 && (
            <div className="row nowrap">
              <Btn sm icon title={t("上一步")} disabled={sel === 0} onClick={() => setSel(sel - 1)}><ChevronLeft size={14} /></Btn>
              <Btn sm icon title={playing ? t("暫停回放") : t("回放")} onClick={() => { if (!playing && sel >= steps.length - 1) setSel(0); setPlaying(!playing); }}>{playing ? <Pause size={13} /> : <Play size={13} />}</Btn>
              <Btn sm icon title={t("下一步")} disabled={sel >= steps.length - 1} onClick={() => setSel(sel + 1)}><ChevronRight size={14} /></Btn>
            </div>
          )}>
            <div className="col gap16">
              <div className="shot-frame"><AuthImg src={pic ? `/v1/runs/${id}/steps/${pic.i}/shot.jpg` : null} alt={t("這一步之後的頁面截圖")} /></div>
              {cur && pic && pic !== cur && <span className="faint" style={{ fontSize: 12 }}>{t("這一步只讀取頁面，畫面與上一步相同。")}</span>}
              {cur && (
                <dl className="kv">
                  <dt>{t("動作")}</dt><dd><b>{cur.action}</b> {cur.name} {cur.element && <span className="faint mono">{cur.element}</span>}</dd>
                  {cur.value != null && <><dt>{t("填入的值")}</dt><dd className="break">{typeof cur.value === "string" ? cur.value : JSON.stringify(cur.value)}</dd></>}
                  {cur.by && <><dt>{t("操作人")}</dt><dd>{cur.by}（{t("人工接管")}）</dd></>}
                  {cur.ts && isSession && <><dt>{t("時間")}</dt><dd><Time ts={cur.ts} /></dd></>}
                  {cur.via && <><dt>{t("定位方式")}</dt><dd className="mono break">{cur.via}</dd></>}
                  {cur.heal && <><dt>{t("修復")}</dt><dd>{cur.heal.from} → {cur.heal.to}（{cur.heal.method}，{cur.heal.decision}）</dd></>}
                  {cur.requests && <><dt>{t("發出的寫請求")}</dt><dd className="mono break">{cur.requests.join("\n")}</dd></>}
                  {cur.dismissed_overlays && <><dt>{t("關閉的彈窗")}</dt><dd>{cur.dismissed_overlays.join("、")}</dd></>}
                  {cur.output != null && <><dt>{t("輸出")}</dt><dd className="break">{typeof cur.output === "string" ? cur.output : JSON.stringify(cur.output)}</dd></>}
                  {cur.approval_id && <><dt>{t("審批單")}</dt><dd className="mono">{cur.approval_id}</dd></>}
                </dl>
              )}
            </div>
          </Panel>
          {Object.keys(outputs).length > 0 && <Panel title={t("運行輸出")}><Json value={outputs} /></Panel>}
          {!isSession && run.params && Object.keys(run.params).length > 0 && <Panel title={t("參數")}><Json value={run.params} /></Panel>}
        </div>
      </div>
    </div>
  );
}

export function Runs({ me, runId }: { me: Me; runId?: string }) {
  useLang();
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 25;
  const { data, error, reload } = useAsync<any>(() => admin("search_runs", { status: status || null, q: query || null, limit, offset }), [status, query, offset]);
  useLive(["run"], () => !runId && reload(true));
  if (runId) return <RunDetail id={runId} me={me} />;
  return (
    <div className="page">
      <form className="row" onSubmit={(e) => { e.preventDefault(); setOffset(0); setQuery(q.trim()); }}>
        <div className="row nowrap" style={{ position: "relative" }}>
          <Search size={14} style={{ position: "absolute", left: 10, color: "var(--ink-3)" }} />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("搜索工作流、用戶、運行 id 或錯誤")} style={{ paddingLeft: 30, width: 300 }} aria-label={t("搜索")} />
        </div>
        <select value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }} aria-label={t("狀態")}>
          {STATUSES.map((s) => <option key={s} value={s}>{s ? t({ running: "運行中", needs_approval: "待審批", needs_human: "待人工處理", succeeded: "成功", failed: "失敗", cancelled: "已取消", queued: "排隊中" }[s]!) : t("全部狀態")}</option>)}
        </select>
      </form>
      <Panel flush>
        {!data ? <Loading error={error} /> : data.items.length === 0 ? (
          <Empty title={query || status ? t("沒有符合條件的運行") : t("還沒有運行記錄")} hint={query || status ? t("換一個關鍵詞或狀態試試。") : t("agent 調用 run_workflow，或定時任務觸發後，運行會出現在這裡。")} />
        ) : (
          <>
            <div className="table-wrap"><table>
              <thead><tr><th>{t("工作流")}</th><th>{t("狀態")}</th><th>{t("發起人")}</th><th>{t("開始")}</th><th>{t("耗時")}</th></tr></thead>
              <tbody>{data.items.map((r: any) => (
                <tr key={r.id} className="click" onClick={() => (location.hash = "#/runs/" + r.id)}>
                  <td><b>{r.ref}</b>{r.error && <div className="muted truncate" style={{ maxWidth: 520 }}>{r.error}</div>}</td>
                  <td><Badge status={r.status} /></td><td className="muted">{r.user}</td><td><Time ts={r.created} /></td>
                  <td className="num muted">{r.started && r.finished ? fmtDur(r.finished - r.started) : "—"}</td>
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
