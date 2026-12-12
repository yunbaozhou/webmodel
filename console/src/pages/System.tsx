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
    <Panel title={t("允許訪問的網站")}>
      <div className="col" data-network-policy>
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

export function SystemView({ me }: { me: Me }) {
  useLang();
  const { data: s, error } = useAsync<any>(() => admin("system_info"), []);
  if (!s) return <Loading error={error} />;
  const st = s.settings;
  const yes = (b: boolean) => (b ? t("是") : t("否"));
  const rows: [string, any, string?][] = [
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
