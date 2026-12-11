import { useState } from "react";
import { Download } from "lucide-react";
import { auth, call, download } from "../api";
import { t, useLang } from "../i18n";
import { Btn, Drawer, Empty, Json, Loading, Panel, useAsync } from "../ui";
import type { Me } from "../App";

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
