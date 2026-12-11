import { useState } from "react";
import { Plus } from "lucide-react";
import { admin, call } from "../api";
import { t, useLang } from "../i18n";
import { Badge, Btn, Empty, Field, Loading, Modal, Panel, Time, toast, useAsync, confirmDo } from "../ui";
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
