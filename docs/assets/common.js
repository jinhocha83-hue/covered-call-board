// 공통 유틸
const CC = (() => {
  const cache = {};
  async function j(path) {
    if (!cache[path]) cache[path] = fetch(path, { cache: "no-cache" }).then(r => { if (!r.ok) throw new Error(path); return r.json(); });
    return cache[path];
  }
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const series = i => css(`--series-${(i % 8) + 1}`);
  const fmt = (v, d = 1, suf = "") => (v === null || v === undefined || Number.isNaN(v)) ? "–" : `${Number(v).toLocaleString("ko-KR", { minimumFractionDigits: d, maximumFractionDigits: d })}${suf}`;
  const pct = (v, d = 1, sign = true) => v === null || v === undefined || Number.isNaN(v) ? "–" : `${sign && v > 0 ? "+" : ""}${fmt(v, d)}%`;
  const cls = v => v === null || v === undefined ? "" : v > 0 ? "pos" : v < 0 ? "neg" : "";
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
  const BENCH = { KOSPI200: "코스피200", KOSDAQ150: "코스닥150", SPX: "S&P500", NDX: "나스닥100" };
  const NAV = [["board", "index.html", "보드"], ["structure", "structure.html", "구조 비교"], ["compare", "compare.html", "기초지수 비교"],
               ["sim", "simulator.html", "현금흐름 시뮬레이터"], ["review", "review.html", "신규·변경 이력"]];
  const distSrc = f => f.dist_source ? `<span class="tag" title="분배금 출처">${esc(f.dist_source)}</span>` : '<span class="tag unv" title="분배 이력 없음/미수집">–</span>';
  const nextDist = f => f.next_dist ? `${f.next_dist.pay || f.next_dist.record} 지급 · 주당 ${fmt(f.next_dist.amount, f.market === "KR" ? 0 : 4)}${f.market === "KR" ? "원" : "$"}` : "–";
  const ratioText = f => f.call_ratio_pct == null ? "–" : (typeof f.call_ratio_pct === "number" ? f.call_ratio_pct + "%" : f.call_ratio_pct);
  const statusBadge = f => {
    const t = { verified: ["ok", "확인"], reported: ["rep", "공시·기사"], auto: ["unv", "추정"] }[f.status || "auto"];
    return `<span class="tag ${t[0]}" title="${esc(f.meta_source)}">${t[1]}</span>`;
  };
  function aumText(f) {
    if (f.market === "KR") {
      const a = f.aum_krw_100m;
      if (a == null) return "–";
      return a >= 10000 ? `${fmt(a / 10000, 1)}조` : `${fmt(a, 0)}억`;
    }
    if (f.aum_usd == null) return "–";
    return f.aum_usd >= 1e9 ? `$${fmt(f.aum_usd / 1e9, 2)}B` : `$${fmt(f.aum_usd / 1e6, 0)}M`;
  }
  // 운용사 짧은 표기 — 목록 폭을 줄이기 위해 법인격·'자산운용' 접미사를 떼고 title에 원명을 남긴다
  const ISSUER_CUT = [/\s*투자자산운용$/, /\s*자산운용$/, /\s*Investment Management( LLC)?$/i, /\s*Asset Management( LLC)?$/i,
    /\s*Global Investments$/i, /\s*Investments$/i, /\s*Advisors (LLC|Inc\.?)$/i, /\s*Group LLC$/i, /\s*Capital Management$/i,
    /\s*Management (LLC|Company|ETF)$/i, /\s*ETFs?$/i, /\s*Funds$/i, /\s*Advisors$/i, /\s*,?\s*(LLC|Inc\.?)$/, /\s*AG$/, /\s*AM$/];
  function issuerShort(f) {
    const s = String(f.issuer || "").trim();
    if (!s) return "–";
    let t = s;
    for (const re of ISSUER_CUT) t = t.replace(re, "");
    return t.trim() || s;
  }
  const aumKrw = (f, fx = 1400) => f.market === "KR" ? (f.aum_krw_100m || 0) * 1e8 : (f.aum_usd || 0) * fx;
  const atvText = f => f.atv20 == null ? "–" : f.market === "KR" ? `${fmt(f.atv20, 1)}억` : `$${fmt(f.atv20, 1)}M`;
  const atvKrw100m = (f, fx = 1400) => f.atv20 == null ? null : f.market === "KR" ? f.atv20 : f.atv20 * 1e6 * fx / 1e8;
  // 테마: auto(OS) → light → dark 순환, 브라우저별 기억
  const THEMES = { auto: "◐ 자동", light: "☀ 라이트", dark: "☾ 다크" };
  const getTheme = () => { try { return localStorage.getItem("cc-theme") || "auto"; } catch { return "auto"; } };
  const applyTheme = t => { if (t === "auto") document.documentElement.removeAttribute("data-theme"); else document.documentElement.setAttribute("data-theme", t); };
  applyTheme(getTheme());
  async function header(active) {
    document.querySelector("nav").innerHTML = NAV.map(([k, h, l]) => `<a data-k="${k}" href="${h}" class="${k === active ? "on" : ""}">${l}</a>`).join("");
    const meta = await j("data/meta.json").catch(() => ({}));
    const h = { ok: ["ok", "데이터 정상"], degraded: ["warn", "일부 소스 지연"], error: ["bad", "수집 장애"] }[meta.health || "ok"];
    const healthTip = [...(meta.warnings || []).map(w => `참고: ${w}`), ...(meta.fails || []).map(f => `장애: ${f}`)].join(" · ");
    document.querySelector("#updated").innerHTML = `<a href="review.html#health" class="health ${h[0]}" title="${esc(healthTip)}">● ${h[1]}</a> ${meta.price_asof ? `가격 ${meta.price_asof} · ` : ""}${meta.updated_kst ? `갱신 ${meta.updated_kst} KST` : ""}<button class="theme-btn" id="themeBtn" title="화면 테마">${THEMES[getTheme()]}</button>`;
    document.getElementById("themeBtn").onclick = () => {
      const order = ["auto", "light", "dark"], t = order[(order.indexOf(getTheme()) + 1) % 3];
      try { localStorage.setItem("cc-theme", t); } catch { /* 저장 불가 환경 */ }
      applyTheme(t); location.reload();  // 차트 색을 새 테마로 다시 그림
    };
    if (meta.sample) {
      const b = document.createElement("div");
      b.className = "banner";
      b.textContent = "샘플 데이터입니다 — 실제 수치가 아닙니다. 첫 GitHub Actions 실행 후 실데이터로 교체됩니다.";
      document.querySelector("header.top").after(b);
    }
    return meta;
  }
  const qs = () => Object.fromEntries(new URLSearchParams(location.search));
  function csv(filename, rows) {
    const s = rows.map(r => r.map(v => { const t = String(v ?? ""); return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; }).join(",")).join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(["﻿" + s], { type: "text/csv;charset=utf-8" }));
    a.download = filename; a.click(); URL.revokeObjectURL(a.href);
  }
  const chartBase = (fmtY, extra = {}) => ({
    responsive: true, maintainAspectRatio: false, animation: false, interaction: { mode: "index", intersect: false },
    plugins: { legend: { display: false }, tooltip: { callbacks: { label: c => ` ${c.dataset.label}: ${fmtY(c.parsed.y)}` } } },
    scales: { x: { ticks: { color: css("--text-secondary"), maxTicksLimit: 8, maxRotation: 0 }, grid: { display: false } },
              y: { ticks: { color: css("--text-secondary"), callback: fmtY }, grid: { color: css("--grid") } } }, ...extra });
  const legend = (el, items) => { el.innerHTML = items.map(x => `<span><i class="${x.dash ? "dash" : ""}" style="background:${x.dash ? "" : x.color}"></i>${esc(x.name)}</span>`).join(""); };
  return { j, css, series, fmt, pct, cls, esc, BENCH, aumText, aumKrw, atvText, atvKrw100m, ratioText, statusBadge, distSrc, nextDist,
           issuerShort, header, qs, csv, chartBase, legend };
})();
