let __currentCustomerId = null;
let __DOCS_CACHE = [];
let __QUOTES_CACHE = [];
let __TIMELINE_CACHE = [];
let __quoteItems = [];

// ===== Customers table (client-side upsert) =====
function _statusBadge(status){
  const s = String(status||'').toLowerCase();
  if(s==='active') return '<span class="badge text-bg-success">Aktiv</span>';
  if(s==='at_risk') return '<span class="badge text-bg-warning">Gefährdet</span>';
  if(s==='inactive') return '<span class="badge text-bg-secondary">Inaktiv</span>';
  return '<span class="badge text-bg-light border">—</span>';
}

function _typeBadge(t){
  const v = (t ? String(t).toUpperCase() : '—');
  return `<span class="badge text-bg-light border">${escapeHtml(v)}</span>`;
}

function _customerRowHtml(c){
  const id = Number(c.id||0);
  const name = escapeHtml(c.name||'');
  const email = escapeHtml(c.email||'');
  const phone = escapeHtml(c.phone||'');
  const tags = escapeHtml(c.tags||'');
  const status = _statusBadge(c.status);
  const typ = _typeBadge(c.customer_type);
  return `
    <tr data-customer-id="${id}" class="customer-row">
      <td class="fw-semibold">
        <button class="btn btn-sm btn-neo-outline px-2 py-1" type="button" onclick="openCustomer(${id})" title="Details öffnen">
          <i class="bi bi-box-arrow-up-right me-1"></i>${name}
        </button>
      </td>
      <td class="d-none d-xl-table-cell">${status}</td>
      <td class="d-none d-xl-table-cell">${typ}</td>
      <td>${email}</td>
      <td>${phone}</td>
      <td><span class="badge text-bg-light border">${tags}</span></td>
      <td class="text-end">
        <button class="btn btn-sm btn-neo-outline me-1" onclick="openCustomer(${id})">Öffnen</button>
        <button class="btn btn-sm btn-outline-danger" onclick="deleteCustomer(${id})">Löschen</button>
      </td>
    </tr>
  `;
}

function _refreshCustomerCount(){
  try{
    const tbody = document.querySelector('#dataTable tbody');
    const n = tbody ? tbody.querySelectorAll('tr').length : 0;
    const countEl = document.getElementById('customerLoadedCount');
    if(countEl) countEl.textContent = String(n);
    const empty = document.getElementById('customersEmpty');
    if(empty) empty.classList.toggle('d-none', n>0);
  }catch(e){}
}

function upsertCustomerRow(c, {prepend=true} = {}){
  const tbody = document.querySelector('#dataTable tbody');
  if(!tbody) return;
  const id = Number(c.id||0);
  if(!id) return;
  const existing = tbody.querySelector(`tr[data-customer-id="${id}"]`);
  if(existing){
    existing.outerHTML = _customerRowHtml(c);
  } else {
    if(prepend) tbody.insertAdjacentHTML('afterbegin', _customerRowHtml(c));
    else tbody.insertAdjacentHTML('beforeend', _customerRowHtml(c));
  }
  _refreshCustomerCount();
}

// Auto-open customer drawer when coming back from create/redirect
function _tryAutoOpenCustomer(){
  try{
    const sp = new URLSearchParams(window.location.search || '');
    const q = (sp.get('open') || '').trim();
    let id = q && /^\d+$/.test(q) ? Number(q) : null;
    if(!id){
      const s = (sessionStorage.getItem('kmu_open_customer_id') || '').trim();
      if(s && /^\d+$/.test(s)) id = Number(s);
    }
    try{ sessionStorage.removeItem('kmu_open_customer_id'); }catch(e){}
    if(id){
      // Delay a tick so Bootstrap is ready + DOM settled
      setTimeout(()=>{ try{ openCustomer(id); }catch(e){} }, 60);
    }
  }catch(e){}
}

async function apiGet(url){
  const resp = await fetch(url, { headers: { "Accept": "application/json" }});
  let data = {};
  try { data = await resp.json(); } catch (e) {}
  data.status = resp.status;
  data.ok = !!data.ok && resp.ok;
  if (!resp.ok && !data.error) data.error = "HTTP " + resp.status;
  return data;
}

function moneyFmt(v, cur){
  try{
    const n = Number(v || 0);
    return new Intl.NumberFormat('de-DE', { style: 'currency', currency: cur || 'EUR' }).format(n);
  }catch(e){
    return String(v||'0');
  }
}

function dtFmt(iso){
  if(!iso) return '—';
  try{ return new Date(iso).toLocaleString('de-DE'); }catch(e){ return iso; }
}

function setHealthBadge(health){
  const b = document.getElementById('custHealthBadge');
  const h = (health||'').toLowerCase();
  b.classList.remove('text-bg-success','text-bg-warning','text-bg-danger','text-bg-light');
  if(h === 'red'){ b.classList.add('text-bg-danger'); b.textContent='Risiko'; }
  else if(h === 'amber'){ b.classList.add('text-bg-warning'); b.textContent='Offen'; }
  else { b.classList.add('text-bg-success'); b.textContent='OK'; }
}

function renderDocs(docs, currency){
  const root = document.getElementById('recentDocs');
  if(!docs || docs.length === 0){
    root.innerHTML = '<div class="text-muted small">Keine Dokumente verknüpft (noch).</div>';
    return;
  }
  root.innerHTML = docs.map(d => {
    const title = escapeHtml(d.title || d.doc_type || 'Dokument');
    const dt = escapeHtml(d.doc_date || '');
    const amt = moneyFmt(d.total_gross || 0, d.currency || currency || 'EUR');
    return `
      <div class="d-flex align-items-center justify-content-between gap-2 py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
        <div>
          <div class="fw-semibold">${title}</div>
          <div class="text-muted small">${escapeHtml(d.doc_type||'')}${dt ? ' · ' + dt : ''}</div>
        </div>
        <div class="text-end">
          <div class="fw-semibold">${amt}</div>
          <div class="text-muted small">${dtFmt(d.created_at)}</div>
        </div>
      </div>
    `;
  }).join('');
}

function renderContacts(contacts){
  const root = document.getElementById('contactsList');
  if(!contacts || contacts.length === 0){
    root.innerHTML = '<div class="text-muted small">Noch keine Ansprechpartner.</div>';
    return;
  }
  root.innerHTML = contacts.map(c => {
    const badge = c.is_primary ? '<span class="badge text-bg-light border ms-2">Primär</span>' : '';
    const role = c.role ? `<div class="text-muted small">${escapeHtml(c.role)}</div>` : '<div class="text-muted small">&nbsp;</div>';
    const mail = c.email ? `<div class="small"><i class="bi bi-envelope me-1"></i>${escapeHtml(c.email)}</div>` : '';
    const phone = c.phone ? `<div class="small"><i class="bi bi-telephone me-1"></i>${escapeHtml(c.phone)}</div>` : '';
    return `
      <div class="d-flex align-items-start justify-content-between gap-2 py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
        <div>
          <div class="fw-semibold">${escapeHtml(c.name)}${badge}</div>
          ${role}
          ${mail}
          ${phone}
        </div>
        <div>
          <button class="btn btn-sm btn-outline-danger" type="button" onclick="deleteContact(${c.id})">Löschen</button>
        </div>
      </div>
    `;
  }).join('');
}


function renderAddresses(addrs){
  const root = document.getElementById('addressesList');
  if(!root) return;
  if(!addrs || addrs.length === 0){
    root.innerHTML = '<div class="text-muted small">Noch keine Adressen.</div>';
    return;
  }
  root.innerHTML = addrs.map(a => {
    const t = (a.addr_type||'billing');
    const badges = [
      a.is_default_billing ? '<span class="badge text-bg-light border me-1">Default Rechnung</span>' : '',
      a.is_default_shipping ? '<span class="badge text-bg-light border">Default Lieferung</span>' : ''
    ].join('');
    const line = [a.line1, a.line2, [a.postal_code, a.city].filter(Boolean).join(' '), a.country].filter(Boolean).map(escapeHtml).join(', ');
    const meta = [t==='billing'?'Rechnung':(t==='shipping'?'Lieferung':'Sonstiges'), a.label||''].filter(Boolean).map(escapeHtml).join(' · ');
    const rec = a.recipient ? `<div class="small"><i class="bi bi-person-badge me-1"></i>${escapeHtml(a.recipient)}</div>` : '';
    const note = a.notes ? `<div class="text-muted small">${escapeHtml(a.notes)}</div>` : '';
    return `
      <div class="d-flex align-items-start justify-content-between gap-2 py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
        <div>
          <div class="fw-semibold">${meta} ${badges}</div>
          ${rec}
          <div class="small"><i class="bi bi-geo-alt me-1"></i>${line || '—'}</div>
          ${note}
          <div class="d-flex gap-2 mt-2 flex-wrap">
            <button class="btn btn-sm btn-neo-outline" type="button" onclick="setDefaultAddress(${a.id}, 'billing')">Default Rechnung</button>
            <button class="btn btn-sm btn-neo-outline" type="button" onclick="setDefaultAddress(${a.id}, 'shipping')">Default Lieferung</button>
          </div>
        </div>
        <div>
          <button class="btn btn-sm btn-outline-danger" type="button" onclick="deleteAddress(${a.id})">Löschen</button>
        </div>
      </div>
    `;
  }).join('');
}

function fillBillingForm(b){
  const stageEl = document.getElementById('bill_stage');
  if(stageEl) stageEl.textContent = String((b && b.reminder_level!=null) ? b.reminder_level : 0);
  const setVal = (id, v)=>{ const el=document.getElementById(id); if(el){ el.value = (v==null?'':String(v)); } };
  setVal('bill_terms', b?.payment_terms_days ?? 14);
  setVal('bill_disc_pct', b?.discount_percent ?? 0);
  setVal('bill_disc_days', b?.discount_days ?? 0);
  setVal('bill_method', b?.payment_method ?? '');
  setVal('bill_remail', b?.reminder_email ?? '');
  setVal('bill_iban', b?.iban ?? '');
  setVal('bill_bic', b?.bic ?? '');
  setVal('bill_sepa_ref', b?.sepa_mandate_ref ?? '');
  setVal('bill_sepa_from', b?.sepa_valid_from ?? '');
  setVal('bill_credit', b?.credit_limit ?? 0);
  setVal('bill_notes', b?.notes ?? '');
  const hold = document.getElementById('bill_hold');
  if(hold) hold.checked = !!(b && b.on_hold);
}

function fillTaxForm(t){
  const setVal = (id, v)=>{ const el=document.getElementById(id); if(el){ el.value = (v==null?'':String(v)); } };
  setVal('tax_mode', t?.tax_mode ?? 'standard');
  setVal('tax_vat', t?.vat_id ?? '');
  setVal('tax_bref', t?.buyer_reference ?? '');
  setVal('tax_eas', t?.buyer_endpoint_scheme ?? 'EM');
  setVal('tax_eas_id', t?.buyer_endpoint_id ?? '');
  const pub = document.getElementById('tax_public');
  if(pub) pub.checked = !!(t && t.is_public_sector);
  setVal('tax_exempt', t?.tax_exemption_reason ?? '');
  const st = document.getElementById('vat_status');
  if(st){
    if(!t) st.textContent = '—';
    else st.textContent = t.vat_id_valid ? 'OK' : 'prüfen';
  }
}

function renderOpenItems(items, currency, aging){
  const root = document.getElementById('openItemsList');
  if(!root) return;
  const a = aging || {};
  const agingHtml = `
    <div class="d-flex flex-wrap gap-2 mb-2">
      <span class="badge text-bg-light border">0: ${moneyFmt(a['0']||0, currency||'EUR')}</span>
      <span class="badge text-bg-light border">1–14: ${moneyFmt(a['1-14']||0, currency||'EUR')}</span>
      <span class="badge text-bg-light border">15–30: ${moneyFmt(a['15-30']||0, currency||'EUR')}</span>
      <span class="badge text-bg-light border">31–60: ${moneyFmt(a['31-60']||0, currency||'EUR')}</span>
      <span class="badge text-bg-light border">60+: ${moneyFmt(a['60+']||0, currency||'EUR')}</span>
    </div>
  `;
  if(!items || items.length === 0){
    root.innerHTML = agingHtml + '<div class="text-muted small">Keine offenen Posten (noch).</div>';
    return;
  }
  root.innerHTML = agingHtml + items.map(i => {
    const due = i.due_date ? escapeHtml(i.due_date) : '—';
    const doc = escapeHtml(i.doc_no || '');
    const amt = moneyFmt(i.amount_open || 0, i.currency || currency || 'EUR');
    const btns = `
      <div class="d-flex gap-2 justify-content-end flex-wrap">
        <button class="btn btn-sm btn-neo-outline" type="button" onclick="markOpenItemPaid(${i.id})">Als bezahlt</button>
        <button class="btn btn-sm btn-outline-danger" type="button" onclick="cancelOpenItem(${i.id})">Storno</button>
      </div>
    `;
    return `
      <div class="d-flex align-items-start justify-content-between gap-2 py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
        <div>
          <div class="fw-semibold">${doc || 'OPOS'} <span class="badge text-bg-light border ms-2">${escapeHtml(i.status||'open')}</span></div>
          <div class="text-muted small">Fällig: ${due}${i.doc_date ? ' · Beleg: '+escapeHtml(i.doc_date) : ''}</div>
        </div>
        <div class="text-end">
          <div class="fw-semibold">${amt}</div>
          ${btns}
        </div>
      </div>
    `;
  }).join('');
}

function renderInvoices(invoices, currency){
  const root = document.getElementById('invoiceList');
  if(!root) return;
  if(!invoices || invoices.length === 0){
    root.innerHTML = '<div class="text-muted small">Keine Rechnungen gefunden (noch).</div>';
    return;
  }
  root.innerHTML = invoices.map(inv => {
    const st = escapeHtml(inv.status||'');
    const amt = moneyFmt(inv.gross_total||0, inv.currency||currency||'EUR');
    const due = inv.due_date ? escapeHtml(inv.due_date) : '—';
    const stage = Number(inv.reminder_stage||0);
    const badge = stage ? `<span class="badge text-bg-warning ms-2">Mahnstufe ${stage}</span>` : '';
    const finalBadge = inv.is_final ? `<span class="badge text-bg-light border ms-2">Final</span>` : `<span class="badge text-bg-light border ms-2">Draft</span>`;
    return `
      <div class="d-flex align-items-start justify-content-between gap-2 py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
        <div>
          <div class="fw-semibold">${escapeHtml(inv.invoice_no||'Rechnung')} ${finalBadge}${badge}</div>
          <div class="text-muted small">Datum: ${escapeHtml(inv.invoice_date||'—')} · Fällig: ${due} · Status: ${st}</div>
        </div>
        <div class="text-end">
          <div class="fw-semibold">${amt}</div>
          <div class="d-flex gap-2 justify-content-end mt-1 flex-wrap">
            <button class="btn btn-sm btn-neo-outline" type="button" onclick="remindInvoice(${inv.id})">Mahnen</button>
            <a class="btn btn-sm btn-neo-outline" href="/umsatz#sec-invoices" title="Rechnungen öffnen">Öffnen</a>
          </div>
        </div>
      </div>
    `;
  }).join('');
}

function renderReminderHistory(rows){
  const root = document.getElementById('reminderHistory');
  if(!root) return;
  if(!rows || rows.length === 0){
    root.innerHTML = '<div class="text-muted small">Noch keine Einträge.</div>';
    return;
  }
  root.innerHTML = rows.map(r => {
    return `
      <div class="d-flex align-items-start justify-content-between gap-2 py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
        <div>
          <div class="fw-semibold">Mahnstufe ${Number(r.stage||0)} <span class="badge text-bg-light border ms-2">${escapeHtml(r.channel||'internal')}</span></div>
          <div class="text-muted small">${dtFmt(r.created_at)}</div>
          ${r.note ? `<div class="small">${escapeHtml(r.note)}</div>` : ''}
        </div>
      </div>
    `;
  }).join('');
}

/* =========================
   Insights (Punkt 10)
   ========================= */

function renderInsights(ins, currency){
  ins = ins || {};
  const elTotal = document.getElementById('insRevTotal');
  const elYtd = document.getElementById('insRevYtd');
  const elCnt = document.getElementById('insInvCount');
  const elPay = document.getElementById('insPayStats');
  if(elTotal) elTotal.textContent = moneyFmt(ins.revenue_total || 0, currency);
  if(elYtd) elYtd.textContent = moneyFmt(ins.revenue_ytd || 0, currency);
  if(elCnt) elCnt.textContent = `${Number(ins.invoice_count||0)} Rechnungen · ${Number(ins.invoice_open||0)} offen · ${Number(ins.invoice_paid||0)} bezahlt`;
  if(elPay) elPay.textContent = `Ø Zahlung: ${Number(ins.avg_days_to_pay||0)} Tage · Ø Verzug: ${Number(ins.avg_days_late||0)} Tage`;

  const sroot = document.getElementById('insSeries');
  const series = (ins.series && ins.series.revenue) ? ins.series.revenue : [];
  const labels = (ins.series && ins.series.labels) ? ins.series.labels : [];
  if(sroot){
    if(!series.length){
      sroot.innerHTML = '<div class="text-muted small">Noch keine Rechnungsdaten.</div>';
    } else {
      const maxV = Math.max(...series.map(v=>Number(v||0)), 1);
      const bars = series.map((v, i)=>{
        const h = Math.round((Number(v||0)/maxV)*42);
        const lbl = escapeHtml(labels[i] || '');
        return `<div class="d-flex flex-column align-items-center" style="width:18px;">
          <div title="${lbl}: ${moneyFmt(v, currency)}" style="height:${h}px; width:10px; border-radius:999px; background:color-mix(in srgb, var(--bs-primary) 70%, transparent);"></div>
        </div>`;
      }).join('');
      sroot.innerHTML = `
        <div class="d-flex align-items-end gap-1" style="min-height:48px;">${bars}</div>
        <div class="text-muted" style="font-size:.78rem;">${escapeHtml(labels[0]||'')} … ${escapeHtml(labels[labels.length-1]||'')}</div>
      `;
    }
  }

  const iroot = document.getElementById('insTopItems');
  const top = ins.top_items || [];
  if(iroot){
    if(!top.length){
      iroot.innerHTML = '<div class="text-muted small">Noch keine Positionsdaten.</div>';
    } else {
      iroot.innerHTML = top.map(it=>{
        return `<div class="d-flex align-items-center justify-content-between gap-2 py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
          <div class="fw-semibold">${escapeHtml(it.label||'Leistung')}</div>
          <div class="fw-semibold">${moneyFmt(it.amount||0, currency)}</div>
        </div>`;
      }).join('');
    }
  }
}


/* =========================
   Automationen (Punkt 11)
   ========================= */

function renderAutomationRules(rules){
  const root = document.getElementById('autoRulesList');
  if(!root) return;
  if(!rules || !rules.length){
    root.innerHTML = '<div class="text-muted small">Noch keine Regeln. Erstelle unten deine erste Automation.</div>';
    return;
  }
  root.innerHTML = rules.map(r=>{
    const trig = escapeHtml(r.trigger_type||'');
    const act = escapeHtml(r.action_type||'');
    const tp = r.trigger_params || {};
    const ap = r.action_params || {};
    const meta = `${trig}(${escapeHtml(String(tp.value ?? tp.days ?? tp.amount ?? ''))}) → ${act}(${escapeHtml(String(ap.value ?? ap.title ?? ap.status ?? ''))})`;
    const en = !!r.enabled;
    const badge = en ? '<span class="badge text-bg-success">aktiv</span>' : '<span class="badge text-bg-light border">aus</span>';
    return `
      <div class="d-flex align-items-start justify-content-between gap-2 py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
        <div>
          <div class="fw-semibold">${escapeHtml(r.name||'Regel')} ${badge}</div>
          <div class="text-muted small">${meta}</div>
          ${r.last_fired_at ? `<div class="text-muted small">Zuletzt: ${dtFmt(r.last_fired_at)}</div>` : ''}
        </div>
        <div class="d-flex gap-2 flex-wrap justify-content-end">
          <button class="btn btn-sm btn-neo-outline" type="button" onclick="toggleAutomation(${r.id})">Toggle</button>
          <button class="btn btn-sm btn-outline-danger" type="button" onclick="deleteAutomation(${r.id})">Löschen</button>
        </div>
      </div>
    `;
  }).join('');
}

async function toggleAutomation(id){
  const fd = new FormData();
  fd.append('id', String(id));
  const res = await apiPost('/api/customer/automation/toggle', fd);
  if(res.ok) await refreshCustomer();
  else { try{ toast(res.error||'Fehler'); }catch(e){} }
}

async function deleteAutomation(id){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("Regel löschen?", { kind: "danger", okText: "Löschen" }) : Promise.resolve(confirm("Regel löschen?")));
  if(!ok) return;
  const fd = new FormData();
  fd.append('id', String(id));
  const res = await apiPost('/api/customer/automation/delete', fd);
  if(res.ok) await refreshCustomer();
  else { try{ toast(res.error||'Fehler'); }catch(e){} }
}

async function runAutomations(){
  if(!__currentCustomerId) return;
  const fd = new FormData();
  const res = await apiPost(`/api/customer/${__currentCustomerId}/automation/run`, fd);
  if(res.ok){
    try{ toast(`Automationen: ${res.fired||0} ausgelöst`); }catch(e){}
    await refreshCustomer();
  } else {
    try{ toast(res.error||'Fehler'); }catch(e){}
  }
}


/* =========================
   Kundenportal (Punkt 12)
   ========================= */

function renderPortalStatus(p){
  const root = document.getElementById('portalStatus');
  if(!root) return;
  p = p || {};
  if(!p.has_token){
    root.innerHTML = '<div class="text-muted small">Noch kein Portal-Link aktiv.</div>';
  } else {
    const exp = p.expires_at ? ` · Ablauf: ${escapeHtml(p.expires_at)}` : '';
    const exb = p.is_expired ? ' <span class="badge text-bg-warning ms-2">abgelaufen</span>' : ' <span class="badge text-bg-success ms-2">aktiv</span>';
    root.innerHTML = `<div class="small">Erstellt: ${escapeHtml(p.created_at||'—')}${exp}${exb}</div><div class="text-muted small">${escapeHtml(p.hint||'')}</div>`;
  }
  const box = document.getElementById('portalLinkBox');
  if(box) box.style.display = 'none';
}

async function generatePortal(){
  if(!__currentCustomerId) return;
  const fd = new FormData();
  const res = await apiPost(`/api/customer/${__currentCustomerId}/portal/generate`, fd);
  if(!res.ok){
    try{ toast(res.error||'Fehler'); }catch(e){}
    return;
  }
  const url = res.portal_url || '';
  const jsUrl = JSON.stringify(url || '');
  const box = document.getElementById('portalLinkBox');
  if(box){
    box.style.display = 'block';
    box.innerHTML = `
      <div class="alert alert-secondary mb-0">
        <div class="fw-semibold">Portal-Link (einmalig)</div>
        <div class="small" style="word-break:break-all;"><a href="${escapeHtml(url)}" target="_blank" rel="noopener">${escapeHtml(url)}</a></div>
        <div class="d-flex gap-2 mt-2 flex-wrap">
          <button class="btn btn-sm btn-neo-outline" type="button" onclick="navigator.clipboard && navigator.clipboard.writeText(${jsUrl})">Kopieren</button>
          <a class="btn btn-sm btn-neo-outline" href="${escapeHtml(url)}" target="_blank" rel="noopener">Öffnen</a>
        </div>
        <div class="text-muted small mt-2">Tipp: Speichere den Link, danach kann er nicht erneut angezeigt werden (Token wird nur gehasht gespeichert).</div>
      </div>
    `;
  }
  await refreshCustomer();
}

async function revokePortal(){
  if(!__currentCustomerId) return;
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("Portal-Link sperren?", { kind: "danger", okText: "Sperren" }) : Promise.resolve(confirm("Portal-Link sperren?")));
  if(!ok) return;
  const fd = new FormData();
  const res = await apiPost(`/api/customer/${__currentCustomerId}/portal/revoke`, fd);
  if(res.ok){
    try{ toast('Link gesperrt'); }catch(e){}
    await refreshCustomer();
  } else {
    try{ toast(res.error||'Fehler'); }catch(e){}
  }
}


/* =========================
   Rechte & Audit (Punkt 13)
   ========================= */

function renderTeamAndAudit(team, audit){
  const tRoot = document.getElementById('teamList');
  if(tRoot){
    if(!team || !team.length){
      tRoot.innerHTML = '<div class="text-muted small">Keine Team-Daten.</div>';
    } else {
      tRoot.innerHTML = team.map(m=>{
        return `<div class="d-flex align-items-center justify-content-between gap-2 py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
          <div class="fw-semibold">${escapeHtml(m.email||('User '+m.user_id))}</div>
          <span class="badge text-bg-light border">${escapeHtml(m.role||'member')}</span>
        </div>`;
      }).join('');
    }
  }

  const aRoot = document.getElementById('auditList');
  if(aRoot){
    if(!audit || !audit.length){
      aRoot.innerHTML = '<div class="text-muted small">Noch keine Audit-Einträge.</div>';
    } else {
      aRoot.innerHTML = audit.map(ev=>{
        const meta = `${escapeHtml(ev.entity_type||'')}#${Number(ev.entity_id||0)} · ${escapeHtml(ev.action||'')}`;
        const who = escapeHtml(ev.actor||'');
        const ts = dtFmt(ev.ts);
        return `<div class="py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
          <div class="d-flex align-items-center justify-content-between gap-2">
            <div class="fw-semibold">${meta}</div>
            <div class="text-muted small">${ts}</div>
          </div>
          <div class="text-muted small">${who || ''}</div>
        </div>`;
      }).join('');
    }
  }
}

function setTodayIfEmpty(el){
  try{
    if(el && !el.value){
      const d = new Date();
      const m = String(d.getMonth()+1).padStart(2,'0');
      const day = String(d.getDate()).padStart(2,'0');
      el.value = `${d.getFullYear()}-${m}-${day}`;
    }
  }catch(e){}
}

/* =========================
   Offers / Quotes (Punkt 7)
   ========================= */

function initQuoteItems(){
  if(__quoteItems && __quoteItems.length) return;
  __quoteItems = [{description:'Leistung', category:'', qty:1, unit_price_net:0, vat_rate:19}];
}

function computeQuoteSums(){
  let gross=0;
  (__quoteItems||[]).forEach(it=>{
    const qty = Number(it.qty||0);
    const unit = Number(it.unit_price_net||0);
    const vr = Number(it.vat_rate||0);
    const n = qty * unit;
    const v = n * (vr/100);
    gross += (n+v);
  });
  const el = document.getElementById('quoteSumGross');
  if(el) el.textContent = gross.toFixed(2);
}

function renderQuoteItems(){
  initQuoteItems();
  const box = document.getElementById('quoteItemsBox');
  const hid = document.getElementById('quoteItemsJson');
  if(hid) hid.value = JSON.stringify(__quoteItems||[]);
  if(!box) return;

  box.innerHTML = (__quoteItems||[]).map((it, idx)=>{
    return `
      <div class="row g-2 align-items-end mb-2">
        <div class="col-5"><input class="form-control form-control-sm" data-qk="description" data-qidx="${idx}" value="${escapeHtml(it.description||'')}" placeholder="Beschreibung" /></div>
        <div class="col-2"><input class="form-control form-control-sm" data-qk="category" data-qidx="${idx}" value="${escapeHtml(it.category||'')}" placeholder="Kategorie" /></div>
        <div class="col-2"><input class="form-control form-control-sm" data-qk="qty" data-qidx="${idx}" type="number" step="0.01" value="${Number(it.qty||0)}" /></div>
        <div class="col-2"><input class="form-control form-control-sm" data-qk="unit_price_net" data-qidx="${idx}" type="number" step="0.01" value="${Number(it.unit_price_net||0)}" placeholder="Netto" /></div>
        <div class="col-1">
          <select class="form-select form-select-sm" data-qk="vat_rate" data-qidx="${idx}" title="USt">
            <option value="19" ${Number(it.vat_rate)==19?'selected':''}>19%</option>
            <option value="7" ${Number(it.vat_rate)==7?'selected':''}>7%</option>
            <option value="0" ${Number(it.vat_rate)==0?'selected':''}>0%</option>
          </select>
        </div>
      </div>
      <div class="d-flex justify-content-end mb-2">
        <button class="btn btn-sm btn-outline-danger" type="button" data-qdel="${idx}"><i class="bi bi-x"></i> Entfernen</button>
      </div>
      <div style="border-bottom:1px solid color-mix(in srgb, var(--border) 60%, transparent);" class="mb-2"></div>
    `;
  }).join('');

  box.querySelectorAll('[data-qidx]').forEach(inp=>{
    const handler = ()=>{
      const i = Number(inp.getAttribute('data-qidx'));
      const k = inp.getAttribute('data-qk');
      if(k==='qty' || k==='unit_price_net' || k==='vat_rate') __quoteItems[i][k] = Number(inp.value || 0);
      else __quoteItems[i][k] = inp.value;
      if(hid) hid.value = JSON.stringify(__quoteItems||[]);
      computeQuoteSums();
    };
    inp.addEventListener('input', handler);
    if(inp.tagName && inp.tagName.toLowerCase()==='select') inp.addEventListener('change', handler);
  });

  box.querySelectorAll('button[data-qdel]').forEach(btn=>{
    btn.addEventListener('click', ()=>{
      const i = Number(btn.getAttribute('data-qdel'));
      __quoteItems.splice(i, 1);
      if(__quoteItems.length===0) __quoteItems=[{description:'Leistung', category:'', qty:1, unit_price_net:0, vat_rate:19}];
      renderQuoteItems();
      computeQuoteSums();
    });
  });

  computeQuoteSums();
}

/* =========================
   Documents (Punkt 9)
   ========================= */

function renderDocsFull(docs, currency){
  __DOCS_CACHE = docs || [];
  const root = document.getElementById('docsList');
  if(!root) return;

  const filter = document.getElementById('docTypeFilter');
  const ft = filter ? (filter.value || '') : '';
  const rows = (__DOCS_CACHE||[]).filter(d=> !ft || String(d.doc_type||'')===ft);

  if(!rows || rows.length===0){
    root.innerHTML = '<div class="text-muted small">Keine Dokumente.</div>';
    return;
  }

  root.innerHTML = rows.map(d=>{
    const v = d.current_version;
    const locked = d.locked ? '<span class="badge text-bg-light border ms-2">Locked</span>' : '';
    const dt = d.doc_date ? ` · ${escapeHtml(d.doc_date)}` : '';
    const amt = moneyFmt(d.total_gross||0, d.currency||currency||'EUR');
    const dl = v && v.download_url ? `<a class="btn btn-sm btn-neo-outline" href="${escapeHtml(v.download_url)}"><i class="bi bi-download me-1"></i>Download</a>` : '';
    const ver = v && v.original_filename ? `<span class="badge text-bg-light border ms-2">${escapeHtml(v.original_filename)}</span>` : '';
    const meta = `${escapeHtml(d.doc_type||'Dokument')}${dt}${ver}`;

    return `
      <div class="d-flex align-items-start justify-content-between gap-2 py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
        <div>
          <div class="fw-semibold">${escapeHtml(d.title || d.doc_type || 'Dokument')}${locked}</div>
          <div class="text-muted small">${meta}</div>
          <div class="text-muted small">${dtFmt(d.created_at)}</div>
        </div>
        <div class="text-end">
          <div class="fw-semibold">${amt}</div>
          <div class="d-flex gap-2 justify-content-end mt-2 flex-wrap">
            ${dl}
            <button class="btn btn-sm btn-neo-outline" type="button" onclick="docAddVersion(${d.id})"><i class="bi bi-layers me-1"></i>Neue Version</button>
            <button class="btn btn-sm btn-outline-danger" type="button" onclick="docLock(${d.id})"><i class="bi bi-lock me-1"></i>Sperren</button>
          </div>
        </div>
      </div>
    `;
  }).join('');
}

async function docAddVersion(documentId){
  const inp = document.createElement('input');
  inp.type = 'file';
  inp.accept = '.pdf,.png,.jpg,.jpeg,.xml,.csv,.txt';
  inp.onchange = async ()=>{
    if(!inp.files || !inp.files[0]) return;
    const fd = new FormData();
    fd.append('document_id', String(documentId));
    fd.append('file', inp.files[0]);
    const res = await apiPost('/api/finance/document/add_version', fd);
    if(res.ok){
      try{ toast('Version hinzugefügt'); }catch(e){}
      await refreshCustomer();
    } else {
      try{ toast(res.error || 'Fehler (Plan?)'); }catch(e){ alert(res.error||'Fehler'); }
    }
  };
  inp.click();
}

async function docLock(documentId){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("Dokument sperren? (nicht rückgängig)", { kind: "danger", okText: "Sperren" }) : Promise.resolve(confirm("Dokument sperren? (nicht rückgängig)")));
  if(!ok) return;
  const fd = new FormData();
  fd.append('document_id', String(documentId));
  const res = await apiPost('/api/finance/document/lock', fd);
  if(res.ok){
    try{ toast('Gesperrt'); }catch(e){}
    await refreshCustomer();
  } else {
    try{ toast(res.error || 'Fehler (Plan?)'); }catch(e){ alert(res.error||'Fehler'); }
  }
}

/* =========================
   Quotes list + actions
   ========================= */

function quoteStatusBadge(s){
  const m = {draft:'secondary', sent:'info', accepted:'success', declined:'danger', converted:'dark'};
  const cls = m[String(s||'draft')] || 'secondary';
  return `<span class="badge text-bg-${cls}">${escapeHtml(s||'draft')}</span>`;
}

let __QUOTE_WORKFLOW = null;
async function loadQuoteWorkflow(){
  try{
    const r = await apiGet('/api/settings/workflows?entity_type=quote');
    if(r && r.ok) __QUOTE_WORKFLOW = (r.statuses || []).filter(x=>x && x.is_active);
  }catch(e){ __QUOTE_WORKFLOW = null; }
}

function quoteBadgeFromObj(q){
  const tone = (q && q.status_tone) ? String(q.status_tone) : null;
  const label = (q && q.status_label) ? String(q.status_label) : null;
  if(tone && label){
    return `<span class="badge text-bg-${escapeHtml(tone)}">${escapeHtml(label)}</span>`;
  }
  return quoteStatusBadge(q?.status);
}

function renderQuotes(quotes, currency){
  __QUOTES_CACHE = quotes || [];
  const root = document.getElementById('quoteList');
  if(!root) return;
  if(!__QUOTES_CACHE || __QUOTES_CACHE.length===0){
    root.innerHTML = '<div class="text-muted small">Keine Angebote.</div>';
    return;
  }
  root.innerHTML = (__QUOTES_CACHE||[]).map(q=>{
    const st = quoteBadgeFromObj(q);
    const amt = moneyFmt(q.gross_total||0, q.currency||currency||'EUR');
    const dateLine = `Datum: ${escapeHtml(q.quote_date||'—')}${q.valid_until ? ' · gültig bis: '+escapeHtml(q.valid_until) : ''}`;
    const converted = q.converted_invoice_id ? `<span class="badge text-bg-light border ms-2">Invoice-ID ${Number(q.converted_invoice_id)}</span>` : '';
    return `
      <div class="d-flex align-items-start justify-content-between gap-2 py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
        <div>
          <div class="fw-semibold">${escapeHtml(q.quote_no||'Angebot')} ${st} ${converted}</div>
          <div class="text-muted small">${dateLine} · Positionen: ${Number(q.item_count||0)}</div>
        </div>
        <div class="text-end">
          <div class="fw-semibold">${amt}</div>
          <div class="d-flex gap-2 justify-content-end mt-1 flex-wrap">
            <button class="btn btn-sm btn-neo-outline" type="button" onclick="quoteConvert(${q.id})"><i class="bi bi-arrow-repeat me-1"></i>→ Rechnung</button>
            <div class="btn-group">
              <button class="btn btn-sm btn-neo-outline dropdown-toggle" type="button" data-bs-toggle="dropdown">Status</button>
              <ul class="dropdown-menu">
                ${(()=>{
                  const stList = (__QUOTE_WORKFLOW && __QUOTE_WORKFLOW.length) ? __QUOTE_WORKFLOW : [
                    {status_key:'draft', label:'Draft'},
                    {status_key:'sent', label:'Sent'},
                    {status_key:'accepted', label:'Accepted'},
                    {status_key:'declined', label:'Declined'},
                  ];
                  return stList.map(x=>`<li><button class="dropdown-item" type="button" onclick="quoteSetStatus(${q.id}, '${String(x.status_key||'').replace(/'/g,"\\'")}')">${escapeHtml(x.label||x.status_key)}</button></li>`).join('');
                })()}
              </ul>
            </div>
            <button class="btn btn-sm btn-outline-danger" type="button" onclick="quoteDelete(${q.id})"><i class="bi bi-trash me-1"></i>Löschen</button>
          </div>
        </div>
      </div>
    `;
  }).join('');
}

async function quoteDelete(id){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("Angebot wirklich löschen?", { kind: "danger", okText: "Löschen" }) : Promise.resolve(confirm("Angebot wirklich löschen?")));
  if(!ok) return;
  const fd = new FormData();
  fd.append('id', String(id));
  const res = await apiPost('/api/customer/quote/delete', fd);
  if(res.ok) await refreshCustomer();
  else { try{ toast(res.error || 'Fehler'); }catch(e){} }
}

async function quoteSetStatus(id, status){
  const fd = new FormData();
  fd.append('id', String(id));
  fd.append('status', String(status||'draft'));
  const res = await apiPost('/api/customer/quote/status', fd);
  if(res.ok) await refreshCustomer();
  else { try{ toast(res.error || 'Fehler'); }catch(e){} }
}

async function quoteConvert(id){
  const fd = new FormData();
  fd.append('id', String(id));
  const res = await apiPost('/api/customer/quote/convert', fd);
  if(res.ok){
    try{ toast('Invoice Draft erstellt: ' + (res.invoice_no||'')); }catch(e){}
    await refreshCustomer();
  } else {
    try{ toast(res.error || 'Fehler'); }catch(e){}
  }
}

/* =========================
   Timeline (Punkt 8)
   ========================= */

function kindIcon(kind){
  const k = String(kind||'').toLowerCase();
  const map = {
    note: 'bi-journal-text',
    call: 'bi-telephone',
    email: 'bi-envelope',
    meeting: 'bi-people',
    task: 'bi-check2-square',
    system: 'bi-cpu',
    invoice: 'bi-receipt',
    quote: 'bi-file-earmark-text',
    document: 'bi-paperclip',
    open_item: 'bi-exclamation-circle',
    reminder: 'bi-bell',
  };
  return map[k] || 'bi-dot';
}

function renderTimeline(rows, currency){
  __TIMELINE_CACHE = rows || [];
  const root = document.getElementById('timelineList');
  if(!root) return;
  if(!__TIMELINE_CACHE || __TIMELINE_CACHE.length===0){
    root.innerHTML = '<div class="text-muted small">Noch keine Einträge.</div>';
    return;
  }

  root.innerHTML = (__TIMELINE_CACHE||[]).map(r=>{
    const icon = kindIcon(r.kind);
    const when = dtFmt(r.ts);
    const due = r.due_date ? `<span class="badge text-bg-light border ms-2">Fällig: ${escapeHtml(r.due_date)}</span>` : '';
    const done = r.manual && r.done ? `<span class="badge text-bg-success ms-2">Done</span>` : '';
    const amt = (r.amount!=null && r.currency) ? `<span class="badge text-bg-light border ms-2">${moneyFmt(r.amount, r.currency||currency||'EUR')}</span>` : '';
    const sub = r.sub ? `<div class="text-muted small">${escapeHtml(r.sub)}</div>` : '';
    let links = '';
    try{
      if(r.ref && r.ref.type==='invoice' && r.ref.pdf){
        links += `<a class="btn btn-sm btn-neo-outline" href="${escapeHtml(r.ref.pdf)}"><i class="bi bi-download me-1"></i>PDF</a>`;
      }
      if(r.ref && r.ref.type==='document' && r.ref.download){
        links += `<a class="btn btn-sm btn-neo-outline" href="${escapeHtml(r.ref.download)}"><i class="bi bi-download me-1"></i>Datei</a>`;
      }
    }catch(e){}

    const actions = r.manual ? `
      <div class="d-flex gap-2 justify-content-end flex-wrap">
        <button class="btn btn-sm btn-neo-outline" type="button" onclick="activityToggleDone(${Number(r.id||0)})"><i class="bi bi-check2 me-1"></i>${r.done?'Undo':'Done'}</button>
        <button class="btn btn-sm btn-outline-danger" type="button" onclick="activityDelete(${Number(r.id||0)})"><i class="bi bi-trash me-1"></i>Löschen</button>
      </div>` : '';

    return `
      <div class="d-flex align-items-start justify-content-between gap-2 py-2" style="border-bottom: 1px solid color-mix(in srgb, var(--border) 60%, transparent);">
        <div>
          <div class="fw-semibold"><i class="bi ${icon} me-1"></i>${escapeHtml(r.title||'Event')}${due}${done}${amt}</div>
          ${sub}
          <div class="text-muted small">${when}</div>
        </div>
        <div class="text-end">
          <div class="d-flex gap-2 justify-content-end flex-wrap">${links}</div>
          ${actions}
        </div>
      </div>
    `;
  }).join('');
}

async function activityToggleDone(id){
  const fd = new FormData();
  fd.append('id', String(id));
  const res = await apiPost('/api/customer/activity/toggle_done', fd);
  if(res.ok) await refreshCustomer();
  else { try{ toast(res.error || 'Fehler'); }catch(e){} }
}

async function activityDelete(id){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("Eintrag löschen?", { kind: "danger", okText: "Löschen" }) : Promise.resolve(confirm("Eintrag löschen?")));
  if(!ok) return;
  const fd = new FormData();
  fd.append('id', String(id));
  const res = await apiPost('/api/customer/activity/delete', fd);
  if(res.ok) await refreshCustomer();
  else { try{ toast(res.error || 'Fehler'); }catch(e){} }
}

function fillEditForm(c){
  document.getElementById('edit_id').value = c.id;
  document.getElementById('edit_name').value = c.name || '';
  document.getElementById('edit_email').value = c.email || '';
  document.getElementById('edit_phone').value = c.phone || '';
  document.getElementById('edit_address').value = c.address || '';
  document.getElementById('edit_tags').value = c.tags || '';
  document.getElementById('edit_notes').value = c.notes || '';
  document.getElementById('edit_customer_no').value = c.customer_no || '';
  document.getElementById('edit_customer_type').value = c.customer_type || 'b2b';
  document.getElementById('edit_status').value = c.status || 'active';
  document.getElementById('edit_industry').value = c.industry || '';
  document.getElementById('edit_source').value = c.source || '';
  document.getElementById('edit_legal_form').value = c.legal_form || '';
  document.getElementById('edit_website').value = c.website || '';
  document.getElementById('edit_vat_id').value = c.vat_id || '';
  document.getElementById('edit_country').value = c.country || 'DE';
  document.getElementById('edit_language').value = c.language || 'de';
  document.getElementById('edit_currency').value = c.currency || 'EUR';
  document.getElementById('edit_contact_pref').value = c.contact_pref || '';
}

async function openCustomer(id){
  __currentCustomerId = id;
  const drawer = document.getElementById('customerDrawer');
  const oc = bootstrap.Offcanvas.getOrCreateInstance(drawer);
  oc.show();
  // Always start on Overview for clarity
  try{ bootstrap.Tab.getOrCreateInstance(document.getElementById('tab-overview')).show(); }catch(e){}
  try{ const sel=document.getElementById('custJump'); if(sel) sel.value = '#pane-overview'; }catch(e){}
  try{ custSetSectionTitle('#pane-overview'); }catch(e){}
  try{ custScrollTop(true); }catch(e){}
  await refreshCustomer();
}

async function refreshCustomer(){
  if(!__currentCustomerId) return;
  if(!__QUOTE_WORKFLOW) { try{ await loadQuoteWorkflow(); }catch(e){} }
  const res = await apiGet(`/api/customer/${__currentCustomerId}/detail`);
  if(!res.ok){
    try{ toast(res.error || 'Fehler'); }catch(e){ alert(res.error || 'Fehler'); }
    return;
  }
  const c = res.customer || {};
  const o = res.overview || {};

  document.getElementById('customerDrawerLabel').textContent = c.name || 'Kunde';
  document.getElementById('custMetaLine').textContent = `${(c.customer_no||'—')} · ${(c.customer_type||'').toUpperCase() || '—'} · ${(c.status||'')}`;
  setHealthBadge(o.health);

  document.getElementById('kpiOpenAmount').textContent = moneyFmt(o.open_amount || 0, c.currency || 'EUR');
  document.getElementById('kpiOpenCount').textContent = `${o.open_count || 0} Vorgänge`;
  document.getElementById('kpiOverdueAmount').textContent = moneyFmt(o.overdue_amount || 0, c.currency || 'EUR');
  document.getElementById('kpiOverdueCount').textContent = `${o.overdue_count || 0} Vorgänge`;
  document.getElementById('kpiLastActivity').textContent = dtFmt(o.last_activity);

  renderDocs(o.recent_docs || [], c.currency || 'EUR');
  fillEditForm(c);
  renderContacts(res.contacts || []);
  renderAddresses(res.addresses || []);
  fillBillingForm(res.billing || null);
  fillTaxForm(res.tax || null);
  try{
    const qtm=document.getElementById('quoteTaxMode');
    if(qtm && res.tax && res.tax.tax_mode) qtm.value = res.tax.tax_mode;
    const qcur=document.querySelector('#quoteForm input[name="currency"]');
    if(qcur && c.currency) qcur.value = c.currency;
    const dcur=document.querySelector('#custDocForm input[name="currency"]');
    if(dcur && c.currency) dcur.value = c.currency;
    setTodayIfEmpty(document.getElementById('quoteDate'));
  }catch(e){}
  renderReminderHistory(res.reminders || []);
  renderQuotes(res.quotes || [], c.currency || 'EUR');
  renderTimeline(res.timeline || [], c.currency || 'EUR');
  renderInsights(res.insights || {}, c.currency || 'EUR');
  renderAutomationRules(res.automations || []);
  renderPortalStatus(res.portal || {});
  renderTeamAndAudit(res.team || [], res.audit || []);


// Drawer lists: server-paginated (fast) + keep UI responsive on huge datasets
window.__CUST_AGING = (o.aging || {});
try{
  await Promise.all([
    loadCustOpenItems({ reset: true }),
    loadCustInvoices({ reset: true }),
    loadCustDocuments({ reset: true }),
  ]);
}catch(e){}

    window.__CURRENT_CUSTOMER = c;
}

document.getElementById("custEditForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost("/api/customer/update", fd);
  if(res.ok){
    try{ toast('Gespeichert'); }catch(e){}
    await refreshCustomer();
    // Update row in list without reload (works even with app-shell/service worker)
    try{
      const c = window.__CURRENT_CUSTOMER || {};
      upsertCustomerRow({
        id: c.id,
        name: c.name,
        email: c.email,
        phone: c.phone,
        tags: c.tags,
        status: c.status,
        customer_type: c.customer_type,
      }, { prepend: true });
    }catch(e){}
  }
});

document.getElementById("contactForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if(!__currentCustomerId) return;
  const fd = new FormData(e.target);
  const res = await apiPost(`/api/customer/${__currentCustomerId}/contact/create`, fd);
  if(res.ok){
    e.target.reset();
    await refreshCustomer();
  }
});

async function deleteContact(id){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("Kontakt wirklich löschen?", { kind: "danger", okText: "Löschen" }) : Promise.resolve(confirm("Kontakt wirklich löschen?")));
  if(!ok) return;
  const fd = new FormData();
  fd.append("csrf_token", window.CSRF_TOKEN);
  fd.append("id", id);
  const res = await apiPost("/api/customer/contact/delete", fd);
  if(res.ok) await refreshCustomer();
}

document.getElementById("customerForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost("/api/customer/create", fd);
  if (res.ok){
    const id = Number(res.id || 0);
    // Upsert into table immediately (no hard reload needed)
    try{
      upsertCustomerRow({
        id,
        name: fd.get('name'),
        email: fd.get('email'),
        phone: fd.get('phone'),
        tags: fd.get('tags'),
        status: fd.get('status') || 'active',
        customer_type: fd.get('customer_type') || 'b2b'
      }, { prepend: true });
    }catch(e){}

    // Reset form + collapse advanced
    try{ e.target.reset(); }catch(e){}
    try{ bootstrap.Collapse.getOrCreateInstance(document.getElementById('custAdvanced')).hide(); }catch(e){}

    // Open customer workspace
    if(id){
      await openCustomer(id);
      try{ toast('Kunde angelegt'); }catch(e){}
    }
  } else {
    let msg = res.error || 'Kunde konnte nicht gespeichert werden';
    if((res.status||0) === 400) msg = 'Fehler 400 (CSRF). Bitte Seite einmal neu laden (Strg+F5) und erneut speichern.';
    try{ toast(msg); }catch(e){ alert(msg); }
  }
});

async function deleteCustomer(id){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("Kunde wirklich löschen?", { kind: "danger", okText: "Löschen" }) : Promise.resolve(confirm("Kunde wirklich löschen?")));
  if(!ok) return;
  const fd = new FormData();
  fd.append("csrf_token", window.CSRF_TOKEN);
  fd.append("id", id);
  const res = await apiPost("/api/customer/delete", fd);
  if(res.ok){
    try{
      const tr = document.querySelector(`#dataTable tbody tr[data-customer-id="${Number(id)}"]`);
      if(tr) tr.remove();
      _refreshCustomerCount();
      if(__currentCustomerId === Number(id)){
        try{ bootstrap.Offcanvas.getOrCreateInstance(document.getElementById('customerDrawer')).hide(); }catch(e){}
        __currentCustomerId = null;
      }
    }catch(e){}
  }
}


// Address create
(function(){
  const f = document.getElementById('addressForm');
  if(!f) return;
  f.addEventListener('submit', async (e)=>{
    e.preventDefault();
    if(!__currentCustomerId) return;
    const fd = new FormData(f);
    const res = await apiPost(`/api/customer/${__currentCustomerId}/address/create`, fd);
    if(res.ok){
      f.reset();
      await refreshCustomer();
    } else {
      try{ toast(res.error || 'Fehler'); }catch(e){ alert(res.error || 'Fehler'); }
    }
  });
})();

// Billing update
(function(){
  const f = document.getElementById('billingForm');
  if(!f) return;
  f.addEventListener('submit', async (e)=>{
    e.preventDefault();
    if(!__currentCustomerId) return;
    const fd = new FormData(f);
    const res = await apiPost(`/api/customer/${__currentCustomerId}/billing/update`, fd);
    if(res.ok){
      try{ toast('Gespeichert'); }catch(e){}
      await refreshCustomer();
    } else {
      try{ toast(res.error || 'Fehler'); }catch(e){ alert(res.error || 'Fehler'); }
    }
  });
})();

// Tax update
(function(){
  const f = document.getElementById('taxForm');
  if(!f) return;
  f.addEventListener('submit', async (e)=>{
    e.preventDefault();
    if(!__currentCustomerId) return;
    const fd = new FormData(f);
    const res = await apiPost(`/api/customer/${__currentCustomerId}/tax/update`, fd);
    if(res.ok){
      try{ toast('Gespeichert'); }catch(e){}
      await refreshCustomer();
    } else {
      try{ toast(res.error || 'Fehler'); }catch(e){ alert(res.error || 'Fehler'); }
    }
  });
})();

// Automation create (Pro+)
(function(){
  const f = document.getElementById('automationForm');
  if(!f) return;
  f.addEventListener('submit', async (e)=>{
    e.preventDefault();
    if(!__currentCustomerId) return;
    const fd = new FormData(f);
    const res = await apiPost(`/api/customer/${__currentCustomerId}/automation/create`, fd);
    if(res.ok){
      try{ toast('Regel gespeichert'); }catch(e){}
      f.reset();
      // default checkbox back on
      try{ document.getElementById('auto_enabled').checked = true; }catch(e){}
      await refreshCustomer();
    } else {
      try{ toast(res.error||'Fehler'); }catch(e){ alert(res.error||'Fehler'); }
    }
  });
})();

// Open Item create (Pro)
(function(){
  const f = document.getElementById('openItemForm');
  if(!f) return;
  f.addEventListener('submit', async (e)=>{
    e.preventDefault();
    const c = window.__CURRENT_CUSTOMER || null;
    if(!c || !__currentCustomerId) return;

    const fd = new FormData(f);
    const total = Number(fd.get('amount_total') || 0);
    fd.append('item_type', 'receivable');
    fd.append('partner_name', c.name || '');
    fd.append('customer_id', String(c.id || __currentCustomerId));
    fd.append('amount_open', String(total || 0));
    const res = await apiPost('/api/finance/open_item/create', fd);
    if(res.ok){
      f.reset();
      await refreshCustomer();
    } else {
      try{ toast(res.error || 'Fehler (Plan?)'); }catch(e){ alert(res.error || 'Fehler'); }
    }
  });
})();

async function deleteAddress(id){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("Adresse wirklich löschen?", { kind: "danger", okText: "Löschen" }) : Promise.resolve(confirm("Adresse wirklich löschen?")));
  if(!ok) return;
  const fd = new FormData();
  fd.append("csrf_token", window.CSRF_TOKEN);
  fd.append("id", id);
  const res = await apiPost("/api/customer/address/delete", fd);
  if(res.ok) await refreshCustomer();
  else { try{ toast(res.error || 'Fehler'); }catch(e){} }
}

async function setDefaultAddress(id, kind){
  const fd = new FormData();
  fd.append("csrf_token", window.CSRF_TOKEN);
  fd.append("id", id);
  fd.append("kind", kind || 'billing');
  const res = await apiPost("/api/customer/address/set_default", fd);
  if(res.ok) await refreshCustomer();
  else { try{ toast(res.error || 'Fehler'); }catch(e){} }
}

async function bumpReminder(){
  if(!__currentCustomerId) return;
  const fd = new FormData();
  fd.append("csrf_token", window.CSRF_TOKEN);
  fd.append("channel", "internal");
  const res = await apiPost(`/api/customer/${__currentCustomerId}/reminder/bump`, fd);
  if(res.ok) await refreshCustomer();
  else { try{ toast(res.error || 'Fehler'); }catch(e){} }
}

async function markOpenItemPaid(id){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("Als bezahlt markieren?", { kind: "primary", okText: "Ja" }) : Promise.resolve(confirm("Als bezahlt markieren?")));
  if(!ok) return;
  const fd = new FormData();
  fd.append("csrf_token", window.CSRF_TOKEN);
  fd.append("open_item_id", id);
  const res = await apiPost("/api/finance/open_item/mark_paid", fd);
  if(res.ok) await refreshCustomer();
  else { try{ toast(res.error || 'Fehler (Plan?)'); }catch(e){} }
}

async function cancelOpenItem(id){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("OPOS stornieren?", { kind: "danger", okText: "Storno" }) : Promise.resolve(confirm("OPOS stornieren?")));
  if(!ok) return;
  const fd = new FormData();
  fd.append("csrf_token", window.CSRF_TOKEN);
  fd.append("open_item_id", id);
  const res = await apiPost("/api/finance/open_item/cancel", fd);
  if(res.ok) await refreshCustomer();
  else { try{ toast(res.error || 'Fehler (Plan?)'); }catch(e){} }
}

async function remindInvoice(invoiceId){
  const fd = new FormData();
  fd.append("csrf_token", window.CSRF_TOKEN);
  fd.append("invoice_id", invoiceId);
  fd.append("channel", "internal");
  const res = await apiPost("/api/finance/invoices/remind", fd);
  if(res.ok) await refreshCustomer();
  else { try{ toast(res.error || 'Fehler'); }catch(e){} }
}


// ===== Offers form =====
(function(){
  initQuoteItems();
  renderQuoteItems();
  setTodayIfEmpty(document.getElementById('quoteDate'));

  document.getElementById('btnAddQuoteItem')?.addEventListener('click', ()=>{
    __quoteItems.push({description:'Leistung', category:'', qty:1, unit_price_net:0, vat_rate:19});
    renderQuoteItems();
  });

  document.getElementById('quoteForm')?.addEventListener('submit', async (e)=>{
    e.preventDefault();
    if(!__currentCustomerId) return;
    const fd = new FormData(e.target);
    fd.set('items_json', JSON.stringify(__quoteItems||[]));
    const res = await apiPost(`/api/customer/${__currentCustomerId}/quote/create`, fd);
    const hint = document.getElementById('quoteCreateHint');
    if(res.ok){
      if(hint) hint.textContent = 'Gespeichert ✓ ' + (res.quote_no || '');
      // reset items (keep customer defaults)
      __quoteItems = [{description:'Leistung', category:'', qty:1, unit_price_net:0, vat_rate:19}];
      renderQuoteItems();
      setTodayIfEmpty(document.getElementById('quoteDate'));
      await refreshCustomer();
    } else {
      if(hint) hint.textContent = 'Fehler: ' + (res.error || '');
      try{ toast('Fehler: ' + (res.error || '')); }catch(e){}
    }
  });
})();

// ===== Document form + filter =====
(function(){
  const f = document.getElementById('custDocForm');
  if(f){
    f.addEventListener('submit', async (e)=>{
      e.preventDefault();
      if(!__currentCustomerId) return;
      const fd = new FormData(f);
      const res = await apiPost(`/api/customer/${__currentCustomerId}/document/create`, fd);
      const hint = document.getElementById('docCreateHint');
      if(res.ok){
        if(hint) hint.textContent = 'Upload ✓';
        f.reset();
        // keep currency default on next refresh
        await refreshCustomer();
      } else {
        if(hint) hint.textContent = 'Fehler: ' + (res.error || '');
        try{ toast(res.error || 'Fehler'); }catch(e){}
      }
    });
  }
  document.getElementById('docTypeFilter')?.addEventListener('change', ()=>{
    const cur = (window.__CURRENT_CUSTOMER && window.__CURRENT_CUSTOMER.currency) ? window.__CURRENT_CUSTOMER.currency : 'EUR';
  });
})();

// ===== Activity form =====
(function(){
  const f = document.getElementById('activityForm');
  if(!f) return;
  f.addEventListener('submit', async (e)=>{
    e.preventDefault();
    if(!__currentCustomerId) return;
    const fd = new FormData(f);
    const res = await apiPost(`/api/customer/${__currentCustomerId}/activity/create`, fd);
    if(res.ok){
      f.reset();
      await refreshCustomer();
    } else {
      try{ toast(res.error || 'Fehler'); }catch(e){}
    }
  });
})();

// ===== Drawer navigation helpers (scroll-friendly + no "zurück nach oben" Stress) =====
function __custScrollEl(){
  // We scroll the whole drawer body (works reliably on all browsers)
  return document.querySelector('#customerDrawer .offcanvas-body');
}

function custSetSectionTitle(target){
  const sel = document.getElementById('custJump');
  let title = '';
  if(sel){
    const opt = Array.from(sel.options).find(o => o.value === target);
    title = opt ? opt.textContent : '';
  }
  if(!title){
    const btn = document.querySelector(`#custTabs button[data-bs-target="${CSS.escape(target)}"]`);
    title = btn ? btn.textContent.trim() : '';
  }
  const el = document.getElementById('custSectionTitle');
  if(el) el.textContent = title || 'Kunden‑Workspace';
}

function custScrollTop(instant=false){
  const el = __custScrollEl();
  if(!el) return;
  try{
    el.scrollTo({ top: 0, behavior: instant ? 'auto' : 'smooth' });
  }catch(e){
    try{ el.scrollTop = 0; }catch(_){}
  }
}

function __custTargets(){
  const sel = document.getElementById('custJump');
  if(sel) return Array.from(sel.options).map(o => String(o.value));
  return Array.from(document.querySelectorAll('#custTabs button[data-bs-toggle="pill"]')).map(b => String(b.getAttribute('data-bs-target')||''));
}

function __custCurrentTarget(){
  const active = document.querySelector('#custTabs .nav-link.active');
  return active ? String(active.getAttribute('data-bs-target') || '') : '#pane-overview';
}

function __custShowTarget(target){
  const btn = document.querySelector(`#custTabs button[data-bs-target="${CSS.escape(target)}"]`);
  if(btn){
    try{ bootstrap.Tab.getOrCreateInstance(btn).show(); }catch(e){}
    custSetSectionTitle(target);
    // Always start at top of section (UX)
    setTimeout(()=>custScrollTop(true), 0);
  }
}

function custNextTab(){
  const t = __custTargets();
  const cur = __custCurrentTarget();
  const i = Math.max(0, t.indexOf(cur));
  const next = t[Math.min(t.length-1, i+1)];
  if(next) __custShowTarget(next);
}

function custPrevTab(){
  const t = __custTargets();
  const cur = __custCurrentTarget();
  const i = Math.max(0, t.indexOf(cur));
  const prev = t[Math.max(0, i-1)];
  if(prev) __custShowTarget(prev);
}

(function(){
  const sel = document.getElementById('custJump');
  if(sel){
    sel.addEventListener('change', ()=>{
      const target = String(sel.value||'');
      __custShowTarget(target);
    });
  }
  document.querySelectorAll('#custTabs button[data-bs-toggle="pill"]').forEach(btn=>{
    btn.addEventListener('shown.bs.tab', ()=>{
      const target = btn.getAttribute('data-bs-target') || '';
      try{ if(sel) sel.value = target; }catch(e){}
      custSetSectionTitle(String(target));
      // Ensure scrolling always works after switching tabs
      setTimeout(()=>custScrollTop(true), 0);
    });
    btn.addEventListener('click', ()=>{
      // If user is far down, keep it simple: jump to top after a tab switch
      setTimeout(()=>custScrollTop(false), 0);
    });
  });

  // Default title on load
  custSetSectionTitle('#pane-overview');
})();

// Click row to open (more user-friendly)
(function(){
  const table = document.getElementById('dataTable');
  if(!table) return;
  table.addEventListener('click', (e)=>{
    const t = e.target;
    if(!t) return;
    // Ignore clicks on explicit buttons/links
    if(t.closest('button, a, input, select, textarea, label')) return;
    const tr = t.closest('tr[data-customer-id]');
    if(!tr) return;
    const id = Number(tr.getAttribute('data-customer-id') || 0);
    if(id) openCustomer(id);
  });
})();


async function _loadMoreCustomers(){
  const btn = document.getElementById('btnLoadMoreCustomers');
  const body = document.getElementById('customersBody');
  if(!btn || !body) return;
  btn.disabled = true;

  const nextPage = Number(btn.dataset.nextPage || '2');
  const perPage = Number(btn.dataset.perPage || '50');
  const q = (btn.dataset.q || '').trim();
  const status = (btn.dataset.status || '').trim();
  const type = (btn.dataset.type || '').trim();
  const sort = (btn.dataset.sort || 'created_at').trim();
  const dir = (btn.dataset.dir || 'desc').trim();
  const cursor = (btn.dataset.cursor || '').trim();

  const params = new URLSearchParams();
  params.set('per_page', String(perPage));
  params.set('want_total', '0'); // keep "Mehr laden" light (no expensive COUNT on every click)
  if(q) params.set('q', q);
  if(status) params.set('status', status);
  if(type) params.set('type', type);
  if(sort) params.set('sort', sort);
  if(dir) params.set('dir', dir);

  if(cursor){
    params.set('cursor', cursor);
    // page is only a UI hint here
    params.set('page', String(nextPage));
  } else {
    params.set('page', String(nextPage));
  }

  const res = await apiGet('/api/customers/list?' + params.toString());
  if(!res.ok){
    try{ toast(res.error || 'Fehler'); }catch(e){ alert(res.error || 'Fehler'); }
    btn.disabled = false;
    return;
  }

  const html = res.html || '';
  if(html) body.insertAdjacentHTML('beforeend', html);

  // Update counters
  try{
    const loaded = body.querySelectorAll('tr').length;
    const loadedEl = document.getElementById('customerLoadedCount');
    const totalEl = document.getElementById('customerTotalCount');
    if(loadedEl) loadedEl.textContent = String(loaded);
    if(totalEl && typeof res.total !== 'undefined' && res.total !== null) totalEl.textContent = String(res.total);
    const pageEl = document.getElementById('customersPage');
    if(pageEl) pageEl.textContent = String(nextPage);
  }catch(e){}

  // Next page / hide
  if(res.has_more){
    btn.dataset.nextPage = String(nextPage + 1);
    if(res.next_cursor) btn.dataset.cursor = String(res.next_cursor);
    btn.disabled = false;
  }else{
    btn.remove();
  }
}

(function(){
  const btn = document.getElementById('btnLoadMoreCustomers');
  if(btn){
    btn.addEventListener('click', _loadMoreCustomers);
  }

  function applyServerFilters(){
    const params = new URLSearchParams(location.search);

    // per_page
    const perEl = document.getElementById('customersPerPage');
    if(perEl && perEl.value) params.set('per_page', perEl.value);

    // q (server search)
    const q = (document.getElementById('tableFilter')?.value || '').trim();
    if(q) params.set('q', q); else params.delete('q');

    // status/type
    const st = (document.getElementById('custStatusFilter')?.value || '').trim();
    if(st) params.set('status', st); else params.delete('status');

    const ty = (document.getElementById('custTypeFilter')?.value || '').trim();
    if(ty) params.set('type', ty); else params.delete('type');

    // sort
    const sortSel = (document.getElementById('custSort')?.value || '').trim();
    if(sortSel && sortSel.includes(':')){
      const parts = sortSel.split(':');
      params.set('sort', parts[0]);
      params.set('dir', parts[1] || 'desc');
    }else{
      params.delete('sort');
      params.delete('dir');
    }

    params.set('page', '1');
    location.href = location.pathname + (params.toString() ? ('?' + params.toString()) : '') + '#list';
  }

  const per = document.getElementById('customersPerPage');
  if(per) per.addEventListener('change', applyServerFilters);

  const stSel = document.getElementById('custStatusFilter');
  if(stSel) stSel.addEventListener('change', applyServerFilters);

  const tySel = document.getElementById('custTypeFilter');
  if(tySel) tySel.addEventListener('change', applyServerFilters);

  const sortSel = document.getElementById('custSort');
  if(sortSel) sortSel.addEventListener('change', applyServerFilters);
})();




// ===============================
// Customer Drawer: server lists
// ===============================
const __CUST_LISTS = {
  oi: { items: [], page: 1, per_page: 50, next_cursor: null, total: null, has_more: false, mode: 'page', loading: false },
  inv: { items: [], page: 1, per_page: 50, next_cursor: null, total: null, has_more: false, mode: 'page', loading: false },
  doc: { items: [], page: 1, per_page: 50, next_cursor: null, total: null, has_more: false, mode: 'page', loading: false },
};

function _splitSortDir(v, defSort, defDir){
  v = (v || '').trim();
  if(!v) return [defSort, defDir];
  if(v.includes(':')){
    const p = v.split(':');
    return [p[0] || defSort, p[1] || defDir];
  }
  return [v, defDir];
}

function _setInfo(elId, loaded, total){
  const el = document.getElementById(elId);
  if(!el) return;
  if(typeof total === 'number' && isFinite(total)){
    el.textContent = `Geladen: ${loaded} / ${total}`;
  }else{
    el.textContent = `Geladen: ${loaded}`;
  }
}

function _setLoadMore(btnId, hasMore){
  const btn = document.getElementById(btnId);
  if(!btn) return;
  btn.style.display = hasMore ? '' : 'none';
  btn.disabled = !hasMore;
}

function _setListLoading(rootId){
  const root = document.getElementById(rootId);
  if(!root) return;
  root.innerHTML = '<div class="text-muted small">Lade…</div>';
}

async function loadCustOpenItems({ reset=false } = {}){
  if(!__currentCustomerId) return;
  const st = __CUST_LISTS.oi;
  if(st.loading) return;
  st.loading = true;

  const statusSel = document.getElementById('custOiStatus');
  const sortSel = document.getElementById('custOiSort');
  const perSel = document.getElementById('custOiPerPage');
  const status = statusSel ? (statusSel.value || '') : 'open';
  const [sort, dir] = _splitSortDir(sortSel ? sortSel.value : '', 'created_at', 'desc');
  const per_page = Number(perSel ? perSel.value : 50) || 50;

  if(reset){
    st.items = [];
    st.page = 1;
    st.per_page = per_page;
    st.next_cursor = null;
    st.total = null;
    st.has_more = false;
    st.mode = 'page';
    _setListLoading('openItemsList');
  }

  const params = new URLSearchParams();
  params.set('per_page', String(per_page));
  if(status) params.set('status', status);
  params.set('sort', sort);
  params.set('dir', dir);

  const use_cursor = (!reset) && st.next_cursor && sort === 'created_at' && dir === 'desc';
  if(use_cursor){
    params.set('cursor', st.next_cursor);
    params.set('want_total', '0');
  }else{
    params.set('page', String(reset ? 1 : (st.page + 1)));
    params.set('want_total', reset ? '1' : '0');
  }

  const res = await apiGet(`/api/customer/${__currentCustomerId}/open-items/list?` + params.toString());
  st.loading = false;
  if(!res || !res.ok){
    _setInfo('custOiInfo', st.items.length, st.total);
    try{ toast(res && res.error ? res.error : 'Fehler'); }catch(e){}
    return;
  }
  const rows = res.items || [];
  if(reset){
    st.items = rows;
  }else{
    st.items = (st.items || []).concat(rows);
  }
  st.page = Number(res.page || st.page || 1);
  st.per_page = Number(res.per_page || per_page);
  if(typeof res.total === 'number') st.total = Number(res.total);
  st.has_more = !!res.has_more;
  st.next_cursor = res.next_cursor || null;
  st.mode = res.mode || st.mode;

  const cur = (window.__CURRENT_CUSTOMER && window.__CURRENT_CUSTOMER.currency) ? window.__CURRENT_CUSTOMER.currency : 'EUR';
  renderOpenItems(st.items || [], cur, (window.__CUST_AGING || {}));
  _setInfo('custOiInfo', (st.items||[]).length, st.total);
  _setLoadMore('custOiLoadMore', st.has_more);
}

async function loadCustInvoices({ reset=false } = {}){
  if(!__currentCustomerId) return;
  const st = __CUST_LISTS.inv;
  if(st.loading) return;
  st.loading = true;

  const statusSel = document.getElementById('custInvStatus');
  const taxSel = document.getElementById('custInvTaxMode');
  const sortSel = document.getElementById('custInvSort');
  const perSel = document.getElementById('custInvPerPage');
  const status = statusSel ? (statusSel.value || '') : '';
  const tax_mode = taxSel ? (taxSel.value || '') : '';
  const [sort, dir] = _splitSortDir(sortSel ? sortSel.value : '', 'invoice_date', 'desc');
  const per_page = Number(perSel ? perSel.value : 50) || 50;

  if(reset){
    st.items = [];
    st.page = 1;
    st.per_page = per_page;
    st.next_cursor = null;
    st.total = null;
    st.has_more = false;
    st.mode = 'page';
    _setListLoading('invoiceList');
  }

  const params = new URLSearchParams();
  params.set('per_page', String(per_page));
  if(status) params.set('status', status);
  if(tax_mode) params.set('tax_mode', tax_mode);
  params.set('sort', sort);
  params.set('dir', dir);

  const use_cursor = (!reset) && st.next_cursor && sort === 'created_at' && dir === 'desc';
  if(use_cursor){
    params.set('cursor', st.next_cursor);
    params.set('want_total', '0');
  }else{
    params.set('page', String(reset ? 1 : (st.page + 1)));
    params.set('want_total', reset ? '1' : '0');
  }

  const res = await apiGet(`/api/customer/${__currentCustomerId}/invoices/list?` + params.toString());
  st.loading = false;
  if(!res || !res.ok){
    _setInfo('custInvInfo', st.items.length, st.total);
    try{ toast(res && res.error ? res.error : 'Fehler'); }catch(e){}
    return;
  }
  const rows = res.items || [];
  if(reset){
    st.items = rows;
  }else{
    st.items = (st.items || []).concat(rows);
  }
  st.page = Number(res.page || st.page || 1);
  st.per_page = Number(res.per_page || per_page);
  if(typeof res.total === 'number') st.total = Number(res.total);
  st.has_more = !!res.has_more;
  st.next_cursor = res.next_cursor || null;
  st.mode = res.mode || st.mode;

  const cur = (window.__CURRENT_CUSTOMER && window.__CURRENT_CUSTOMER.currency) ? window.__CURRENT_CUSTOMER.currency : 'EUR';
  renderInvoices(st.items || [], cur);
  _setInfo('custInvInfo', (st.items||[]).length, st.total);
  _setLoadMore('custInvLoadMore', st.has_more);
}

async function loadCustDocuments({ reset=false } = {}){
  if(!__currentCustomerId) return;
  const st = __CUST_LISTS.doc;
  if(st.loading) return;
  st.loading = true;

  const typeSel = document.getElementById('docTypeFilter');
  const perSel = document.getElementById('custDocPerPage');
  const doc_type = typeSel ? (typeSel.value || '') : '';
  const per_page = Number(perSel ? perSel.value : 50) || 50;

  if(reset){
    st.items = [];
    st.page = 1;
    st.per_page = per_page;
    st.next_cursor = null;
    st.total = null;
    st.has_more = false;
    st.mode = 'page';
    _setListLoading('docsList');
  }

  const params = new URLSearchParams();
  params.set('per_page', String(per_page));
  if(doc_type) params.set('doc_type', doc_type);
  params.set('sort', 'created_at');
  params.set('dir', 'desc');

  const use_cursor = (!reset) && st.next_cursor;
  if(use_cursor){
    params.set('cursor', st.next_cursor);
    params.set('want_total', '0');
  }else{
    params.set('page', String(reset ? 1 : (st.page + 1)));
    params.set('want_total', reset ? '1' : '0');
  }

  const res = await apiGet(`/api/customer/${__currentCustomerId}/documents/list?` + params.toString());
  st.loading = false;
  if(!res || !res.ok){
    _setInfo('custDocInfo', st.items.length, st.total);
    try{ toast(res && res.error ? res.error : 'Fehler'); }catch(e){}
    return;
  }
  const rows = res.items || [];
  if(reset){
    st.items = rows;
  }else{
    st.items = (st.items || []).concat(rows);
  }
  st.page = Number(res.page || st.page || 1);
  st.per_page = Number(res.per_page || per_page);
  if(typeof res.total === 'number') st.total = Number(res.total);
  st.has_more = !!res.has_more;
  st.next_cursor = res.next_cursor || null;
  st.mode = res.mode || st.mode;

  const cur = (window.__CURRENT_CUSTOMER && window.__CURRENT_CUSTOMER.currency) ? window.__CURRENT_CUSTOMER.currency : 'EUR';
  renderDocsFull(st.items || [], cur);
  _setInfo('custDocInfo', (st.items||[]).length, st.total);
  _setLoadMore('custDocLoadMore', st.has_more);
}

// Wire up controls (only once)
(function initCustDrawerListControls(){
  const oiMore = document.getElementById('custOiLoadMore');
  if(oiMore) oiMore.addEventListener('click', ()=>loadCustOpenItems({ reset:false }));
  const oiStatus = document.getElementById('custOiStatus');
  if(oiStatus) oiStatus.addEventListener('change', ()=>loadCustOpenItems({ reset:true }));
  const oiSort = document.getElementById('custOiSort');
  if(oiSort) oiSort.addEventListener('change', ()=>loadCustOpenItems({ reset:true }));
  const oiPer = document.getElementById('custOiPerPage');
  if(oiPer) oiPer.addEventListener('change', ()=>loadCustOpenItems({ reset:true }));

  const invMore = document.getElementById('custInvLoadMore');
  if(invMore) invMore.addEventListener('click', ()=>loadCustInvoices({ reset:false }));
  const invStatus = document.getElementById('custInvStatus');
  if(invStatus) invStatus.addEventListener('change', ()=>loadCustInvoices({ reset:true }));
  const invTax = document.getElementById('custInvTaxMode');
  if(invTax) invTax.addEventListener('change', ()=>loadCustInvoices({ reset:true }));
  const invSort = document.getElementById('custInvSort');
  if(invSort) invSort.addEventListener('change', ()=>loadCustInvoices({ reset:true }));
  const invPer = document.getElementById('custInvPerPage');
  if(invPer) invPer.addEventListener('change', ()=>loadCustInvoices({ reset:true }));

  const docMore = document.getElementById('custDocLoadMore');
  if(docMore) docMore.addEventListener('click', ()=>loadCustDocuments({ reset:false }));
  const docType = document.getElementById('docTypeFilter');
  if(docType) docType.addEventListener('change', ()=>loadCustDocuments({ reset:true }));
  const docPer = document.getElementById('custDocPerPage');
  if(docPer) docPer.addEventListener('change', ()=>loadCustDocuments({ reset:true }));
})();

tableFilterInit();
_refreshCustomerCount();
_tryAutoOpenCustomer();