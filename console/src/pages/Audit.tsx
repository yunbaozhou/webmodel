import { useState } from "react";
import { Search } from "lucide-react";
import { admin } from "../api";
import { t, useLang } from "../i18n";
import { Drawer, Empty, Json, Loading, Pager, Panel, Time, useAsync } from "../ui";
import type { Me } from "../App";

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
