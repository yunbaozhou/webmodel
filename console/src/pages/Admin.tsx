import { useState } from "react";
import { Download, Plus, Search } from "lucide-react";
import { admin, auth, call, download } from "../api";
import { t, useLang } from "../i18n";
import { Badge, Btn, CopyBtn, Drawer, Empty, Field, fmtDur, Json, Loading, Modal, Pager, Panel, Time, toast, useAsync, confirmDo } from "../ui";
import type { Me } from "../App";

const parseJson = (s: string, what: string) => {
  if (!s.trim()) return {};
  try {
    const v = JSON.parse(s);
    if (typeof v !== "object" || Array.isArray(v)) throw new Error();
    return v;
  } catch {
    throw new Error(`${what}${t("必須是 JSON 對象，例如")} {"keyword": "鍵盤"}`);
  }
};

// ---------------------------------------------------------------- schedules
export function Schedules({ me }: { me: Me }) {
  useLang();
  const list = useAsync<any[]>(() => admin("list_schedules"), []);
  const wfs = useAsync<any[]>(() => call("list_workflows"), []);
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ name: "", kind: "workflow", target: "", cron: "30 8 * * 1-5", params: "" });
  const isAdmin = me.role === "admin";
  const create = async () => {
    await admin("create_schedule", { name: f.name, kind: f.kind, target: f.target, cron: f.cron, params: parseJson(f.params, t("參數")) });
    toast(t("定時任務已創建"));
    setOpen(false);
    list.reload(true);
  };
  const published = (wfs.data || []).filter((w) => w.status === "published");
  return (
    <div className="page">
      {isAdmin && <div className="row"><Btn kind="primary" onClick={() => setOpen(true)}><Plus size={14} />{t("新建定時任務")}</Btn></div>}
      <Panel flush>
        {!list.data ? <Loading error={list.error} /> : list.data.length === 0 ? (
          <Empty title={t("還沒有定時任務")} hint={t("定時運行已發布的工作流，或定時檢查某個頁面有沒有改版。")} />
        ) : (
          <div className="table-wrap"><table>
            <thead><tr><th>{t("名稱")}</th><th>{t("做什麼")}</th><th>cron</th><th>{t("上次")}</th><th>{t("下次")}</th><th></th></tr></thead>
            <tbody>{list.data.map((s) => (
              <tr key={s.id}>
                <td><b>{s.name}</b>{!s.enabled && <span className="tag" style={{ marginLeft: 6 }}>{t("已停用")}</span>}</td>
                <td><span className="tag">{s.kind === "workflow" ? t("運行工作流") : t("監控頁面")}</span> <span className="muted break">{s.target}</span></td>
                <td className="mono">{s.cron}</td>
                <td>{s.last_status ? <span title={s.last_status}><Badge status={s.last_status} /></span> : <span className="faint">—</span>} <Time ts={s.last_run} /></td>
                <td><Time ts={s.enabled ? s.next_run : null} /></td>
                <td className="actions">{isAdmin && <>
                  <Btn sm onClick={async () => { const r = await admin("run_schedule_now", { schedule_id: s.id }); toast(`${t("已執行")}：${r.last_status}`); list.reload(true); }}>{t("立即運行")}</Btn>{" "}
                  <Btn sm onClick={async () => { await admin("set_schedule_enabled", { schedule_id: s.id, enabled: !s.enabled }); list.reload(true); }}>{s.enabled ? t("停用") : t("啟用")}</Btn>{" "}
                  <Btn sm kind="danger" onClick={() => confirmDo(`${t("刪除定時任務")}「${s.name}」？`, async () => { await admin("delete_schedule", { schedule_id: s.id }); list.reload(true); })}>{t("刪除")}</Btn>
                </>}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Panel>
      {open && (
        <Modal title={t("新建定時任務")} onClose={() => setOpen(false)} footer={<><Btn onClick={() => setOpen(false)}>{t("取消")}</Btn><Btn kind="primary" disabled={!f.name || !f.target || !f.cron} onClick={create}>{t("創建")}</Btn></>}>
          <Field label={t("名稱")}><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} autoFocus /></Field>
          <Field label={t("類型")}><select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value, target: "" })}><option value="workflow">{t("運行工作流")}</option><option value="monitor">{t("監控頁面有沒有改版")}</option></select></Field>
          {f.kind === "workflow" ? (
            <Field label={t("工作流（只有已發布的可以定時）")}><select value={f.target} onChange={(e) => setF({ ...f, target: e.target.value })}><option value="">{t("請選擇")}</option>{published.map((w) => <option key={w.name}>{w.name}</option>)}</select></Field>
          ) : <Field label={t("頁面網址")}><input value={f.target} onChange={(e) => setF({ ...f, target: e.target.value })} placeholder="https://" /></Field>}
          <Field label={t("時間（cron：分 時 日 月 週），例如 30 8 * * 1-5 是工作日 8:30")}><input className="mono" value={f.cron} onChange={(e) => setF({ ...f, cron: e.target.value })} /></Field>
          {f.kind === "workflow" && <Field label={t("參數（JSON；密碼寫 \"secret:名稱\"）")}><textarea className="mono" rows={3} value={f.params} onChange={(e) => setF({ ...f, params: e.target.value })} placeholder='{"keyword": "鍵盤", "pwd": "secret:shop_pw"}' /></Field>}
          <span className="faint" style={{ fontSize: 12 }}>{t("服務停機超過 5 分鐘錯過的任務不會補跑；上一次還沒跑完時會跳過。")}</span>
        </Modal>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- secrets & sites
export function Secrets({ me }: { me: Me }) {
  useLang();
  const secrets = useAsync<any[]>(() => admin("list_secrets"), []);
  const sites = useAsync<any[]>(() => admin("list_sites"), []);
  const wfs = useAsync<any[]>(() => call("list_workflows"), []);
  const [s, setS] = useState({ name: "", value: "" });
  const [site, setSite] = useState({ host: "", login_workflow: "", params: "" });
  return (
    <div className="page">
      <div className="grid cols-2" style={{ alignItems: "start" }}>
        <Panel title={t("密鑰庫")} flush>
          <form className="panel-body row" style={{ borderBottom: "1px solid var(--line)" }} onSubmit={async (e) => {
            e.preventDefault();
            try { await admin("put_secret", s); toast(`${t("已保存")} ${s.name}`); setS({ name: "", value: "" }); secrets.reload(true); } catch (x: any) { toast(x.message, true); }
          }}>
            <input value={s.name} onChange={(e) => setS({ ...s, name: e.target.value })} placeholder={t("名稱，如 erp_pw")} aria-label={t("密鑰名稱")} style={{ width: 150 }} />
            <input className="grow" type="password" value={s.value} onChange={(e) => setS({ ...s, value: e.target.value })} placeholder={t("值（保存後不再顯示）")} aria-label={t("密鑰的值")} autoComplete="new-password" />
            <button className="btn primary" type="submit" disabled={!s.name || !s.value}>{t("保存")}</button>
          </form>
          {!secrets.data ? <Loading error={secrets.error} /> : secrets.data.length === 0 ? <Empty title={t("密鑰庫是空的")} hint={t("把密碼存在這裡，步驟裡寫 {{secret:名稱}}，運行參數裡寫 secret:名稱。值加密保存，不會出現在返回、日誌或截圖說明裡。")} /> : (
            <table><tbody>{secrets.data.map((x) => (
              <tr key={x.name}><td><span className="mono">{"{{secret:" + x.name + "}}"}</span></td><td className="muted">{x.created_by}</td><td><Time ts={x.created} /></td>
                <td className="actions"><Btn sm kind="danger" onClick={() => confirmDo(`${t("刪除密鑰")} ${x.name}？${t("用到它的工作流會失敗。")}`, async () => { await admin("delete_secret", { name: x.name }); secrets.reload(true); })}>{t("刪除")}</Btn></td></tr>
            ))}</tbody></table>
          )}
        </Panel>
        <Panel title={t("站點自動登錄")} flush>
          <form className="panel-body col" style={{ borderBottom: "1px solid var(--line)" }} onSubmit={async (e) => {
            e.preventDefault();
            try { await admin("set_site", { host: site.host, login_workflow: site.login_workflow || null, params: parseJson(site.params, t("參數")) }); toast(t("已保存")); setSite({ host: "", login_workflow: "", params: "" }); sites.reload(true); } catch (x: any) { toast(x.message, true); }
          }}>
            <div className="row">
              <input className="grow" value={site.host} onChange={(e) => setSite({ ...site, host: e.target.value })} placeholder={t("域名，如 erp.mycorp.com")} aria-label={t("域名")} />
              <select value={site.login_workflow} onChange={(e) => setSite({ ...site, login_workflow: e.target.value })} aria-label={t("登錄工作流")}><option value="">{t("登錄工作流")}</option>{(wfs.data || []).map((w) => <option key={w.name}>{w.name}</option>)}</select>
            </div>
            <div className="row">
              <input className="grow mono" value={site.params} onChange={(e) => setSite({ ...site, params: e.target.value })} placeholder='{"account": "alice", "pwd": "{{secret:erp_pw}}"}' aria-label={t("登錄參數")} />
              <button className="btn primary" type="submit" disabled={!site.host}>{t("保存")}</button>
            </div>
          </form>
          {!sites.data ? <Loading error={sites.error} /> : sites.data.length === 0 ? <Empty title={t("沒有配置自動登錄")} hint={t("配置後，任何步驟被跳到這個域名的登錄頁時，系統會先運行登錄工作流再繼續。")} /> : (
            <table><tbody>{sites.data.map((x) => (
              <tr key={x.host}><td><b>{x.host}</b></td><td className="muted">{x.login_workflow || "—"}</td><td className="mono muted break">{JSON.stringify(x.params || {})}</td></tr>
            ))}</tbody></table>
          )}
        </Panel>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- audit
export function Audit({ me }: { me: Me }) {
  useLang();
  const [f, setF] = useState({ q: "", event: "", user: "" });
  const [applied, setApplied] = useState(f);
  const [offset, setOffset] = useState(0);
  const [detail, setDetail] = useState<any>(null);
  const limit = 50;
  const { data, error } = useAsync<any>(() => admin("search_audit", { q: applied.q || null, event: applied.event || null, user: applied.user || null, limit, offset }), [applied, offset]);
  return (
    <div className="page">
      <form className="row" onSubmit={(e) => { e.preventDefault(); setOffset(0); setApplied(f); }}>
        <div className="row nowrap" style={{ position: "relative" }}>
          <Search size={14} style={{ position: "absolute", left: 10, color: "var(--ink-3)" }} />
          <input value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} placeholder={t("搜索內容：網址、元素、工作流、審批單號")} style={{ paddingLeft: 30, width: 320 }} aria-label={t("搜索")} />
        </div>
        <select value={f.event} onChange={(e) => { const n = { ...f, event: e.target.value }; setF(n); setApplied(n); setOffset(0); }} aria-label={t("事件")}>
          <option value="">{t("全部事件")}</option>{(data?.events || []).map((x: string) => <option key={x}>{x}</option>)}
        </select>
        <input value={f.user} onChange={(e) => setF({ ...f, user: e.target.value })} placeholder={t("用戶")} style={{ width: 140 }} aria-label={t("用戶")} />
        <button className="btn" type="submit">{t("篩選")}</button>
      </form>
      <Panel flush>
        {!data ? <Loading error={error} /> : data.items.length === 0 ? <Empty title={t("沒有符合條件的記錄")} /> : (
          <>
            <div className="table-wrap"><table>
              <thead><tr><th>{t("時間")}</th><th>{t("用戶")}</th><th>{t("事件")}</th><th>{t("內容")}</th></tr></thead>
              <tbody>{data.items.map((a: any) => (
                <tr key={a.id} className="click" onClick={() => setDetail(a)}>
                  <td><Time ts={a.ts} /></td><td className="muted">{a.user}</td><td><span className="tag">{a.event}</span></td>
                  <td className="muted mono truncate" style={{ maxWidth: 560 }}>{JSON.stringify(a.detail)}</td>
                </tr>
              ))}</tbody>
            </table></div>
            <Pager total={data.total} limit={limit} offset={offset} onChange={setOffset} />
          </>
        )}
      </Panel>
      {detail && (
        <Drawer title={<span><span className="tag">{detail.event}</span> {detail.user}</span>} onClose={() => setDetail(null)}>
          <dl className="kv">
            <dt>{t("時間")}</dt><dd>{new Date(detail.ts * 1000).toLocaleString()}</dd>
            {detail.session_id && <><dt>{t("會話")}</dt><dd className="mono break">{detail.session_id}</dd></>}
            {detail.run_id && <><dt>{t("運行")}</dt><dd><a className="link mono" href={"#/runs/" + detail.run_id}>{detail.run_id}</a></dd></>}
          </dl>
          <Json value={detail.detail} />
        </Drawer>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- users
export function UsersView({ me }: { me: Me }) {
  useLang();
  const list = useAsync<any[]>(() => admin("list_users"), []);
  const [f, setF] = useState({ name: "", role: "operator" });
  const [issued, setIssued] = useState<{ name: string; key: string } | null>(null);
  const ROLE: Record<string, string> = { admin: "管理員：審批、發布、管理", operator: "操作員：給 agent 或同事，能操作網頁和保存草稿", viewer: "只讀：只能查看" };
  return (
    <div className="page">
      <Panel title={t("新建用戶")}>
        <form className="row" onSubmit={async (e) => {
          e.preventDefault();
          try { const u = await admin("create_user", f); setIssued({ name: u.name, key: u.api_key }); setF({ name: "", role: "operator" }); list.reload(true); } catch (x: any) { toast(x.message, true); }
        }}>
          <input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder={t("名稱，如 dify-agent 或 王小明")} style={{ width: 240 }} aria-label={t("名稱")} />
          <select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })} aria-label={t("角色")}>{Object.entries(ROLE).map(([k, v]) => <option key={k} value={k}>{t(v)}</option>)}</select>
          <button className="btn primary" type="submit" disabled={!f.name.trim()}>{t("創建並生成 key")}</button>
        </form>
        <p className="faint" style={{ fontSize: 12, marginTop: 8 }}>{t("每個 agent、每位同事各用一個 key。審批必須由申請人以外的管理員完成，所以至少需要兩個身份。")}</p>
      </Panel>
      <Panel flush>
        {!list.data ? <Loading error={list.error} /> : (
          <div className="table-wrap"><table>
            <thead><tr><th>{t("名稱")}</th><th>{t("角色")}</th><th>id</th><th>{t("創建時間")}</th><th></th></tr></thead>
            <tbody>{list.data.map((u) => (
              <tr key={u.id} style={u.disabled ? { opacity: 0.5 } : undefined}>
                <td><b>{u.name}</b>{u.id === me.user_id && <span className="tag" style={{ marginLeft: 6 }}>{t("你")}</span>}</td>
                <td>{t(u.role)}{u.disabled ? <span className="tag" style={{ marginLeft: 6 }}>{t("已停用")}</span> : null}</td>
                <td className="mono muted">{u.id}</td><td><Time ts={u.created} /></td>
                <td className="actions">{!u.disabled && <>
                  <Btn sm onClick={() => confirmDo(`${t("給")} ${u.name} ${t("換一個新 key？舊 key 立即失效。")}`, async () => { const r = await admin("rotate_user_key", { user_id: u.id }); setIssued({ name: u.name, key: r.api_key }); if (u.id === me.user_id) auth.set(r.api_key); })}>{t("更換 key")}</Btn>{" "}
                  {u.id !== me.user_id && <Btn sm kind="danger" onClick={() => confirmDo(`${t("停用")} ${u.name}？${t("它的 key 立即失效。")}`, async () => { await admin("disable_user", { user_id: u.id }); list.reload(true); })}>{t("停用")}</Btn>}
                </>}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Panel>
      {issued && (
        <Modal title={`${issued.name} ${t("的 API key")}`} onClose={() => setIssued(null)} footer={<Btn kind="primary" onClick={() => setIssued(null)}>{t("我已保存")}</Btn>}>
          <p>{t("這個 key 只顯示這一次。現在就複製並交給使用者；之後只能更換，不能再查看。")}</p>
          <div className="row nowrap"><pre className="grow" data-issued-key style={{ userSelect: "all" }}>{issued.key}</pre><CopyBtn text={issued.key} /></div>
        </Modal>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- system
// Which sites sessions may reach. Saved to the database and in force at once: no restart.
function NetworkPolicy() {
  useLang();
  const { data, error, reload } = useAsync<any>(() => admin("get_network_policy"), []);
  const [f, setF] = useState<{ restrict: boolean; hosts: string; sub: string } | null>(null);
  const [busy, setBusy] = useState(false);
  if (!data) return <Panel title={t("允許訪問的網站")}><Loading error={error} /></Panel>;
  const cur = { restrict: !!data.restrict, hosts: (data.hosts as string[]).join("\n"), sub: data.subresource_policy as string };
  const v = f || cur;
  const dirty = v.restrict !== cur.restrict || v.hosts.trim() !== cur.hosts.trim() || v.sub !== cur.sub;
  const save = async () => {
    setBusy(true);
    try {
      await admin("set_network_policy", { restrict: v.restrict, hosts: v.hosts.split(/[\n,，、\s]+/).filter(Boolean), subresource_policy: v.sub });
      setF(null); reload(); toast(t("已保存，立即生效（不用重啟）"));
    } catch (e: any) { toast(e?.message || String(e), true); } finally { setBusy(false); }
  };
  const reset = () => confirmDo(t("放棄在管理台保存的設置，恢復為啟動時的配置？"), async () => { await admin("reset_network_policy"); setF(null); reload(); toast(t("已恢復為啟動配置")); });
  return (
    <Panel title={t("允許訪問的網站")}>
      <div className="col" data-network-policy>
        <label className="choice"><input type="radio" name="np" checked={!v.restrict} onChange={() => setF({ ...v, restrict: false })} />
          <span><b>{t("不限制")}</b><span className="muted"> · {t("可以打開任何公網網站")}</span></span></label>
        <label className="choice"><input type="radio" name="np" checked={v.restrict} onChange={() => setF({ ...v, restrict: true })} />
          <span><b>{t("只允許下面列出的網站")}</b><span className="muted"> · {t("其他網站一律拒絕")}</span></span></label>
        <Field label={v.restrict ? t("允許的網站（每行一個）") : t("另外允許的內網或本機地址（每行一個）")}>
          <textarea className="mono" rows={Math.min(10, Math.max(3, v.hosts.split("\n").length + 1))} value={v.hosts} spellCheck={false}
            placeholder={"erp.mycorp.com\n*.mycorp.com\n10.0.0.5:8443"} onChange={(e) => setF({ ...v, hosts: e.target.value })} />
        </Field>
        <p className="faint" style={{ fontSize: 12, margin: 0 }}>
          {v.restrict ? t("可以寫域名、*.域名、域名:端口或 IP，也可以直接粘貼網址。") : t("內網和本機地址默認禁止訪問。要讓 agent 操作公司內部系統或本機演示站，把它們列在這裡。")}
        </p>
        {v.restrict && (
          <Field label={t("頁面裡的圖片、樣式和腳本")}>
            <select value={v.sub} onChange={(e) => setF({ ...v, sub: e.target.value })}>
              <option value="strict">{t("也必須來自列出的網站")}</option>
              <option value="public">{t("可以來自任何公網網站（公網網站通常需要選這個）")}</option>
            </select>
          </Field>
        )}
        <div className="row">
          <Btn kind="primary" disabled={!dirty || busy} onClick={save}>{t("保存")}</Btn>
          {dirty && <Btn kind="ghost" onClick={() => setF(null)}>{t("放棄修改")}</Btn>}
          <span className="grow" />
          <span className="faint" style={{ fontSize: 12 }}>
            {data.source === "console" ? <>{t("在管理台設置")} · {data.updated_by} · <Time ts={data.updated} /></> : t("來自啟動配置（環境變量 / config.env）")}
          </span>
          {data.source === "console" && <Btn sm onClick={reset}>{t("恢復為啟動配置")}</Btn>}
        </div>
      </div>
    </Panel>
  );
}

export function SystemView({ me }: { me: Me }) {
  useLang();
  const { data: s, error } = useAsync<any>(() => admin("system_info"), []);
  if (!s) return <Loading error={error} />;
  const st = s.settings;
  const yes = (b: boolean) => (b ? t("是") : t("否"));
  const rows: [string, any, string?][] = [
    [t("禁止訪問未列出的內網地址"), yes(st.block_private), "WM_BLOCK_PRIVATE"],
    [t("審批模式"), { off: t("不審批"), risky: t("高風險操作需要審批"), writes: t("所有提交類操作需要審批") }[st.approval_mode as string] || st.approval_mode, "WM_APPROVAL_MODE"],
    [t("審批綁定表單內容"), yes(st.approval_bind === "form"), "WM_APPROVAL_BIND"],
    [t("審批有效期"), fmtDur(st.approval_ttl_s), "WM_APPROVAL_TTL"],
    [t("自動修復定位"), { safe: t("只讀和輸入步驟自動修復，寫操作要審批"), auto: t("全部自動"), off: t("關閉") }[st.heal_mode as string] || st.heal_mode, "WM_HEAL_MODE"],
    [t("並發會話上限"), `${st.max_sessions}（${t("每用戶")} ${st.max_sessions_per_user}）`, "WM_MAX_SESSIONS"],
    [t("工作流並發數"), st.workers, "WM_WORKERS"],
    [t("運行記錄保留"), `${st.retention_days} ${t("天")}`, "WM_RETENTION_DAYS"],
    [t("審計日誌保留"), `${st.audit_retention_days} ${t("天")}`, "WM_AUDIT_RETENTION_DAYS"],
    [t("逐步截圖"), { runs: t("工作流運行的每一步"), all: t("全部"), off: t("關閉") }[st.step_shots as string] || st.step_shots, "WM_STEP_SHOTS"],
    [t("Webhook 通知"), yes(st.webhook), "WM_WEBHOOK_URL"],
    [t("服務端大模型（instruct、輔助修復）"), yes(st.server_llm)],
  ];
  return (
    <div className="page">
      <div className="grid cols-4">
        <div className="panel stat"><span className="label">{t("版本")}</span><span className="value">{s.version}</span><span className="hint">{t("已運行")} {fmtDur(s.uptime_s)}</span></div>
        <div className="panel stat"><span className="label">{t("瀏覽器")}</span><span className="value">{s.browser ? t("正常") : t("未連接")}</span><span className="hint">{t("重啟次數")} {s.counters.browser_restarts || 0}</span></div>
        <div className="panel stat"><span className="label">{t("被攔截的請求")}</span><span className="value">{s.counters.requests_blocked || 0}</span><span className="hint">{t("出口代理")} {s.egress_proxy ? t("已啟用") : t("未啟用")}</span></div>
        <div className="panel stat"><span className="label">{t("已執行的步驟")}</span><span className="value">{s.counters.steps || 0}</span><span className="hint">{t("自動修復")} {s.counters.heals || 0}　{t("限流")} {s.counters.rate_limited || 0}</span></div>
      </div>
      {me.role === "admin" && <NetworkPolicy />}
      <Panel title={t("其他配置")} flush>
        <table><tbody>{rows.map(([k, v, env]) => <tr key={k}><td style={{ width: "32%" }}>{k}</td><td className="break">{String(v)}</td><td className="actions faint mono">{env}</td></tr>)}</tbody></table>
      </Panel>
      <p className="faint" style={{ fontSize: 12 }}>{t("以上配置通過環境變量設置（本機在 config.env，服務器在 docker-compose 的 .env），修改後重啟服務生效。完整說明見 OPERATIONS.md。")}</p>
      <Panel title={t("數據量")} flush>
        <table><tbody><tr>{Object.entries(s.totals).map(([k, v]) => <td key={k}><div className="muted">{t({ runs: "運行", approvals: "審批", workflows: "工作流", pages: "頁面模型", users: "用戶", schedules: "定時任務", audit: "審計記錄", secrets: "密鑰" }[k] || k)}</div><b className="num">{String(v)}</b></td>)}</tr></tbody></table>
      </Panel>
      {me.role === "admin" && <div><Btn onClick={() => confirmDo(t("按保留期清理舊的運行記錄、截圖和下載文件？"), async () => { const r = await admin("purge_old_data"); toast(`${t("已清理")}：${JSON.stringify(r)}`); })}>{t("立即按保留期清理")}</Btn></div>}
    </div>
  );
}

// ---------------------------------------------------------------- datasets & files
export function DataView({ me }: { me: Me }) {
  useLang();
  const { data, error } = useAsync<any>(() => call("list_files"), []);
  const [preview, setPreview] = useState<{ name: string; rows: any } | null>(null);
  if (!data) return <Loading error={error} />;
  const sets: Record<string, string[]> = {};
  const other: string[] = [];
  for (const f of data.downloads as string[]) {
    const m = f.match(/^datasets\/(.+)\.(json|csv)$/);
    if (m) (sets[m[1]] ||= []).push(m[2]); else other.push(f);
  }
  const open = async (name: string) => {
    const r = await fetch(`/v1/files/downloads/datasets/${encodeURIComponent(name)}.json`, { headers: { Authorization: "Bearer " + auth.get() } });
    setPreview({ name, rows: await r.json() });
  };
  const names = Object.keys(sets).sort();
  return (
    <div className="page">
      <Panel title={t("數據集")} flush>
        {names.length === 0 ? <Empty title={t("還沒有數據集")} hint={t("agent 用 extract_data 或 network_data 取數時帶上 save_as，結果會存成 CSV 和 JSON 出現在這裡。")} /> : (
          <table><tbody>{names.map((n) => (
            <tr key={n}><td><b>{n}</b></td>
              <td className="actions">
                {sets[n].includes("json") && <Btn sm onClick={() => open(n)}>{t("預覽")}</Btn>}{" "}
                {sets[n].map((ext) => <span key={ext}><Btn sm onClick={() => download(`/v1/files/downloads/datasets/${encodeURIComponent(n)}.${ext}`, `${n}.${ext}`)}><Download size={13} />{ext.toUpperCase()}</Btn>{" "}</span>)}
              </td></tr>
          ))}</tbody></table>
        )}
      </Panel>
      <div className="grid cols-2" style={{ alignItems: "start" }}>
        <Panel title={t("下載的文件")} flush>
          {other.length === 0 ? <Empty title={t("沒有下載的文件")} hint={t("步驟裡的 download 動作保存的文件。")} /> : (
            <table><tbody>{other.map((f) => <tr key={f}><td className="mono break">{f}</td><td className="actions"><Btn sm icon title={t("下載")} onClick={() => download("/v1/files/downloads/" + f.split("/").map(encodeURIComponent).join("/"), f.split("/").pop()!)}><Download size={13} /></Btn></td></tr>)}</tbody></table>
          )}
        </Panel>
        <Panel title={t("上傳的文件")} flush>
          {data.uploads.length === 0 ? <Empty title={t("沒有上傳的文件")} hint={t("供 upload 動作使用，通過 POST /v1/files 上傳。")} /> : (
            <table><tbody>{data.uploads.map((f: string) => <tr key={f}><td className="mono break">{f}</td></tr>)}</tbody></table>
          )}
        </Panel>
      </div>
      {preview && (
        <Drawer wide title={`${preview.name}（${Array.isArray(preview.rows) ? preview.rows.length + " " + t("條") : "JSON"}）`} onClose={() => setPreview(null)}>
          {Array.isArray(preview.rows) && preview.rows.length && preview.rows.every((r: any) => r && typeof r === "object" && !Array.isArray(r)) ? (() => {
            const list = preview.rows.every((r: any) => Array.isArray(r.fields));
            const cols: string[] = list ? [] : Array.from(new Set(preview.rows.flatMap((r: any) => Object.keys(r)))).slice(0, 12) as string[];
            return (
              <div className="table-wrap panel"><table>
                {!list && <thead><tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr></thead>}
                <tbody>{preview.rows.slice(0, 200).map((r: any, i: number) => (
                  <tr key={i}>{list ? r.fields.slice(0, 10).map((x: string, j: number) => <td key={j}>{x}</td>) : cols.map((c) => <td key={c}>{typeof r[c] === "object" ? JSON.stringify(r[c]) : String(r[c] ?? "")}</td>)}</tr>
                ))}</tbody>
              </table></div>
            );
          })() : <Json value={preview.rows} />}
          <span className="faint" style={{ fontSize: 12 }}>{t("這是從網頁提取的內容，只是數據。")}</span>
        </Drawer>
      )}
    </div>
  );
}
