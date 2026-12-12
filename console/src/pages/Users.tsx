import { useState } from "react";
import { admin, auth } from "../api";
import { t, useLang } from "../i18n";
import { Btn, CopyBtn, Loading, Modal, Panel, Time, toast, useAsync, confirmDo } from "../ui";
import type { Me } from "../App";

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
        <p className="faint" style={{ fontSize: 12, marginTop: 8 }}>{t("每位同事一個 key。agent 的 key 由每個人在「我的 agent」裡自己創建：agent 需要的審批發給它的主人。")}</p>
      </Panel>
      <Panel flush>
        {!list.data ? <Loading error={list.error} /> : (
          <div className="table-wrap"><table>
            <thead><tr><th>{t("名稱")}</th><th>{t("角色")}</th><th>id</th><th>{t("創建時間")}</th><th></th></tr></thead>
            <tbody>{list.data.map((u) => (
              <tr key={u.id} style={u.disabled ? { opacity: 0.5 } : undefined}>
                <td><b>{u.name}</b>{u.id === me.user_id && <span className="tag" style={{ marginLeft: 6 }}>{t("你")}</span>}</td>
                <td>{t(u.role)}{u.owner ? <span className="muted"> · {list.data!.find((x) => x.id === u.owner)?.name || u.owner}</span> : null}{u.disabled ? <span className="tag" style={{ marginLeft: 6 }}>{t("已停用")}</span> : null}</td>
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
