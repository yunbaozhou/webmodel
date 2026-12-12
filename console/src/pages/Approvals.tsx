import { useState } from "react";
import { admin } from "../api";
import { t, useLang } from "../i18n";
import { AuthImg, Badge, Btn, Empty, FilterBar, Json, Loading, Modal, Pager, Panel, Time, noFlt, sinceOf, toast, useAsync, useLive, useSite } from "../ui";
import type { Flt } from "../ui";
import type { Me } from "../App";

function Request({ a, me, onDone }: { a: any; me: Me; onDone: () => void }) {
  const [note, setNote] = useState("");
  const [zoom, setZoom] = useState(false);
  const mine = a.user?.startsWith(me.user + "(");
  const decide = async (approve: boolean) => {
    await admin("decide_approval", { approval_id: a.id, approve, note });
    toast(approve ? t("已批准") : t("已拒絕"));
    onDone();
  };
  const step = Object.fromEntries(Object.entries(a.step || {}).filter(([k]) => !["form", "form_digest", "heal_candidate"].includes(k)));
  return (
    <section className="panel" data-approval={a.id}>
      <div className="grid cols-2" style={{ gap: 0 }}>
        <div className="panel-body col gap16" style={{ borderRight: "1px solid var(--line)" }}>
          <div className="col" style={{ gap: 4 }}>
            <h2 style={{ fontSize: 15 }}>{a.step?.action} 「{a.element?.name || a.step?.element || "—"}」</h2>
            <div className="row muted"><Badge status={a.status} /><Time ts={a.created} /><span>{t("申請人")} {a.user}</span></div>
            <span className="muted">{a.reason}</span>
          </div>
          <dl className="kv">
            <dt>{t("要操作的元素")}</dt><dd><b>{a.element?.name || "—"}</b> <span className="muted">{a.element?.role}</span>{a.element?.context && <div className="muted">{a.element.context}</div>}</dd>
            <dt>{t("頁面")}</dt><dd className="break">{a.url}</dd>
            <dt>{a.run_id ? t("運行") : t("會話")}</dt>
            <dd>{a.run_id ? <a className="link mono" href={"#/runs/" + a.run_id}>{a.run_id}</a> : <a className="link mono" href={"#/sessions/" + a.session_id}>{(a.session_id || "").slice(0, 16)}…</a>}</dd>
          </dl>
          {a.step?.form?.length > 0 && (
            <div className="col">
              <h3>{t("頁面上將要提交的內容")}</h3>
              <pre>{a.step.form.join("\n")}</pre>
              <span className="faint" style={{ fontSize: 12 }}>{t("批准只對這些值有效。之後如果被改動，這張審批單作廢，agent 需要重新申請。")}</span>
            </div>
          )}
          {a.step?.heal_candidate && (
            <div className="col">
              <h3>{t("頁面改版：元素定位已變化")}</h3>
              <span className="muted">{t("系統找到的最接近的元素是")} <b>{a.step.heal_candidate.name}</b>{t("。批准後會用它繼續，並更新頁面模型。")}</span>
            </div>
          )}
          <details><summary className="muted" style={{ cursor: "pointer" }}>{t("步驟詳情")}</summary><div style={{ marginTop: 8 }}><Json value={step} /></div></details>
          {a.can_decide || mine ? (
            <div className="col">
              <input value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("備註（可選，會記入審計）")} aria-label={t("備註")} />
              <div className="row">
                <Btn kind="primary" disabled={mine} onClick={() => decide(true)}>{t("批准")}</Btn>
                <Btn kind="danger" onClick={() => decide(false)}>{t("拒絕")}</Btn>
                {mine && <span className="muted">{t("這是用你自己的 key 發起的操作，要由管理員批准。給 agent 建一把它自己的 key（「我的 agent」），之後它的審批就由你決定。")}</span>}
              </div>
            </div>
          ) : <span className="muted">{t("由這個 agent 的主人或管理員決定。")}</span>}
        </div>
        <div className="panel-body">
          <div className="shot-frame" style={{ cursor: "zoom-in" }} onClick={() => setZoom(true)}>
            <AuthImg src={a.has_shot === 0 ? null : `/v1/approvals/${a.id}/screenshot.png`} alt={t("申請時的頁面截圖")} />
          </div>
          <span className="faint" style={{ fontSize: 12 }}>{t("申請時 agent 看到的頁面。點擊放大。")}</span>
        </div>
      </div>
      {zoom && <Modal wide title={t("申請時的頁面截圖")} onClose={() => setZoom(false)}><div className="shot-frame"><AuthImg src={`/v1/approvals/${a.id}/screenshot.png`} alt="" /></div></Modal>}
    </section>
  );
}

export function Approvals({ me }: { me: Me }) {
  useLang();
  const [offset, setOffset] = useState(0);
  const [site] = useSite();
  const [flt, setFlt] = useState<Flt>(noFlt);
  const pend = useAsync<any>(() => admin("search_approvals", { status: "pending", limit: 50, site: site || null }), [site]);
  const hist = useAsync<any>(() => admin("search_approvals", {
    status: flt.status || "decided", limit: 20, offset, site: site || null, user: flt.q || null, since: sinceOf(flt.range),
  }), [offset, site, flt]);
  const reload = () => { pend.reload(true); hist.reload(true); };
  useLive(["approval", "approval_requested"], reload);
  if (!pend.data) return <Loading error={pend.error} />;
  return (
    <div className="page">
      {pend.data.items.length === 0 && <div className="panel"><Empty title={t("沒有待審批的操作")} hint={t("agent 要做刪除、支付、提交這類高風險操作時，會停下來在這裡等你決定。")} /></div>}
      {pend.data.items.map((a: any) => <Request key={a.id} a={a} me={me} onDone={reload} />)}
      <FilterBar value={flt} onChange={(f) => { setFlt(f); setOffset(0); }} placeholder={t("按申請人篩選")}
        statuses={[["", "全部結果"], ["approved", "已批准"], ["used", "已使用"], ["rejected", "已拒絕"], ["expired", "已過期"]]} />
      <Panel title={t("已處理")} flush>
        {!hist.data ? <Loading error={hist.error} /> : hist.data.items.length === 0 ? <Empty title={t("還沒有處理過的審批")} /> : (
          <>
            <div className="table-wrap"><table>
              <thead><tr><th>{t("時間")}</th><th>{t("操作")}</th><th>{t("申請人")}</th><th>{t("結果")}</th><th>{t("處理人")}</th><th>{t("備註")}</th></tr></thead>
              <tbody>{hist.data.items.map((a: any) => (
                <tr key={a.id}><td><Time ts={a.created} /></td><td>{a.reason}</td><td className="muted">{a.user}</td><td><Badge status={a.status} /></td><td className="muted">{a.decided_by || "—"}</td><td className="muted">{a.note || ""}</td></tr>
              ))}</tbody>
            </table></div>
            <Pager total={hist.data.total} limit={20} offset={offset} onChange={setOffset} />
          </>
        )}
      </Panel>
    </div>
  );
}
