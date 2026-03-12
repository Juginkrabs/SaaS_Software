/* Dashboard: KPIs + Charts + Alerts (Enterprise) */

function fmtEUR(n) {
  const val = Number(n || 0);
  try {
    return new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR" }).format(val);
  } catch (e) {
    return val.toFixed(2) + " €";
  }
}

function text(el, v) {
  if (!el) return;
  el.textContent = v;
}

function el(id) {
  return document.getElementById(id);
}

function cssVar(name, fallback) {
  const v = getComputedStyle(document.body).getPropertyValue(name);
  return (v && v.trim()) ? v.trim() : fallback;
}


function setRing(strokeEl, pct) {
  try {
    if (!strokeEl) return;
    const p = Math.max(0, Math.min(100, Number(pct || 0)));
    const C = 226.2; // 2πr with r=36
    const off = C - (C * (p / 100));
    strokeEl.style.strokeDasharray = C.toFixed(1);
    strokeEl.style.strokeDashoffset = off.toFixed(1);
  } catch (e) {}
}
function renderSuppliers(items) {
  const host = el("topSuppliers");
  if (!host) return;
  if (!items || !items.length) {
    host.innerHTML = '<div class="text-muted small">Keine Daten</div>';
    return;
  }
  host.innerHTML = items.map(s => {
    const amount = fmtEUR(s.amount);
    const cnt = (s.count || 0);
    return `
      <div class="supplier-row">
        <div class="supplier-name">${escapeHtml(s.name)}</div>
        <div class="supplier-meta">
          <span class="badge plan-badge">${cnt}×</span>
          <span class="supplier-amt">${amount}</span>
        </div>
      </div>
    `;
  }).join("");
}

function renderAlerts(items) {
  const host = el("healthAlerts");
  if (!host) return;
  if (!items || !items.length) {
    host.innerHTML = '<div class="text-muted small">Keine Hinweise</div>';
    return;
  }

  const iconMap = {
    danger: "bi-exclamation-octagon",
    warning: "bi-exclamation-triangle",
    info: "bi-info-circle",
    success: "bi-check2-circle"
  };

  host.innerHTML = items.map(a => {
    const sev = (a.severity || "info");
    const ico = iconMap[sev] || iconMap.info;
    const cta = a.cta && a.cta.href ? `<a class="btn btn-sm btn-neo-outline" href="${a.cta.href}">${escapeHtml(a.cta.label || "Öffnen")}</a>` : "";
    return `
      <div class="health-item health-${sev}">
        <div class="health-ico"><i class="bi ${ico}"></i></div>
        <div class="health-body">
          <div class="health-title">${escapeHtml(a.title || "Hinweis")}</div>
          <div class="health-msg">${escapeHtml(a.message || "")}</div>
        </div>
        <div class="health-cta">${cta}</div>
      </div>
    `;
  }).join("");
}

function buildCharts(payload) {
  if (!window.Chart) return;

  // Use CSS vars so both themes look consistent.
  const accent = cssVar("--accent", "#e31b23");
  const accent2 = cssVar("--accent2", "#8aa2ff");
  const textColor = cssVar("--text", "rgba(244,247,255,.94)");
  const gridColor = "rgba(255,255,255,.08)";

  // Global defaults
  try {
    Chart.defaults.color = textColor;
    Chart.defaults.borderColor = gridColor;
    Chart.defaults.font.family = "system-ui, -apple-system, Segoe UI, Roboto, Ubuntu, Cantarell, Noto Sans, Arial";
  } catch (e) {}

  // Cashflow line
  const cf = payload.series || {};
  const ctx1 = el("cashflowChart");
  if (ctx1) {
    const chart1 = new Chart(ctx1, {
      type: "line",
      data: {
        labels: cf.labels || [],
        datasets: [
          {
            label: "Einnahmen",
            data: cf.income || [],
            tension: 0.3,
            borderWidth: 2,
            borderColor: accent2,
            pointRadius: 0
          },
          {
            label: "Ausgaben",
            data: cf.expense || [],
            tension: 0.3,
            borderWidth: 2,
            borderColor: accent,
            pointRadius: 0
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: true, labels: { boxWidth: 10 } },
          tooltip: {
            callbacks: {
              label: (ctx) => `${ctx.dataset.label}: ${fmtEUR(ctx.parsed.y)}`
            }
          }
        },
        scales: {
          x: { grid: { display: false } },
          y: {
            grid: { color: gridColor },
            ticks: {
              callback: (v) => {
                const n = Number(v || 0);
                return n === 0 ? "0" : (n >= 1000 ? (n/1000).toFixed(0) + "k" : n);
              }
            }
          }
        }
      }
    });

    // Rebuild on theme switch (best effort)
    window.__kmuCharts = window.__kmuCharts || [];
    window.__kmuCharts.push(chart1);
  }

  // Category donut
  const cat = payload.categories || {};
  const ctx2 = el("categoryChart");
  if (ctx2) {
    const chart2 = new Chart(ctx2, {
      type: "doughnut",
      data: {
        labels: cat.labels || [],
        datasets: [{
          data: cat.values || [],
          borderWidth: 1,
          borderColor: "rgba(255,255,255,.10)",
          backgroundColor: (cat.values || []).map((_, i) => i % 2 === 0 ? accent : accent2)
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "72%",
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 10 } },
          tooltip: {
            callbacks: { label: (ctx) => `${ctx.label}: ${fmtEUR(ctx.parsed)}` }
          }
        }
      }
    });
    window.__kmuCharts = window.__kmuCharts || [];
    window.__kmuCharts.push(chart2);
  }
}

async function loadDashboard() {
  const host = el("dashKpis");
  if (!host) return;

  try {
    const resp = await fetch("/api/dashboard/overview", { headers: { "Accept": "application/json" } });
    const data = await resp.json();
    if (!resp.ok || !data || !data.ok) throw new Error(data.error || "API Error");

    const k = data.kpis || {};

    // Provide tiny-series data for KPI sparklines (purely visual).
    try {
      const cf = data.series || {};
      const income = Array.isArray(cf.income) ? cf.income.map(n => Number(n || 0)) : [];
      const expense = Array.isArray(cf.expense) ? cf.expense.map(n => Number(n || 0)) : [];
      const L = Math.max(income.length, expense.length);
      const net = new Array(L).fill(0).map((_, i) => (Number(income[i] || 0) - Number(expense[i] || 0)));

      const stretch = (arr, n) => {
        if (!Array.isArray(arr) || !arr.length) return [];
        if (arr.length === n) return arr.slice();
        const out = new Array(n);
        for (let i=0;i<n;i++){
          const t = (i/(n-1))*(arr.length-1);
          const a = Math.floor(t);
          const b = Math.min(arr.length-1, a+1);
          const f = t - a;
          out[i] = (arr[a] || 0) * (1-f) + (arr[b] || 0) * f;
        }
        return out;
      };

      const N = 24;
      const incomeN = stretch(income, N);
      const expenseN = stretch(expense, N);
      const netN = stretch(net, N);

      // Cash: synthetic curve derived from net series (keeps finance look without changing backend)
      const cash0 = Number(k.cash_balance || 0);
      const cashN = (() => {
        if (!netN.length) return [];
        const out = new Array(N);
        let c = cash0;
        for (let i=0;i<N;i++){
          // scale down so it doesn't explode; sparkline normalizes anyway
          c += netN[i] * 0.18;
          out[i] = c;
        }
        return out;
      })();

      const q = Number(k.data_quality || 0);
      const um = Number(k.unmatched_bank || 0);

      window.__kmuDashSpark = {
        income: incomeN,
        expense: expenseN,
        net: netN,
        cash: cashN,
        quality: new Array(N).fill(q),
        unmatched: new Array(N).fill(um)
      };
      if (window.KMU_SPARKLINES && typeof window.KMU_SPARKLINES.render === 'function') {
        window.KMU_SPARKLINES.render(window.__kmuDashSpark);
      }
    } catch (e) {}
    if (window.kmuCountUp) window.kmuCountUp(el("kpiMtdIncome"), k.mtd_income, fmtEUR, {duration: 900}); else text(el("kpiMtdIncome"), fmtEUR(k.mtd_income));
    if (window.kmuCountUp) window.kmuCountUp(el("kpiMtdExpense"), k.mtd_expense, fmtEUR, {duration: 900}); else text(el("kpiMtdExpense"), fmtEUR(k.mtd_expense));
    if (window.kmuCountUp) window.kmuCountUp(el("kpiMtdNet"), k.mtd_net, fmtEUR, {duration: 900}); else text(el("kpiMtdNet"), fmtEUR(k.mtd_net));
    if (window.kmuCountUp) window.kmuCountUp(el("kpiCash"), k.cash_balance, fmtEUR, {duration: 900}); else text(el("kpiCash"), fmtEUR(k.cash_balance));
    text(el("kpiQuality"), (k.data_quality ?? "—") + "%");
    text(el("kpiUnmatched"), String(k.unmatched_bank ?? "—"));

    // Value-based KPI heat glow (visual only)
    try { if (window.KMU_KPI_HEAT && typeof window.KMU_KPI_HEAT.apply === 'function') window.KMU_KPI_HEAT.apply(); } catch (e) {}

    const bar = el("kpiQualityBar");
    if (bar) {
      const pct = Math.max(0, Math.min(100, Number(k.data_quality || 0)));
      bar.style.width = pct + "%";

    // ===== Rings (quick glance) =====
    try {
      const now = new Date();
      const daysInMonth = new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
      const monthPct = Math.round((now.getDate() / Math.max(1, daysInMonth)) * 100);

      const income = Number(k.mtd_income || 0);
      const expense = Number(k.mtd_expense || 0);
      const net = Number(k.mtd_net || 0);
      const quality = Number(k.data_quality || 0);

      const expRatioPct = income > 0 ? Math.round((expense / income) * 100) : (expense > 0 ? 100 : 0);
      const marginPctRaw = income > 0 ? ((net / income) * 100) : 0;
      const marginPct = Math.round(Math.max(0, Math.min(100, marginPctRaw)));
      const marginText = (income > 0) ? Math.round(marginPctRaw) + "%" : "—%";

      // Month progress ring
      text(el("ringMonthProgPct"), monthPct + "%");
      setRing(el("ringMonthProgStroke"), monthPct);

      // Expense ratio ring
      text(el("ringExpenseRatioPct"), expRatioPct + "%");
      setRing(el("ringExpenseRatioStroke"), Math.max(0, Math.min(100, expRatioPct)));

      // Margin ring (positive portion)
      text(el("ringMarginPct"), marginText);
      setRing(el("ringMarginStroke"), marginPct);

      // Quality ring
      text(el("ringQualityPct"), Math.round(quality) + "%");
      text(el("ringQualityVal"), (quality ?? "—") + "%");
      setRing(el("ringQualityStroke"), quality);

      // Ring values
      if (window.kmuCountUp) window.kmuCountUp(el("ringIncomeVal"), income, fmtEUR, {duration: 900}); else text(el("ringIncomeVal"), fmtEUR(income));
      if (window.kmuCountUp) window.kmuCountUp(el("ringExpenseVal"), expense, fmtEUR, {duration: 900}); else text(el("ringExpenseVal"), fmtEUR(expense));
      if (window.kmuCountUp) window.kmuCountUp(el("ringNetVal"), net, fmtEUR, {duration: 900}); else text(el("ringNetVal"), fmtEUR(net));
    } catch (e) {}

    }

    renderSuppliers(data.top_suppliers || []);
    renderAlerts(data.alerts || []);

    buildCharts(data);
  } catch (e) {
    // Silent fail with minimal UI
    const ha = el("healthAlerts");
    if (ha) {
      ha.innerHTML = '<div class="alert alert-warning">Dashboard‑Daten konnten nicht geladen werden. Bitte Seite neu laden.</div>';
    }
  }
}

function hookCmdkButton() {
  const btn = el("openCmdk");
  if (!btn) return;
  btn.addEventListener("click", () => {
    if (window.KMU_CMDK && typeof window.KMU_CMDK.open === "function") {
      window.KMU_CMDK.open();
    }
  });
}


function initDashboardPage() {
  // Only run on the Dashboard view
  if (!document.getElementById('dashKpis') && !document.getElementById('cashflowChart')) return;
  hookCmdkButton();
  loadDashboard();
}

if (document.readyState !== "loading") {
  initDashboardPage();
}
document.addEventListener("DOMContentLoaded", initDashboardPage);
window.addEventListener("kmu:page", initDashboardPage);

// Rebuild charts on theme switch
window.addEventListener("kmu:themechange", () => {
  if (Array.isArray(window.__kmuCharts)) {
    window.__kmuCharts.forEach(ch => { try { ch.destroy(); } catch (e) {} });
    window.__kmuCharts = [];
  }
  // Reload (best-effort)
  loadDashboard();
});
