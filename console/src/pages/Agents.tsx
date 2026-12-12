import { useState } from "react";
import { admin, call } from "../api";
import { t, useLang } from "../i18n";
import { Btn, CopyBtn, Field, Loading, Modal, Panel, Time, toast, useAsync, confirmDo } from "../ui";
import type { Me } from "../App";

const MODES: [string, string, string][] = [
  ["off", "全部放行", "任何操作都不等審批，一直執行到結束"],
  ["risky", "只審高風險操作", "提交訂單、刪除、付款、發送等操作等我批准"],
  ["writes", "所有寫入都審", "每一次提交或保存都等我批准"],
];

function Policy() {
  useLang();
  const { data, error, reload } = useAsync<any>(() => call("get_approval_policy"), []);
  const [f, setF] = useState<{ mode: string; sites: [string, string][] } | null>(null);
  const [busy, setBusy] = useState(false);
  if (!data) return <Panel title={t("我的審批策略")}><Loading error={error} /></Panel>;
  const cur = { mode: data.mode as string, sites: Object.entries(data.sites as Record<string, string>) };
  const v = f || cur;
  const dirty = JSON.stringify(v) !== JSON.stringify(cur);
  const save = async () => {
    setBusy(true);
    try {
      await admin("set_approval_policy", { mode: v.mode, sites: Object.fromEntries(v.sites.filter(([h]) => h.trim())) });
      setF(null); reload(); toast(t("已保存，立即生效（不用重啟）"));
    } catch (e: any) { toast(e?.message || String(e), true); } finally { setBusy(false); }
  };
  return (
    <Panel title={t("我的審批策略")}>
      <div className="col" data-approval-policy>
        <p className="muted" style={{ margin: 0 }}>{t("決定你的 agent 哪些操作要先等你批准。只對你和你的 agent 生效，別人的不受影響。")}</p>
        {MODES.map(([k, name, hint]) => (
          <label className="choice" key={k}><input type="radio" name="ap" checked={v.mode === k} onChange={() => setF({ ...v, mode: k })} />
            <span><b>{t(name)}</b><span className="muted"> · {t(hint)}</span></span></label>
        ))}
        {v.mode === "off" && <p className="faint" style={{ fontSize: 12, margin: 0 }}>{t("放行的高風險操作仍會記入審計日誌，標記為「自動放行」。")}</p>}
        <Field label={t("個別系統單獨設置（可選）")}>
          <div className="col">
            {v.sites.map(([h, m], i) => (
              <div className="row nowrap" key={i}>
                <input className="mono grow" value={h} placeholder="erp.mycorp.com" aria-label={t("網站")} spellCheck={false}
                  onChange={(e) => setF({ ...v, sites: v.sites.map((x, k) => (k === i ? [e.target.value, x[1]] : x)) as [string, string][] })} />
                <select value={m} aria-label={t("策略")} onChange={(e) => setF({ ...v, sites: v.sites.map((x, k) => (k === i ? [x[0], e.target.value] : x)) as [string, string][] })}>
                  {MODES.map(([k, name]) => <option key={k} value={k}>{t(name)}</option>)}
                </select>
                <Btn sm kind="ghost" onClick={() => setF({ ...v, sites: v.sites.filter((_, k) => k !== i) })}>{t("移除")}</Btn>
              </div>
            ))}
            <div><Btn sm onClick={() => setF({ ...v, sites: [...v.sites, ["", v.mode === "off" ? "risky" : "off"]] })}>{t("添加一個系統")}</Btn></div>
          </div>
        </Field>
        <div className="row">
          <Btn kind="primary" disabled={!dirty || busy} onClick={save}>{t("保存")}</Btn>
          {dirty && <Btn kind="ghost" onClick={() => setF(null)}>{t("放棄修改")}</Btn>}
          <span className="grow" />
          {data.custom && <Btn sm kind="ghost" onClick={() => confirmDo(t("放棄你自己的審批策略，改用系統默認？"), async () => { await admin("reset_approval_policy"); setF(null); reload(); })}>{t("恢復系統默認")}</Btn>}
        </div>
      </div>
    </Panel>
  );
}

export function AgentsView({ me }: { me: Me }) {
  useLang();
  const list = useAsync<any[]>(() => admin("list_agents"), []);
  const [name, setName] = useState("");
  const [issued, setIssued] = useState<{ name: string; key: string } | null>(null);
  return (
    <div className="page">
      <Panel title={t("我的 agent")}>
        <p className="muted" style={{ marginTop: 0 }}>{t("給每個 agent 一把它自己的 key。agent 用它替你操作網頁；它需要的審批只發給你，由你在「審批」頁決定。agent 的 key 不能審批，也不能改這裡的設置。")}</p>
        <form className="row" onSubmit={async (e) => {
          e.preventDefault();
          try { const u = await admin("create_agent", { name }); setIssued({ name: u.name, key: u.api_key }); setName(""); list.reload(true); } catch (x: any) { toast(x.message, true); }
        }}>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder={t("名稱，如 報銷助手")} style={{ width: 240 }} aria-label={t("名稱")} />
          <button className="btn primary" type="submit" disabled={!name.trim()}>{t("創建並生成 key")}</button>
        </form>
      </Panel>
      <Panel flush>
        {!list.data ? <Loading error={list.error} /> : list.data.length === 0 ? <div className="empty"><b>{t("還沒有 agent")}</b><span className="muted">{t("在上面創建一個，把 key 配到你的 agent 裡。")}</span></div> : (
          <div className="table-wrap"><table data-agents>
            <thead><tr><th>{t("名稱")}</th><th>id</th><th>{t("創建時間")}</th><th></th></tr></thead>
            <tbody>{list.data.map((u) => (
              <tr key={u.id} style={u.disabled ? { opacity: 0.5 } : undefined}>
                <td><b>{u.name}</b>{u.disabled ? <span className="tag" style={{ marginLeft: 6 }}>{t("已停用")}</span> : null}</td>
                <td className="mono muted">{u.id}</td><td><Time ts={u.created} /></td>
                <td className="actions">{!u.disabled && <>
                  <Btn sm onClick={() => confirmDo(`${t("給")} ${u.name} ${t("換一個新 key？舊 key 立即失效。")}`, async () => { const r = await admin("rotate_agent_key", { agent_id: u.id }); setIssued({ name: u.name, key: r.api_key }); })}>{t("換 key")}</Btn>
                  <Btn sm kind="danger" onClick={() => confirmDo(`${t("停用")} ${u.name}？${t("它的 key 立即失效。")}`, async () => { await admin("disable_agent", { agent_id: u.id }); list.reload(true); })}>{t("停用")}</Btn>
                </>}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Panel>
      <Policy />
      {issued && (
        <Modal title={`${issued.name} ${t("的 API key")}`} onClose={() => setIssued(null)} footer={<Btn kind="primary" onClick={() => setIssued(null)}>{t("我已保存")}</Btn>}>
          <p>{t("這個 key 只顯示這一次。現在就複製並交給使用者；之後只能更換，不能再查看。")}</p>
          <div className="row nowrap"><pre className="grow" data-issued-key style={{ userSelect: "all" }}>{issued.key}</pre><CopyBtn text={issued.key} /></div>
        </Modal>
      )}
      {me.role === "viewer" && null}
    </div>
  );
}
