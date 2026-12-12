import { useMemo, useState } from "react";
import { ArrowLeft, ChevronDown, ChevronRight, RefreshCw, Search, Trash2 } from "lucide-react";
import { admin, call } from "../api";
import { t, useLang } from "../i18n";
import { AuthImg, Badge, Btn, Empty, Loading, Panel, Pick, Tabs, Time, confirmDo, toast, useAsync, usePicked, useSite } from "../ui";
import type { Me } from "../App";

function Model({ p }: { p: any }) {
  const [state, setState] = useState<string>(p.states[0]?.id || "S0");
  const [sel, setSel] = useState<string | null>(null);
  const st = p.states.find((s: any) => s.id === state) || p.states[0];
  const onPicture = state === "S0" || state === "SD";
  const ids: string[] = st?.elements || [];
  const W = p.shot?.w || 1366, H = p.shot?.h || 900;
  const pick = (id: string) => {
    setSel(id);
    document.querySelector(`[data-el="${id}"]`)?.scrollIntoView({ block: "nearest" });
    document.querySelector(`[data-box="${id}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  };
  const label = (s: any) => s.id === "S0" ? t("初始頁面") : s.id === "SD" ? t("運行中發現的動態元素") : `${t("點擊")}「${p.elements[s.trigger]?.name || s.trigger}」${t("之後")}`;
  const cur = sel ? p.elements[sel] : null;
  return (
    <div className="col gap16">
      <div className="row">
        <div className="seg" role="group" aria-label={t("頁面狀態")}>
          {p.states.map((s: any) => <button key={s.id} aria-pressed={state === s.id} onClick={() => { setState(s.id); setSel(null); }}>{label(s)} <span className="faint num">{s.elements.length}</span></button>)}
        </div>
      </div>
      <div className="grid" style={{ gridTemplateColumns: "minmax(0, 1.9fr) minmax(0, 1fr)", alignItems: "start" }}>
        <div className="col">
          {p.shot ? (
            <div className="overlay"><div className="overlay-inner">
              <AuthImg src={`/v1/pages/shot.jpg?page_id=${encodeURIComponent(p.page_id)}`} alt={t("頁面截圖")} refreshKey={p.shot.at} />
              {onPicture && ids.map((id) => {
                const b = p.elements[id]?.box;
                if (!b || b[2] < 2 || b[3] < 2 || b[1] > H) return null;
                return <div key={id} className="box" data-box={id} aria-selected={sel === id} onClick={() => pick(id)}
                  style={{ left: (b[0] / W) * 100 + "%", top: (b[1] / H) * 100 + "%", width: (b[2] / W) * 100 + "%", height: (b[3] / H) * 100 + "%" }}><span className="lbl">{id}</span></div>;
              })}
            </div></div>
          ) : <div className="panel"><Empty title={t("這個頁面還沒有截圖")} hint={t("點「重新分析」，或等 agent 下次打開它。")} /></div>}
          <span className="faint" style={{ fontSize: 12 }}>{onPicture ? t("框出的是 agent 能操作的元素。點擊框或右側列表可以互相定位。") : t("這個狀態裡的元素藏在菜單或彈窗中，截圖上看不到；agent 使用時系統會先自動點開。")}</span>
        </div>
        <div className="col gap16">
          {cur && (
            <Panel title={<span><span className="faint mono">{sel}</span> {cur.name || t("（沒有名稱）")}</span>}>
              <dl className="kv">
                <dt>{t("角色")}</dt><dd>{cur.role}{cur.type ? ` / ${cur.type}` : ""}</dd>
                <dt>{t("可用定位器")}</dt><dd className="num">{cur.locators}{cur.locators === 0 && <span style={{ color: "var(--critical-ink)" }}> {t("沒有穩定的定位方式")}</span>}</dd>
                {cur.context && <><dt>{t("所在行")}</dt><dd>{cur.context}</dd></>}
                {cur.dialog && <><dt>{t("所在彈窗")}</dt><dd>{cur.dialog}</dd></>}
                {cur.form_submit && <><dt>{t("表單提交按鈕")}</dt><dd>{cur.form_submit}</dd></>}
                {cur.options && <><dt>{t("選項")}</dt><dd>{cur.options.join("、")}</dd></>}
                {cur.healed && <><dt>{t("自動修復於")}</dt><dd>{cur.healed}</dd></>}
              </dl>
            </Panel>
          )}
          <div className="panel el-list">
            {ids.map((id) => {
              const e = p.elements[id];
              if (!e) return null;
              return <div key={id} className="el-row" data-el={id} aria-selected={sel === id} onClick={() => pick(id)}>
                <span className="id">{id}</span><span className="tag">{e.role}</span><span className="grow truncate">{e.name || <span className="faint">{t("（沒有名稱）")}</span>}</span>
                {e.disabled && <span className="faint">{t("禁用")}</span>}
              </div>;
            })}
          </div>
        </div>
      </div>
    </div>
  );
}

function Detail({ id, me }: { id: string; me: Me }) {
  const [tab, setTab] = useState<"model" | "versions">("model");
  const page = useAsync<any>(() => admin("get_page", { page_id: id }), [id]);
  const vs = useAsync<any[]>(() => (tab === "versions" ? admin("page_versions", { page_id: id }) : Promise.resolve([])), [id, tab]);
  if (!page.data) return <Loading error={page.error} />;
  const p = page.data;
  return (
    <div className="page">
      <div className="row"><a className="btn ghost sm" href="#/pages"><ArrowLeft size={14} />{t("全部頁面")}</a></div>
      <div className="panel">
        <div className="panel-body row" style={{ gap: 16 }}>
          <div className="col grow" style={{ gap: 4 }}>
            <h1 className="truncate">{p.title || p.page_id}</h1>
            <span className="muted mono break">{p.url}</span>
            <div className="row muted"><span className="tag">v{p.version}</span><span>{Object.keys(p.elements).length} {t("個元素")}</span><span>{p.explored ? t("已探索隱藏狀態") : t("未探索隱藏狀態")}</span></div>
          </div>
          {me.role !== "viewer" && <Btn onClick={async () => { const r = await call("analyze_page", { url: p.url, explore: true }); toast(`${t("已重新分析")}：${r.elements} ${t("個元素")}`); page.reload(true); }}><RefreshCw size={14} />{t("重新分析")}</Btn>}
        </div>
        <Tabs value={tab} onChange={setTab} items={[["model", t("模型")], ["versions", t("版本")]]} />
        <div className="panel-body">
          {tab === "model" && <Model p={p} />}
          {tab === "versions" && (!vs.data ? <Loading error={vs.error} /> : (
            <div className="table-wrap"><table>
              <thead><tr><th>{t("版本")}</th><th>{t("原因")}</th><th>{t("時間")}</th><th></th></tr></thead>
              <tbody>{vs.data.map((v) => (
                <tr key={v.version}><td className="num"><b>v{v.version}</b></td><td className="muted">{v.reason}</td><td><Time ts={v.created} /></td>
                  <td className="actions">{me.role === "admin" && v.version !== p.version && <Btn sm onClick={() => confirmDo(`${t("把頁面模型回滾到")} v${v.version}？`, async () => { await admin("rollback_page", { page_id: id, version: v.version }); toast(t("已回滾")); page.reload(true); vs.reload(true); })}>{t("回滾到這個版本")}</Btn>}</td></tr>
              ))}</tbody>
            </table></div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function PagesView({ me, pageId }: { me: Me; pageId?: string }) {
  useLang();
  const [q, setQ] = useState("");
  const [tab, setTab] = useState<"pages" | "changes">("pages");
  const [site] = useSite();
  const [shut, setShut] = useState<Set<string>>(new Set());
  const picked = usePicked();
  const { data, error, reload } = useAsync<any[]>(() => call("list_pages", { site: site || null }), [pageId, site]);
  const changes = useAsync<any[]>(() => (tab === "changes" ? admin("list_changes", { limit: 100 }) : Promise.resolve([])), [tab]);
  const rows = useMemo(() => (data || []).filter((p) => !q || (p.page_id + " " + (p.title || "")).toLowerCase().includes(q.toLowerCase())), [data, q]);
  const groups = useMemo(() => {
    const m = new Map<string, any[]>();
    for (const p of rows) m.set(p.site, [...(m.get(p.site) || []), p]);
    return [...m.entries()];
  }, [rows]);
  if (pageId) return <Detail id={pageId} me={me} />;
  const remove = () => confirmDo(`${t("刪除選中的")} ${picked.ids.size} ${t("個頁面模型？下次打開這些頁面時會重新學習和探索；工作流不受影響。")}`, async () => {
    const r = await admin("delete_pages", { page_ids: [...picked.ids] });
    toast(`${t("已刪除")} ${r.deleted} ${t("個")}`); picked.clear(); reload(true);
  });
  return (
    <div className="page">
      <div className="panel">
        <Tabs value={tab} onChange={setTab} items={[["pages", t("頁面")], ["changes", t("改版記錄")]]} />
        {tab === "pages" && (
          <>
            <div className="panel-body row nowrap" style={{ position: "relative", borderBottom: "1px solid var(--line)" }}>
              <Search size={14} style={{ position: "absolute", left: 26, color: "var(--ink-3)" }} />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("按網址或標題篩選")} style={{ paddingLeft: 30, width: 320 }} aria-label={t("篩選頁面")} />
              <span className="muted num">{rows.length} / {data?.length ?? 0}</span>
              {site && <span className="tag">{site}</span>}
              <span className="grow" />
              {me.role === "admin" && picked.ids.size > 0 && <Btn sm kind="danger" onClick={remove}><Trash2 size={13} />{t("刪除所選")}（{picked.ids.size}）</Btn>}
            </div>
            {!data ? <Loading error={error} /> : rows.length === 0 ? (
              <Empty title={data.length || site ? t("沒有符合條件的頁面") : t("還沒有頁面模型")} hint={data.length || site ? undefined : me.role === "admin" ? t("agent 打開過的每個頁面都會在這裡留下模型：元素、定位器和隱藏的彈窗。") : t("你的 agent 打開過的頁面會在這裡留下模型：元素、定位器和隱藏的彈窗。")} />
            ) : (
              <div className="table-wrap"><table>
                <thead><tr>{me.role === "admin" && <th style={{ width: 28 }} />}<th>{t("頁面")}</th><th>{t("元素")}</th><th>{t("狀態數")}</th><th>{t("探索")}</th><th>{t("版本")}</th><th>{t("更新")}</th></tr></thead>
                {groups.map(([host, items]) => {
                  const ids = items.map((p) => p.page_id as string), open = !shut.has(host);
                  return (
                    <tbody key={host} data-site={host}>
                      <tr className="group click" onClick={() => setShut((old) => { const n = new Set(old); if (n.has(host)) n.delete(host); else n.add(host); return n; })}>
                        {me.role === "admin" && <td><Pick label={t("選擇這個站點的全部頁面")} checked={ids.every((i) => picked.has(i))} onChange={() => picked.all(ids)} /></td>}
                        <td colSpan={6}>{open ? <ChevronDown size={13} /> : <ChevronRight size={13} />} <b>{host}</b> <span className="muted num">{items.length} {t("個頁面")}</span></td>
                      </tr>
                      {open && items.map((p) => (
                        <tr key={p.page_id} className="click" onClick={() => (location.hash = "#/pages/" + encodeURIComponent(p.page_id))}>
                          {me.role === "admin" && <td><Pick label={t("選擇")} checked={picked.has(p.page_id)} onChange={() => picked.toggle(p.page_id)} /></td>}
                          <td><b>{p.title || "—"}</b><div className="muted mono truncate" style={{ maxWidth: 520 }}>{p.page_id.slice(host.length) || "/"}</div></td>
                          <td className="num">{p.elements}</td><td className="num">{p.states}</td>
                          <td className="muted">{p.explored ? t("已探索") : t("部分")}</td><td className="num">v{p.version}</td><td><Time ts={p.updated} /></td>
                        </tr>
                      ))}
                    </tbody>
                  );
                })}
              </table></div>
            )}
          </>
        )}
        {tab === "changes" && (!changes.data ? <Loading error={changes.error} /> : changes.data.length === 0 ? (
          <Empty title={t("沒有檢測到頁面改版")} hint={t("重新分析頁面，或給關鍵頁面建一個監控定時任務，元素的增減會記錄在這裡。")} />
        ) : (
          <div className="table-wrap"><table>
            <thead><tr><th>{t("時間")}</th><th>{t("頁面")}</th><th>{t("新增")}</th><th>{t("消失")}</th></tr></thead>
            <tbody>{changes.data.map((c) => (
              <tr key={c.id} className="click" onClick={() => (location.hash = "#/pages/" + encodeURIComponent(c.page_id))}>
                <td><Time ts={c.detected} /></td><td className="mono truncate" style={{ maxWidth: 360 }}>{c.page_id}{c.summary.monitor && <Badge status="changed" label={t("監控發現")} />}</td>
                <td className="muted">{(c.summary.added || []).slice(0, 6).join("、") || "—"}</td><td className="muted">{(c.summary.removed || []).slice(0, 6).join("、") || "—"}</td>
              </tr>
            ))}</tbody>
          </table></div>
        ))}
      </div>
    </div>
  );
}
