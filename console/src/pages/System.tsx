import { useState } from "react";
import { admin } from "../api";
import { t, useLang } from "../i18n";
import { Btn, Field, fmtDur, Loading, Panel, Time, toast, useAsync, confirmDo } from "../ui";
import type { Me } from "../App";

// Which sites sessions may reach. Saved to the database and in force at once: no restart.
function NetworkPolicy() {
  useLang();
  const { data, error, reload } = useAsync<any>(() => admin("get_network_policy"), []);
  const [f, setF] = useState<{ scope: string; hosts: string; sub: string } | null>(null);
  const [busy, setBusy] = useState(false);
  if (!data) return <Panel title={t("允許訪問的網站")}><Loading error={error} /></Panel>;
  const cur = { scope: data.scope as string, hosts: (data.hosts as string[]).join("\n"), sub: data.subresource_policy as string };
  const v = f || cur;
  const listed = v.scope === "listed";
  const dirty = v.scope !== cur.scope || v.hosts.trim() !== cur.hosts.trim() || v.sub !== cur.sub;
  const save = async () => {
    setBusy(true);
    try {
      await admin("set_network_policy", { scope: v.scope, hosts: v.hosts.split(/[\n,，、\s]+/).filter(Boolean), subresource_policy: v.sub });
      setF(null); reload(); toast(t("已保存，立即生效（不用重啟）"));
    } catch (e: any) { toast(e?.message || String(e), true); } finally { setBusy(false); }
  };
  const reset = () => confirmDo(t("放棄在管理台保存的設置，恢復為啟動時的配置？"), async () => { await admin("reset_network_policy"); setF(null); reload(); toast(t("已恢復為啟動配置")); });
  return (
    <Panel title={t("允許訪問的網站")} hint={t("決定 agent 的會話能打開哪些地址。保存後立即生效，已經打開的會話也一樣。webmodel 自己的後台地址始終不能從會話裡打開。")}>
      <div className="col measure" data-network-policy>
        <label className="choice"><input type="radio" name="np" checked={v.scope === "all"} onChange={() => setF({ ...v, scope: "all" })} />
          <span><b>{t("不限制")}</b><span className="muted"> · {t("所有地址都可以訪問，包括內網和本機")}</span></span></label>
        <label className="choice"><input type="radio" name="np" checked={v.scope === "public"} onChange={() => setF({ ...v, scope: "public" })} />
          <span><b>{t("只允許公網網站")}</b><span className="muted"> · {t("內網和本機地址要在下面列出才能訪問")}</span></span></label>
        <label className="choice"><input type="radio" name="np" checked={listed} onChange={() => setF({ ...v, scope: "listed" })} />
          <span><b>{t("只允許下面列出的網站")}</b><span className="muted"> · {t("其他網站一律拒絕")}</span></span></label>
        {v.scope !== "all" && <Field label={listed ? t("允許的網站（每行一個）") : t("另外允許的內網或本機地址（每行一個）")}>
          <textarea className="mono" rows={Math.min(10, Math.max(3, v.hosts.split("\n").length + 1))} value={v.hosts} spellCheck={false}
            placeholder={"erp.mycorp.com\n*.mycorp.com\n10.0.0.5:8443"} onChange={(e) => setF({ ...v, hosts: e.target.value })} />
        </Field>}
        <p className="faint" style={{ fontSize: 12, margin: 0 }}>
          {listed ? t("可以寫域名、*.域名、域名:端口或 IP，也可以直接粘貼網址。")
            : v.scope === "public" ? t("要讓 agent 操作公司內部系統或本機演示站，把它們列在這裡。")
            : t("agent 可以打開任何地址。只有 webmodel 自己的後台地址始終不能從會話裡打開。多人共用的服務器建議改成下面兩項之一。")}
        </p>
        {listed && (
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

// What each setting is called and, in one line, what it does. Order = order on the page.
const GROUPS: [string, string][] = [["approvals", "審批"], ["runs", "腳本與步驟"], ["explore", "頁面探索"], ["capacity", "容量與保留"]];
const META: Record<string, { label: string; desc?: string; unit?: string; names?: Record<string, string> }> = {
  approval_mode: { label: "默認審批策略", desc: "沒有自己設置審批策略的用戶用這個", names: { off: "全部放行", risky: "只審高風險操作", writes: "所有寫入都審" } },
  admin_approves: { label: "管理員可以代批", desc: "agent 的主人不在時，管理員也能批准或拒絕" },
  approval_wait_s: { label: "調用內等待審批", desc: "期間批准，agent 直接繼續，不用人通知", unit: "秒" },
  approval_ttl_s: { label: "審批有效期", desc: "批准後多久內可以使用", unit: "秒" },
  approval_bind: { label: "審批綁定表單內容", desc: "批准後表單內容變了要重新審批", names: { form: "綁定", off: "不綁定" } },
  on_stuck: { label: "腳本某一步失敗時", desc: "交給 agent 判斷後繼續，或直接記為失敗", names: { pause: "暫停，交給 agent", fail: "直接失敗" } },
  agent_wait_s: { label: "等 agent 接手", desc: "暫停的運行超過這個時間沒人接手就記為失敗", unit: "秒" },
  heal_mode: { label: "元素定位自動修復", desc: "頁面改版後按備用方式找到元素", names: { safe: "只修復讀取和輸入步驟", auto: "全部自動修復", off: "關閉" } },
  step_timeout_ms: { label: "單步超時", unit: "毫秒" },
  fast_settle_ms: { label: "步驟間最短等待", desc: "頁面沒有動靜時只等這麼久；0 表示總是等滿", unit: "毫秒" },
  step_shots: { label: "逐步截圖", desc: "回看時每一步的畫面", names: { all: "會話和運行都截", runs: "只截工作流運行", off: "關閉" } },
  trace_mode: { label: "錄製 Trace", desc: "排查問題時下載", names: { on_failure: "失敗時保留", always: "總是保留", off: "關閉" } },
  auto_explore: { label: "首次打開時自動探索頁面", desc: "後台點開選項卡、下拉框、彈窗，記下隱藏的控件" },
  explore_budget_s: { label: "單次探索時間上限", desc: "沒探索完的下次繼續", unit: "秒" },
  max_sessions: { label: "同時打開的會話上限", unit: "個" },
  max_sessions_per_user: { label: "每個用戶的會話上限", unit: "個" },
  idle_timeout: { label: "會話空閒多久後關閉", unit: "秒" },
  rate_limit_per_min: { label: "每個 key 每分鐘請求數", unit: "次" },
  retention_days: { label: "運行記錄和截圖保留", unit: "天" },
  audit_retention_days: { label: "審計日誌保留", unit: "天" },
};

function Settings() {
  useLang();
  const { data, error, reload } = useAsync<any>(() => admin("get_settings"), []);
  const [edit, setEdit] = useState<Record<string, any>>({});
  const [busy, setBusy] = useState(false);
  if (!data) return <Panel title={t("服務設置")}><Loading error={error} /></Panel>;
  const items: any[] = data.items;
  const val = (it: any) => (it.key in edit ? edit[it.key] : it.value);
  const dirty = Object.keys(edit).filter((k) => edit[k] !== items.find((i) => i.key === k)?.value);
  const set = (k: string, v: any) => setEdit((e) => ({ ...e, [k]: v }));
  const save = async () => {
    setBusy(true);
    try {
      await admin("set_settings", { values: Object.fromEntries(dirty.map((k) => [k, edit[k]])) });
      setEdit({}); reload(true); toast(t("已保存，立即生效（不用重啟）"));
    } catch (e: any) { toast(e?.message || String(e), true); } finally { setBusy(false); }
  };
  return (
    <Panel title={t("服務設置")} hint={t("這裡的修改立即生效，不用重啟，並記入審計日誌。帶圓點的項已經和配置文件不同，可以單獨恢復。")} flush>
      <div data-settings>
        {GROUPS.map(([g, name]) => (
          <div className="set-group" key={g}>
            <h3>{t(name)}</h3>
            {items.filter((it) => it.group === g && META[it.key]).map((it) => {
              const m = META[it.key];
              return (
                <div className="set-row" key={it.key} data-setting={it.key}>
                  <div className="what"><span>{t(m.label)}</span>{m.desc && <small>{t(m.desc)}</small>}</div>
                  <div className="ctl" title={it.env}>
                    {it.changed && !(it.key in edit) && <Btn sm kind="ghost" title={`${t("恢復為配置文件的值")}：${String(m.names?.[it.startup] ? t(m.names[it.startup]) : it.startup)}`}
                      onClick={async () => { await admin("reset_settings", { keys: [it.key] }); reload(true); }}><span className="dot" />{t("恢復")}</Btn>}
                    {it.kind === "bool" ? <button type="button" role="switch" className="switch" aria-checked={!!val(it)} aria-label={t(m.label)} onClick={() => set(it.key, !val(it))} />
                      : it.kind === "choice" ? <select value={val(it)} aria-label={t(m.label)} onChange={(e) => set(it.key, e.target.value)}>{it.choices.map((c: string) => <option key={c} value={c}>{t(m.names?.[c] || c)}</option>)}</select>
                      : <><input type="number" value={val(it)} min={it.min} max={it.max} aria-label={t(m.label)} onChange={(e) => set(it.key, e.target.value === "" ? "" : Number(e.target.value))} /><span className="unit">{t(m.unit || "")}</span></>}
                  </div>
                </div>
              );
            })}
          </div>
        ))}
        {dirty.length > 0 && (
          <div className="save-bar">
            <Btn kind="primary" disabled={busy || dirty.some((k) => edit[k] === "")} onClick={save}>{t("保存")}（{dirty.length}）</Btn>
            <Btn kind="ghost" onClick={() => setEdit({})}>{t("放棄修改")}</Btn>
          </div>
        )}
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
  const fixed: [string, any, string][] = [
    [t("工作流並發數"), st.workers, "WM_WORKERS"],
    [t("Webhook 通知"), yes(st.webhook), "WM_WEBHOOK_URL"],
    [t("服務端大模型（instruct、輔助修復）"), yes(st.server_llm), "WM_LLM_*"],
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
      {me.role === "admin" && <Settings />}
      <Panel title={t("啟動時固定的配置")} hint={t("這幾項在服務啟動時讀取，要在配置文件裡改（本機是 config.env，服務器是 docker-compose 的 .env），改後重啟生效。")} flush>
        <table><tbody>{fixed.map(([k, v, env]) => <tr key={k}><td style={{ width: "40%" }}>{k}</td><td className="break">{String(v)}</td><td className="actions faint mono">{env}</td></tr>)}</tbody></table>
      </Panel>
      <Panel title={t("數據量")} flush>
        <table><tbody><tr>{Object.entries(s.totals).map(([k, v]) => <td key={k}><div className="muted">{t({ runs: "運行", approvals: "審批", workflows: "工作流", pages: "頁面模型", users: "用戶", schedules: "定時任務", audit: "審計記錄", secrets: "密鑰" }[k] || k)}</div><b className="num">{String(v)}</b></td>)}</tr></tbody></table>
      </Panel>
      {me.role === "admin" && <div><Btn onClick={() => confirmDo(t("按保留期清理舊的運行記錄、截圖和下載文件？"), async () => { const r = await admin("purge_old_data"); toast(`${t("已清理")}：${JSON.stringify(r)}`); })}>{t("立即按保留期清理")}</Btn></div>}
    </div>
  );
}
