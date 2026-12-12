import { useEffect, useMemo, useState } from "react";
import { ArrowDown, ArrowLeft, ArrowUp, ChevronDown, ChevronRight, Copy, Plus, Trash2 } from "lucide-react";
import { admin, call } from "../api";
import { t, useLang } from "../i18n";
import { Badge, Btn, Empty, Field, Json, Loading, Panel, Tabs, Time, confirmDo, hostOf, toast, useAsync, useSite } from "../ui";
import type { Me } from "../App";

const NO_ELEMENT = ["wait", "wait_for", "goto", "back", "reload", "press", "scroll", "scroll_until", "assert_text", "extract_text", "extract_table", "extract_list"];
const ON_ELEMENT = ["click", "dblclick", "hover", "fill", "type", "select", "check", "uncheck", "press", "set_value", "upload", "download", "scroll", "extract_text", "extract_table", "extract_list"];
const EDITABLE = ["action", "value", "as", "expect", "when", "optional", "retry", "dialog", "target"] as const;

type EStep = { _from?: number; _key: number; auto?: boolean; el?: any; element?: string; page?: string; [k: string]: any };
let keySeq = 1;
const toEdit = (steps: any[]): EStep[] => steps.map((s, i) => ({ ...s, _from: i, _key: keySeq++ }));
const payload = (steps: EStep[]) => steps.map((s) => {
  const o: any = {};
  if (s._from != null) o._from = s._from;
  for (const k of EDITABLE) if (s[k] !== undefined && s[k] !== "" && s[k] !== null) o[k] = s[k];
  return o;
});
const brief = (s: any) => {
  const v = s.value == null ? "" : typeof s.value === "string" ? s.value : JSON.stringify(s.value);
  return [s.el?.name ? `「${s.el.name}」` : s.target ? `「${s.target}」` : "", v && (v.length > 60 ? v.slice(0, 60) + "…" : v)].filter(Boolean).join(" ");
};

function JsonInput({ value, onChange, placeholder }: { value: any; onChange: (v: any) => void; placeholder: string }) {
  const [text, setText] = useState(value == null ? "" : JSON.stringify(value));
  const [bad, setBad] = useState(false);
  useEffect(() => setText(value == null ? "" : JSON.stringify(value)), [JSON.stringify(value)]);
  return (
    <input value={text} placeholder={placeholder} style={bad ? { borderColor: "var(--critical)" } : undefined} className="mono"
      onChange={(e) => {
        setText(e.target.value);
        if (!e.target.value.trim()) { setBad(false); onChange(undefined); return; }
        try { const v = JSON.parse(e.target.value); setBad(typeof v !== "object" || Array.isArray(v)); if (typeof v === "object" && !Array.isArray(v)) onChange(v); } catch { setBad(true); }
      }} />
  );
}

function StepCard({ s, n, open, onToggle, onChange, onMove, onDelete, onDup, first, last, readOnly }: any) {
  const set = (k: string, v: any) => onChange({ ...s, [k]: v });
  const actions = s.el || s.element ? ON_ELEMENT : NO_ELEMENT;
  const valueText = s.value == null ? "" : typeof s.value === "string" ? s.value : JSON.stringify(s.value);
  if (s.auto) return (
    <div className="wstep"><div className="wstep-head faint" style={{ cursor: "default" }}><span className="idx">{n}</span>{t("自動點擊展開")} {s.element}<span className="grow" /><span className="tag">{t("運行時自動推導")}</span></div></div>
  );
  return (
    <div className="wstep">
      <div className="wstep-head" onClick={onToggle}>
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        <span className="idx">{n}</span><b>{s.action}</b><span className="truncate grow muted">{brief(s)}</span>
        {s.expect && <span className="tag">{t("有驗證")}</span>}{s.when && <span className="tag">{t("有條件")}</span>}{s.optional && <span className="tag">{t("可選")}</span>}
        {!readOnly && (
          <span className="row nowrap" onClick={(e) => e.stopPropagation()}>
            <Btn sm icon kind="ghost" title={t("上移")} disabled={first} onClick={() => onMove(-1)}><ArrowUp size={13} /></Btn>
            <Btn sm icon kind="ghost" title={t("下移")} disabled={last} onClick={() => onMove(1)}><ArrowDown size={13} /></Btn>
            <Btn sm icon kind="ghost" title={t("複製這一步")} onClick={onDup}><Copy size={13} /></Btn>
            <Btn sm icon kind="ghost" title={t("刪除這一步")} onClick={onDelete}><Trash2 size={13} /></Btn>
          </span>
        )}
      </div>
      {open && (
        <div className="wstep-body">
          {s.el && <div className="wide muted">{t("元素")} <b style={{ color: "var(--ink)" }}>{s.el.name || s.element}</b> <span className="tag">{s.el.role}</span> <span className="faint mono">{s.page}</span>{s.row_param && <> <span className="tag">{t("按行參數")} {"{{" + s.row_param + "}}"}</span></>}</div>}
          <Field label={t("動作")}><select disabled={readOnly} value={s.action} onChange={(e) => set("action", e.target.value)}>{(actions.includes(s.action) ? actions : [s.action, ...actions]).map((a) => <option key={a}>{a}</option>)}</select></Field>
          <Field label={t("值（文字、選項、按鍵、網址；參數寫成 {{名稱}}）")} wide={false}><input disabled={readOnly} value={valueText} onChange={(e) => set("value", e.target.value)} /></Field>
          <Field label={t("輸出名（提取類動作）")}><input disabled={readOnly} value={s.as || ""} onChange={(e) => set("as", e.target.value)} /></Field>
          <Field label={t("執行後必須滿足（expect）")}><JsonInput value={s.expect} onChange={(v) => set("expect", v)} placeholder='{"text": "保存成功"}' /></Field>
          <Field label={t("滿足才執行（when）")}><JsonInput value={s.when} onChange={(v) => set("when", v)} placeholder='{"text": "待處理"}' /></Field>
          <Field label={t("確認框（confirm）")}><select disabled={readOnly} value={s.dialog || ""} onChange={(e) => set("dialog", e.target.value || undefined)}><option value="">{t("默認取消")}</option><option value="accept">{t("點確定")}</option><option value="dismiss">{t("點取消")}</option></select></Field>
          <Field label={t("失敗重試次數（0–5）")}><input disabled={readOnly} type="number" min={0} max={5} value={s.retry ?? 0} onChange={(e) => set("retry", Number(e.target.value) || undefined)} /></Field>
          <label className="row" style={{ alignSelf: "end", height: 30 }}><input disabled={readOnly} type="checkbox" style={{ height: 14 }} checked={!!s.optional} onChange={(e) => set("optional", e.target.checked || undefined)} />{t("失敗不中斷（可選步驟）")}</label>
        </div>
      )}
    </div>
  );
}

function Editor({ wf, canEdit, onSaved }: { wf: any; canEdit: boolean; onSaved: (v: number) => void }) {
  const [steps, setSteps] = useState<EStep[]>(() => toEdit(wf.steps));
  const [desc, setDesc] = useState(wf.description || "");
  const [success, setSuccess] = useState<any>(wf.success || undefined);
  const [open, setOpen] = useState<number | null>(null);
  const [add, setAdd] = useState("wait");
  useEffect(() => { setSteps(toEdit(wf.steps)); setDesc(wf.description || ""); setSuccess(wf.success || undefined); setOpen(null); }, [wf.name, wf.version]);
  const original = useMemo(() => JSON.stringify([payload(toEdit(wf.steps)).map(({ ...x }) => x), wf.description || "", wf.success || null]), [wf]);
  const dirty = JSON.stringify([payload(steps), desc, success || null]) !== original;
  const update = (i: number, s: EStep) => setSteps(steps.map((x, j) => (j === i ? s : x)));
  const move = (i: number, d: number) => { const a = [...steps]; const [x] = a.splice(i, 1); a.splice(i + d, 0, x); setSteps(a); };
  const save = async () => {
    const r = await admin("update_workflow", { name: wf.name, steps: payload(steps), description: desc, success: success || {}, base_version: wf.version });
    toast(`${t("已保存為草稿")} v${r.version}`);
    onSaved(r.version);
  };
  let n = 0;
  return (
    <div className="col gap16">
      <div className="grid cols-2">
        <Field label={t("說明")}><input disabled={!canEdit} value={desc} onChange={(e) => setDesc(e.target.value)} /></Field>
        <Field label={t("整個流程成功的標誌（success）")}><JsonInput value={success} onChange={setSuccess} placeholder='{"text": "提交成功"}' /></Field>
      </div>
      <div className="muted">{t("起始網址")} <span className="mono break">{wf.start_url}</span>　{t("參數")} {(wf.params || []).map((p: string) => <span key={p} className="tag" style={{ marginRight: 4 }}>{p}{(wf.secret_params || []).includes(p) ? " 🔒" : ""}</span>)}{!(wf.params || []).length && "—"}</div>
      <div>
        {steps.map((s, i) => (
          <StepCard key={s._key} s={s} n={++n} open={open === s._key} readOnly={!canEdit} first={i === 0} last={i === steps.length - 1}
            onToggle={() => setOpen(open === s._key ? null : s._key)} onChange={(x: EStep) => update(i, x)} onMove={(d: number) => move(i, d)}
            onDelete={() => setSteps(steps.filter((_, j) => j !== i))} onDup={() => { const a = [...steps]; a.splice(i + 1, 0, { ...s, _key: keySeq++ }); setSteps(a); }} />
        ))}
      </div>
      {canEdit && (
        <div className="row">
          <select value={add} onChange={(e) => setAdd(e.target.value)} aria-label={t("新步驟的動作")}>{NO_ELEMENT.map((a) => <option key={a}>{a}</option>)}</select>
          <Btn onClick={() => { const k = keySeq++; setSteps([...steps, { _key: k, action: add }]); setOpen(k); }}><Plus size={14} />{t("添加步驟")}</Btn>
          <span className="faint grow" style={{ fontSize: 12 }}>{t("這裡只能添加不針對具體元素的步驟。要操作新的頁面元素，請讓 agent 重新錄製。")}</span>
          <Btn kind="ghost" disabled={!dirty} onClick={() => { setSteps(toEdit(wf.steps)); setDesc(wf.description || ""); setSuccess(wf.success || undefined); }}>{t("放棄修改")}</Btn>
          <Btn kind="primary" disabled={!dirty || steps.length === 0} onClick={save}>{t("保存為新草稿")}</Btn>
        </div>
      )}
    </div>
  );
}

const flat = (s: any) => `${s.action} ${brief(s)}${s.expect ? " expect " + JSON.stringify(s.expect) : ""}${s.when ? " when " + JSON.stringify(s.when) : ""}${s.optional ? " optional" : ""}${s.retry ? " retry " + s.retry : ""}${s.dialog ? " dialog " + s.dialog : ""}${s.as ? " as " + s.as : ""}`;

/** Longest-common-subsequence alignment of two step lists, so an inserted step does not mark everything after it as changed. */
function diffSteps(a: any[], b: any[]) {
  const A = a.filter((s) => !s.auto).map(flat), B = b.filter((s) => !s.auto).map(flat);
  const m = A.length, n = B.length, L = Array.from({ length: m + 1 }, () => new Array(n + 1).fill(0));
  for (let i = m - 1; i >= 0; i--) for (let j = n - 1; j >= 0; j--) L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const rows: { l?: string; r?: string }[] = [];
  let i = 0, j = 0;
  while (i < m && j < n) {
    if (A[i] === B[j]) rows.push({ l: A[i++], r: B[j++] });
    else if (L[i + 1][j] >= L[i][j + 1]) rows.push({ l: A[i++] });
    else rows.push({ r: B[j++] });
  }
  while (i < m) rows.push({ l: A[i++] });
  while (j < n) rows.push({ r: B[j++] });
  // a removal directly followed by an addition reads better as one changed row
  const out: typeof rows = [];
  for (const r of rows) {
    const p = out[out.length - 1];
    if (p && p.l && !p.r && r.r && !r.l) p.r = r.r; else out.push({ ...r });
  }
  return out;
}

function Versions({ name, head, me, onChange }: { name: string; head: any; me: Me; onChange: () => void }) {
  const vs = useAsync<any[]>(() => admin("workflow_versions", { name }), [name, head.latest_version, head.published_version]);
  const [left, setLeft] = useState<number>(head.published_version || Math.max(1, head.latest_version - 1));
  const [right, setRight] = useState<number>(head.latest_version);
  const pair = useAsync<any[]>(() => Promise.all([call("get_workflow", { name, version: left }), call("get_workflow", { name, version: right })]), [name, left, right]);
  if (!vs.data) return <Loading error={vs.error} />;
  const rows = pair.data ? diffSteps(pair.data[0].steps, pair.data[1].steps) : [];
  const changed = rows.filter((r) => r.l !== r.r).length;
  return (
    <div className="col gap16">
      <div className="table-wrap"><table>
        <thead><tr><th>{t("版本")}</th><th>{t("狀態")}</th><th>{t("保存人")}</th><th>{t("時間")}</th><th></th></tr></thead>
        <tbody>{vs.data.map((v) => (
          <tr key={v.version}><td className="num"><b>v{v.version}</b></td><td><Badge status={v.version === head.published_version ? "published" : v.status === "published" ? "superseded" : v.status} /></td>
            <td className="muted">{v.created_by}</td><td><Time ts={v.created} /></td>
            <td className="actions">{me.role === "admin" && v.version !== head.published_version && <Btn sm onClick={() => confirmDo(`${t("發布")} v${v.version}？${t("之後的運行和定時任務都會使用這個版本。")}`, async () => { await admin("publish_workflow", { name, version: v.version }); toast(`${t("已發布")} v${v.version}`); onChange(); })}>{t("發布這個版本")}</Btn>}</td></tr>
        ))}</tbody>
      </table></div>
      <div className="row">
        <h3>{t("對比")}</h3>
        <select value={left} onChange={(e) => setLeft(Number(e.target.value))} aria-label={t("左側版本")}>{vs.data.map((v) => <option key={v.version} value={v.version}>v{v.version}</option>)}</select>
        <span className="muted">{t("和")}</span>
        <select value={right} onChange={(e) => setRight(Number(e.target.value))} aria-label={t("右側版本")}>{vs.data.map((v) => <option key={v.version} value={v.version}>v{v.version}</option>)}</select>
        {pair.data && <span className="muted">{left === right ? t("同一個版本") : changed ? `${changed} ${t("處不同")}` : t("步驟完全相同")}</span>}
      </div>
      {pair.data && left !== right && (
        <div className="panel" style={{ overflow: "hidden" }}>
          {rows.map((r, k) => (
            <div key={k} className="diff-row"><span className="faint num">{k + 1}</span>
              <div className={r.l === r.r ? "" : r.l ? (r.r ? "diff-chg" : "diff-del") : ""}>{r.l || ""}</div>
              <div className={r.l === r.r ? "" : r.r ? (r.l ? "diff-chg" : "diff-add") : ""}>{r.r || ""}</div></div>
          ))}
        </div>
      )}
    </div>
  );
}

function RunForm({ wf, head }: { wf: any; head: any }) {
  const [params, setParams] = useState<Record<string, string>>({});
  const [version, setVersion] = useState<number>(head.published_version || head.latest_version);
  const secret = new Set<string>(wf.secret_params || []);
  const run = async () => {
    const r = await call("run_workflow", { name: wf.name, params, version, background: true });
    location.hash = "#/runs/" + r.run_id;
  };
  return (
    <div className="col gap16" style={{ maxWidth: 560 }}>
      <Field label={t("版本")}><select value={version} onChange={(e) => setVersion(Number(e.target.value))}>
        {head.published_version && <option value={head.published_version}>v{head.published_version}（{t("已發布，無人值守")}）</option>}
        {head.latest_version !== head.published_version && <option value={head.latest_version}>v{head.latest_version}（{t("草稿，高風險步驟會等審批")}）</option>}
      </select></Field>
      {(wf.params || []).map((p: string) => (
        <Field key={p} label={secret.has(p) ? `${p}（${t("密鑰參數：填 secret:名稱，從密鑰庫取值")}）` : p}>
          <input value={params[p] || ""} placeholder={secret.has(p) ? "secret:shop_pw" : ""} onChange={(e) => setParams({ ...params, [p]: e.target.value })} />
        </Field>
      ))}
      {!(wf.params || []).length && <span className="muted">{t("這個工作流沒有參數。")}</span>}
      <div><Btn kind="primary" onClick={run} disabled={head.status === "disabled"}>{t("在後台運行")}</Btn></div>
    </div>
  );
}

function Detail({ name, me }: { name: string; me: Me }) {
  const [tab, setTab] = useState<"steps" | "versions" | "script" | "run">("steps");
  const head = useAsync<any>(() => call("get_workflow", { name }), [name]);
  const [ver, setVer] = useState<number | null>(null);
  const latest = head.data?.latest_version;
  const wf = useAsync<any>(() => (latest ? call("get_workflow", { name, version: ver || latest }) : Promise.resolve(null)), [name, latest, ver]);
  const script = useAsync<string>(() => (tab === "script" && latest ? call("get_workflow_script", { name, version: ver || latest }) : Promise.resolve("")), [tab, name, latest, ver]);
  if (!head.data) return <Loading error={head.error} />;
  const h = head.data, isAdmin = me.role === "admin";
  const refresh = () => { head.reload(true); wf.reload(true); };
  const setStatus = async (status: string, msg: string) => { await admin("publish_workflow", { name, status }); toast(msg); refresh(); };
  return (
    <div className="page">
      <div className="row"><a className="btn ghost sm" href="#/workflows"><ArrowLeft size={14} />{t("全部工作流")}</a></div>
      <div className="panel">
        <div className="panel-body row" style={{ gap: 16 }}>
          <div className="col grow" style={{ gap: 4 }}>
            <div className="row"><h1>{name}</h1><Badge status={h.status} />
              {h.published_version && <span className="tag">{t("生效版本")} v{h.published_version}</span>}
              {h.published_version && h.latest_version > h.published_version && <span className="tag" style={{ borderColor: "var(--accent)", color: "var(--ink)" }}>{t("草稿")} v{h.latest_version} {t("待發布")}</span>}
            </div>
            <span className="muted">{wf.data?.description || t("沒有說明")}</span>
          </div>
          {isAdmin && h.latest_version !== h.published_version && h.status !== "disabled" && <Btn kind="primary" onClick={() => confirmDo(`${t("發布")} v${h.latest_version}？${t("發布後視為已審核：高風險步驟不再逐次審批，可以定時無人值守運行。")}`, () => setStatus("published", `${t("已發布")} v${h.latest_version}`))}>{t("發布")} v{h.latest_version}</Btn>}
          {isAdmin && h.published_version && h.status === "published" && <Btn onClick={() => confirmDo(t("撤回發布？之後的運行都要對高風險步驟逐次審批，定時任務會失敗。"), () => setStatus("draft", t("已撤回發布")))}>{t("撤回發布")}</Btn>}
          {isAdmin && h.status !== "disabled" && <Btn kind="danger" onClick={() => confirmDo(t("停用這個工作流？所有運行都會被拒絕，直到重新發布。"), () => setStatus("disabled", t("已停用")))}>{t("停用")}</Btn>}
          {isAdmin && h.status === "disabled" && <Btn kind="primary" onClick={() => setStatus("published", t("已重新發布"))}>{t("重新發布")}</Btn>}
        </div>
        <Tabs value={tab} onChange={setTab} items={[["steps", t("步驟")], ["versions", t("版本與對比")], ["script", t("導出腳本")], ["run", t("運行")]]} />
        <div className="panel-body">
          {tab === "steps" && (!wf.data ? <Loading error={wf.error} /> : (
            <div className="col gap16">
              <div className="row muted">{t("正在查看")} <select value={ver || latest} onChange={(e) => setVer(Number(e.target.value))} aria-label={t("版本")}>
                {Array.from({ length: latest }, (_, i) => latest - i).map((v) => <option key={v} value={v}>v{v}{v === h.published_version ? `（${t("已發布")}）` : v === latest ? `（${t("最新")}）` : ""}</option>)}
              </select>{t("。保存修改會生成新的草稿版本，不影響正在生效的版本。")}</div>
              <Editor wf={wf.data} canEdit={me.role !== "viewer"} onSaved={() => { setVer(null); refresh(); }} />
            </div>
          ))}
          {tab === "versions" && <Versions name={name} head={h} me={me} onChange={refresh} />}
          {tab === "script" && (script.data ? <Json value={script.data} /> : <Loading error={script.error} />)}
          {tab === "run" && (wf.data ? <RunForm wf={wf.data} head={h} /> : <Loading />)}
        </div>
      </div>
      {isAdmin && <div><Btn kind="ghost" onClick={() => confirmDo(t("刪除這個工作流？版本歷史會保留用於審計。"), async () => { await admin("delete_workflow", { name }); location.hash = "#/workflows"; })}><Trash2 size={14} />{t("刪除工作流")}</Btn></div>}
    </div>
  );
}

export function Workflows({ me, name }: { me: Me; name?: string }) {
  useLang();
  const { data: all, error } = useAsync<any[]>(() => call("list_workflows"), [name]);
  const [site] = useSite();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  if (name) return <Detail name={name} me={me} />;
  const data = all && all.filter((w) => (!site || hostOf(w.start_url) === site)
    && (!status || (status === "draft_waiting" ? w.has_unpublished_draft || w.status === "draft" : w.status === status))
    && (!q || (w.name + " " + (w.description || "")).toLowerCase().includes(q.toLowerCase())));
  return (
    <div className="page">
      <div className="row filters" data-filters>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("搜索名稱或說明")} style={{ width: 240 }} aria-label={t("搜索")} />
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label={t("狀態")}>
          <option value="">{t("全部狀態")}</option><option value="published">{t("已發布")}</option>
          <option value="draft_waiting">{t("有草稿待發布")}</option><option value="disabled">{t("已停用")}</option>
        </select>
        {site && <span className="tag">{site}</span>}
        {all && <span className="muted num">{data!.length} / {all.length}</span>}
      </div>
      <Panel flush>
        {!data ? <Loading error={error} /> : data.length === 0 ? (
          <Empty title={all!.length ? t("沒有符合條件的工作流") : t("還沒有工作流")} hint={all!.length ? t("放寬篩選條件，或切換頂部的站點。") : t("agent 完成一次任務後調用 save_workflow，就會在這裡出現一個草稿，等你審核發布。")} />
        ) : (
          <div className="table-wrap"><table>
            <thead><tr><th>{t("名稱")}</th><th>{t("狀態")}</th><th>{t("版本")}</th><th>{t("參數")}</th><th>{t("高風險步驟")}</th><th>{t("更新")}</th></tr></thead>
            <tbody>{data.map((w) => (
              <tr key={w.name} className="click" onClick={() => (location.hash = "#/workflows/" + encodeURIComponent(w.name))}>
                <td><b>{w.name}</b><div className="muted truncate" style={{ maxWidth: 360 }}>{w.description}</div></td>
                <td><Badge status={w.status} /></td>
                <td className="num">v{w.version}{w.has_unpublished_draft && <span className="tag" style={{ marginLeft: 6 }}>{t("草稿")} v{w.latest_version}</span>}</td>
                <td className="muted">{(w.params || []).join("、") || "—"}</td><td className="num">{w.risky_steps || 0}</td>
                <td><Time ts={w.updated} /></td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Panel>
    </div>
  );
}
