/* ===== Finance Navigation: keine Scroll-Hölle (Sidebar/Dropdown schaltet Panels) ===== */
(function(){
  const panelsWrap = document.getElementById('financePanels');
  if(!panelsWrap) return;
  panelsWrap.classList.add('js-enabled');

  const panels = Array.from(panelsWrap.querySelectorAll('.finance-panel[id]'));
  const navLinks = Array.from(document.querySelectorAll('.finance-subnav-item[href^="#"]'));
  const select = document.getElementById('financeSectionSelect');
  const topAnchor = document.getElementById('financeMainTop');

  function normalizeHash(h){
    if(!h) return '#overview';
    if(!String(h).startsWith('#')) return '#' + h;
    return h;
  }

  function exists(hash){
    const id = normalizeHash(hash).slice(1);
    const el = document.getElementById(id);
    return !!(el && el.classList && el.classList.contains('finance-panel'));
  }

  function setActive(hash, opts){
    opts = opts || {};
    const updateHash = (opts.updateHash !== false);
    const store = (opts.store !== false);
    const doScroll = (opts.scroll !== false);

    let h = normalizeHash(hash);
    if(!exists(h)) h = '#overview';
    const id = h.slice(1);

    panels.forEach(p => p.classList.toggle('active', p.id === id));
    navLinks.forEach(a => a.classList.toggle('active', normalizeHash(a.getAttribute('href')) === h));
    if(select) select.value = h;

    if(updateHash){
      try{ history.replaceState(null, '', h); }catch(e){ location.hash = h; }
    }
    if(store){
      try{ localStorage.setItem('finance_active_section', h); }catch(e){}
    }
    if(doScroll && topAnchor){
      try{ topAnchor.scrollIntoView({behavior:'smooth', block:'start'}); }catch(e){}
    }
  }

  // Sidebar clicks
  navLinks.forEach(a => {
    a.addEventListener('click', (e)=>{
      const h = a.getAttribute('href');
      if(h && h.startsWith('#')){
        e.preventDefault();
        setActive(h);
      }
    });
  });

  // Mobile select
  if(select){
    select.addEventListener('change', ()=> setActive(select.value));
  }

  // Any hash links inside panels (Quick-Buttons)
  document.addEventListener('click', (e)=>{
    const a = e.target && e.target.closest ? e.target.closest('a[href^="#"]') : null;
    if(!a) return;
    const h = a.getAttribute('href');
    if(!h || !h.startsWith('#')) return;
    if(!exists(h)) return;
    e.preventDefault();
    setActive(h);
  });

  // Initial
  const saved = (function(){ try{ return localStorage.getItem('finance_active_section'); }catch(e){ return null; } })();
  const initial = exists(location.hash) ? location.hash : (saved && exists(saved) ? saved : '#overview');
  setActive(initial, {updateHash: true, scroll: false});

  window.addEventListener('hashchange', ()=>{
    if(exists(location.hash)) setActive(location.hash, {updateHash:false, store:true, scroll:false});
  });
})();

/* ===== Legacy handlers (keine Funktionen verlieren) ===== */
document.getElementById("accForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost("/api/bank/account/create", fd);
  if(res.ok) location.reload();
});

async function deleteAccount(id){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("Konto wirklich löschen?", { kind: "danger", okText: "Löschen" }) : Promise.resolve(confirm("Konto wirklich löschen?")));
  if(!ok) return;
  const fd = new FormData();
  fd.append("csrf_token", window.CSRF_TOKEN);
  fd.append("id", id);
  const res = await apiPost("/api/bank/account/delete", fd);
  if(res.ok) location.reload();
}

async function saveAccDetails(ev, accountId){
  ev.preventDefault();
  const fd = new FormData(ev.target);
  const res = await apiPost("/api/finance/bank/account/details", fd);
  if(res.ok){
    toastInline(ev.target, "Gespeichert ✓");
  } else {
    toastInline(ev.target, "Fehler: " + (res.error || ""));
  }
}

function toastInline(rootEl, msg){
  const el = document.createElement('div');
  el.className = 'small text-muted mt-2';
  el.textContent = msg;
  rootEl.appendChild(el);
  setTimeout(()=>{ try{ el.remove(); }catch(e){} }, 1600);
}


document.getElementById("txForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost("/api/transaction/create", fd);
  if(res.ok) location.reload();
});

async function deleteTx(id){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("Transaktion wirklich löschen?", { kind: "danger", okText: "Löschen" }) : Promise.resolve(confirm("Transaktion wirklich löschen?")));
  if(!ok) return;
  const fd = new FormData();
  fd.append("csrf_token", window.CSRF_TOKEN);
  fd.append("id", id);
  const res = await apiPost("/api/transaction/delete", fd);
  if(res.ok) location.reload();
}


/* ===== Bank Import (Enterprise) ===== */
document.getElementById("importForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost("/api/finance/bank/import_csv", fd);
  const box = document.getElementById("importResult");
  if(res.ok){
    box.textContent = "Import ok: " + (res.imported || 0) + " Zeilen.";
    setTimeout(()=>location.reload(), 650);
  } else {
    box.textContent = "Import fehlgeschlagen: " + (res.error || "Fehler (evtl. Plan?)");
    if(res.status === 403) {
      box.innerHTML += " → Upgrade: <a href='" + ((window.MONEY_PAGE_CFG && window.MONEY_PAGE_CFG.pricingUrl) || '/pricing') + "'>Pakete</a>";
    }
  }
});

async function loadReconcileEnterprise(){
  const hint = document.getElementById('reconcileHint');
  const box = document.getElementById("reconcileBox");
  hint.textContent = "";
  box.innerHTML = "<div class='text-muted small'>Lade…</div>";
  const resp = await fetch("/api/finance/reconcile/unmatched");
  if(!resp.ok){
    box.innerHTML = "<div class='text-muted small'>Nicht verfügbar (Pro Plan). <a href='" + ((window.MONEY_PAGE_CFG && window.MONEY_PAGE_CFG.pricingUrl) || '/pricing') + "'>Upgrade</a></div>";
    return;
  }
  const data = await resp.json();
  const list = data.unmatched || [];
  const expenses = data.expenses || [];
  const invoices = data.invoices || [];
  if(list.length === 0){
    box.innerHTML = "<div class='text-muted small'>Keine offenen Bankimporte.</div>";
    return;
  }

  const expOptions = expenses.map(e => `<option value="${e.id}">${escapeHtml(e.label)}</option>`).join("");
  const invOptions = invoices.map(i => `<option value="${i.id}">${escapeHtml(i.label)}</option>`).join("");

  box.innerHTML = list.map(x => `
    <div class="border rounded-4 p-3 mb-2" style="border-color: var(--border) !important; background: rgba(255,255,255,.03);">
      <div class="d-flex justify-content-between align-items-start gap-2">
        <div>
          <div class="fw-semibold">${escapeHtml(x.date)} · ${Number(x.amount).toFixed(2)} ${escapeHtml(x.currency || 'EUR')}</div>
          <div class="text-muted small">${escapeHtml(x.description || '')}</div>
          <div class="text-muted small">${escapeHtml(x.counterparty || '')} ${x.reference ? ('· ' + escapeHtml(x.reference)) : ''}</div>
        </div>
        <span class="badge text-bg-light border">ID ${x.id}</span>
      </div>

      <div class="row g-2 mt-2">
        <div class="col-md-8">
          <select class="form-select form-select-sm" id="expSel_${x.id}">
            <option value="">Ausgabe wählen…</option>
            ${expOptions}
          </select>
        </div>
        <div class="col-md-4 d-grid">
          <button class="btn btn-sm btn-outline-primary" onclick="matchExpense(${x.id})">Match Ausgabe</button>
        </div>

        <div class="col-md-8">
          <select class="form-select form-select-sm" id="invSel_${x.id}">
            <option value="">Rechnung wählen…</option>
            ${invOptions}
          </select>
        </div>
        <div class="col-md-4 d-grid">
          <button class="btn btn-sm btn-outline-secondary" onclick="matchInvoice(${x.id})">Match Rechnung</button>
        </div>

        <div class="col-12"><div class="small text-muted" id="diff_${x.id}"></div></div>
      </div>
    </div>
  `).join("");
}



async function matchInvoice(bankMovementId){
  const sel = document.getElementById(`invSel_${bankMovementId}`);
  const diffEl = document.getElementById(`diff_${bankMovementId}`);
  const invoiceId = Number(sel.value || 0);
  if(!invoiceId){
    diffEl.textContent = "Bitte Rechnung wählen.";
    return;
  }
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('bank_movement_id', bankMovementId);
  fd.append('invoice_id', invoiceId);
  const res = await apiPost('/api/finance/reconcile/match_invoice', fd);
  if(res.ok){
    const d = Number(res.difference || 0);
    diffEl.textContent = (d === 0) ? "Match ✓ (keine Differenz)" : ("Match ✓ · Differenz: " + d.toFixed(2) + " €");
    setTimeout(()=>loadReconcileEnterprise(), 650);
  } else {
    diffEl.textContent = "Fehler: " + (res.error || '');
  }
}
async function matchExpense(bankMovementId){
  const sel = document.getElementById(`expSel_${bankMovementId}`);
  const diffEl = document.getElementById(`diff_${bankMovementId}`);
  const expenseId = Number(sel.value || 0);
  if(!expenseId){
    diffEl.textContent = "Bitte Ausgabe wählen.";
    return;
  }
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('bank_movement_id', bankMovementId);
  fd.append('expense_id', expenseId);
  const res = await apiPost('/api/finance/reconcile/match_expense', fd);
  if(res.ok){
    const d = Number(res.difference || 0);
    diffEl.textContent = (d === 0) ? "Match ✓ (keine Differenz)" : ("Match ✓ · Differenz: " + d.toFixed(2) + " €");
    setTimeout(()=>loadReconcileEnterprise(), 650);
  } else {
    diffEl.textContent = "Fehler: " + (res.error || '');
  }
}


/* ===== Belege (GoBD) ===== */
document.getElementById('docCreateForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost('/api/finance/document/create', fd);
  const box = document.getElementById('docCreateResult');
  if(res.ok){
    box.textContent = 'Gespeichert ✓';
    setTimeout(()=>location.reload(), 700);
  } else {
    box.textContent = 'Fehler: ' + (res.error || '');
    if(res.status === 403) box.innerHTML += " → <a href='" + ((window.MONEY_PAGE_CFG && window.MONEY_PAGE_CFG.pricingUrl) || '/pricing') + "'>Upgrade</a>";
  }
});

function openDocVersionModal(docId){
  const el = document.getElementById('docVersionDocumentId');
  el.value = String(docId);
  const modalEl = document.getElementById('docVersionModal');
  const m = new bootstrap.Modal(modalEl);
  m.show();
}

document.getElementById('docVersionForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost('/api/finance/document/add_version', fd);
  const box = document.getElementById('docVersionResult');
  if(res.ok){
    box.textContent = 'Upload ✓';
    setTimeout(()=>location.reload(), 700);
  } else {
    box.textContent = 'Fehler: ' + (res.error || '');
  }
});

async function lockDoc(docId){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask('Beleg sperren (Lock)? Danach nur neue Version möglich.', { kind: 'warning', okText: 'Sperren' }) : Promise.resolve(confirm('Beleg sperren (Lock)? Danach nur neue Version möglich.')));
  if(!ok) return;
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('document_id', docId);
  const res = await apiPost('/api/finance/document/lock', fd);
  if(res.ok) location.reload();
  else alert('Fehler: ' + (res.error||''));
}


/* ===== Journal (Buchungen) ===== */
async function submitLedger(status){
  const form = document.getElementById('ledgerForm');
  const fd = new FormData(form);
  fd.append('status', status);
  const res = await apiPost('/api/finance/ledger/create', fd);
  const box = document.getElementById('ledgerResult');
  if(res.ok){
    box.textContent = (status === 'posted') ? 'Gebucht ✓' : 'Entwurf ✓';
    setTimeout(()=>location.reload(), 650);
  } else {
    box.textContent = 'Fehler: ' + (res.error || '');
    if(res.status === 403) box.innerHTML += " → <a href='" + ((window.MONEY_PAGE_CFG && window.MONEY_PAGE_CFG.pricingUrl) || '/pricing') + "'>Upgrade</a>";
  }
}

async function postLedger(entryId){
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('entry_id', entryId);
  const res = await apiPost('/api/finance/ledger/post', fd);
  if(res.ok) location.reload();
  else alert('Fehler: ' + (res.error || ''));
}

async function reverseLedger(entryId){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask('Storno erstellen? (append-only)', { kind: 'warning', okText: 'Storno' }) : Promise.resolve(confirm('Storno erstellen? (append-only)')));
  if(!ok) return;
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('entry_id', entryId);
  const res = await apiPost('/api/finance/ledger/reverse', fd);
  if(res.ok) location.reload();
  else alert('Fehler: ' + (res.error || ''));
}


/* ===== OPOS ===== */
document.getElementById('oposForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost('/api/finance/open_item/create', fd);
  const box = document.getElementById('oposResult');
  if(res.ok){
    box.textContent='Gespeichert ✓';
    setTimeout(()=>location.reload(), 650);
  } else {
    box.textContent='Fehler: ' + (res.error || '');
  }
});

async function markOposPaid(id){
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('open_item_id', id);
  const res = await apiPost('/api/finance/open_item/mark_paid', fd);
  if(res.ok) location.reload();
  else alert('Fehler: ' + (res.error||''));
}

async function cancelOpos(id){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask('OPOS auf "cancelled" setzen?', { kind: 'warning', okText: 'Setzen' }) : Promise.resolve(confirm('OPOS auf "cancelled" setzen?')));
  if(!ok) return;
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('open_item_id', id);
  const res = await apiPost('/api/finance/open_item/cancel', fd);
  if(res.ok) location.reload();
  else alert('Fehler: ' + (res.error||''));
}


/* ===== Kasse ===== */
document.getElementById('cashForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost('/api/finance/cashbook/create', fd);
  const box = document.getElementById('cashResult');
  if(res.ok){
    box.textContent = 'Gespeichert ✓ · Saldo: ' + Number(res.balance_after||0).toFixed(2) + ' €';
    setTimeout(()=>location.reload(), 650);
  } else {
    box.textContent = 'Fehler: ' + (res.error || '');
  }
});


/* ===== VAT ===== */
document.getElementById('vatForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const year = fd.get('year') || '';
  const type = fd.get('type') || 'month';
  const period = fd.get('period') || '';
  const box = document.getElementById('vatResult');
  box.innerHTML = '<div class="text-muted small">Berechne…</div>';

  const url = `/api/finance/tax/vat_calc?year=${encodeURIComponent(year)}&type=${encodeURIComponent(type)}&period=${encodeURIComponent(period)}`;
  const resp = await fetch(url);
  if(!resp.ok){
    const t = await resp.text();
    box.innerHTML = `<div class="text-muted small">Fehler (${resp.status}): ${escapeHtml(t||'')}</div>`;
    return;
  }
  const data = await resp.json();
  if(!data.ok){
    box.innerHTML = `<div class="text-muted small">Fehler: ${escapeHtml(data.error||'')}</div>`;
    return;
  }
  box.innerHTML = `
    <div class="border rounded-4 p-3" style="border-color: var(--border) !important; background: rgba(255,255,255,.03);">
      <div class="fw-semibold">Zeitraum: ${escapeHtml(data.range.start)} → ${escapeHtml(data.range.end)}</div>
      <div class="small text-muted mt-1">Umsatzsteuer: <span class="fw-semibold">${Number(data.output_vat||0).toFixed(2)} €</span></div>
      <div class="small text-muted">Vorsteuer: <span class="fw-semibold">${Number(data.input_vat||0).toFixed(2)} €</span></div>
      <div class="small text-muted">Zahllast: <span class="fw-semibold">${Number(data.payable||0).toFixed(2)} €</span></div>
    </div>
  `;
});


/* ===== DATEV download ===== */
function downloadDatev(e){
  e.preventDefault();
  const fd = new FormData(e.target);
  const start = (fd.get('start')||'').trim();
  const end = (fd.get('end')||'').trim();
  const skr = (fd.get('skr')||'SKR03');
  const url = `/api/finance/export/datev.csv?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}&skr=${encodeURIComponent(skr)}`;
  document.getElementById('datevHint').innerHTML = "Download startet… (falls 403: <a href='" + ((window.MONEY_PAGE_CFG && window.MONEY_PAGE_CFG.pricingUrl) || '/pricing') + "'>Upgrade</a>)";
  window.location.href = url;
}

// DATEV ZIP (mit Belegen)
(function(){
  const btn = document.getElementById('btnDatevZip');
  if(!btn) return;
  btn.addEventListener('click', function(){
    try{
      const form = btn.closest('form');
      const fd = new FormData(form);
      const start = (fd.get('start')||'').trim();
      const end = (fd.get('end')||'').trim();
      const skr = (fd.get('skr')||'SKR03');
      const url = `/api/finance/export/datev.zip?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}&skr=${encodeURIComponent(skr)}`;
      document.getElementById('datevHint').innerHTML = "Download startet… (falls 403: <a href='" + ((window.MONEY_PAGE_CFG && window.MONEY_PAGE_CFG.pricingUrl) || '/pricing') + "'>Upgrade</a>)";
      window.location.href = url;
    }catch(e){}
  });
})();


/* ===== UX: active section highlight ===== */
(function initFinanceSubnav(){
  const links = Array.from(document.querySelectorAll('.finance-subnav-item'));
  const targets = links
    .map(a => document.querySelector(a.getAttribute('href')))
    .filter(Boolean);

  function setActive(id){
    links.forEach(a => {
      const isActive = (a.getAttribute('href') === ('#' + id));
      a.classList.toggle('active', isActive);
    });
  }

  if('IntersectionObserver' in window){
    const io = new IntersectionObserver((entries)=>{
      const vis = entries.filter(e=>e.isIntersecting).sort((a,b)=>b.intersectionRatio-a.intersectionRatio)[0];
      if(vis && vis.target && vis.target.id) setActive(vis.target.id);
    }, { rootMargin: '-35% 0px -55% 0px', threshold: [0.1,0.2,0.3]});
    targets.forEach(t => io.observe(t));
  }
})();


/* ===== VAT year autofill ===== */
(function vatYearAutofill(){
  const y = document.querySelector('#vatForm input[name="year"]');
  const p = document.querySelector('#vatForm input[name="period"]');
  if(y && !y.value) y.value = String((new Date()).getFullYear());
  if(p && !p.value) p.value = String((new Date()).getMonth() + 1);
})();


/* ===== Finance v2 (Multi-Mandant) ===== */
(function financeV2(){
  const $ = (sel)=>document.querySelector(sel);
  const $$ = (sel)=>Array.from(document.querySelectorAll(sel));

  const toast = window.toast || ((msg)=>{ try { console.log(msg); } catch(e){}; alert(msg); });
  const escapeHtml = window.escapeHtml || ((s)=>String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;'));

  function setTodayIfEmpty(input){
    if(input && !input.value){
      const d = new Date();
      const mm = String(d.getMonth()+1).padStart(2,'0');
      const dd = String(d.getDate()).padStart(2,'0');
      input.value = `${d.getFullYear()}-${mm}-${dd}`;
    }
  }

  // ----- Company switch/create -----
  const btnSwitch = $('#btnCompanySwitch');
  if(btnSwitch){
    btnSwitch.addEventListener('click', async ()=>{
      const cid = Number($('#companySwitch')?.value || 0);
      if(!cid) return;
      const fd = new FormData();
      fd.append('csrf_token', window.CSRF_TOKEN);
      fd.append('company_id', String(cid));
      const res = await apiPost('/api/company/switch', fd);
      if(res.ok){
        location.reload();
      } else {
        toast('Fehler: ' + (res.error || '')); 
      }
    });
  }

  const companyCreateForm = $('#companyCreateForm');
  if(companyCreateForm){
    companyCreateForm.addEventListener('submit', async (e)=>{
      e.preventDefault();
      const fd = new FormData(companyCreateForm);
      fd.append('csrf_token', window.CSRF_TOKEN);
      const res = await apiPost('/api/company/create', fd);
      if(res.ok){
        location.reload();
      } else {
        toast('Fehler: ' + (res.error || '')); 
      }
    });
  }

  // ----- Invoices -----
  let invoiceItems = [];
  const itemsBox = $('#invoiceItems');
  const itemsJson = $('#invoiceItemsJson');

  function renderInvoiceItems(){
    if(!itemsBox) return;
    itemsJson.value = JSON.stringify(invoiceItems);
    itemsBox.innerHTML = invoiceItems.map((it, idx)=>{
      return `
        <div class="row g-2 align-items-end mb-2">
          <div class="col-6"><input class="form-control form-control-sm" data-k="description" data-idx="${idx}" value="${escapeHtml(it.description||'')}" placeholder="Beschreibung" /></div>
          <div class="col-2"><input class="form-control form-control-sm" data-k="qty" data-idx="${idx}" type="number" step="0.01" value="${it.qty}" /></div>
          <div class="col-3"><input class="form-control form-control-sm" data-k="unit_price_net" data-idx="${idx}" type="number" step="0.01" value="${it.unit_price_net}" placeholder="Netto" /></div>
          <div class="col-1 d-grid"><button class="btn btn-sm btn-outline-danger" type="button" data-del="${idx}"><i class="bi bi-x"></i></button></div>
        </div>`;
    }).join('');

    // wire inputs
    itemsBox.querySelectorAll('input[data-idx]').forEach(inp=>{
      inp.addEventListener('input', ()=>{
        const i = Number(inp.getAttribute('data-idx'));
        const k = inp.getAttribute('data-k');
        if(k==='qty' || k==='unit_price_net') invoiceItems[i][k] = Number(inp.value || 0);
        else invoiceItems[i][k] = inp.value;
        itemsJson.value = JSON.stringify(invoiceItems);
      });
    });
    itemsBox.querySelectorAll('button[data-del]').forEach(btn=>{
      btn.addEventListener('click', ()=>{
        const i = Number(btn.getAttribute('data-del'));
        invoiceItems.splice(i,1);
        if(invoiceItems.length===0) invoiceItems=[{description:'Leistung', qty:1, unit_price_net:0, vat_rate:19}];
        renderInvoiceItems();
      });
    });
  }

  const btnAddItem = $('#btnAddItem');
  if(btnAddItem){
    btnAddItem.addEventListener('click', ()=>{
      invoiceItems.push({description:'Leistung', qty:1, unit_price_net:0, vat_rate:19});
      renderInvoiceItems();
    });
  }

  const invoiceForm = $('#invoiceForm');
  if(invoiceForm){
    // seed
    invoiceItems = [{description:'Leistung', qty:1, unit_price_net:0, vat_rate:19}];
    renderInvoiceItems();
    setTodayIfEmpty(invoiceForm.querySelector('input[name="invoice_date"]'));

    invoiceForm.addEventListener('submit', async (e)=>{
      e.preventDefault();
      const fd = new FormData(invoiceForm);
      fd.append('csrf_token', window.CSRF_TOKEN);
      // ensure JSON is current
      fd.set('items_json', JSON.stringify(invoiceItems));
      const res = await apiPost('/api/finance/invoices/create', fd);
      if(res.ok){
        toast('Rechnung gespeichert: ' + (res.invoice_no || ''));
        invoiceForm.reset();
        invoiceItems = [{description:'Leistung', qty:1, unit_price_net:0, vat_rate:19}];
        renderInvoiceItems();
        setTodayIfEmpty(invoiceForm.querySelector('input[name="invoice_date"]'));
        loadInvoices();
        loadOPOS();
      } else {
        toast('Fehler: ' + (res.error || '')); 
      }
    });
  }

  async function loadInvoices(){
    const body = $('#invoiceTable');
    if(!body) return;
    const res = await apiGet('/api/finance/invoices/list');
    if(!res.ok){
      body.innerHTML = `<tr><td colspan="7" class="text-muted">${escapeHtml(res.error || 'Keine Daten')}</td></tr>`;
      return;
    }
    const inv = res.invoices || [];
    body.innerHTML = inv.map(i=>{
      const statusBadge = (s)=>{
        const map = {open:'secondary', partial:'warning', paid:'success', cancelled:'dark'};
        const cls = map[s] || 'secondary';
        return `<span class="badge text-bg-${cls}">${escapeHtml(s)}</span>`;
      };
      return `
        <tr>
          <td class="fw-semibold">${escapeHtml(i.invoice_no)}</td>
          <td class="text-muted small">${escapeHtml(i.invoice_date||'')}</td>
          <td>${escapeHtml(i.customer_name||'')}</td>
          <td class="text-end">${Number(i.net_total||0).toFixed(2)}</td>
          <td class="text-end">${Number(i.vat_total||0).toFixed(2)}</td>
          <td class="text-end fw-semibold">${Number(i.gross_total||0).toFixed(2)}</td>
          <td>${statusBadge(i.status||'open')}</td>
        </tr>`;
    }).join('') || `<tr><td colspan="7" class="text-muted">Keine Rechnungen</td></tr>`;
  }

  // ----- Journal v2 -----
  const journal2Form = $('#journal2Form');
  if(journal2Form){
    setTodayIfEmpty(journal2Form.querySelector('input[name="booking_date"]'));

    journal2Form.addEventListener('submit', async (e)=>{
      e.preventDefault();
      const debitAcc = ($('#j2_debit_acc')?.value || '').trim();
      const creditAcc = ($('#j2_credit_acc')?.value || '').trim();
      const debitAmt = Number($('#j2_debit_amt')?.value || 0);
      const creditAmt = Number($('#j2_credit_amt')?.value || 0);
      if(!debitAcc || !creditAcc || !debitAmt || !creditAmt){
        toast('Bitte Soll/Haben Konten + Beträge ausfüllen');
        return;
      }
      const lines = [
        {account: debitAcc, text: 'Soll', debit: debitAmt, credit: 0, tax_rate:0, tax_key:''},
        {account: creditAcc, text: 'Haben', debit: 0, credit: creditAmt, tax_rate:0, tax_key:''},
      ];
      $('#journal2LinesJson').value = JSON.stringify(lines);

      const fd = new FormData(journal2Form);
      fd.append('csrf_token', window.CSRF_TOKEN);
      fd.set('lines_json', JSON.stringify(lines));
      const res = await apiPost('/api/finance/journal2/create', fd);
      if(res.ok){
        toast('Gebucht');
        journal2Form.reset();
        setTodayIfEmpty(journal2Form.querySelector('input[name="booking_date"]'));
        loadJournal2();
      } else {
        toast('Fehler: ' + (res.error || '')); 
      }
    });
  }

  async function loadJournal2(){
    const body = $('#journal2Table');
    if(!body) return;
    const res = await apiGet('/api/finance/journal2/list');
    if(!res.ok){
      body.innerHTML = `<tr><td colspan="5" class="text-muted">${escapeHtml(res.error || 'Keine Daten')}</td></tr>`;
      return;
    }
    const entries = res.entries || [];
    body.innerHTML = entries.map(e=>{
      const h = (e.hash || '').slice(0,10);
      return `
        <tr>
          <td class="fw-semibold">${e.entry_no}</td>
          <td class="text-muted small">${escapeHtml(e.booking_date||'')}</td>
          <td>${escapeHtml(e.text||'')}</td>
          <td class="text-muted small">${escapeHtml(h)}…</td>
          <td class="text-end"><button class="btn btn-sm btn-outline-secondary" data-rev="${e.id}">Storno</button></td>
        </tr>`;
    }).join('') || `<tr><td colspan="5" class="text-muted">Keine Einträge</td></tr>`;

    body.querySelectorAll('button[data-rev]').forEach(btn=>{
      btn.addEventListener('click', async ()=>{
        const id = Number(btn.getAttribute('data-rev'));
        const fd = new FormData();
        fd.append('csrf_token', window.CSRF_TOKEN);
        fd.append('entry_id', String(id));
        const res = await apiPost('/api/finance/journal2/reverse', fd);
        if(res.ok){
          toast('Storno gebucht');
          loadJournal2();
        } else {
          toast('Fehler: ' + (res.error || '')); 
        }
      });
    });
  }

  // ----- Assets -----
  const assetForm = $('#assetForm');
  if(assetForm){
    assetForm.addEventListener('submit', async (e)=>{
      e.preventDefault();
      const fd = new FormData(assetForm);
      fd.append('csrf_token', window.CSRF_TOKEN);
      const res = await apiPost('/api/finance/assets/create', fd);
      if(res.ok){
        toast('Anlage gespeichert');
        assetForm.reset();
        loadAssets();
      } else {
        toast('Fehler: ' + (res.error || '')); 
      }
    });
  }

  async function loadAssets(){
    const body = $('#assetTable');
    if(!body) return;
    const res = await apiGet('/api/finance/assets/list');
    if(!res.ok){
      body.innerHTML = `<tr><td colspan="5" class="text-muted">${escapeHtml(res.error || '')}</td></tr>`;
      return;
    }
    const assets = res.assets || [];
    const now = new Date();
    const y = now.getFullYear();
    const m = now.getMonth()+1;
    body.innerHTML = assets.map(a=>{
      return `
        <tr>
          <td class="fw-semibold">${escapeHtml(a.name)}</td>
          <td class="text-muted small">${escapeHtml(a.acquisition_date||'')}</td>
          <td class="text-end">${Number(a.net_cost||0).toFixed(2)}</td>
          <td class="text-end">${Number(a.depr_booked||0).toFixed(2)}</td>
          <td class="text-end"><button class="btn btn-sm btn-outline-secondary" data-afa="${a.id}" title="AfA buchen (Pro)">AfA</button></td>
        </tr>`;
    }).join('') || `<tr><td colspan="5" class="text-muted">Keine Anlagen</td></tr>`;

    body.querySelectorAll('button[data-afa]').forEach(btn=>{
      btn.addEventListener('click', async ()=>{
        const id = Number(btn.getAttribute('data-afa'));
        const fd = new FormData();
        fd.append('csrf_token', window.CSRF_TOKEN);
        fd.append('asset_id', String(id));
        fd.append('year', String(y));
        fd.append('month', String(m));
        const res = await apiPost('/api/finance/assets/post_depreciation', fd);
        if(res.ok){
          toast('AfA gebucht: ' + Number(res.amount||0).toFixed(2));
          loadAssets();
          loadJournal2();
        } else {
          toast('Fehler: ' + (res.error || '')); 
        }
      });
    });
  }

  // ----- Projects / Cost centers -----
  async function loadProjects(){
    const res = await apiGet('/api/finance/projects/list');
    const pl = $('#projectList');
    const cl = $('#costCenterList');
    if(!pl || !cl) return;
    if(!res.ok){
      pl.innerHTML = `<li class="list-group-item text-muted">${escapeHtml(res.error || '')}</li>`;
      cl.innerHTML = `<li class="list-group-item text-muted">${escapeHtml(res.error || '')}</li>`;
      return;
    }
    pl.innerHTML = (res.projects||[]).map(p=>`<li class="list-group-item"><span class="text-muted small">${escapeHtml(p.code||'')}</span> <span class="fw-semibold">${escapeHtml(p.name)}</span></li>`).join('') || '<li class="list-group-item text-muted">—</li>';
    cl.innerHTML = (res.cost_centers||[]).map(c=>`<li class="list-group-item"><span class="text-muted small">${escapeHtml(c.code||'')}</span> <span class="fw-semibold">${escapeHtml(c.name)}</span></li>`).join('') || '<li class="list-group-item text-muted">—</li>';
  }

  const projectForm = $('#projectForm');
  if(projectForm){
    projectForm.addEventListener('submit', async (e)=>{
      e.preventDefault();
      const fd = new FormData(projectForm);
      fd.append('csrf_token', window.CSRF_TOKEN);
      const res = await apiPost('/api/finance/projects/create', fd);
      if(res.ok){
        projectForm.reset();
        loadProjects();
      } else {
        toast('Fehler: ' + (res.error || '')); 
      }
    });
  }

  const costCenterForm = $('#costCenterForm');
  if(costCenterForm){
    costCenterForm.addEventListener('submit', async (e)=>{
      e.preventDefault();
      const fd = new FormData(costCenterForm);
      fd.append('csrf_token', window.CSRF_TOKEN);
      const res = await apiPost('/api/finance/cost_centers/create', fd);
      if(res.ok){
        costCenterForm.reset();
        loadProjects();
      } else {
        toast('Fehler: ' + (res.error || '')); 
      }
    });
  }

  // ----- Liquidity -----
  const btnLoadLiquidity = $('#btnLoadLiquidity');
  if(btnLoadLiquidity){
    btnLoadLiquidity.addEventListener('click', async ()=>{
      const box = $('#liqCards');
      if(!box) return;
      const res = await apiGet('/api/finance/liquidity/kpis');
      if(!res.ok){
        box.innerHTML = `<div class="col-12"><div class="text-muted">${escapeHtml(res.error || 'Nicht verfügbar')}</div></div>`;
        return;
      }
      const card = (title, value, sub='')=>`
        <div class="col-md-3">
          <div class="p-3 rounded-4 border" style="border-color: var(--border) !important; background: rgba(255,255,255,.03);">
            <div class="small text-muted">${escapeHtml(title)}</div>
            <div class="fs-5 fw-semibold">${escapeHtml(value)}</div>
            <div class="small text-muted">${escapeHtml(sub)}</div>
          </div>
        </div>`;
      box.innerHTML = [
        card('Cash', Number(res.cash||0).toFixed(2) + ' €', 'Summe Bankbewegungen'),
        card('Offene Forderungen', Number(res.open_receivables||0).toFixed(2) + ' €'),
        card('Offene Verbindlichkeiten', Number(res.open_payables||0).toFixed(2) + ' €'),
        card('Runway', (res.runway_months==null ? '—' : (Number(res.runway_months).toFixed(1) + ' Monate')), 'Ø Net/Monat: ' + Number(res.avg_net||0).toFixed(2) + ' €'),
      ].join('');
    });
  }

  // ----- Controls (IKS) -----
  const btnRun = $('#btnRunControls');
  const btnLoad = $('#btnLoadControls');
  async function loadControls(){
    const body = $('#controlsTable');
    if(!body) return;
    const res = await apiGet('/api/finance/controls/list');
    if(!res.ok){
      body.innerHTML = `<tr><td colspan="4" class="text-muted">${escapeHtml(res.error || '')}</td></tr>`;
      return;
    }
    const rows = res.findings || [];
    body.innerHTML = rows.map(r=>{
      const sev = (r.severity||'info');
      const map = {info:'secondary', warning:'warning', danger:'danger'};
      return `
        <tr>
          <td class="text-muted small">${escapeHtml((r.created_at||'').slice(0,10))}</td>
          <td><span class="badge text-bg-${map[sev]||'secondary'}">${escapeHtml(sev)}</span></td>
          <td class="text-muted small">${escapeHtml(r.code||'')}</td>
          <td>${escapeHtml(r.message||'')}</td>
        </tr>`;
    }).join('') || `<tr><td colspan="4" class="text-muted">Keine Findings</td></tr>`;
  }

  if(btnRun){
    btnRun.addEventListener('click', async ()=>{
      const fd = new FormData();
      fd.append('csrf_token', window.CSRF_TOKEN);
      const res = await apiPost('/api/finance/controls/run', fd);
      if(res.ok){
        toast('Checks fertig: ' + (res.created||0));
        loadControls();
      } else {
        toast('Fehler: ' + (res.error || '')); 
      }
    });
  }
  if(btnLoad){
    btnLoad.addEventListener('click', loadControls);
  }

  // ----- Bank API -----
  const bankApiConnectForm = $('#bankApiConnectForm');
  async function loadBankApi(){
    const body = $('#bankApiTable');
    if(!body) return;
    const res = await apiGet('/api/finance/bankapi/list');
    if(!res.ok){
      body.innerHTML = `<tr><td colspan="4" class="text-muted">${escapeHtml(res.error || '')}</td></tr>`;
      return;
    }
    const rows = res.connections || [];
    body.innerHTML = rows.map(r=>{
      return `
        <tr>
          <td class="fw-semibold">${escapeHtml(r.provider)}</td>
          <td><span class="badge text-bg-${r.status==='connected'?'success':'secondary'}">${escapeHtml(r.status)}</span></td>
          <td class="text-muted small">${escapeHtml(r.last_sync_at||'')}</td>
          <td class="text-end"><button class="btn btn-sm btn-outline-secondary" data-sync="${r.id}">Sync</button></td>
        </tr>`;
    }).join('') || `<tr><td colspan="4" class="text-muted">Keine Verbindungen</td></tr>`;

    body.querySelectorAll('button[data-sync]').forEach(btn=>{
      btn.addEventListener('click', async ()=>{
        const id = Number(btn.getAttribute('data-sync'));
        const fd = new FormData();
        fd.append('csrf_token', window.CSRF_TOKEN);
        fd.append('connection_id', String(id));
        const res = await apiPost('/api/finance/bankapi/sync', fd);
        if(res.ok){
          toast('Sync aktualisiert');
          loadBankApi();
        } else {
          toast('Fehler: ' + (res.error || '')); 
        }
      });
    });
  }

  if(bankApiConnectForm){
    bankApiConnectForm.addEventListener('submit', async (e)=>{
      e.preventDefault();
      const fd = new FormData(bankApiConnectForm);
      fd.append('csrf_token', window.CSRF_TOKEN);
      const res = await apiPost('/api/finance/bankapi/connect', fd);
      if(res.ok){
        toast('Connected');
        loadBankApi();
      } else {
        toast('Fehler: ' + (res.error || '')); 
      }
    });
  }

  // Initial loads
  loadInvoices();
  loadJournal2();
  loadAssets();
  loadProjects();
  loadControls();
  loadBankApi();
})();


tableFilterInit();