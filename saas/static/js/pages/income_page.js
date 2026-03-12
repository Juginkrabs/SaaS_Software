    window.CSRF_TOKEN = window.CSRF_TOKEN || "";
    window.INCOME_SERIES = (window.INCOME_PAGE_CFG && window.INCOME_PAGE_CFG.series) || [];

    function exportCsvHint(){
      alert('CSV Export kommt als nächster Schritt (Premium Export-Suite). Aktuell: Copy/Paste aus Tabelle oder Export via Geld/Transaktionen.');
    }

    // ===== Search filter =====
    document.getElementById('incSearch')?.addEventListener('input', (e)=>{
      const q = String(e.target.value||'').trim().toLowerCase();
      document.querySelectorAll('#incomeTable tbody tr').forEach(tr => {
        const hay = (tr.getAttribute('data-search')||'');
        tr.style.display = (!q || hay.includes(q)) ? '' : 'none';
      });
    });

    // ===== Chart =====
    (function(){
      try{
        const ctx = document.getElementById('incomeSeriesChart');
        if(!ctx || !window.Chart) return;
        const pts = (window.INCOME_SERIES || []);
        const labels = pts.map(p => String(p.d||''));
        const values = pts.map(p => Number(p.v||0));
        new Chart(ctx, {
          type: 'line',
          data: {
            labels: labels,
            datasets: [{
              label: 'Einnahmen (Brutto)',
              data: values,
              tension: 0.32,
              fill: true,
            }]
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
              x: { ticks: { maxRotation: 0 }, grid: { display: false } },
              y: { beginAtZero: true }
            },
            plugins: {
              legend: { display: true }
            }
          }
        });
      }catch(e){}
    })();

    // ===== Tax mode handling + auto calc =====
    function _num(v){
      v = String(v||'').trim().replace(',', '.');
      const n = Number(v);
      return isFinite(n) ? n : 0;
    }
    function _setVal(id, n){
      const el = document.getElementById(id);
      if(!el) return;
      el.value = (isFinite(n) ? n.toFixed(2) : '0.00');
    }
    function applyTaxMode(){
      const mode = (document.getElementById('taxMode')?.value || 'standard');
      const vatRateEl = document.getElementById('vatRate');
      if(!vatRateEl) return;
      if(mode !== 'standard'){
        vatRateEl.value = '0';
        vatRateEl.setAttribute('disabled', 'disabled');
      } else {
        vatRateEl.removeAttribute('disabled');
        if(!String(vatRateEl.value||'').trim()) vatRateEl.value = '19';
      }
      recalcFromAny('net');
    }
    document.getElementById('taxMode')?.addEventListener('change', applyTaxMode);

    function recalcFromAny(src){
      const mode = (document.getElementById('taxMode')?.value || 'standard');
      const rate = _num(document.getElementById('vatRate')?.value);
      let net = _num(document.getElementById('netAmount')?.value);
      let gross = _num(document.getElementById('grossAmount')?.value);
      let vat = _num(document.getElementById('vatAmount')?.value);

      if(mode !== 'standard'){
        // No VAT shown
        if(src === 'gross' && gross > 0){ net = gross; }
        if(src === 'net' && net > 0){ gross = net; }
        vat = 0;
        _setVal('netAmount', net);
        _setVal('vatAmount', vat);
        _setVal('grossAmount', gross);
        return;
      }

      const r = Math.max(0, rate) / 100.0;
      if(src === 'net'){
        vat = net * r;
        gross = net + vat;
      } else if(src === 'gross'){
        if(r > 0){
          net = gross / (1 + r);
          vat = gross - net;
        } else {
          net = gross; vat = 0;
        }
      } else {
        // vat edited
        gross = net + vat;
      }
      _setVal('netAmount', net);
      _setVal('vatAmount', vat);
      _setVal('grossAmount', gross);
    }
    document.getElementById('netAmount')?.addEventListener('input', ()=>recalcFromAny('net'));
    document.getElementById('grossAmount')?.addEventListener('input', ()=>recalcFromAny('gross'));
    document.getElementById('vatRate')?.addEventListener('input', ()=>recalcFromAny('net'));
    document.getElementById('vatAmount')?.addEventListener('input', ()=>recalcFromAny('vat'));

    // Status -> partial field
    function applyStatus(){
      const st = (document.getElementById('incomeStatus')?.value || 'received');
      const w = document.getElementById('partialWrap');
      if(!w) return;
      w.style.display = (st === 'partial') ? '' : 'none';
    }
    document.getElementById('incomeStatus')?.addEventListener('change', applyStatus);

    applyStatus();
    applyTaxMode();

    // ===== Branchenmodule (Punkt 10) =====
    function _readModEnabled(){
      try{
        const e = (window.KMU_COMPANY_MODULES && window.KMU_COMPANY_MODULES.enabled) ? window.KMU_COMPANY_MODULES.enabled : [];
        return Array.isArray(e) ? e : [];
      }catch(x){ return []; }
    }

    function applyModuleVisibility(){
      const enabled = _readModEnabled();
      document.querySelectorAll('[data-mod-badge]').forEach(b => {
        const k = b.getAttribute('data-mod-badge');
        const on = enabled.includes(k);
        b.style.display = on ? '' : 'none';
      });
      document.querySelectorAll('[data-mod-section]').forEach(sec => {
        const k = sec.getAttribute('data-mod-section');
        const on = enabled.includes(k);
        sec.style.display = on ? '' : 'none';
      });
      document.querySelectorAll('[data-mod-off]').forEach(el => {
        const k = el.getAttribute('data-mod-off');
        const on = enabled.includes(k);
        el.style.display = on ? 'none' : '';
      });
    }

    async function loadCompanyModules(){
      try{
        if (!window.apiGet) { applyModuleVisibility(); return; }
        const res = await window.apiGet('/api/company/modules');
        if (res && res.ok) window.KMU_COMPANY_MODULES = res;
      }catch(e){}
      applyModuleVisibility();
    }

    function gatherIncomeModulePayload(){
      const enabled = _readModEnabled();
      const payload = {};

      if (enabled.includes('handwerk')){
        const stage = (document.getElementById('hw_stage')?.value || '').trim();
        const progress = (document.getElementById('hw_progress')?.value || '').trim();
        const retention = (document.getElementById('hw_retention')?.value || '').trim();
        const lv = (document.getElementById('hw_lv')?.value || '').trim();
        if (stage || progress || retention || lv){
          payload.handwerk = {
            stage,
            progress_percent: progress ? Number(String(progress).replace(',', '.')) : null,
            retention_percent: retention ? Number(String(retention).replace(',', '.')) : null,
            lv_ref: lv,
          };
        }
      }

      if (enabled.includes('ecom')){
        const market = (document.getElementById('ec_market')?.value || '').trim();
        const order = (document.getElementById('ec_order')?.value || '').trim();
        const ret = (document.getElementById('ec_return')?.value || 'no') === 'yes';
        const sale = (document.getElementById('ec_sale')?.value || '').trim();
        const payout = (document.getElementById('ec_payout')?.value || '').trim();
        const fee = (document.getElementById('ec_fee')?.value || '').trim();
        const feeProv = (document.getElementById('ec_fee_provider')?.value || '').trim();
        const ship = (document.getElementById('ec_ship')?.value || '').trim();

        const saleN = sale ? Number(String(sale).replace(',', '.')) : null;
        const payoutN = payout ? Number(String(payout).replace(',', '.')) : null;
        const feeN = fee ? Number(String(fee).replace(',', '.')) : null;
        const shipN = ship ? Number(String(ship).replace(',', '.')) : null;

        if (saleN && isFinite(saleN)){
          try{ document.getElementById('grossAmount').value = String(saleN.toFixed(2)); recalcFromAny('gross'); }catch(e){}
        }

        if (payoutN && isFinite(payoutN)){
          // Use received_gross override for cashflow (even when status=received)
          try{ document.getElementById('receivedGross').value = String(payoutN.toFixed(2)); }catch(e){}
          try{ const st = document.getElementById('incomeStatus'); if (st && st.value === 'open') st.value = 'received'; }catch(e){}
        }

        if (market || order || ret || saleN || payoutN || feeN || feeProv || shipN){
          payload.ecom = {
            marketplace: market,
            order_id: order,
            is_return: !!ret,
            sale_gross: saleN,
            payout_gross: payoutN,
            platform_fee_gross: feeN,
            fee_provider: feeProv,
            shipping_gross: shipN,
          };
        }
      }

      if (enabled.includes('agency')){
        const hours = (document.getElementById('ag_hours')?.value || '').trim();
        const rate = (document.getElementById('ag_rate')?.value || '').trim();
        const ms = (document.getElementById('ag_milestone')?.value || '').trim();
        const h = hours ? Number(String(hours).replace(',', '.')) : null;
        const r = rate ? Number(String(rate).replace(',', '.')) : null;
        if (h && r && isFinite(h) && isFinite(r)){
          // Auto-fill net if empty
          try{
            const netEl = document.getElementById('netAmount');
            const grossEl = document.getElementById('grossAmount');
            if (netEl && !String(netEl.value||'').trim() && grossEl && !String(grossEl.value||'').trim()){
              netEl.value = String((h*r).toFixed(2));
              recalcFromAny('net');
            }
          }catch(e){}
        }
        if (h || r || ms){
          payload.agency = { hours: h, hourly_rate_net: r, milestone: ms };
        }
      }

      if (enabled.includes('realestate')){
        const prop = (document.getElementById('re_property')?.value || '').trim();
        const per = (document.getElementById('re_period')?.value || '').trim();
        if (prop || per){ payload.realestate = { property: prop, period: per }; }
      }

      if (enabled.includes('saas')){
        const plan = (document.getElementById('ss_plan')?.value || '').trim();
        const seats = (document.getElementById('ss_seats')?.value || '').trim();
        const trial = (document.getElementById('ss_trial')?.value || 'no') === 'yes';
        const seatsN = seats ? Number(String(seats).replace(',', '.')) : null;
        if (plan || seatsN || trial){ payload.saas = { plan, seats: seatsN, is_trial: !!trial }; }
      }

      return payload;
    }

    // ===== Create income =====
    document.getElementById('incomeForm')?.addEventListener('submit', async (e)=>{
      e.preventDefault();

      // Build module payload (Punkt 10)
      const modPayload = gatherIncomeModulePayload();
      try{
        const h = document.getElementById('incomeModuleJson');
        if (h) h.value = (Object.keys(modPayload||{}).length ? JSON.stringify(modPayload) : '');
      }catch(e){}

      const fd = new FormData(e.target);
      // if vat_rate disabled, ensure it is still sent
      try{
        if(document.getElementById('vatRate')?.hasAttribute('disabled')){
          fd.set('vat_rate', document.getElementById('vatRate').value || '0');
        }
      }catch(err){}

      // Ensure module_json is sent
      try{
        if (Object.keys(modPayload||{}).length){
          fd.set('module_json', JSON.stringify(modPayload));
        }
      }catch(e){}

      const res = await apiPost('/api/income/create', fd);
      if(!res.ok){
        alert(res.error || 'Fehler');
        return;
      }
      location.href = '/einnahmen#list';
      location.reload();
    });

    async function deleteIncome(id){
      const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask('Einnahme wirklich löschen?', { kind: 'danger', okText: 'Löschen' }) : Promise.resolve(confirm('Einnahme wirklich löschen?')));
      if(!ok) return;
      const fd = new FormData();
      fd.append('csrf_token', window.CSRF_TOKEN);
      fd.append('id', String(id));
      const res = await apiPost('/api/income/delete', fd);
      if(res.ok) location.reload();
      else alert(res.error || 'Fehler');
    }
    window.deleteIncome = deleteIncome;

    // Hash -> open tab
    (function(){
      try{
        const h = String(location.hash||'').toLowerCase();
        if(h.includes('list')) document.getElementById('tab-list-btn')?.click();
        if(h.includes('new')) document.getElementById('tab-new-btn')?.click();
        if(h.includes('overview')) document.getElementById('tab-overview-btn')?.click();
      }catch(e){}
    })();

    loadCompanyModules();

    // ============================
    // Premium Erweiterung P7–P9 (Steuern · Payments · Insights)
    // ============================

    window.CUSTOMERS_JSON = (window.INCOME_PAGE_CFG && window.INCOME_PAGE_CFG.customers) || [];

    function fmtEur(n){
      const v = Number(n||0);
      return (isFinite(v) ? v.toFixed(2) : '0.00');
    }

    async function apiGet(url){
      const resp = await fetch(url, { headers: { "X-CSRF-Token": getCsrfTokenFromDom() }});
      let data = {};
      try{ data = await resp.json(); }catch(e){}
      data.status = resp.status;
      data.ok = !!data.ok && resp.ok;
      if(!resp.ok && !data.error) data.error = "HTTP " + resp.status;
      return data;
    }

    // ===== Export helpers =====
    function downloadVatExport(){
      const basis = (document.getElementById('taxBasis')?.value || 'cash');
      const start = (document.getElementById('taxStart')?.value || ((window.INCOME_PAGE_CFG && window.INCOME_PAGE_CFG.start) || ''));
      const end = (document.getElementById('taxEnd')?.value || ((window.INCOME_PAGE_CFG && window.INCOME_PAGE_CFG.end) || ''));
      const url = `/api/finance/export/vat.csv?basis=${encodeURIComponent(basis)}&start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`;
      window.location.href = url;
    }
    window.downloadVatExport = downloadVatExport;

    function exportCsvHint(){
      // Upgrade: Incomes export => VAT export (steuerberater-freundlich)
      try{
        const ok = confirm("Export: VAT‑CSV (steuerberater‑freundlich) herunterladen?");
        if(ok) downloadVatExport();
      }catch(e){
        downloadVatExport();
      }
    }

    // ===== Steuern (P7) =====
    async function loadTaxSummary(force){
      try{
        const basis = (document.getElementById('taxBasis')?.value || 'cash');
        const start = (document.getElementById('taxStart')?.value || ((window.INCOME_PAGE_CFG && window.INCOME_PAGE_CFG.start) || ''));
        const end = (document.getElementById('taxEnd')?.value || ((window.INCOME_PAGE_CFG && window.INCOME_PAGE_CFG.end) || ''));
        const url = `/api/finance/tax/vat_summary?basis=${encodeURIComponent(basis)}&start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`;
        const res = await apiGet(url);
        if(!res.ok){
          document.getElementById('taxMeta').textContent = res.error || 'Fehler';
          return;
        }
        document.getElementById('taxMeta').textContent = `Basis: ${basis} · Zeitraum: ${start} → ${end}`;
        document.getElementById('taxTotalNet').textContent = fmtEur(res.totals?.net||0);
        document.getElementById('taxTotalVat').textContent = fmtEur(res.totals?.vat||0);
        document.getElementById('taxTotalGross').textContent = fmtEur(res.totals?.gross||0);

        function fillTable(id, rows){
          const tb = document.querySelector(`#${id} tbody`);
          if(!tb) return;
          tb.innerHTML = '';
          (rows||[]).slice(0,12).forEach(r=>{
            const tr = document.createElement('tr');
            tr.innerHTML = `<td>${escapeHtml(r.key||'')}</td><td class="text-end fw-semibold">${fmtEur(r.gross||0)} €</td>`;
            tb.appendChild(tr);
          });
          if(!(rows||[]).length){
            const tr = document.createElement('tr');
            tr.innerHTML = `<td class="text-muted">—</td><td class="text-end text-muted">0.00 €</td>`;
            tb.appendChild(tr);
          }
        }
        fillTable('taxByRate', res.by_rate);
        fillTable('taxByMode', res.by_mode);
        fillTable('taxByRegion', res.by_region);

        // UStVA hints
        const u = res.ustva_hints || {};
        const box = document.getElementById('ustvaBox');
        if(box){
          box.innerHTML = `
            <div class="d-flex justify-content-between py-1"><span>19% Netto</span><b>${fmtEur(u.net_19||0)} €</b></div>
            <div class="d-flex justify-content-between py-1"><span>19% USt</span><b>${fmtEur(u.vat_19||0)} €</b></div>
            <div class="d-flex justify-content-between py-1"><span>7% Netto</span><b>${fmtEur(u.net_7||0)} €</b></div>
            <div class="d-flex justify-content-between py-1"><span>7% USt</span><b>${fmtEur(u.vat_7||0)} €</b></div>
            <hr class="my-2"/>
            <div class="d-flex justify-content-between py-1"><span>Reverse‑Charge (Netto)</span><b>${fmtEur(u.reverse_charge_net||0)} €</b></div>
            <div class="d-flex justify-content-between py-1"><span>EU B2B (Netto)</span><b>${fmtEur(u.eu_b2b_net||0)} €</b></div>
            <div class="d-flex justify-content-between py-1"><span>Export/Drittland (Netto)</span><b>${fmtEur(u.export_net||0)} €</b></div>
            <hr class="my-2"/>
            <div class="d-flex justify-content-between py-1"><span>Kleinunternehmer (Brutto)</span><b>${fmtEur(u.small_business_gross||0)} €</b></div>
            <div class="d-flex justify-content-between py-1"><span>Steuerfrei (Brutto)</span><b>${fmtEur(u.taxfree_gross||0)} €</b></div>
          `;
        }
      }catch(e){}
    }
    window.loadTaxSummary = loadTaxSummary;

    // ===== Payments (P8) =====
    let _PAYMENTS_CACHE = [];
    let _BANK_ACCOUNTS = [];
    let _SEL_MV = null;

    function _renderPaymentsTable(){
      const tb = document.querySelector('#paymentsTable tbody');
      if(!tb) return;
      tb.innerHTML = '';
      const q = String(document.getElementById('paySearch')?.value||'').trim().toLowerCase();

      const rows = (_PAYMENTS_CACHE||[]).filter(r=>{
        if(!q) return true;
        const hay = `${r.counterparty||''} ${r.description||''} ${r.reference||''}`.toLowerCase();
        return hay.includes(q);
      });

      document.getElementById('paymentsEmpty').style.display = rows.length ? 'none' : '';

      rows.forEach(r=>{
        const sug = (r.invoice_suggestions||[]).slice(0,2).map(s=>`<span class="badge text-bg-secondary me-1">${escapeHtml(s.invoice_no||'RE')}</span>`).join('') 
                 + (r.income_suggestions||[]).slice(0,1).map(s=>`<span class="badge text-bg-dark">Income #${escapeHtml(s.id)}</span>`).join('');
        const tr = document.createElement('tr');
        tr.setAttribute('data-search', `${r.counterparty||''} ${r.description||''} ${r.reference||''}`.toLowerCase());
        tr.innerHTML = `
          <td class="text-muted">${escapeHtml(r.date||'')}</td>
          <td>${escapeHtml(r.counterparty||'—')}</td>
          <td class="text-truncate" style="max-width: 360px">${escapeHtml(r.description||'')}</td>
          <td class="text-end fw-semibold">${fmtEur(r.amount||0)} ${escapeHtml(r.currency||'EUR')}</td>
          <td>${sug || '<span class="text-muted small">—</span>'}</td>
          <td class="text-end">
            <button class="btn btn-sm btn-neo" type="button" onclick="openPaymentBook(${Number(r.id)})"><i class="bi bi-plus-lg me-1"></i>Buchen</button>
          </td>
        `;
        tb.appendChild(tr);
      });
    }

    async function loadPayments(force){
      const res = await apiGet('/api/finance/payments/unmatched?limit=200');
      if(!res.ok){
        alert(res.error || 'Fehler');
        return;
      }
      _PAYMENTS_CACHE = res.unmatched || [];
      _BANK_ACCOUNTS = res.bank_accounts || [];

      // Populate bank account select
      const sel = document.getElementById('bankAccountSelect');
      if(sel){
        sel.innerHTML = '';
        if(!_BANK_ACCOUNTS.length){
          const o = document.createElement('option');
          o.value = '';
          o.textContent = '— Kein Konto —';
          sel.appendChild(o);
        } else {
          const o0 = document.createElement('option');
          o0.value = '';
          o0.textContent = '— Konto wählen —';
          sel.appendChild(o0);
          _BANK_ACCOUNTS.forEach(a=>{
            const o = document.createElement('option');
            o.value = String(a.id);
            o.textContent = `${a.name || ('Konto #' + a.id)} (${a.currency || 'EUR'})`;
            sel.appendChild(o);
          });
          if(!_BANK_ACCOUNTS.some(a=>String(a.id)===String(sel.value))){
            // keep selection if possible
          }
        }
      }

      _renderPaymentsTable();
    }
    window.loadPayments = loadPayments;

    document.getElementById('paySearch')?.addEventListener('input', ()=>_renderPaymentsTable());

    async function openPaymentBook(movementId){
      const mv = (_PAYMENTS_CACHE||[]).find(x=>Number(x.id)===Number(movementId));
      if(!mv) return;
      _SEL_MV = mv;

      // Prefill modal
      document.getElementById('pb_movement_id').value = String(mv.id);
      document.getElementById('pb_desc').value = (mv.counterparty ? `Zahlung: ${mv.counterparty}` : (mv.description||'Zahlungseingang'));
      document.getElementById('pb_category').value = 'Zahlungseingang';
      document.getElementById('pb_payment_method').value = 'Bank';
      document.getElementById('pb_country').value = 'DE';
      document.getElementById('pb_vat_rate').value = '19';
      document.getElementById('pb_fee').value = '';
      document.getElementById('pb_fee_provider').value = 'Payment Provider';
      document.getElementById('pb_reference').value = mv.reference || '';
      document.getElementById('pb_amount_hint').textContent = `${fmtEur(mv.amount||0)} ${mv.currency||'EUR'}`;

      const el = document.getElementById('paymentBookModal');
      if(el && window.bootstrap){
        bootstrap.Modal.getOrCreateInstance(el).show();
      } else {
        el?.classList.add('show');
      }
    }
    window.openPaymentBook = openPaymentBook;

    document.getElementById('paymentBookForm')?.addEventListener('submit', async (e)=>{
      e.preventDefault();
      const fd = new FormData(e.target);
      const res = await apiPost('/api/finance/reconcile/create_income_from_movement', fd);
      if(!res.ok){
        alert(res.error || 'Fehler');
        return;
      }
      try{ bootstrap.Modal.getOrCreateInstance(document.getElementById('paymentBookModal')).hide(); }catch(e){}
      await loadPayments(true);
    });

    document.getElementById('bankImportForm')?.addEventListener('submit', async (e)=>{
      e.preventDefault();
      const fd = new FormData(e.target);
      if(!fd.get('bank_account_id')){
        alert('Bitte Konto auswählen.');
        return;
      }
      const res = await apiPost('/api/finance/bank/import_csv', fd);
      if(!res.ok){
        alert(res.error || 'Fehler');
        return;
      }
      alert(`Import ok: ${res.imported || 0} Zeilen`);
      await loadPayments(true);
    });

    // ===== Insights (P9) =====
    let _INS_CHART = null;

    async function loadInsights(force){
      const months = Number(document.getElementById('insMonths')?.value || 12);
      const res = await apiGet(`/api/finance/income/insights?months=${encodeURIComponent(months)}`);
      if(!res.ok){
        alert(res.error || 'Fehler');
        return;
      }
      const k = res.kpis || {};
      document.getElementById('kpiAvgIncome').textContent = `${fmtEur(k.avg_income||0)} €`;
      document.getElementById('kpiTrend').textContent = `${fmtEur(k.trend_pct||0)} %`;
      document.getElementById('kpiBE').textContent = String(k.break_even_months||0);
      document.getElementById('insMeta').textContent = `Zeitraum: ${res.period?.start || ''} → ${res.period?.end || ''} (${res.period?.months || months} Monate)`;

      const monthly = res.monthly || [];
      const labels = monthly.map(x=>x.m);
      const income = monthly.map(x=>Number(x.income||0));
      const expense = monthly.map(x=>Number(x.expense||0));

      // forecast: extend labels
      const fc = res.forecast || [];
      const labels2 = labels.concat(fc.map(x=>x.m));
      const income2 = income.concat(new Array(fc.length).fill(null));
      const expense2 = expense.concat(new Array(fc.length).fill(null));
      const pred = new Array(labels.length).fill(null).concat(fc.map(x=>Number(x.pred||0)));

      try{
        const ctx = document.getElementById('insChart');
        if(ctx && window.Chart){
          if(_INS_CHART) _INS_CHART.destroy();
          _INS_CHART = new Chart(ctx, {
            type: 'line',
            data: {
              labels: labels2,
              datasets: [
                { label: 'Einnahmen', data: income2, tension: 0.32, fill: false },
                { label: 'Ausgaben', data: expense2, tension: 0.32, fill: false },
                { label: 'Forecast', data: pred, tension: 0.32, fill: false }
              ]
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              scales: { x: { grid: { display: false } }, y: { beginAtZero: true } },
              plugins: { legend: { display: true } }
            }
          });
        }
      }catch(e){}

      // ABC
      const cust = res.customers || {};
      document.getElementById('abcMeta').textContent = `Kunden: ${cust.total_customers||0} · Umsatz: ${fmtEur(cust.total_revenue||0)} €`;

      const tb = document.querySelector('#abcTable tbody');
      if(tb){
        tb.innerHTML = '';
        (cust.top||[]).forEach(c=>{
          const seg = c.segment || 'C';
          const tr = document.createElement('tr');
          tr.innerHTML = `
            <td>${escapeHtml(c.name||'')}</td>
            <td><span class="badge ${seg==='A'?'text-bg-success':(seg==='B'?'text-bg-warning':'text-bg-secondary')}">${escapeHtml(seg)}</span></td>
            <td class="text-end fw-semibold">${fmtEur(c.amount||0)} €</td>
            <td class="text-end text-muted">${fmtEur(c.share_pct||0)}%</td>
          `;
          tb.appendChild(tr);
        });
        if(!(cust.top||[]).length){
          const tr = document.createElement('tr');
          tr.innerHTML = `<td class="text-muted">—</td><td></td><td class="text-end text-muted">0.00 €</td><td class="text-end text-muted">0%</td>`;
          tb.appendChild(tr);
        }
      }
    }
    window.loadInsights = loadInsights;

    // ===== Invoices / Recurring wiring (stabilisiert) =====
    let INV_ITEMS = [];

    function invAddItem(seed){
      const it = Object.assign({
        description: 'Leistung',
        qty: 1,
        unit_price_net: 0,
        vat_rate: 19,
        category: '',
        item_type: 'service'
      }, seed||{});
      INV_ITEMS.push(it);
      invRenderItems();
    }
    window.invAddItem = invAddItem;

    function invRemoveItem(idx){
      INV_ITEMS.splice(idx, 1);
      if(INV_ITEMS.length === 0) invAddItem();
      else invRenderItems();
    }
    window.invRemoveItem = invRemoveItem;

    function invRenderItems(){
      const tb = document.querySelector('#invItemsTable tbody');
      if(!tb) return;
      tb.innerHTML = '';
      const taxMode = (document.getElementById('invTaxMode')?.value || 'standard');
      INV_ITEMS.forEach((it, idx)=>{
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td><input class="form-control form-control-sm" data-k="description" data-i="${idx}" value="${escapeHtml(it.description)}"></td>
          <td><input class="form-control form-control-sm" data-k="qty" data-i="${idx}" value="${escapeHtml(it.qty)}"></td>
          <td><input class="form-control form-control-sm" data-k="unit_price_net" data-i="${idx}" value="${escapeHtml(it.unit_price_net)}"></td>
          <td><input class="form-control form-control-sm" data-k="vat_rate" data-i="${idx}" value="${escapeHtml((taxMode!=='standard')?0:it.vat_rate)}" ${taxMode!=='standard'?'disabled':''}></td>
          <td><input class="form-control form-control-sm" data-k="category" data-i="${idx}" value="${escapeHtml(it.category)}"></td>
          <td>
            <select class="form-select form-select-sm" data-k="item_type" data-i="${idx}">
              <option value="service">Dienstleistung</option>
              <option value="product_physical">Physisch</option>
              <option value="product_digital">Digital</option>
              <option value="license">Lizenz</option>
              <option value="commission">Provision</option>
              <option value="rent">Miete</option>
              <option value="project">Projekt</option>
              <option value="oneoff">Einmal</option>
              <option value="installment">Rate</option>
            </select>
          </td>
          <td class="text-end"><button class="btn btn-sm btn-outline-danger" type="button" onclick="invRemoveItem(${idx})"><i class="bi bi-x"></i></button></td>
        `;
        tb.appendChild(tr);
        try{
          tr.querySelector('select').value = it.item_type || 'service';
        }catch(e){}
      });

      tb.querySelectorAll('input,select').forEach(el=>{
        el.addEventListener('input', ()=>{
          const i = Number(el.getAttribute('data-i'));
          const k = String(el.getAttribute('data-k')||'');
          if(!INV_ITEMS[i]) return;
          let v = el.value;
          if(['qty','unit_price_net','vat_rate'].includes(k)){
            v = Number(String(v).replace(',','.'));
            if(!isFinite(v)) v = 0;
          }
          INV_ITEMS[i][k] = v;
        });
        el.addEventListener('change', ()=>{
          const i = Number(el.getAttribute('data-i'));
          const k = String(el.getAttribute('data-k')||'');
          if(!INV_ITEMS[i]) return;
          INV_ITEMS[i][k] = el.value;
        });
      });
    }

    function openInvoiceCreate(){
      if(INV_ITEMS.length === 0) invAddItem();
      else invRenderItems();
      const el = document.getElementById('invoiceCreateModal');
      bootstrap?.Modal?.getOrCreateInstance(el)?.show();
    }
    window.openInvoiceCreate = openInvoiceCreate;

    document.getElementById('invCustomerSelect')?.addEventListener('change', (e)=>{
      const id = Number(e.target.value||0);
      const c = (window.CUSTOMERS_JSON||[]).find(x=>Number(x.id)===id);
      if(!c) return;
      document.getElementById('invCustomerName').value = c.name || '';
      document.getElementById('invCustomerEmail').value = c.email || '';
      document.getElementById('invCustomerAddr').value = c.address || '';
      document.getElementById('invCustomerVat').value = c.vat_id || '';
    });

    document.getElementById('invTaxMode')?.addEventListener('change', ()=>{
      invRenderItems();
    });

    let INVOICE_CUSTOM_FIELD_DEFS = [];

    function renderInvoiceCustomFields(values){
      const wrap = document.getElementById('invoiceCustomFieldsWrap');
      const badge = document.getElementById('invoiceCustomFieldsBadge');
      if (!wrap) return;
      const defs = (INVOICE_CUSTOM_FIELD_DEFS||[]).filter(d => d && d.is_active !== false);
      if (badge) badge.textContent = defs.length ? `${defs.length} Feld${defs.length===1?'':'er'}` : 'keine';
      if (!defs.length){
        wrap.innerHTML = '<div class="col-12 text-muted small">Keine aktiven Custom Fields für Rechnungen.</div>';
        return;
      }
      const v = (values && typeof values === 'object') ? values : {};
      wrap.innerHTML = defs.map(d => {
        const key = String(d.field_key||'');
        const label = escapeHtml(d.label || key);
        const ph = escapeHtml(d.placeholder || '');
        const help = d.help_text ? `<div class="form-text">${escapeHtml(d.help_text)}</div>` : '';
        const req = d.is_required ? 'required' : '';
        const curVal = (v[key] ?? d.default_value ?? '');
        const col = (d.field_type === 'textarea') ? 'col-12' : 'col-md-6';
        if (d.field_type === 'checkbox'){
          const checked = (v[key] === true || String(curVal).toLowerCase() === 'true' || String(curVal) === '1');
          return `<div class="${col}"><div class="form-check mt-2"><input class="form-check-input" type="checkbox" data-cf-input data-cf-key="${escapeHtml(key)}" data-cf-type="checkbox" ${checked?'checked':''}><label class="form-check-label">${label}</label></div>${help}</div>`;
        }
        let input = '';
        if (d.field_type === 'textarea') {
          input = `<textarea class="form-control" rows="2" placeholder="${ph}" data-cf-input data-cf-key="${escapeHtml(key)}" data-cf-type="textarea" ${req}>${escapeHtml(curVal)}</textarea>`;
        } else if (d.field_type === 'number') {
          input = `<input class="form-control" type="number" step="0.01" placeholder="${ph}" data-cf-input data-cf-key="${escapeHtml(key)}" data-cf-type="number" value="${escapeHtml(curVal)}" ${req}>`;
        } else if (d.field_type === 'date') {
          input = `<input class="form-control" type="date" data-cf-input data-cf-key="${escapeHtml(key)}" data-cf-type="date" value="${escapeHtml(curVal)}" ${req}>`;
        } else if (d.field_type === 'select') {
          const opts = Array.isArray(d.options) ? d.options : [];
          input = `<select class="form-select" data-cf-input data-cf-key="${escapeHtml(key)}" data-cf-type="select" ${req}><option value="">Bitte wählen</option>${opts.map(o => `<option value="${escapeHtml(o)}" ${String(o)===String(curVal)?'selected':''}>${escapeHtml(o)}</option>`).join('')}</select>`;
        } else {
          input = `<input class="form-control" type="text" placeholder="${ph}" data-cf-input data-cf-key="${escapeHtml(key)}" data-cf-type="text" value="${escapeHtml(curVal)}" ${req}>`;
        }
        return `<div class="${col}"><label class="form-label small text-muted mb-1">${label}${d.is_required ? ' *' : ''}</label>${input}${help}</div>`;
      }).join('');
    }

    function collectInvoiceCustomFields(){
      const out = {};
      document.querySelectorAll('#invoiceCustomFieldsWrap [data-cf-input]').forEach(el => {
        const key = el.getAttribute('data-cf-key');
        const type = el.getAttribute('data-cf-type') || 'text';
        if (!key) return;
        let v = (type === 'checkbox') ? !!el.checked : String(el.value || '').trim();
        if (type !== 'checkbox' && v === '') return;
        out[key] = v;
      });
      return out;
    }

    async function loadInvoiceCustomFieldDefs(){
      try {
        const res = await apiGet('/api/settings/custom-fields?entity_type=invoice');
        INVOICE_CUSTOM_FIELD_DEFS = (res && res.ok && Array.isArray(res.definitions)) ? res.definitions : [];
      } catch (e) {
        INVOICE_CUSTOM_FIELD_DEFS = [];
      }
      renderInvoiceCustomFields({});
    }

    function gatherInvoiceModulePayload(){
      const enabled = _readModEnabled();
      const payload = {};
      if (enabled.includes('handwerk')){
        const stage = (document.getElementById('inv_hw_stage')?.value || '').trim();
        const pct = (document.getElementById('inv_hw_percent')?.value || '').trim();
        const pctN = pct ? Number(String(pct).replace(',', '.')) : null;
        if (stage || pctN){ payload.handwerk = { stage, percent: pctN }; }
      }
      if (enabled.includes('ecom')){
        const order = (document.getElementById('inv_ec_order')?.value || '').trim();
        const market = (document.getElementById('inv_ec_market')?.value || '').trim();
        if (order || market){ payload.ecom = { order_id: order, marketplace: market }; }
      }
      if (enabled.includes('agency')){
        const h = (document.getElementById('inv_ag_hours')?.value || '').trim();
        const r = (document.getElementById('inv_ag_rate')?.value || '').trim();
        const hn = h ? Number(String(h).replace(',', '.')) : null;
        const rn = r ? Number(String(r).replace(',', '.')) : null;
        if (hn || rn){ payload.agency = { hours: hn, hourly_rate_net: rn }; }
      }
      return payload;
    }

    document.getElementById('invoiceCreateForm')?.addEventListener('submit', async (e)=>{
      e.preventDefault();

      // module meta (Punkt 10)
      const modPayload = gatherInvoiceModulePayload();
      const invoiceCustomFields = collectInvoiceCustomFields();
      if (Object.keys(invoiceCustomFields).length){ modPayload.custom_fields = invoiceCustomFields; }
      try{
        const h = document.getElementById('invoiceModuleJson');
        if (h) h.value = (Object.keys(modPayload||{}).length ? JSON.stringify(modPayload) : '');
        const hc = document.getElementById('invoiceCustomFieldsJson');
        if (hc) hc.value = (Object.keys(invoiceCustomFields||{}).length ? JSON.stringify(invoiceCustomFields) : '');
      }catch(x){}

      const fd = new FormData(e.target);
      fd.append('items_json', JSON.stringify(INV_ITEMS||[]));

      try{
        if (Object.keys(modPayload||{}).length){
          fd.set('module_json', JSON.stringify(modPayload));
        }
      }catch(x){}

      const res = await apiPost('/api/finance/invoices/create', fd);
      if(!res.ok){
        alert(res.error || 'Fehler');
        return;
      }
      try{ bootstrap.Modal.getOrCreateInstance(document.getElementById('invoiceCreateModal')).hide(); }catch(e){}
      await refreshInvoices(true);
    });

    let __INV_WORKFLOW = null;
    async function loadInvoiceWorkflow(){
      try{
        const r = await apiGet('/api/settings/workflows?entity_type=invoice');
        if(r && r.ok) __INV_WORKFLOW = (r.statuses || []).filter(x=>x && x.is_active);
      }catch(e){ __INV_WORKFLOW = null; }
    }

    function invBadge(inv){
      const tone = inv && inv.status_tone ? String(inv.status_tone) : null;
      const label = inv && inv.status_label ? String(inv.status_label) : null;
      if(tone && label) return `<span class="badge text-bg-${escapeHtml(tone)}">${escapeHtml(label)}</span>`;
      const st = String(inv?.status||'').toLowerCase();
      const badge = st==='paid' ? 'success' : (st==='open'?'warning':(st==='draft'?'secondary':'info'));
      return `<span class="badge text-bg-${badge}">${escapeHtml(inv.status||'')}</span>`;
    }

    async function setInvoiceStatus(invoiceId, status){
      const fd = new FormData();
      fd.append('invoice_id', String(invoiceId));
      fd.append('status', String(status||''));
      const res = await apiPost('/api/finance/invoices/status', fd);
      if(!res.ok){
        try{ toast(res.error || 'Fehler'); }catch(e){ alert(res.error || 'Fehler'); }
        return;
      }
      await refreshInvoices(true);
    }
    window.setInvoiceStatus = setInvoiceStatus;

    async function refreshInvoices(force){
      if(!__INV_WORKFLOW){ try{ await loadInvoiceWorkflow(); }catch(e){} }
      const res = await apiGet('/api/finance/invoices/list');
      if(!res.ok) return;
      const invs = res.invoices || [];
      const tb = document.querySelector('#invoicesTable tbody');
      if(!tb) return;
      tb.innerHTML = '';
      const q = String(document.getElementById('invSearch')?.value||'').trim().toLowerCase();
      const filtered = invs.filter(i=>{
        if(!q) return true;
        const hay = `${i.invoice_no||''} ${i.customer_name||''} ${i.project||''}`.toLowerCase();
        return hay.includes(q);
      });

      document.getElementById('invEmpty').style.display = filtered.length ? 'none' : '';

      filtered.forEach(i=>{
        const openAmt = Math.max(0, Number(i.gross_total||0) - Number(i.paid_sum||0));
        const st = (i.status||'').toLowerCase();
        const pdfBtn = i.pdf_version_id ? `<a class="btn btn-sm btn-outline-secondary" href="/document/version/${i.pdf_version_id}/download" title="PDF"><i class="bi bi-filetype-pdf"></i></a>` : '';
        const payBtn = (openAmt>0.009 && st!=='draft') ? `<button class="btn btn-sm btn-neo-outline" type="button" onclick="openInvoicePay(${i.id}, ${openAmt})" title="Zahlung"><i class="bi bi-cash-coin"></i></button>` : '';
        const statusMenu = (()=>{
          const stList = (__INV_WORKFLOW && __INV_WORKFLOW.length) ? __INV_WORKFLOW : [
            {status_key:'draft', label:'Entwurf'},
            {status_key:'open', label:'Offen'},
            {status_key:'partial', label:'Teilweise bezahlt'},
            {status_key:'paid', label:'Bezahlt'},
            {status_key:'cancelled', label:'Storniert'},
          ];
          return `
            <div class="dropdown">
              <button class="btn btn-sm btn-outline-secondary dropdown-toggle" type="button" data-bs-toggle="dropdown" title="Status ändern"><i class="bi bi-sliders"></i></button>
              <ul class="dropdown-menu dropdown-menu-end">
                ${stList.map(x=>`<li><button class="dropdown-item" type="button" onclick="setInvoiceStatus(${i.id}, '${String(x.status_key||'').replace(/'/g,"\\'")}')">${escapeHtml(x.label||x.status_key)}</button></li>`).join('')}
              </ul>
            </div>
          `;
        })();
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td class="fw-semibold">${escapeHtml(i.invoice_no||'')}</td>
          <td class="text-muted">${escapeHtml(i.invoice_date||'')}</td>
          <td>
            <div>${escapeHtml(i.customer_name||'')}</div>
            ${(()=>{
              const cf = (i.custom_fields && typeof i.custom_fields === 'object') ? i.custom_fields : {};
              const entries = Object.entries(cf).filter(([k,v]) => !(v===null || v==='' || v===false)).slice(0,3);
              if (!entries.length) return '';
              return `<div class="small text-muted mt-1">${entries.map(([k,v]) => `<span class="badge text-bg-light border me-1 mb-1">${escapeHtml(k)}: ${escapeHtml(String(v))}</span>`).join('')}</div>`;
            })()}
          </td>
          <td>${invBadge(i)}</td>
          <td class="text-end fw-semibold">${fmtEur(i.gross_total||0)} €</td>
          <td class="text-end">${fmtEur(openAmt)} €</td>
          <td class="text-end d-flex justify-content-end gap-1">
            ${pdfBtn}
            ${payBtn}
            ${statusMenu}
          </td>
        `;
        tb.appendChild(tr);
      });
    }
    window.refreshInvoices = refreshInvoices;
    document.getElementById('invSearch')?.addEventListener('input', ()=>refreshInvoices());

    function openInvoicePay(invoiceId, openAmt){
      document.getElementById('payInvoiceId').value = String(invoiceId);
      document.getElementById('payAmount').value = fmtEur(openAmt||0);
      bootstrap?.Modal?.getOrCreateInstance(document.getElementById('invoicePayModal'))?.show();
    }
    window.openInvoicePay = openInvoicePay;

    document.getElementById('invoicePayForm')?.addEventListener('submit', async (e)=>{
      e.preventDefault();
      const fd = new FormData(e.target);
      const res = await apiPost('/api/finance/invoices/add_payment', fd);
      if(!res.ok){
        alert(res.error || 'Fehler');
        return;
      }
      try{ bootstrap.Modal.getOrCreateInstance(document.getElementById('invoicePayModal')).hide(); }catch(e){}
      await refreshInvoices(true);
    });

    // Recurring
    async function refreshRecurring(force){
      const res = await apiGet('/api/finance/recurring_income/list');
      if(!res.ok) return;
      const rules = res.rules || [];
      document.getElementById('mrrValue').textContent = `${fmtEur(res.kpis?.mrr||0)} €`;

      const tb = document.querySelector('#recurringTable tbody');
      if(!tb) return;
      tb.innerHTML = '';
      const q = String(document.getElementById('recSearch')?.value||'').trim().toLowerCase();
      const filtered = rules.filter(r=>{
        if(!q) return true;
        const hay = `${r.name||''} ${r.customer_name||''} ${r.rrule||''}`.toLowerCase();
        return hay.includes(q);
      });

      document.getElementById('recEmpty').style.display = filtered.length ? 'none' : '';

      filtered.forEach(r=>{
        const active = !!r.active;
        const badge = active ? 'success' : 'secondary';
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td class="fw-semibold">${escapeHtml(r.name||'')}</td>
          <td><span class="badge text-bg-dark">${escapeHtml(r.mode||'')}</span></td>
          <td class="text-muted">${escapeHtml(r.rrule||'')}</td>
          <td>${escapeHtml(r.next_run_date||'')}</td>
          <td class="text-end fw-semibold">${fmtEur(r.amount_gross||0)} ${escapeHtml(r.currency||'EUR')}</td>
          <td><span class="badge text-bg-${badge}">${active?'Aktiv':'Pause'}</span></td>
          <td class="text-end d-flex justify-content-end gap-1">
            <button class="btn btn-sm btn-neo-outline" type="button" onclick="runRecurringNow(${r.id})" title="Run"><i class="bi bi-lightning"></i></button>
            <button class="btn btn-sm btn-outline-secondary" type="button" onclick="toggleRecurring(${r.id})" title="Toggle"><i class="bi bi-pause-circle"></i></button>
            <button class="btn btn-sm btn-outline-danger" type="button" onclick="deleteRecurring(${r.id})" title="Delete"><i class="bi bi-trash"></i></button>
          </td>
        `;
        tb.appendChild(tr);
      });
    }
    window.refreshRecurring = refreshRecurring;
    document.getElementById('recSearch')?.addEventListener('input', ()=>refreshRecurring());

    function openRecurringCreate(){
      bootstrap?.Modal?.getOrCreateInstance(document.getElementById('recCreateModal'))?.show();
    }
    window.openRecurringCreate = openRecurringCreate;

    document.getElementById('recCreateForm')?.addEventListener('submit', async (e)=>{
      e.preventDefault();
      const fd = new FormData(e.target);
      const res = await apiPost('/api/finance/recurring_income/create', fd);
      if(!res.ok){
        alert(res.error || 'Fehler');
        return;
      }
      try{ bootstrap.Modal.getOrCreateInstance(document.getElementById('recCreateModal')).hide(); }catch(e){}
      await refreshRecurring(true);
    });

    async function runRecurringDue(){
      const fd = new FormData(); fd.append('csrf_token', window.CSRF_TOKEN);
      const res = await apiPost('/api/finance/recurring_income/run_due', fd);
      if(!res.ok) { alert(res.error || 'Fehler'); return; }
      alert(`Erzeugt: ${res.created_incomes||0} Einnahmen, ${res.created_invoices||0} Rechnungen`);
      await refreshRecurring(true);
      await refreshInvoices(true);
    }
    window.runRecurringDue = runRecurringDue;

    async function runRecurringNow(id){
      const fd = new FormData(); fd.append('csrf_token', window.CSRF_TOKEN); fd.append('id', String(id));
      const res = await apiPost('/api/finance/recurring_income/run_now', fd);
      if(!res.ok) { alert(res.error || 'Fehler'); return; }
      await refreshRecurring(true);
      await refreshInvoices(true);
    }
    window.runRecurringNow = runRecurringNow;

    async function toggleRecurring(id){
      const fd = new FormData(); fd.append('csrf_token', window.CSRF_TOKEN); fd.append('id', String(id));
      const res = await apiPost('/api/finance/recurring_income/toggle', fd);
      if(!res.ok) { alert(res.error || 'Fehler'); return; }
      await refreshRecurring(true);
    }
    window.toggleRecurring = toggleRecurring;

    async function deleteRecurring(id){
      const ok = confirm('Regel löschen?');
      if(!ok) return;
      const fd = new FormData(); fd.append('csrf_token', window.CSRF_TOKEN); fd.append('id', String(id));
      const res = await apiPost('/api/finance/recurring_income/delete', fd);
      if(!res.ok) { alert(res.error || 'Fehler'); return; }
      await refreshRecurring(true);
    }
    window.deleteRecurring = deleteRecurring;

    try{
      document.getElementById('invoiceCreateModal')?.addEventListener('shown.bs.modal', ()=>{ if (!INVOICE_CUSTOM_FIELD_DEFS.length) loadInvoiceCustomFieldDefs(); });
      loadInvoiceCustomFieldDefs();
    }catch(e){}

    // Auto-load when tabs open
    try{
      document.getElementById('tab-tax-btn')?.addEventListener('shown.bs.tab', ()=>loadTaxSummary());
      document.getElementById('tab-payments-btn')?.addEventListener('shown.bs.tab', ()=>loadPayments());
      document.getElementById('tab-insights-btn')?.addEventListener('shown.bs.tab', ()=>loadInsights());
      document.getElementById('tab-invoices-btn')?.addEventListener('shown.bs.tab', ()=>refreshInvoices());
      document.getElementById('tab-rec-btn')?.addEventListener('shown.bs.tab', ()=>refreshRecurring());
    }catch(e){}


  