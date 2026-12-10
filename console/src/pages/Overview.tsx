import { useRef, useState } from "react";
import { admin } from "../api";
import { t, useLang } from "../i18n";
import { Badge, Empty, fmtDur, Loading, Panel, Time, useAsync, useLive } from "../ui";
import type { Me } from "../App";

type Day = { day: string; succeeded: number; failed: number; other: number };
const SERIES: [keyof Omit<Day, "day">, string, string][] = [
  ["succeeded", "成功", "var(--chart-ok)"], ["failed", "失敗", "var(--chart-failed)"], ["other", "其他（取消、暫停、進行中）", "var(--chart-other)"],
];

/** Runs per day, stacked by outcome. The legend and the tooltip name every segment, so colour never stands alone. */
function RunsChart({ data }: { data: Day[] }) {
  const [tip, setTip] = useState<{ x: number; y: number; d: Day } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const W = 720, H = 200, L = 28, B = 22, T = 8;
  const max = Math.max(1, ...data.map((d) => d.succeeded + d.failed + d.other));
  const ticks = max <= 4 ? max : 4;
  const step = (W - L) / data.length, bw = Math.min(28, step - 10);
  const y = (v: number) => T + (H - T - B) * (1 - v / max);
  return (
    <div className="chart" ref={box} onMouseLeave={() => setTip(null)}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("最近 14 天每天的運行次數")}>
        {Array.from({ length: ticks + 1 }, (_, i) => Math.round((max * i) / ticks)).map((v, i) => (
          <g key={i}>
            <line className="gridline" x1={L} x2={W} y1={y(v)} y2={y(v)} />
            <text x={L - 6} y={y(v) + 4} textAnchor="end">{v}</text>
          </g>
        ))}
        {data.map((d, i) => {
          const x = L + i * step + (step - bw) / 2;
          let acc = 0;
          const total = d.succeeded + d.failed + d.other;
          return (
            <g key={d.day} onMouseMove={(e) => {
              const r = box.current!.getBoundingClientRect();
              setTip({ x: e.clientX - r.left, y: e.clientY - r.top, d });
            }}>
              <rect x={L + i * step} y={T} width={step} height={H - T - B} fill="transparent" />
              {SERIES.map(([k, , color]) => {
                const v = d[k];
                if (!v) return null;
                const y1 = y(acc + v), h = y(acc) - y1;
                acc += v;
                // 2px surface gap between segments; only the top of the stack is rounded
                return <rect key={k} x={x} y={y1 + (acc < total ? 1 : 0)} width={bw} height={Math.max(1, h - (acc < total ? 2 : 1))} rx={acc === total ? 3 : 0} fill={color} />;
              })}
              {(i % 2 === 1 || data.length <= 7) && <text x={x + bw / 2} y={H - 6} textAnchor="middle">{d.day.slice(5)}</text>}
            </g>
          );
        })}
      </svg>
      {tip && (
        <div className="tip" style={{ left: Math.min(tip.x + 12, (box.current?.clientWidth || 0) - 190), top: Math.max(0, tip.y - 70) }}>
          <b>{tip.d.day}</b>
          {SERIES.map(([k, label, color]) => (
            <div key={k} className="row nowrap" style={{ gap: 6 }}>
              <i style={{ width: 8, height: 8, borderRadius: 2, background: color, display: "inline-block" }} />
              <span className="grow">{t(label)}</span><span className="num">{tip.d[k]}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function Overview({ me }: { me: Me }) {
  useLang();
  const { data: o, error, reload } = useAsync<any>(() => admin("overview"), []);
  useLive(["run", "approval", "approval_requested", "session", "page_changed"], () => reload(true));
  if (!o) return <Loading error={error} />;
  const todo: [string, number, string][] = [
    [t("待審批的操作"), o.pending_approvals, "#/approvals"],
    [t("等人處理的會話（驗證碼等）"), o.sessions_need_human, "#/sessions"],
    [t("暫停中的運行"), o.runs_paused, "#/runs"],
    [t("等待發布的工作流草稿"), o.workflows.pending_drafts + o.workflows.draft, "#/workflows"],
  ];
  const nothing = todo.every((x) => !x[1]);
  const total24 = o.runs_24h.succeeded + o.runs_24h.failed + o.runs_24h.other;
  return (
    <div className="page">
      <div className="grid cols-4">
        <a className="panel stat" href="#/approvals">
          <span className="label">{t("待審批")}</span>
          <span className="value">{o.pending_approvals}</span>
          <span className="hint">{o.pending_approvals ? t("agent 正在等你決定") : t("沒有等待中的申請")}</span>
        </a>
        <a className="panel stat" href="#/runs">
          <span className="label">{t("過去 24 小時的運行")}</span>
          <span className="value">{total24}</span>
          <span className="hint">{t("成功")} {o.runs_24h.succeeded}　{t("失敗")} {o.runs_24h.failed}</span>
        </a>
        <a className="panel stat" href="#/runs">
          <span className="label">{t("7 天成功率")}</span>
          <span className="value">{o.success_rate_7d == null ? "—" : Math.round(o.success_rate_7d * 100) + "%"}</span>
          <span className="hint">{o.runs_7d ? `${o.runs_7d} ${t("次已結束的運行")}` : t("還沒有結束的運行")}{o.median_seconds != null && `　${t("中位耗時")} ${fmtDur(o.median_seconds)}`}</span>
        </a>
        <a className="panel stat" href="#/sessions">
          <span className="label">{t("打開的瀏覽器會話")}</span>
          <span className="value">{o.sessions_open}</span>
          <span className="hint">{o.runs_running} {t("個運行正在執行")}</span>
        </a>
      </div>
      <div className="grid cols-main">
        <Panel title={t("最近 14 天的運行")} actions={<div className="legend">{SERIES.map(([k, label, color]) => <span key={k}><i style={{ background: color }} />{t(label)}</span>)}</div>}>
          {o.series.some((d: Day) => d.succeeded + d.failed + d.other) ? <RunsChart data={o.series} /> : <Empty title={t("還沒有運行記錄")} hint={t("agent 運行工作流後，這裡會顯示每天的結果。")} />}
        </Panel>
        <Panel title={t("需要你處理")} flush>
          {nothing ? <Empty title={t("都處理完了")} hint={t("沒有待審批、待接管或待發布的事項。")} /> : (
            <table><tbody>
              {todo.filter((x) => x[1]).map(([label, n, href]) => (
                <tr key={href + label} className="click" onClick={() => (location.hash = href)}><td>{label}</td><td className="num actions"><b>{n}</b></td></tr>
              ))}
            </tbody></table>
          )}
        </Panel>
      </div>
      <div className="grid cols-2">
        <Panel title={t("最近失敗的運行")} flush>
          {o.recent_failures.length ? (
            <div className="table-wrap"><table><tbody>
              {o.recent_failures.map((r: any) => (
                <tr key={r.id} className="click" onClick={() => (location.hash = "#/runs/" + r.id)}>
                  <td><div className="truncate" style={{ maxWidth: 420 }}><b>{r.ref}</b></div><div className="muted truncate" style={{ maxWidth: 420 }}>{r.error}</div></td>
                  <td className="actions"><Time ts={r.created} /></td>
                </tr>
              ))}
            </tbody></table></div>
          ) : <Empty title={t("沒有失敗的運行")} />}
        </Panel>
        <Panel title={t("接下來的定時任務")} flush>
          {o.upcoming.length ? (
            <table><tbody>
              {o.upcoming.map((s: any) => (
                <tr key={s.id} className="click" onClick={() => (location.hash = "#/schedules")}>
                  <td><b>{s.name}</b><div className="muted truncate" style={{ maxWidth: 360 }}>{s.target}</div></td>
                  <td>{s.last_status && <Badge status={s.last_status} />}</td>
                  <td className="actions"><Time ts={s.next_run} /></td>
                </tr>
              ))}
            </tbody></table>
          ) : <Empty title={t("沒有啟用的定時任務")} hint={t("已發布的工作流可以按 cron 定時運行。")} />}
        </Panel>
      </div>
      <p className="faint" style={{ fontSize: 12 }}>
        webmodel {o.health.version}　{t("瀏覽器")} {o.health.browser ? t("正常") : t("未連接")}　{t("出口代理")} {o.health.egress_proxy ? t("已啟用") : t("未啟用")}　{t("已運行")} {fmtDur(o.health.uptime_s)}　{t("租戶")} {me.tenant}
      </p>
    </div>
  );
}
