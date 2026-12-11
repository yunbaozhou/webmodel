import { useState } from "react";
import { admin, call } from "../api";
import { t, useLang } from "../i18n";
import { Btn, Empty, Loading, Panel, Time, toast, useAsync, confirmDo } from "../ui";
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
