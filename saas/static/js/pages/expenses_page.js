let EXPENSE_CUSTOM_FIELD_DEFS = [];
function renderExpenseCustomFields(mode, values){
  const wrap = document.getElementById(mode === 'edit' ? 'expenseEditCustomFieldsWrap' : 'expenseCreateCustomFieldsWrap');
  const badge = document.getElementById(mode === 'edit' ? 'expenseEditCustomFieldsBadge' : 'expenseCustomFieldsBadge');
  if(!wrap) return;
  const defs = (EXPENSE_CUSTOM_FIELD_DEFS || []).filter(d => d && d.is_active !== false);
  if(badge) badge.textContent = defs.length ? `${defs.length} Feld${defs.length===1?'':'er'}` : 'keine';
  if(!defs.length){ wrap.innerHTML = '<div class="col-12 text-muted small">Keine aktiven Custom Fields für Ausgaben.</div>'; return; }
  const current = (values && typeof values === 'object') ? values : {};
  wrap.innerHTML = defs.map(d => {
    const key = String(d.field_key || '');
    const label = escapeHtml(d.label || key);
    const ph = escapeHtml(d.placeholder || '');
    const help = d.help_text ? `<div class="form-text">${escapeHtml(d.help_text)}</div>` : '';
    const req = d.is_required ? 'required' : '';
    const v = current[key] ?? d.default_value ?? '';
    const col = d.field_type === 'textarea' ? 'col-12' : 'col-md-6';
    if(d.field_type === 'checkbox'){
      const checked = current[key] === true || String(v).toLowerCase() === 'true' || String(v) === '1';
      return `<div class="${col}"><div class="form-check mt-2"><input class="form-check-input" type="checkbox" data-exp-cf-input data-cf-key="${escapeHtml(key)}" data-cf-type="checkbox" ${checked?'checked':''}><label class="form-check-label">${label}</label></div>${help}</div>`;
    }
    let input = '';
    if(d.field_type === 'textarea') input = `<textarea class="form-control" rows="2" data-exp-cf-input data-cf-key="${escapeHtml(key)}" data-cf-type="textarea" placeholder="${ph}" ${req}>${escapeHtml(v)}</textarea>`;
    else if(d.field_type === 'number') input = `<input class="form-control" type="number" step="0.01" data-exp-cf-input data-cf-key="${escapeHtml(key)}" data-cf-type="number" placeholder="${ph}" value="${escapeHtml(v)}" ${req}>`;
    else if(d.field_type === 'date') input = `<input class="form-control" type="date" data-exp-cf-input data-cf-key="${escapeHtml(key)}" data-cf-type="date" value="${escapeHtml(v)}" ${req}>`;
    else if(d.field_type === 'select') {
      const opts = Array.isArray(d.options) ? d.options : [];
      input = `<select class="form-select" data-exp-cf-input data-cf-key="${escapeHtml(key)}" data-cf-type="select" ${req}><option value="">Bitte wählen</option>${opts.map(o => `<option value="${escapeHtml(o)}" ${String(o)===String(v)?'selected':''}>${escapeHtml(o)}</option>`).join('')}</select>`;
    } else input = `<input class="form-control" type="text" data-exp-cf-input data-cf-key="${escapeHtml(key)}" data-cf-type="text" placeholder="${ph}" value="${escapeHtml(v)}" ${req}>`;
    return `<div class="${col}"><label class="form-label small mb-1">${label}${d.is_required?' *':''}</label>${input}${help}</div>`;
  }).join('');
}
function collectExpenseCustomFields(mode){
  const out = {};
  const wrap = document.getElementById(mode === 'edit' ? 'expenseEditCustomFieldsWrap' : 'expenseCreateCustomFieldsWrap');
  if(!wrap) return out;
  wrap.querySelectorAll('[data-exp-cf-input]').forEach(el => {
    const key = el.getAttribute('data-cf-key'); const type = el.getAttribute('data-cf-type') || 'text';
    if(!key) return;
    const v = type === 'checkbox' ? !!el.checked : String(el.value || '').trim();
    if(type !== 'checkbox' && v === '') return;
    out[key] = v;
  });
  return out;
}
async function loadExpenseCustomFieldDefs(){
  try {
    const r = await fetch('/api/settings/custom-fields?entity_type=expense');
    const j = await r.json();
    EXPENSE_CUSTOM_FIELD_DEFS = (j && j.ok && Array.isArray(j.definitions)) ? j.definitions : [];
  } catch(e){ EXPENSE_CUSTOM_FIELD_DEFS = []; }
  renderExpenseCustomFields('create', {});
  renderExpenseCustomFields('edit', {});
}
function renderExpenseCustomFieldReadOnly(targetId, values){
  const box = document.getElementById(targetId); if(!box) return;
  const vals = (values && typeof values === 'object') ? values : {};
  const entries = Object.entries(vals).filter(([k,v]) => !(v===null || v==='' || v===false));
  if(!entries.length){ box.innerHTML = ''; return; }
  box.innerHTML = `<div class="card mt-3"><div class="card-body p-3"><div class="fw-semibold mb-2">Custom Fields</div><div class="row g-2">${entries.map(([k,v]) => `<div class="col-md-6"><div class="small text-muted">${escapeHtml(k)}</div><div>${escapeHtml(String(v))}</div></div>`).join('')}</div></div></div>`;
}

// ===== Supplier autocomplete =====
let supplierTimer = null;
document.getElementById('supplierName')?.addEventListener('input', () => {
  clearTimeout(supplierTimer);
  supplierTimer = setTimeout(loadSupplierHints, 220);
});
async function loadSupplierHints(){
  const q = (document.getElementById('supplierName').value || '').trim();
  const res = await fetch('/api/expense/suppliers?q=' + encodeURIComponent(q));
  let data = {}; try { data = await res.json(); } catch(e) {}
  const dl = document.getElementById('supplierDatalist');
  if(!dl) return;
  dl.innerHTML = '';
  (data.suppliers || []).forEach(s => {
    const opt = document.createElement('option');
    opt.value = s.name;
    dl.appendChild(opt);
  });
}

// ===== Line items (create) =====
function addLineRow(pref){
  const tb = document.getElementById('linesBody');
  if(!tb) return;
  const n = tb.querySelectorAll('tr').length + 1;
  const tr = document.createElement('tr');
  tr.innerHTML = `
    <td class='text-muted'>${n}</td>
    <td><input class='form-control form-control-sm' placeholder='Text' value='${escapeHtml(pref?.description||"")}'></td>
    <td><input class='form-control form-control-sm text-end' placeholder='1' value='${escapeHtml(String(pref?.quantity ?? 1))}'></td>
    <td><input class='form-control form-control-sm text-end' placeholder='0,00' value='${escapeHtml(String(pref?.unit_price_net ?? 0))}'></td>
    <td><input class='form-control form-control-sm text-end' placeholder='0,00' value='${escapeHtml(String(pref?.net_amount ?? ""))}'></td>
    <td><input class='form-control form-control-sm text-end' placeholder='19' value='${escapeHtml(String(pref?.vat_rate ?? 19))}'></td>
    <td><input class='form-control form-control-sm text-end' placeholder='0,00' value='${escapeHtml(String(pref?.gross_amount ?? ""))}'></td>
    <td><input class='form-control form-control-sm' placeholder='Kategorie' value='${escapeHtml(pref?.category||"")}'></td>
    <td><input class='form-control form-control-sm' placeholder='Konto' value='${escapeHtml(pref?.account_konto||"")}'></td>
    <td><input class='form-control form-control-sm' placeholder='Projekt' value='${escapeHtml(pref?.project||"")}'></td>
    <td><input class='form-control form-control-sm text-end' placeholder='0' value='${escapeHtml(String(pref?.nondeductible_percent ?? 0))}' title='nicht/teilweise abzugsfähig %'></td>
    <td class='text-end'><button class='btn btn-sm btn-outline-danger' type='button'>×</button></td>
  `;
  tr.querySelector('button').addEventListener('click', () => { tr.remove(); renumberLines('linesBody'); });
  tb.appendChild(tr);
}
function renumberLines(bodyId){
  const tb = document.getElementById(bodyId);
  if(!tb) return;
  [...tb.querySelectorAll('tr')].forEach((tr,i)=>{ const td = tr.querySelector('td'); if(td) td.textContent = String(i+1); });
}
function collectLines(bodyId){
  const tb = document.getElementById(bodyId);
  if(!tb) return [];
  const rows = [...tb.querySelectorAll('tr')];
  const out = [];
  rows.forEach((tr,i)=>{
    const ins = tr.querySelectorAll('input');
    const obj = {
      position_no: i+1,
      description: (ins[0].value || '').trim(),
      quantity: ins[1].value,
      unit_price_net: ins[2].value,
      net_amount: ins[3].value,
      vat_rate: ins[4].value,
      gross_amount: ins[5].value,
      category: (ins[6].value || '').trim(),
      account_konto: (ins[7].value || '').trim(),
      project: (ins[8].value || '').trim(),
      nondeductible_percent: ins[9].value,
    };
    const hasText = !!(obj.description || obj.category || obj.account_konto || obj.project);
    const hasAmount = (String(obj.net_amount||'').trim() !== '') || (String(obj.gross_amount||'').trim() !== '') || (Number(String(obj.unit_price_net||'0').replace(',','.')) > 0);
    if(hasText || hasAmount){
      out.push(obj);
    }
  });
  return out;
}
function recalcFromLines(){
  const lines = collectLines('linesBody');
  if(lines.length === 0){
    alert('Keine Positionen.');
    return;
  }
  const fd = new FormData();
  // local calc for convenience
  let net=0, vat=0, gross=0;
  lines.forEach(ln=>{
    const q = Number(String(ln.quantity||'1').replace(',','.')) || 1;
    const unit = Number(String(ln.unit_price_net||'0').replace(',','.')) || 0;
    const n = Number(String(ln.net_amount||'').replace(',','.')) || (q*unit);
    const rate = Number(String(ln.vat_rate||'0').replace(',','.')) || 0;
    const v = n*(rate/100);
    const g = Number(String(ln.gross_amount||'').replace(',','.')) || (n+v);
    net += n; vat += v; gross += g;
  });
  document.getElementById('netAmount').value = net.toFixed(2);
  document.getElementById('vatAmount').value = vat.toFixed(2);
  document.getElementById('grossAmount').value = gross.toFixed(2);
}

// ===== Create expense =====
document.getElementById("expenseForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const lines = collectLines('linesBody');
  if(lines.length) fd.set('lines_json', JSON.stringify(lines));
  const expCreateCfs = collectExpenseCustomFields('create');
  const expCreateCfsRaw = document.getElementById('expenseCreateCustomFieldsJson');
  if (expCreateCfsRaw) expCreateCfsRaw.value = Object.keys(expCreateCfs).length ? JSON.stringify(expCreateCfs) : '';
  fd.set('custom_fields_json', Object.keys(expCreateCfs).length ? JSON.stringify(expCreateCfs) : '');
  const res = await apiPost("/api/expense/create", fd);
  if (!res.ok) {
    alert(res.error || "Fehler");
    return;
  }
  location.href = '/expenses#list';
  location.reload();
});

async function deleteExpense(id){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask("Ausgabe wirklich löschen?", { kind: "danger", okText: "Löschen" }) : Promise.resolve(confirm("Ausgabe wirklich löschen?")));
  if(!ok) return;
  const fd = new FormData();
  fd.append("csrf_token", window.CSRF_TOKEN);
  fd.append("id", id);
  const res = await apiPost("/api/expense/delete", fd);
  if(res.ok) location.reload();
}

// ===== E-invoice parse =====
async function parseEinvoiceToForm(){
  const f = document.getElementById('einvoiceFile')?.files?.[0];
  const box = document.getElementById('einvoiceResult');
  if(!f){ box.textContent = 'Bitte XML auswählen.'; return; }
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('file', f);
  const res = await apiPost('/api/expense/einvoice/parse', fd);
  if(!res.ok){ box.textContent = 'Fehler: ' + (res.error || ''); return; }
  const s = res.suggest || {};
  if(s.supplier_name) document.getElementById('supplierName').value = s.supplier_name;
  if(s.invoice_number) document.querySelector('[name="invoice_number"]').value = s.invoice_number;
  if(s.invoice_date) document.querySelector('[name="invoice_date"]').value = s.invoice_date;
  if(s.gross_amount) document.getElementById('grossAmount').value = String(s.gross_amount).replace(',', '.');
  box.textContent = 'Felder übernommen ✓';
}

// ===== CSV import =====
document.getElementById('importCsvForm').addEventListener('submit', async (e)=>{
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost('/api/expense/import_csv', fd);
  const box = document.getElementById('importCsvResult');
  if(res.ok){ box.textContent = `Import ✓ · erstellt: ${res.created} · übersprungen: ${res.skipped}`; setTimeout(()=>location.reload(), 700); }
  else { box.textContent = 'Fehler: ' + (res.error || ''); if(res.status===403) box.innerHTML += " → <a href='" + ((window.EXPENSES_PAGE_CFG && window.EXPENSES_PAGE_CFG.pricingUrl) || '/pricing') + "'>Upgrade</a>"; }
});

// ===== Bank Capture =====
async function createExpenseFromBank(bankMovementId){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask('Aus Bankbewegung eine Ausgabe erzeugen (bezahlt) und matchen?', { kind: 'primary', okText: 'Erstellen' }) : Promise.resolve(confirm('Aus Bankbewegung eine Ausgabe erzeugen (bezahlt) und matchen?')));
  if(!ok) return;
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('bank_movement_id', bankMovementId);
  const res = await apiPost('/api/expense/from_bank_movement', fd);
  if(res.ok) location.reload();
  else alert('Fehler: ' + (res.error||''));
}

// ===== Inbox to expense =====
async function createExpenseFromDoc(docId){
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('document_id', docId);
  const res = await apiPost('/api/expense/from_document', fd);
  if(res.ok) { location.href = '/expenses'; location.reload(); }
  else alert('Fehler: ' + (res.error||''));
}

// ===== Budgets =====
async function loadBudgets(){
  const box = document.getElementById('budgetsBox');
  if(!box) return;
  box.textContent = 'Lade…';
  const res = await fetch('/api/expense/budgets');
  let data = {}; try { data = await res.json(); } catch(e) {}
  if(!data.ok){ box.innerHTML = 'Fehler: ' + escapeHtml(data.error||'') + (res.status===403 ? " → <a href='" + ((window.EXPENSES_PAGE_CFG && window.EXPENSES_PAGE_CFG.pricingUrl) || '/pricing') + "'>Upgrade</a>" : ''); return; }
  const rows = data.budgets || [];
  if(rows.length===0){ box.innerHTML = "<div class='text-muted small'>Noch keine Budgets.</div>"; return; }
  box.innerHTML = `
    <div class='table-responsive'>
      <table class='table table-sm align-middle'>
        <thead><tr><th>Name</th><th>Kategorie</th><th>Projekt</th><th>Kostenstelle</th><th class='text-end'>Budget</th><th class='text-end'>Spent</th><th class='text-end'>Rest</th><th class='text-end'></th></tr></thead>
        <tbody>
          ${rows.map(b=>{
            const rest = Number(b.amount||0) - Number(b.spent||0);
            return `<tr>
              <td class='fw-semibold'>${escapeHtml(b.name||'')}</td>
              <td class='text-muted'>${escapeHtml(b.category||'')}</td>
              <td class='text-muted'>${escapeHtml(b.project||'')}</td>
              <td class='text-muted'>${escapeHtml(b.cost_center||'')}</td>
              <td class='text-end'>${Number(b.amount||0).toFixed(2)} ${escapeHtml(b.currency||'EUR')}</td>
              <td class='text-end'>${Number(b.spent||0).toFixed(2)} ${escapeHtml(b.currency||'EUR')}</td>
              <td class='text-end'>${rest.toFixed(2)} ${escapeHtml(b.currency||'EUR')}</td>
              <td class='text-end'><button class='btn btn-sm btn-outline-danger' onclick='deleteBudget(${b.id})'>Löschen</button></td>
            </tr>`;
          }).join('')}
        </tbody>
      </table>
    </div>
  `;
}

document.getElementById('budgetForm').addEventListener('submit', async (e)=>{
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost('/api/expense/budget/create', fd);
  const box = document.getElementById('budgetResult');
  if(res.ok){ box.textContent = 'Gespeichert ✓'; e.target.reset(); loadBudgets(); }
  else { box.textContent = 'Fehler: ' + (res.error||''); }
});
async function deleteBudget(id){
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('id', id);
  const res = await apiPost('/api/expense/budget/delete', fd);
  if(res.ok) loadBudgets();
}

// ===== Rules =====
async function loadRules(){
  const box = document.getElementById('rulesBox');
  if(!box) return;
  box.textContent = 'Lade…';
  const res = await fetch('/api/expense/rules');
  let data = {}; try { data = await res.json(); } catch(e) {}
  if(!data.ok){ box.innerHTML = 'Fehler: ' + escapeHtml(data.error||'') + (res.status===403 ? " → <a href='" + ((window.EXPENSES_PAGE_CFG && window.EXPENSES_PAGE_CFG.pricingUrl) || '/pricing') + "'>Upgrade</a>" : ''); return; }
  const rows = data.rules || [];
  if(rows.length===0){ box.innerHTML = "<div class='text-muted small'>Noch keine Regeln.</div>"; return; }
  box.innerHTML = `
    <div class='table-responsive'>
      <table class='table table-sm align-middle'>
        <thead><tr><th>Name</th><th>Wenn Lieferant enthält</th><th>Wenn Text enthält</th><th>Set Kategorie</th><th>Set Konto</th><th>TaxKey</th><th>Tags</th><th class='text-end'></th></tr></thead>
        <tbody>
          ${rows.map(r=>`
            <tr>
              <td class='fw-semibold'>${escapeHtml(r.name||'')}</td>
              <td class='text-muted'>${escapeHtml(r.supplier_contains||'')}</td>
              <td class='text-muted'>${escapeHtml(r.text_contains||'')}</td>
              <td class='text-muted'>${escapeHtml(r.set_category||'')}</td>
              <td class='text-muted'>${escapeHtml(r.set_account_konto||'')}</td>
              <td class='text-muted'>${escapeHtml(r.set_tax_key||'')}</td>
              <td class='text-muted'>${escapeHtml(r.add_tags||'')}</td>
              <td class='text-end'><button class='btn btn-sm btn-outline-danger' onclick='deleteRule(${r.id})'>Löschen</button></td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    </div>
  `;
}

document.getElementById('ruleForm').addEventListener('submit', async (e)=>{
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost('/api/expense/rule/create', fd);
  const box = document.getElementById('ruleResult');
  if(res.ok){ box.textContent = 'Gespeichert ✓'; e.target.reset(); loadRules(); }
  else { box.textContent = 'Fehler: ' + (res.error||''); }
});
async function deleteRule(id){
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('id', id);
  const res = await apiPost('/api/expense/rule/delete', fd);
  if(res.ok) loadRules();
}

// ===== Recurring =====
async function loadRecurring(){
  const box = document.getElementById('recBox');
  if(!box) return;
  box.textContent = 'Lade…';
  const res = await fetch('/api/expense/recurring');
  let data = {}; try { data = await res.json(); } catch(e) {}
  if(!data.ok){ box.innerHTML = 'Fehler: ' + escapeHtml(data.error||'') + (res.status===403 ? " → <a href='" + ((window.EXPENSES_PAGE_CFG && window.EXPENSES_PAGE_CFG.pricingUrl) || '/pricing') + "'>Upgrade</a>" : ''); return; }
  const rows = data.rules || [];
  if(rows.length===0){ box.innerHTML = "<div class='text-muted small'>Noch keine wiederkehrenden Ausgaben.</div>"; return; }
  box.innerHTML = `
    <div class='table-responsive'>
      <table class='table table-sm align-middle'>
        <thead><tr><th>Name</th><th>Lieferant</th><th>Kategorie</th><th class='text-end'>Brutto</th><th>RRULE</th><th>Nächster Lauf</th><th class='text-end'></th></tr></thead>
        <tbody>
          ${rows.map(r=>`
            <tr>
              <td class='fw-semibold'>${escapeHtml(r.name||'')}</td>
              <td class='text-muted'>${escapeHtml(r.supplier_name||'')}</td>
              <td class='text-muted'>${escapeHtml(r.category||'')}</td>
              <td class='text-end'>${Number(r.amount_gross||0).toFixed(2)} EUR</td>
              <td class='text-muted'>${escapeHtml(r.rrule||'')}</td>
              <td class='text-muted'>${escapeHtml(r.next_run_date||'')}</td>
              <td class='text-end'>
                <div class='btn-group'>
                  <button class='btn btn-sm btn-outline-primary' onclick='runRecurring(${r.id})'>Draft erzeugen</button>
                  <button class='btn btn-sm btn-outline-secondary' onclick='toggleRecurring(${r.id})'>${r.active ? 'Aktiv' : 'Pausiert'}</button>
                </div>
              </td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    </div>
  `;
}

document.getElementById('recForm').addEventListener('submit', async (e)=>{
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost('/api/expense/recurring/create', fd);
  const box = document.getElementById('recResult');
  if(res.ok){ box.textContent = 'Gespeichert ✓'; e.target.reset(); loadRecurring(); }
  else { box.textContent = 'Fehler: ' + (res.error||''); }
});
async function toggleRecurring(id){
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('id', id);
  const res = await apiPost('/api/expense/recurring/toggle', fd);
  if(res.ok) loadRecurring();
}
async function runRecurring(id){
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('id', id);
  const res = await apiPost('/api/expense/recurring/run_now', fd);
  if(res.ok){ alert('Draft erstellt ✓'); location.reload(); }
  else alert('Fehler: ' + (res.error||''));
}

// ===== Details modal =====
let _currentExpense = null;
async function openExpense(id){
  const res = await fetch('/api/expense/' + id);
  let data = {}; try { data = await res.json(); } catch(e) {}
  if(!data.ok){ alert('Fehler: ' + (data.error||'')); return; }
  _currentExpense = data;
  const e = data.expense;
  document.getElementById('editId').value = e.id;
  document.getElementById('editTitle').textContent = `${e.supplier_name} · ${e.invoice_number || ''}`;
  document.getElementById('editMeta').textContent = `Brutto ${Number(e.gross_amount||0).toFixed(2)} ${e.currency||'EUR'} · Beleg #${e.document_id||''} · OPOS #${e.open_item_id||''}`;

  setSel('editStatus', e.status||'open');
  setVal('editDueDate', e.due_date||'');
  setVal('editTerms', e.payment_terms_days||0);
  setVal('editCurrency', e.currency||'EUR');
  setVal('editFx', e.fx_rate||1.0);

  setVal('editSupplierName', e.supplier_name||'');
  setVal('editInvoiceNo', e.invoice_number||'');
  setVal('editInvoiceDate', e.invoice_date||'');

  setVal('editNet', Number(e.net_amount||0).toFixed(2));
  setVal('editVat', Number(e.vat_amount||0).toFixed(2));
  setVal('editGross', Number(e.gross_amount||0).toFixed(2));
  setVal('editVatRate', Number(e.vat_rate||0).toFixed(2));

  setVal('editCategory', e.category||'');
  setVal('editProject', e.project||'');
  setVal('editCostCenter', e.cost_center||'');
  setVal('editTags', e.tags||'');
  setVal('editKonto', e.account_konto||'');
  setVal('editGegen', e.counter_account||'');
  setVal('editTaxKey', e.tax_key||'');
  setVal('editDesc', e.description||'');
  setVal('editNotes', e.notes||'');

  // lines
  const lb = document.getElementById('editLinesBody');
  lb.innerHTML = '';
  (data.lines || []).forEach(ln => addEditLineRow(ln));

  // payments
  renderPayments(data.payments || [], e);
  renderExpenseCustomFields('edit', data.custom_fields || {});
  const ecf = document.getElementById('expenseEditCustomFieldsJson');
  if (ecf) ecf.value = (data.custom_fields && Object.keys(data.custom_fields).length) ? JSON.stringify(data.custom_fields) : '';

  // open item
  const oi = data.open_item;
  document.getElementById('openItemHint').textContent = oi ? (`#${oi.id} · ${oi.status} · offen ${Number(oi.amount_open||0).toFixed(2)} € · fällig ${oi.due_date||''}`) : '—';

  // bank suggestions
  renderBankSuggestions(data.bank_suggestions || [], e.id);

  const modalEl = document.getElementById('expenseModal');
  const m = new bootstrap.Modal(modalEl);
  m.show();
}
function setVal(id, v){ const el = document.getElementById(id); if(el) el.value = (v ?? ''); }
function setSel(id, v){ const el = document.getElementById(id); if(!el) return; el.value = v; }

function addEditLineRow(pref){
  const tb = document.getElementById('editLinesBody');
  if(!tb) return;
  const n = tb.querySelectorAll('tr').length + 1;
  const tr = document.createElement('tr');
  tr.innerHTML = `
    <td class='text-muted'>${n}</td>
    <td><input class='form-control form-control-sm' placeholder='Text' value='${escapeHtml(pref?.description||"")}'></td>
    <td><input class='form-control form-control-sm text-end' placeholder='1' value='${escapeHtml(String(pref?.quantity ?? 1))}'></td>
    <td><input class='form-control form-control-sm text-end' placeholder='0,00' value='${escapeHtml(String(pref?.unit_price_net ?? 0))}'></td>
    <td><input class='form-control form-control-sm text-end' placeholder='0,00' value='${escapeHtml(String(pref?.net_amount ?? ""))}'></td>
    <td><input class='form-control form-control-sm text-end' placeholder='19' value='${escapeHtml(String(pref?.vat_rate ?? 19))}'></td>
    <td><input class='form-control form-control-sm text-end' placeholder='0,00' value='${escapeHtml(String(pref?.gross_amount ?? ""))}'></td>
    <td><input class='form-control form-control-sm' placeholder='Kategorie' value='${escapeHtml(pref?.category||"")}'></td>
    <td><input class='form-control form-control-sm' placeholder='Konto' value='${escapeHtml(pref?.account_konto||"")}'></td>
    <td><input class='form-control form-control-sm' placeholder='Projekt' value='${escapeHtml(pref?.project||"")}'></td>
    <td><input class='form-control form-control-sm text-end' placeholder='0' value='${escapeHtml(String(pref?.nondeductible_percent ?? 0))}' title='nicht/teilweise abzugsfähig %'></td>
    <td class='text-end'><button class='btn btn-sm btn-outline-danger' type='button'>×</button></td>
  `;
  tr.querySelector('button').addEventListener('click', () => { tr.remove(); renumberLines('editLinesBody'); });
  tb.appendChild(tr);
}
function collectEditLines(){ return collectLines('editLinesBody'); }
function editRecalcFromLines(){
  const lines = collectEditLines();
  if(lines.length === 0){ alert('Keine Positionen.'); return; }
  let net=0, vat=0, gross=0;
  lines.forEach(ln=>{
    const q = Number(String(ln.quantity||'1').replace(',','.')) || 1;
    const unit = Number(String(ln.unit_price_net||'0').replace(',','.')) || 0;
    const n = Number(String(ln.net_amount||'').replace(',','.')) || (q*unit);
    const rate = Number(String(ln.vat_rate||'0').replace(',','.')) || 0;
    const v = n*(rate/100);
    const g = Number(String(ln.gross_amount||'').replace(',','.')) || (n+v);
    net += n; vat += v; gross += g;
  });
  setVal('editNet', net.toFixed(2));
  setVal('editVat', vat.toFixed(2));
  setVal('editGross', gross.toFixed(2));
}

async function saveExpense(){
  const fd = new FormData(document.getElementById('expenseEditForm'));
  const lines = collectEditLines();
  if(lines.length) fd.set('lines_json', JSON.stringify(lines));
  const expEditCfs = collectExpenseCustomFields('edit');
  const expEditCfsRaw = document.getElementById('expenseEditCustomFieldsJson');
  if (expEditCfsRaw) expEditCfsRaw.value = Object.keys(expEditCfs).length ? JSON.stringify(expEditCfs) : '';
  fd.set('custom_fields_json', Object.keys(expEditCfs).length ? JSON.stringify(expEditCfs) : '');
  const res = await apiPost('/api/expense/update', fd);
  if(res.ok) location.reload();
  else alert('Fehler: ' + (res.error||''));
}

function renderPayments(list, e){
  const box = document.getElementById('paymentsList');
  const sum = (list||[]).reduce((a,p)=>a+Number(p.amount||0),0);
  document.getElementById('paySummary').textContent = `bezahlt: ${sum.toFixed(2)} € · brutto: ${Number(e.gross_amount||0).toFixed(2)} €`;
  if(!list || list.length===0){
    box.innerHTML = "<div class='text-muted small'>Noch keine Zahlungen.</div>";
    return;
  }
  box.innerHTML = list.map(p=>`
    <div class='d-flex justify-content-between align-items-center border rounded-4 p-2 mb-2' style='border-color: var(--border) !important; background: rgba(255,255,255,.02);'>
      <div>
        <div class='fw-semibold'>${escapeHtml(p.date||'')} · ${Number(p.amount||0).toFixed(2)} €</div>
        <div class='small text-muted'>${escapeHtml(p.method||'')} ${p.reference ? ('· ' + escapeHtml(p.reference)) : ''}</div>
        <div class='small text-muted'>${escapeHtml(p.note||'')}</div>
      </div>
      <button class='btn btn-sm btn-outline-danger' onclick='deletePayment(${p.id})'>Löschen</button>
    </div>
  `).join('');
}
async function addPayment(){
  const eid = Number(document.getElementById('editId').value||0);
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('expense_id', eid);
  fd.append('date', document.getElementById('payDate').value);
  fd.append('amount', document.getElementById('payAmount').value);
  fd.append('method', document.getElementById('payMethod').value);
  const res = await apiPost('/api/expense/payment/add', fd);
  if(res.ok) openExpense(eid); else alert('Fehler: ' + (res.error||''));
}
async function deletePayment(pid){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask('Zahlung löschen?', { kind: 'danger', okText: 'Löschen' }) : Promise.resolve(confirm('Zahlung löschen?')));
  if(!ok) return;
  const eid = Number(document.getElementById('editId').value||0);
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('payment_id', pid);
  const res = await apiPost('/api/expense/payment/delete', fd);
  if(res.ok) openExpense(eid); else alert('Fehler: ' + (res.error||''));
}

function renderBankSuggestions(list, expenseId){
  const box = document.getElementById('bankSuggest');
  if(!list || list.length===0){ box.innerHTML = "<div class='text-muted small'>Keine Vorschläge gefunden. Nutze Money → Reconcile für volle Suche.</div>"; return; }
  box.innerHTML = list.map(mv=>`
    <div class='d-flex justify-content-between align-items-center border rounded-4 p-2 mb-2' style='border-color: var(--border) !important; background: rgba(255,255,255,.02);'>
      <div>
        <div class='fw-semibold'>${escapeHtml(mv.date||'')} · ${Number(mv.amount||0).toFixed(2)} ${escapeHtml(mv.currency||'EUR')}</div>
        <div class='small text-muted'>${escapeHtml(mv.description||'')}</div>
        <div class='small text-muted'>${escapeHtml(mv.counterparty||'')} ${mv.reference ? ('· ' + escapeHtml(mv.reference)) : ''}</div>
      </div>
      <button class='btn btn-sm btn-outline-primary' onclick='matchBankMovement(${mv.id}, ${expenseId})'>Match</button>
    </div>
  `).join('');
}
async function matchBankMovement(bankMovementId, expenseId){
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('bank_movement_id', bankMovementId);
  fd.append('expense_id', expenseId);
  const res = await apiPost('/api/finance/reconcile/match_expense', fd);
  if(res.ok) openExpense(expenseId);
  else alert('Fehler: ' + (res.error||''));
}

async function bookExpense(status){
  const eid = Number(document.getElementById('editId').value||0);
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('expense_id', eid);
  fd.append('status', status);
  const res = await apiPost('/api/expense/book', fd);
  if(res.ok) openExpense(eid);
  else alert('Fehler: ' + (res.error||''));
}

// ===== Workspace (Split Pane) =====
let _wkInit = false;
let _wkCurrentId = null;

function workspaceInit(){
  if(_wkInit) return;
  _wkInit = true;

  const elText = document.getElementById('wkText');
  const elStatus = document.getElementById('wkStatus');
  const elNoDoc = document.getElementById('wkOnlyNoDoc');
  const elDue7 = document.getElementById('wkOnlyDue7');
  const elNoK = document.getElementById('wkOnlyNoKonto');
  const elAll = document.getElementById('wkAll');

  [elText, elStatus, elNoDoc, elDue7, elNoK].forEach(el=>{
    if(!el) return;
    el.addEventListener('input', workspaceApplyFilters);
    el.addEventListener('change', workspaceApplyFilters);
  });

  if(elAll){
    elAll.addEventListener('change', ()=>{
      document.querySelectorAll('#wkTable .wk-one').forEach(cb=>{ cb.checked = elAll.checked; });
      workspaceUpdateSelHint();
    });
  }

  document.querySelectorAll('#wkTable .wk-one').forEach(cb=>{
    cb.addEventListener('change', workspaceUpdateSelHint);
  });

  // Update KPIs from server (fast, company-scoped)
  workspaceRefreshMetrics();
  // Initial filter
  workspaceApplyFilters();
  // Selection hint
  workspaceUpdateSelHint();
}

async function workspaceRefreshMetrics(){
  try{
    const res = await fetch('/api/expense/metrics');
    const data = await res.json();
    if(!data.ok) return;
    const openCnt = (data.counts?.open||0) + (data.counts?.partial||0);
    document.getElementById('wkOpenCount').textContent = String(openCnt);
    document.getElementById('wkOpenSum').textContent = Number(data.open_sum||0).toFixed(2) + ' €';
    document.getElementById('wkDue7').textContent = String(data.due_7d||0);
    document.getElementById('wkMissingDoc').textContent = String(data.missing_doc||0);
  } catch(e){}
}

function workspaceUpdateSelHint(){
  const ids = workspaceSelectedIds();
  const hint = document.getElementById('wkSelHint');
  if(hint) hint.textContent = `${ids.length} ausgewählt`;
}

function workspaceSelectedIds(){
  const ids = [];
  document.querySelectorAll('#wkTable .wk-one:checked').forEach(cb=>{
    const v = Number(cb.value||0);
    if(v) ids.push(v);
  });
  return ids;
}

function workspaceSetSavedFilter(kind){
  const elStatus = document.getElementById('wkStatus');
  const elNoDoc = document.getElementById('wkOnlyNoDoc');
  const elDue7 = document.getElementById('wkOnlyDue7');
  const elNoK = document.getElementById('wkOnlyNoKonto');
  if(kind === 'open'){
    if(elStatus) elStatus.value = 'open';
    if(elNoDoc) elNoDoc.checked = false;
    if(elDue7) elDue7.checked = false;
    if(elNoK) elNoK.checked = false;
  } else if(kind === 'due7'){
    if(elStatus) elStatus.value = '';
    if(elDue7) elDue7.checked = true;
    if(elNoDoc) elNoDoc.checked = false;
    if(elNoK) elNoK.checked = false;
  } else if(kind === 'noDoc'){
    if(elStatus) elStatus.value = '';
    if(elNoDoc) elNoDoc.checked = true;
    if(elDue7) elDue7.checked = false;
    if(elNoK) elNoK.checked = false;
  } else if(kind === 'noKonto'){
    if(elStatus) elStatus.value = '';
    if(elNoK) elNoK.checked = true;
    if(elNoDoc) elNoDoc.checked = false;
    if(elDue7) elDue7.checked = false;
  } else {
    if(elStatus) elStatus.value = '';
    if(elNoDoc) elNoDoc.checked = false;
    if(elDue7) elDue7.checked = false;
    if(elNoK) elNoK.checked = false;
    const elText = document.getElementById('wkText');
    if(elText) elText.value = '';
  }
  workspaceApplyFilters();
}

function workspaceApplyFilters(){
  const q = (document.getElementById('wkText')?.value || '').trim().toLowerCase();
  const st = (document.getElementById('wkStatus')?.value || '').trim().toLowerCase();
  const onlyNoDoc = !!document.getElementById('wkOnlyNoDoc')?.checked;
  const onlyDue7 = !!document.getElementById('wkOnlyDue7')?.checked;
  const onlyNoK = !!document.getElementById('wkOnlyNoKonto')?.checked;

  const today = new Date();
  const d7 = new Date(today.getTime() + 7*24*60*60*1000);

  document.querySelectorAll('#wkTable tbody tr.wk-row').forEach(tr=>{
    const text = (tr.getAttribute('data-text')||'');
    const rowStatus = (tr.getAttribute('data-status')||'').toLowerCase();
    const hasDoc = (tr.getAttribute('data-hasdoc')||'0') === '1';
    const hasKonto = (tr.getAttribute('data-haskonto')||'0') === '1';
    const due = (tr.getAttribute('data-duedate')||'').trim();

    let ok = true;
    if(q && !text.includes(q)) ok = false;
    if(st && rowStatus !== st) ok = false;
    if(onlyNoDoc && hasDoc) ok = false;
    if(onlyNoK && hasKonto) ok = false;
    if(onlyDue7){
      if(!due) ok = false;
      else{
        try{
          const dd = new Date(due + "T00:00:00");
          if(dd > d7) ok = false;
        }catch(e){ ok = false; }
      }
    }
    tr.style.display = ok ? '' : 'none';
  });
}

async function workspaceApplyBulk(markPaid){
  const ids = workspaceSelectedIds();
  if(!ids.length){ alert('Keine Auswahl.'); return; }

  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('ids', ids.join(','));

  const cat = (document.getElementById('wkBulkCategory')?.value || '').trim();
  const st = (document.getElementById('wkBulkStatus')?.value || '').trim();
  const tags = (document.getElementById('wkBulkTags')?.value || '').trim();
  const konto = (document.getElementById('wkBulkKonto')?.value || '').trim();
  const tax = (document.getElementById('wkBulkTaxKey')?.value || '').trim();
  const counter = (document.getElementById('wkBulkCounter')?.value || '').trim();

  if(cat) fd.append('set_category', cat);
  if(st) fd.append('set_status', st);
  if(tags) fd.append('add_tags', tags);
  if(konto) fd.append('set_account_konto', konto);
  if(tax) fd.append('set_tax_key', tax);
  if(counter) fd.append('set_counter_account', counter);

  if(markPaid) fd.append('mark_paid', '1');

  const res = await apiPost('/api/expense/bulk_update', fd);
  if(res.ok){ location.reload(); }
  else alert('Fehler: ' + (res.error||''));
}

function workspaceExportSelected(){
  const ids = workspaceSelectedIds();
  if(!ids.length){ alert('Keine Auswahl.'); return; }
  const qs = encodeURIComponent(ids.join(','));
  window.location.href = '/api/export/expenses_selected.csv?ids=' + qs;
}

async function workspaceOpen(id){
  _wkCurrentId = id;
  const box = document.getElementById('wkDetail');
  if(!box) return;
  box.innerHTML = "<div class='text-muted'>Lade…</div>";
  try{
    const res = await fetch('/api/expense/' + id);
    const data = await res.json();
    if(!data.ok){ box.innerHTML = "<div class='text-danger'>Fehler: "+escapeHtml(data.error||'')+"</div>"; return; }
    const e = data.expense;
    const gross = Number(e.gross_amount||0);
    const paid = Number(e.amount_paid||0);
    const open = Math.max(0, gross - paid);

    const st = (e.status||'open');
    const badge = st === 'paid' ? 'text-bg-success' : (st === 'partial' ? 'text-bg-warning' : (st === 'draft' ? 'text-bg-secondary' : (st === 'canceled' ? 'text-bg-dark' : 'text-bg-primary')));

    const oi = data.open_item;
    const oiText = oi ? (`OPOS #${oi.id} · ${escapeHtml(oi.status||'')} · offen ${Number(oi.amount_open||0).toFixed(2)} € · fällig ${escapeHtml(oi.due_date||'')}`) : '—';

    box.innerHTML = `
      <div class="d-flex justify-content-between align-items-start gap-2 flex-wrap">
        <div>
          <div class="h5 mb-1">${escapeHtml(e.supplier_name||'')}</div>
          <div class="text-muted small">${escapeHtml(e.invoice_number||'')} · ${escapeHtml(e.invoice_date||'')} · <span class="badge ${badge}">${escapeHtml(st)}</span></div>
        </div>
        <div class="d-flex gap-2 flex-wrap">
          <button class="btn btn-sm btn-outline-primary" type="button" onclick="openExpense(${id})">Details / Edit</button>
          <a class="btn btn-sm btn-outline-secondary" href="/money">Money</a>
        </div>
      </div>

      <div class="row g-2 mt-3">
        <div class="col-md-4">
          <div class="border rounded-4 p-2" style="border-color: var(--border) !important; background: rgba(255,255,255,.02);">
            <div class="text-muted small">Brutto</div>
            <div class="h5 mb-0">${gross.toFixed(2)} ${escapeHtml(e.currency||'EUR')}</div>
          </div>
        </div>
        <div class="col-md-4">
          <div class="border rounded-4 p-2" style="border-color: var(--border) !important; background: rgba(255,255,255,.02);">
            <div class="text-muted small">Bezahlt</div>
            <div class="h5 mb-0">${paid.toFixed(2)} €</div>
          </div>
        </div>
        <div class="col-md-4">
          <div class="border rounded-4 p-2" style="border-color: var(--border) !important; background: rgba(255,255,255,.02);">
            <div class="text-muted small">Offen</div>
            <div class="h5 mb-0">${open.toFixed(2)} €</div>
          </div>
        </div>
      </div>

      <div class="mt-2 text-muted small">Beleg: ${e.document_id ? ('#'+e.document_id) : '—'} · Konto: ${escapeHtml(e.account_konto||'—')} · Projekt: ${escapeHtml(e.project||'—')} · Kostenstelle: ${escapeHtml(e.cost_center||'—')}</div>
      <div class="mt-1 text-muted small">OPOS: ${oiText}</div>

      <hr class="my-3">

      <div class="fw-semibold">Quick Payment</div>
      <div class="row g-2 align-items-end">
        <div class="col-md-4">
          <label class="form-label small text-muted mb-1">Datum</label>
          <input class="form-control form-control-sm" id="wkPayDate" value="${escapeHtml(e.payment_date||'')}">
        </div>
        <div class="col-md-4">
          <label class="form-label small text-muted mb-1">Betrag</label>
          <input class="form-control form-control-sm" id="wkPayAmount" value="${open.toFixed(2)}">
        </div>
        <div class="col-md-4 d-grid">
          <button class="btn btn-sm btn-outline-success" type="button" onclick="workspaceAddPayment(${id})">Zahlung buchen</button>
        </div>
      </div>

      <div class="mt-3 fw-semibold">Zahlungen</div>
      <div class="mt-2">${workspaceRenderPayments(data.payments||[])}</div>

      <hr class="my-3">

      <div class="d-flex justify-content-between align-items-center">
        <div class="fw-semibold">Bank-Matching Vorschläge</div>
        <div class="text-muted small">1 Klick → match + Zahlung</div>
      </div>
      <div class="mt-2" id="wkSuggest">${workspaceRenderSuggestions(data.bank_suggestions||[], id)}</div>

      <hr class="my-3">
      <div class="d-flex justify-content-between align-items-center">
        <div class="fw-semibold">Buchen (Journal)</div>
        <div class="text-muted small">Pro+ · erzeugt Ledger Entry</div>
      </div>
      <div class="d-flex gap-2 flex-wrap mt-2">
        <button class="btn btn-sm btn-outline-primary" type="button" onclick="workspaceBook(${id}, 'draft')">Als Draft</button>
        <button class="btn btn-sm btn-outline-primary" type="button" onclick="workspaceBook(${id}, 'posted')">Als Posted</button>
      </div>
    `;
  }catch(e){
    box.innerHTML = "<div class='text-danger'>Fehler beim Laden.</div>";
  }
}

function workspaceRenderPayments(list){
  if(!list || list.length===0) return "<div class='text-muted small'>Noch keine Zahlungen.</div>";
  return list.map(p=>`
    <div class="d-flex justify-content-between align-items-center border rounded-4 p-2 mb-2" style="border-color: var(--border) !important; background: rgba(255,255,255,.02);">
      <div>
        <div class="fw-semibold">${escapeHtml(p.date||'')} · ${Number(p.amount||0).toFixed(2)} €</div>
        <div class="small text-muted">${escapeHtml(p.method||'')} ${p.reference ? ('· '+escapeHtml(p.reference)) : ''}</div>
        <div class="small text-muted">${escapeHtml(p.note||'')}</div>
      </div>
      <button class="btn btn-sm btn-outline-danger" type="button" onclick="deletePayment(${p.id})">Löschen</button>
    </div>
  `).join('');
}

function workspaceRenderSuggestions(list, expenseId){
  if(!list || list.length===0) return "<div class='text-muted small'>Keine Vorschläge gefunden.</div>";
  return list.map(mv=>`
    <div class="d-flex justify-content-between align-items-center border rounded-4 p-2 mb-2" style="border-color: var(--border) !important; background: rgba(255,255,255,.02);">
      <div>
        <div class="fw-semibold">${escapeHtml(mv.date||'')} · ${Number(mv.amount||0).toFixed(2)} ${escapeHtml(mv.currency||'EUR')}</div>
        <div class="small text-muted">${escapeHtml(mv.description||'')}</div>
        <div class="small text-muted">${escapeHtml(mv.counterparty||'')} ${mv.reference ? ('· '+escapeHtml(mv.reference)) : ''}</div>
      </div>
      <button class="btn btn-sm btn-outline-primary" type="button" onclick="workspaceMatch(${mv.id}, ${expenseId})">Match</button>
    </div>
  `).join('');
}

async function workspaceMatch(bankMovementId, expenseId){
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('bank_movement_id', bankMovementId);
  fd.append('expense_id', expenseId);
  const res = await apiPost('/api/finance/reconcile/match_expense', fd);
  if(res.ok){ workspaceRefreshMetrics(); workspaceOpen(expenseId); }
  else alert('Fehler: ' + (res.error||''));
}

async function workspaceAddPayment(expenseId){
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('expense_id', expenseId);
  fd.append('date', document.getElementById('wkPayDate')?.value || '');
  fd.append('amount', document.getElementById('wkPayAmount')?.value || '');
  fd.append('method', 'Bank');
  const res = await apiPost('/api/expense/payment/add', fd);
  if(res.ok){ workspaceRefreshMetrics(); workspaceOpen(expenseId); }
  else alert('Fehler: ' + (res.error||''));
}

async function workspaceBook(expenseId, status){
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('expense_id', expenseId);
  fd.append('status', status);
  const res = await apiPost('/api/expense/book', fd);
  if(res.ok){ workspaceOpen(expenseId); }
  else alert('Fehler: ' + (res.error||''));
}

// Bind init when tab opened
document.getElementById('tab-work-btn')?.addEventListener('click', workspaceInit);

// init
addLineRow(); // start with one line for premium feel (user can delete)
loadExpenseCustomFieldDefs().catch(()=>{});
try { 
async function _loadMoreExpenses(){
  const btn = document.getElementById('btnLoadMoreExpenses');
  const body1 = document.getElementById('wkRowsBody');
  const body2 = document.getElementById('expenseListBody');
  if(!btn || (!body1 && !body2)) return;
  btn.disabled = true;

  const nextPage = Number(btn.dataset.nextPage || '2');
  const perPage = Number(btn.dataset.perPage || '50');
  const q = (btn.dataset.q || '').trim();

  const status = (btn.dataset.status || '').trim();
  const due = (btn.dataset.due || '').trim();
  const dueFrom = (btn.dataset.dueFrom || '').trim();
  const dueTo = (btn.dataset.dueTo || '').trim();
  const sort = (btn.dataset.sort || 'created_at').trim();
  const dir = (btn.dataset.dir || 'desc').trim();
  const cursor = (btn.dataset.cursor || '').trim();

  const params = new URLSearchParams();
  params.set('per_page', String(perPage));
  params.set('want_total', '0');
  if(q) params.set('q', q);
  if(status) params.set('status', status);
  if(due) params.set('due', due);
  if(dueFrom) params.set('due_from', dueFrom);
  if(dueTo) params.set('due_to', dueTo);
  if(sort) params.set('sort', sort);
  if(dir) params.set('dir', dir);

  if(cursor){
    params.set('cursor', cursor);
    params.set('page', String(nextPage));
  }else{
    params.set('page', String(nextPage));
  }

  const res = await apiGet('/api/expenses/list?' + params.toString());
  if(!res.ok){
    try{ toast(res.error || 'Fehler'); }catch(e){ alert(res.error || 'Fehler'); }
    btn.disabled = false;
    return;
  }
  if(body1 && res.wk_html) body1.insertAdjacentHTML('beforeend', res.wk_html);
  if(body2 && res.list_html) body2.insertAdjacentHTML('beforeend', res.list_html);

  // Update counters
  try{
    const loaded = (body2 ? body2.querySelectorAll('tr').length : (body1 ? body1.querySelectorAll('tr').length : 0));
    const loadedEl = document.getElementById('expenseLoadedCount');
    const totalEl = document.getElementById('expenseTotalCount');
    if(loadedEl) loadedEl.textContent = String(loaded);
    if(totalEl && typeof res.total !== 'undefined' && res.total !== null) totalEl.textContent = String(res.total);
    const pageEl = document.getElementById('expensesPage');
    if(pageEl) pageEl.textContent = String(nextPage);
  }catch(e){}

  if(res.has_more){
    btn.dataset.nextPage = String(nextPage + 1);
    if(res.next_cursor) btn.dataset.cursor = String(res.next_cursor);
    btn.disabled = false;
  }else{
    btn.remove();
  }
}

(function(){
  const btn = document.getElementById('btnLoadMoreExpenses');
  if(btn){
    btn.addEventListener('click', _loadMoreExpenses);
  }

  function applyServerFilters(){
    const params = new URLSearchParams(location.search);

    // per_page
    const perEl = document.getElementById('expensesPerPage');
    if(perEl && perEl.value) params.set('per_page', perEl.value);

    // q (server search)
    const q = (document.getElementById('tableFilter')?.value || '').trim();
    if(q) params.set('q', q); else params.delete('q');

    // status/due
    const st = (document.getElementById('expStatusFilter')?.value || '').trim();
    if(st) params.set('status', st); else params.delete('status');

    const due = (document.getElementById('expDueFilter')?.value || '').trim();
    if(due) params.set('due', due); else params.delete('due');

    // sort
    const sortSel = (document.getElementById('expSort')?.value || '').trim();
    if(sortSel && sortSel.includes(':')){
      const parts = sortSel.split(':');
      params.set('sort', parts[0]);
      params.set('dir', parts[1] || 'desc');
    }else{
      params.delete('sort'); params.delete('dir');
    }

    // due range
    const df = (document.getElementById('expDueFrom')?.value || '').trim();
    const dt = (document.getElementById('expDueTo')?.value || '').trim();
    if(df) params.set('due_from', df); else params.delete('due_from');
    if(dt) params.set('due_to', dt); else params.delete('due_to');

    params.set('page', '1');
    location.href = location.pathname + (params.toString() ? ('?' + params.toString()) : '') + '#list';
  }

  const per = document.getElementById('expensesPerPage');
  if(per) per.addEventListener('change', applyServerFilters);

  const stSel = document.getElementById('expStatusFilter');
  if(stSel) stSel.addEventListener('change', applyServerFilters);

  const dueSel = document.getElementById('expDueFilter');
  if(dueSel) dueSel.addEventListener('change', applyServerFilters);

  const sortSel = document.getElementById('expSort');
  if(sortSel) sortSel.addEventListener('change', applyServerFilters);

  document.getElementById('btnApplyExpenseAdv')?.addEventListener('click', applyServerFilters);
  document.getElementById('btnClearExpenseAdv')?.addEventListener('click', ()=>{
    try{
      const df = document.getElementById('expDueFrom'); if(df) df.value = '';
      const dt = document.getElementById('expDueTo'); if(dt) dt.value = '';
    }catch(e){}
    applyServerFilters();
  });
})();


tableFilterInit(); } catch(e) {}

// Hash routing
try {
  if(location.hash === '#workspace'){
    const btnW = document.getElementById('tab-work-btn');
    if(btnW) btnW.click();
  } else if(location.hash === '#list'){
    const btn = document.getElementById('tab-list-btn');
    if(btn) btn.click();
  }
} catch(e) {}

// Lazy load data when opening tabs
document.getElementById('tab-budgets-btn')?.addEventListener('click', loadBudgets);
document.getElementById('tab-rules-btn')?.addEventListener('click', loadRules);
document.getElementById('tab-rec-btn')?.addEventListener('click', loadRecurring);