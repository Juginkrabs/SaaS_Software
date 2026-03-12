  window.CSRF_TOKEN = window.CSRF_TOKEN || "";
  window.REV_BASIS = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.basis) || "soll");

  const CUSTOMER_MAP = (window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.customerMap) || {};
  const customerByName = (function(){
  const m = {};
  try{
    (CUSTOMER_MAP || []).forEach(c => {
      if(c && c.name){
        m[c.name] = {
          id: c.id || null,
          vat_id: c.vat_id || '',
          address: c.address || '',
          email: c.email || '',
          phone: c.phone || '',
          tax_mode: c.tax_mode || 'standard',
          buyer_reference: c.buyer_reference || '',
          buyer_endpoint_scheme: c.buyer_endpoint_scheme || 'EM',
          buyer_endpoint_id: c.buyer_endpoint_id || '',
          payment_terms_days: (c.payment_terms_days===null || c.payment_terms_days===undefined) ? null : Number(c.payment_terms_days),
          discount_percent: (c.discount_percent===null || c.discount_percent===undefined) ? null : Number(c.discount_percent),
          discount_days: (c.discount_days===null || c.discount_days===undefined) ? null : Number(c.discount_days),
          payment_method: c.payment_method || '',
          on_hold: !!c.on_hold
        };
      }
    });
  }catch(e){}
  return m;
})();

window.INV_DEFAULT_VAT_RATE = 19;
window.INV_SMALL_BIZ = false;

  async function apiGet(url){
    const resp = await fetch(url, { method: 'GET' });
    let data = {};
    try { data = await resp.json(); } catch(e) {}
    data.status = resp.status;
    data.ok = !!data.ok && resp.ok;
    if(!resp.ok && !data.error) data.error = 'HTTP ' + resp.status;
    return data;
  }

  function notify(msg, kind){
    kind = kind || 'success';
    const el = document.createElement('div');
    el.className = `alert alert-${kind} shadow-sm`;
    el.style.position = 'fixed';
    el.style.right = '18px';
    el.style.bottom = '18px';
    el.style.zIndex = 1080;
    el.style.maxWidth = '520px';
    el.textContent = msg;
    document.body.appendChild(el);
    setTimeout(()=>{ try{ el.remove(); }catch(e){} }, 2200);
  }

  // Company switch
  (function(){
    const btn = document.getElementById('btnCompanySwitch');
    if(!btn) return;
    btn.addEventListener('click', async ()=>{
      const sel = document.getElementById('companySwitch');
      const cid = Number(sel?.value || 0);
      if(!cid) return;
      const fd = new FormData();
      fd.append('csrf_token', window.CSRF_TOKEN);
      fd.append('company_id', String(cid));
      const res = await apiPost('/api/company/switch', fd);
      if(res.ok) location.reload();
      else notify('Fehler: ' + (res.error || ''), 'danger');
    });
  })();

  function setTodayIfEmpty(input){
    if(input && !input.value){
      const d = new Date();
      const mm = String(d.getMonth()+1).padStart(2,'0');
      const dd = String(d.getDate()).padStart(2,'0');
      input.value = `${d.getFullYear()}-${mm}-${dd}`;
    }
  }

  // Schnellumsatz/Kasse
  (function(){
    const form = document.getElementById('cashRevenueForm');
    const dateInput = document.getElementById('cashDate');
    const btnToday = document.getElementById('btnCashToday');
    const btnMTD = document.getElementById('btnCashMTD');

    if(dateInput) setTodayIfEmpty(dateInput);

    if(btnToday && dateInput){
      btnToday.addEventListener('click', ()=>{
        const d = new Date();
        const mm = String(d.getMonth()+1).padStart(2,'0');
        const dd = String(d.getDate()).padStart(2,'0');
        dateInput.value = `${d.getFullYear()}-${mm}-${dd}`;
        dateInput.focus();
      });
    }

    if(btnMTD){
      btnMTD.addEventListener('click', ()=>{
        const f = document.getElementById('revFilterForm');
        if(!f) return;
        const startEl = f.querySelector('input[name="start"]');
        const endEl = f.querySelector('input[name="end"]');
        const d = new Date();
        const mm = String(d.getMonth()+1).padStart(2,'0');
        const dd = String(d.getDate()).padStart(2,'0');
        const start = `${d.getFullYear()}-${mm}-01`;
        const end = `${d.getFullYear()}-${mm}-${dd}`;
        if(startEl) startEl.value = start;
        if(endEl) endEl.value = end;
        f.submit();
      });
    }

    if(form){
      form.addEventListener('submit', async (e)=>{
        e.preventDefault();
        const fd = new FormData(form);
        fd.append('csrf_token', window.CSRF_TOKEN);
        const res = await apiPost('/api/finance/umsatz/cash_entry/create', fd);
        if(res.ok){
          notify('Schnell‑Umsatz gespeichert.', 'success');
          setTimeout(()=>location.reload(), 250);
        } else {
          notify('Fehler: ' + (res.error || 'unbekannt'), 'danger');
        }
      });
    }

    // Delete buttons
    document.querySelectorAll('[data-cash-del]').forEach(btn => {
      btn.addEventListener('click', async ()=>{
        const id = btn.getAttribute('data-cash-del');
        if(!id) return;
        const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask('Eintrag wirklich löschen?', { kind: 'danger', okText: 'Löschen' }) : Promise.resolve(confirm('Eintrag wirklich löschen?')));
        if(!ok) return;
        const fd = new FormData();
        fd.append('csrf_token', window.CSRF_TOKEN);
        fd.append('id', String(id));
        const res = await apiPost('/api/finance/umsatz/cash_entry/delete', fd);
        if(res.ok){
          notify('Eintrag gelöscht.', 'success');
          setTimeout(()=>location.reload(), 250);
        } else {
          notify('Fehler: ' + (res.error || 'unbekannt'), 'danger');
        }
      });
    });
  })();


  // Customer autofill (VAT + contact snapshot)
(function(){
  const name = document.getElementById('customerName');
  const vat = document.getElementById('customerVat');
  const addr = document.getElementById('customerAddress');
  const email = document.getElementById('customerEmail');
  const phone = document.getElementById('customerPhone');
  if(!name) return;

  // Don't overwrite manual user choices once changed
  const __tm = document.getElementById('invTaxMode');
  if(__tm){ __tm.addEventListener('change', ()=>{ try{ __tm.dataset.userTouched='1'; }catch(e){} }); }

  function fill(){
    const c = (customerByName || {})[name.value] || null;
    if(!c) return;
    if(vat && c.vat_id && !vat.value) vat.value = c.vat_id;
    if(addr && c.address && !addr.value) addr.value = c.address;
    if(email && c.email && !email.value) email.value = c.email;
    if(phone && c.phone && !phone.value) phone.value = c.phone;

    // Tax/E‑Rechnung presets
    const buyerRef = document.querySelector('input[name="buyer_reference"]');
    const easSel = document.querySelector('select[name="buyer_endpoint_scheme"]');
    const easId = document.querySelector('input[name="buyer_endpoint_id"]');
    if(buyerRef && c.buyer_reference && !buyerRef.value) buyerRef.value = c.buyer_reference;
    if(easSel && c.buyer_endpoint_scheme && (!easSel.value || easSel.value==='EM')) easSel.value = c.buyer_endpoint_scheme;
    if(easId && c.buyer_endpoint_id && !easId.value) easId.value = c.buyer_endpoint_id;

    const tm = document.getElementById('invTaxMode');
    if(tm && !tm.dataset.userTouched){
      const m = String(c.tax_mode || 'standard');
      if(m && tm.value==='standard' && m !== 'standard'){
        tm.value = m;
        try{ tm.dispatchEvent(new Event('change')); }catch(e){}
      }
    }

    // Payment terms → due date helper (only if empty)
    const invDateEl = document.getElementById('invoiceDate');
    const dueEl = document.querySelector('input[name="due_date"]');
    const terms = Number(c.payment_terms_days || 0);
    if(dueEl && !dueEl.value && terms && invDateEl && invDateEl.value){
      try{
        const d = new Date(invDateEl.value);
        d.setDate(d.getDate() + terms);
        dueEl.value = d.toISOString().slice(0,10);
      }catch(e){}
    }
  }

  name.addEventListener('input', fill);
  name.addEventListener('change', fill);
})();

  // Invoice items
  let invoiceItems = [];
  const itemsBox = document.getElementById('invoiceItems');
  const itemsJson = document.getElementById('invoiceItemsJson');
  const sumNet = document.getElementById('sumNet');
  const sumVat = document.getElementById('sumVat');
  const sumGross = document.getElementById('sumGross');

  // Catalog / price lists (Punkt 1)
  const invPriceList = document.getElementById('invPriceList');
  const invPlHint = document.getElementById('invPlHint');
  const invPlBadge = document.getElementById('invPlBadge');
  let invPriceListTouched = false;
  let catalogBoot = { categories: [], price_lists: [] };
  let catLastSuggestions = new Map(); // key: display -> item
  const invDl = document.getElementById('invCatalogDl');

  const catModalEl = document.getElementById('catalogPickerModal');
  const catModal = catModalEl ? new bootstrap.Modal(catModalEl) : null;
  const catSearch = document.getElementById('catPickSearch');
  const catKind = document.getElementById('catPickKind');
  const catQty = document.getElementById('catPickQty');
  const catTblBody = document.querySelector('#catPickTbl tbody');
  const catHint = document.getElementById('catPickHint');
  const catAddSelBtn = document.getElementById('catPickAddSel');
  const catClearSelBtn = document.getElementById('catPickClearSel');
  let catTargetIdx = null;
  let catResultMap = new Map();
  let catLastArr = [];
  let catSelected = new Map(); // id -> qty

  function invCurrentPriceListId(){
    const v = (invPriceList?.value || '').trim();
    return v ? v : '';
  }

  function updateInvPlBadge(){
    if(!invPlBadge) return;
    const plId = (invPriceList?.value || '').trim();
    if(!plId){
      invPlBadge.innerHTML = '<i class="bi bi-lightning-charge me-1"></i>Preisliste: Standard (Katalog)';
      return;
    }
    const txt = invPriceList?.options[invPriceList.selectedIndex]?.textContent || 'Preisliste';
    invPlBadge.innerHTML = '<i class="bi bi-lightning-charge me-1"></i>Preisliste: ' + escapeHtml(txt);
  }

  async function loadCatalogBootstrap(){
    try{
      const res = await apiGet('/api/catalog/bootstrap');
      if(res.ok){
        catalogBoot = res;
        // fill preisliste select
        if(invPriceList){
          const current = invPriceList.value || '';
          const opts = ['<option value="">Standard (Katalog)</option>']
            .concat((res.price_lists||[]).map(pl=>`<option value="${pl.id}">${escapeHtml(pl.name)}${pl.active?'' :' (inaktiv)'}</option>`));
          invPriceList.innerHTML = opts.join('');
          invPriceList.value = current || '';
          updateInvPlBadge();
        }
      }
    }catch(e){}
  }

  async function resolveCustomerPriceList(customerName){
    if(!customerName) return null;
    try{
      const fd = new FormData();
      fd.append('csrf_token', window.CSRF_TOKEN || '');
      fd.append('customer_name', customerName);
      const res = await apiPost('/api/catalog/customer-price-list/resolve', fd);
      if(res && res.ok && res.price_list_id){
        return String(res.price_list_id);
      }
    }catch(e){}
    return null;
  }

  function zeroVatMode(){
    const mode = String(invTaxMode?.value || 'standard');
    return (mode==='small_business' || mode==='reverse_charge' || mode==='eu_b2b' || mode==='export');
  }

  function applyCatalogToRow(idx, it, qtyOverride){
    if(!it || idx===null || idx===undefined) return;
    const qty = (qtyOverride===null || qtyOverride===undefined) ? (Number(invoiceItems[idx]?.qty||1) || 1) : Number(qtyOverride||1);
    invoiceItems[idx] = {
      ...(invoiceItems[idx] || {}),
      catalog_item_id: it.id,
      sku: it.sku || '',
      unit: it.unit || '',
      item_type: it.kind || it.type || '',
      description: it.name || invoiceItems[idx]?.description || 'Leistung',
      category: it.category || invoiceItems[idx]?.category || '',
      qty: qty,
      unit_price_net: Number(it.price_net || 0),
      vat_rate: zeroVatMode() ? 0 : Number(it.vat_rate || 0),
    };
    renderInvoiceItems();
  }

  async function catalogSearch(q){
    const url = new URL(location.origin + '/api/catalog/items/search');
    url.searchParams.set('q', q);
    const pl = invCurrentPriceListId();
    if(pl) url.searchParams.set('price_list_id', pl);
    const k = (catKind?.value || '').trim();
    if(k) url.searchParams.set('kind', k);
    const res = await apiGet(url.toString().replace(location.origin,''));
    return res.ok ? (res.items||[]) : [];
  }

  function toDlValue(it){
    const key = (it.sku && it.sku.trim()) ? it.sku.trim() : ('#' + it.id);
    return key + ' | ' + (it.name || '');
  }

  async function updateDatalist(q){
    if(!invDl) return;
    if(!q || q.length < 2){
      invDl.innerHTML = '';
      catLastSuggestions = new Map();
      return;
    }
    const arr = await catalogSearch(q);
    catResultMap = new Map((arr||[]).map(it=>[Number(it.id), it]));
    catLastSuggestions = new Map();
    invDl.innerHTML = arr.map(it=>{
      const val = toDlValue(it);
      catLastSuggestions.set(val, it);
      return `<option value="${escapeHtml(val)}"></option>`;
    }).join('');
  }

  function tryApplyFromDlValue(val, idx){
    if(!val) return false;
    const it = catLastSuggestions.get(val);
    if(!it) return false;
    // normalize: set input visible to name only
    invoiceItems[idx].description = it.name || invoiceItems[idx].description;
    applyCatalogToRow(idx, it, invoiceItems[idx].qty || 1);
    return true;
  }

  async function openCatalogModal(targetIdx){
    catTargetIdx = (targetIdx===null || targetIdx===undefined) ? null : Number(targetIdx);
    catSelected = new Map();
    if(catQty) catQty.value = '1';
    if(catSearch) catSearch.value = '';
    if(catKind) catKind.value = '';
    if(catTblBody) catTblBody.innerHTML = '<tr><td colspan="8" class="text-muted small">Tippe zum Suchen…</td></tr>';
    if(catHint) catHint.textContent = 'Tipp: Die Preise berücksichtigen die ausgewählte Preisliste.';
    updateCatSelectionUi();
    catModal?.show();
    setTimeout(()=>catSearch?.focus(), 200);
  }

  let catTimer = null;

  function updateCatSelectionUi(){
    const n = catSelected ? catSelected.size : 0;
    if(catAddSelBtn) catAddSelBtn.disabled = (n===0);
    if(catClearSelBtn) catClearSelBtn.disabled = (n===0);
    if(catHint){
      const base = 'Tipp: Die Preise berücksichtigen die ausgewählte Preisliste.';
      catHint.textContent = n ? (`${n} ausgewählt · ` + base) : base;
    }
  }

  async function renderCatResults(){
    const q = (catSearch?.value || '').trim();
    if(!q || q.length < 1){
      if(catTblBody) catTblBody.innerHTML = '<tr><td colspan="8" class="text-muted small">Tippe zum Suchen…</td></tr>';
      updateCatSelectionUi();
      return;
    }
    const arr = await catalogSearch(q);
    catResultMap = new Map((arr||[]).map(it=>[Number(it.id), it]));
    if(!arr.length){
      if(catTblBody) catTblBody.innerHTML = '<tr><td colspan="8" class="text-muted small">Keine Treffer.</td></tr>';
      updateCatSelectionUi();
      return;
    }
    if(catTblBody){
      catLastArr = arr;
      catTblBody.innerHTML = arr.map(it=>{
        const selQty = catSelected.get(Number(it.id));
        const qv = (selQty===null || selQty===undefined) ? (Number(catQty?.value||1)||1) : Number(selQty||1);
        const checked = (selQty!==null && selQty!==undefined) ? 'checked' : '';
        return `
        <tr>
          <td>
            <div class="form-check">
              <input class="form-check-input cat-sel" type="checkbox" data-id="${it.id}" ${checked}>
            </div>
          </td>
          <td>
            <div class="fw-semibold">${escapeHtml(it.name||'')}</div>
            <div class="text-muted small">${escapeHtml(it.sku||'')} · ${escapeHtml(it.kind||'')}</div>
          </td>
          <td class="small">${escapeHtml(it.category||'')}</td>
          <td class="small">${Number(it.price_net||0).toFixed(2)}</td>
          <td class="small">${Number(it.vat_rate||0)}%</td>
          <td class="small">${escapeHtml(it.unit||'')}</td>
          <td style="max-width:140px;">
            <input class="form-control form-control-sm cat-qty" type="number" step="0.01" min="0" data-id="${it.id}" value="${qv}">
          </td>
          <td class="text-end"><button class="btn btn-sm btn-outline-info" type="button" data-cat-add="${it.id}"><i class="bi bi-plus-lg"></i></button></td>
        </tr>
        `;
      }).join('');
    }
    updateCatSelectionUi();
  }

  // Preisliste touched flag
  invPriceList?.addEventListener('change', ()=>{
    invPriceListTouched = true;
    updateInvPlBadge();
    if(invPlHint){
      invPlHint.textContent = invPriceList.value ? ('Preisliste: ' + (invPriceList.options[invPriceList.selectedIndex]?.textContent || '')) : 'Standard (Katalog)';
    }
  });

  document.getElementById('btnCatalogAdd')?.addEventListener('click', ()=>openCatalogModal(null));
  // Modal search debounce
  catSearch?.addEventListener('input', ()=>{
    clearTimeout(catTimer);
    catTimer = setTimeout(renderCatResults, 220);
  });
  catKind?.addEventListener('change', renderCatResults);

  // Multi-select handling
  catTblBody?.addEventListener('change', (e)=>{
    const cb = e.target.closest('input.cat-sel');
    if(!cb) return;
    const id = Number(cb.getAttribute('data-id')||0);
    if(!id) return;
    if(cb.checked){
      const qi = catTblBody.querySelector(`input.cat-qty[data-id="${id}"]`);
      const qv = Number(qi?.value || catQty?.value || 1) || 1;
      catSelected.set(id, qv);
    } else {
      catSelected.delete(id);
    }
    updateCatSelectionUi();
  });

  catTblBody?.addEventListener('input', (e)=>{
    const qi = e.target.closest('input.cat-qty');
    if(!qi) return;
    const id = Number(qi.getAttribute('data-id')||0);
    if(!id) return;
    if(catSelected.has(id)){
      catSelected.set(id, Number(qi.value||1)||1);
      updateCatSelectionUi();
    }
  });

  catClearSelBtn?.addEventListener('click', ()=>{
    catSelected = new Map();
    // rerender quickly to uncheck
    renderCatResults();
  });

  catAddSelBtn?.addEventListener('click', ()=>{
    if(!catSelected || !catSelected.size) return;
    // Keep the current search order
    const ordered = (catLastArr||[]).filter(it => catSelected.has(Number(it.id)));
    if(!ordered.length){
      updateCatSelectionUi();
      return;
    }
    const addOne = (it0, qty)=>{
      const it = { ...it0, price_net: Number(it0.price_net||0), vat_rate: Number(it0.vat_rate||0) };
      invoiceItems.push({
        description: it.name || 'Leistung',
        category: it.category || '',
        qty: qty,
        unit_price_net: Number(it.price_net || 0),
        vat_rate: zeroVatMode() ? 0 : Number(it.vat_rate || 0),
        item_type: it.kind || '',
        catalog_item_id: it.id,
        sku: it.sku || '',
        unit: it.unit || ''
      });
    };

    if(catTargetIdx===null || catTargetIdx===undefined){
      ordered.forEach(it0 => addOne(it0, Number(catSelected.get(Number(it0.id))||1)||1));
      renderInvoiceItems();
    } else {
      // First selection updates target row; remaining appended.
      const first = ordered[0];
      applyCatalogToRow(catTargetIdx, first, Number(catSelected.get(Number(first.id))||1)||1);
      ordered.slice(1).forEach(it0 => addOne(it0, Number(catSelected.get(Number(it0.id))||1)||1));
      renderInvoiceItems();
    }
    catModal?.hide();
  });

  catTblBody?.addEventListener('click', async (e)=>{
    const btn = e.target.closest('button[data-cat-add]');
    if(!btn) return;
    const id = Number(btn.getAttribute('data-cat-add')||0);
    if(!id) return;

    const it0 = catResultMap.get(Number(id));
    const qty = Number(catQty?.value || 1) || 1;
    if(!it0){
      alert('Item nicht gefunden.');
      return;
    }

    // Use effective price/vat from search response
    const it = { ...it0, price_net: Number(it0.price_net||0), vat_rate: Number(it0.vat_rate||0) };

    if(catTargetIdx===null || catTargetIdx===undefined){
      invoiceItems.push({
        description: it.name || 'Leistung',
        category: it.category || '',
        qty: qty,
        unit_price_net: Number(it.price_net || 0),
        vat_rate: zeroVatMode() ? 0 : Number(it.vat_rate || 0),
        item_type: it.kind || '',
        catalog_item_id: it.id,
        sku: it.sku || '',
        unit: it.unit || ''
      });
      renderInvoiceItems();
    } else {
      applyCatalogToRow(catTargetIdx, it, qty);
    }
    catModal?.hide();
  });

  // Auto-resolve customer → price list (only if user did not override manually)
  const custNameEl = document.getElementById('customerName');
  let invCustPlTimer = null;

  async function applyResolvedPriceList(customerName){
    const name = String(customerName||'').trim();
    if(!name) return;
    if(invPriceListTouched) return;
    const pl = await resolveCustomerPriceList(name);
    if(invPriceList){
      invPriceList.value = pl ? pl : '';
      updateInvPlBadge();
      if(invPlHint){
        invPlHint.textContent = invPriceList.value ? ('Preisliste: ' + (invPriceList.options[invPriceList.selectedIndex]?.textContent || '')) : 'Standard (Katalog)';
      }
    }
  }

  custNameEl?.addEventListener('change', async (e)=>{ await applyResolvedPriceList(e.target.value); });
  custNameEl?.addEventListener('input', (e)=>{
    clearTimeout(invCustPlTimer);
    invCustPlTimer = setTimeout(()=>applyResolvedPriceList(e.target.value), 320);
  });

  // initial auto-resolve (if prefilled)
  try{
    if(custNameEl?.value) applyResolvedPriceList(custNameEl.value);
  }catch(e){}

  // Tax mode (DE) helpers
  const invTaxMode = document.getElementById('invTaxMode');
  const invSmallAmt = document.getElementById('invSmallAmt');
  const invTaxHint = document.getElementById('invTaxHint');

  function applyTaxModeToItems(){
    const mode = String(invTaxMode?.value || 'standard');
    const zeroVat = (mode==='small_business' || mode==='reverse_charge' || mode==='eu_b2b' || mode==='export');
    if(zeroVat){
      invoiceItems = invoiceItems.map(it => ({...it, vat_rate: 0}));
    }
    renderInvoiceItems();
  }

  function updateTaxModeUI(){
    const mode = String(invTaxMode?.value || 'standard');
    const zeroVat = (mode==='small_business' || mode==='reverse_charge' || mode==='eu_b2b' || mode==='export');
    if(invTaxHint){
      const map = {
        'standard': 'Standard-Umsatzsteuer nach USt-Satz (19%/7%).',
        'small_business': 'Kleinunternehmer: Es wird keine Umsatzsteuer ausgewiesen. Hinweistext kommt aus dem Firmenprofil.',
        'reverse_charge': 'Reverse Charge: Umsatzsteuer wird nicht ausgewiesen; Steuerschuldnerschaft liegt beim Leistungsempfänger.',
        'eu_b2b': 'EU B2B/innergemeinschaftlich: i.d.R. ohne Umsatzsteuer (USt-IdNr. des Kunden erforderlich).',
        'export': 'Ausfuhr/Drittland: i.d.R. steuerfrei (USt wird nicht ausgewiesen).'
      };
      invTaxHint.textContent = map[mode] || '';
    }
    // Disable VAT dropdowns for zeroVAT modes
    const selects = itemsBox?.querySelectorAll('select[data-k="vat_rate"]') || [];
    selects.forEach(s=>{ s.disabled = !!zeroVat; });
  }

  function computeSums(){
    let net=0, vat=0, gross=0;
    invoiceItems.forEach(it=>{
      const qty = Number(it.qty || 0);
      const unit = Number(it.unit_price_net || 0);
      const vr = Number(it.vat_rate || 0);
      const n = qty * unit;
      const v = n * (vr/100);
      net += n; vat += v; gross += (n+v);
    });
    if(sumNet) sumNet.textContent = net.toFixed(2);
    if(sumVat) sumVat.textContent = vat.toFixed(2);
    if(sumGross) sumGross.textContent = gross.toFixed(2);

    // Auto-suggest Kleinbetragsrechnung (<250€)
    try{
      if(invSmallAmt && !invSmallAmt.checked && gross > 0 && gross < 250) invSmallAmt.checked = true;
    } catch(_e) {}
  }

  function renderInvoiceItems(){
    if(!itemsBox) return;
    itemsJson.value = JSON.stringify(invoiceItems);
    itemsBox.innerHTML = invoiceItems.map((it, idx)=>{
      return `
        <div class="row g-2 align-items-end mb-2">
          <div class="col-4"><div class="input-group input-group-sm"><button class="btn btn-outline-info" type="button" data-pick="${idx}" title="Aus Katalog"><i class="bi bi-box-seam"></i></button><input class="form-control form-control-sm" list="invCatalogDl" data-k="description" data-idx="${idx}" value="${escapeHtml(it.description||'')}" placeholder="Beschreibung" /></div></div>
          <div class="col-2"><input class="form-control form-control-sm" data-k="category" data-idx="${idx}" value="${escapeHtml(it.category||'')}" placeholder="Kategorie" /></div>
          <div class="col-2"><input class="form-control form-control-sm" data-k="qty" data-idx="${idx}" type="number" step="0.01" value="${Number(it.qty||0)}" /></div>
          <div class="col-2"><input class="form-control form-control-sm" data-k="unit_price_net" data-idx="${idx}" type="number" step="0.01" value="${Number(it.unit_price_net||0)}" placeholder="Netto" /></div>
          <div class="col-1">
            <select class="form-select form-select-sm" data-k="vat_rate" data-idx="${idx}" title="USt">
              <option value="19" ${Number(it.vat_rate)==19?'selected':''}>19%</option>
              <option value="7" ${Number(it.vat_rate)==7?'selected':''}>7%</option>
              <option value="0" ${Number(it.vat_rate)==0?'selected':''}>0%</option>
            </select>
          </div>
          <div class="col-1 d-grid"><button class="btn btn-sm btn-outline-danger" type="button" data-del="${idx}"><i class="bi bi-x"></i></button></div>
        </div>`;
    }).join('');

    itemsBox.querySelectorAll('[data-idx]').forEach(inp=>{
      inp.addEventListener('input', ()=>{
        const i = Number(inp.getAttribute('data-idx'));
        const k = inp.getAttribute('data-k');
        if(k==='qty' || k==='unit_price_net' || k==='vat_rate') invoiceItems[i][k] = Number(inp.value || 0);
        else invoiceItems[i][k] = inp.value;
        itemsJson.value = JSON.stringify(invoiceItems);
        computeSums();
      });
      if(inp.tagName && inp.tagName.toLowerCase()==='select'){
        inp.addEventListener('change', ()=>{
          const i = Number(inp.getAttribute('data-idx'));
          const k = inp.getAttribute('data-k');
          invoiceItems[i][k] = Number(inp.value || 0);
          itemsJson.value = JSON.stringify(invoiceItems);
          computeSums();
        });
      }
    });
    itemsBox.querySelectorAll('button[data-del]').forEach(btn=>{
      btn.addEventListener('click', ()=>{
        const i = Number(btn.getAttribute('data-del'));
        invoiceItems.splice(i, 1);
        if(invoiceItems.length===0) invoiceItems=[{description:'Leistung', qty:1, unit_price_net:0, vat_rate:19}];
        renderInvoiceItems();
        computeSums();
      });
    });
    // Catalog per-row picker + inline suggestions
    itemsBox.querySelectorAll('button[data-pick]').forEach(btn=>{
      btn.addEventListener('click', ()=>{
        const i = Number(btn.getAttribute('data-pick'));
        openCatalogModal(i);
      });
    });

    itemsBox.querySelectorAll('input[data-k="description"]').forEach(inp=>{
      inp.addEventListener('input', ()=>{
        const i = Number(inp.getAttribute('data-idx'));
        clearTimeout(inp._catTimer);
        const v = String(inp.value||'').trim();
        inp._catTimer = setTimeout(()=>{ updateDatalist(v); }, 220);
      });
      inp.addEventListener('change', ()=>{
        const i = Number(inp.getAttribute('data-idx'));
        tryApplyFromDlValue(String(inp.value||'').trim(), i);
      });
      inp.addEventListener('blur', ()=>{
        const i = Number(inp.getAttribute('data-idx'));
        tryApplyFromDlValue(String(inp.value||'').trim(), i);
      });
    });
    computeSums();
    updateTaxModeUI();
  }

  document.getElementById('btnAddItem')?.addEventListener('click', ()=>{
    invoiceItems.push({description:'Leistung', category:'', qty:1, unit_price_net:0, vat_rate:(window.INV_DEFAULT_VAT_RATE||19)});
    renderInvoiceItems();
  });

  // Init invoice form
  (function(){
    invoiceItems = [{description:'Leistung', category:'', qty:1, unit_price_net:0, vat_rate:(window.INV_DEFAULT_VAT_RATE||19)}];
    renderInvoiceItems();
    setTodayIfEmpty(document.getElementById('invoiceDate'));

    // Catalog bootstrap
    loadCatalogBootstrap().then(()=>{ try{ invPlHint && (invPlHint.textContent = invPriceList?.value ? ('Preisliste: ' + (invPriceList.options[invPriceList.selectedIndex]?.textContent || '')) : 'Standard (Katalog)'); updateInvPlBadge(); }catch(e){} });

    invTaxMode?.addEventListener('change', ()=>{
      applyTaxModeToItems();
    });
  })();

  // Submit invoice
  document.getElementById('invoiceForm')?.addEventListener('submit', async (e)=>{
    e.preventDefault();
    const form = e.target;
    const fd = new FormData(form);
    fd.set('items_json', JSON.stringify(invoiceItems));
    const res = await apiPost('/api/finance/invoices/create', fd);
    const hint = document.getElementById('invoiceCreateHint');
    if(res.ok){
      if(hint) hint.textContent = 'Gespeichert ✓ ' + (res.invoice_no || '');
      form.reset();
      invoiceItems = [{description:'Leistung', category:'', qty:1, unit_price_net:0, vat_rate:(window.INV_DEFAULT_VAT_RATE||19)}];
      renderInvoiceItems();
      setTodayIfEmpty(document.getElementById('invoiceDate'));
      notify((res.status==='draft' ? 'Entwurf gespeichert: ' : 'Rechnung gespeichert: ') + (res.invoice_no || ''), 'success');
      loadInvoices(true);
      try{ await loadARSnapshot(); }catch(e){}
    } else {
      if(hint) hint.textContent = 'Fehler: ' + (res.error || '');
      notify('Fehler: ' + (res.error || ''), 'danger');
    }
  });

  // Invoices table
  
function statusBadge(s, isFinal){
  const map = {draft:'info', open:'secondary', partial:'warning', paid:'success', cancelled:'dark'};
  const cls = map[s] || 'secondary';
  const lock = isFinal ? ' <i class="bi bi-lock-fill"></i>' : '';
  return `<span class="badge text-bg-${cls}">${escapeHtml(s || 'open')}${lock}</span>`;
}

  function fmtDate(s){
    return (s || '').toString();
  }

  let INV_PAGE = 1;
let INV_PER_PAGE = 50;
let INV_CURSOR = ''; // optional keyset cursor for ultra-large lists (created_at desc)

// Keep invoice list filters shareable without full reload (URL: inv_status/inv_tax_mode/inv_sort/inv_per_page)
function _readInvoiceFilterParams(){
  const p = new URLSearchParams(location.search || "");
  return {
    status: (p.get('inv_status') || '').trim(),
    taxMode: (p.get('inv_tax_mode') || '').trim(),
    sort: (p.get('inv_sort') || '').trim(),     // "created_at:desc" etc
    perPage: (p.get('inv_per_page') || '').trim()
  };
}

function _writeInvoiceFilterParams(next){
  const p = new URLSearchParams(location.search || "");
  const setOrDel = (k, v)=>{
    v = (v || '').toString().trim();
    if(v) p.set(k, v); else p.delete(k);
  };
  setOrDel('inv_status', next.status);
  setOrDel('inv_tax_mode', next.taxMode);
  setOrDel('inv_sort', next.sort);
  setOrDel('inv_per_page', next.perPage);
  // keep start/end (Umsatz filter) intact, as they are in the same URLSearchParams
  try{
    const u = location.pathname + (p.toString() ? ('?' + p.toString()) : '') + '#sec-invoices';
    history.replaceState({}, '', u);
  }catch(e){}
}

function _syncInvoiceFilterUIFromUrl(){
  const f = _readInvoiceFilterParams();
  const st = document.getElementById('invStatusFilter');
  const tm = document.getElementById('invTaxModeFilter');
  const so = document.getElementById('invSort');
  const pp = document.getElementById('invPerPage');

  if(st && f.status) st.value = f.status;
  if(tm && f.taxMode) tm.value = f.taxMode;
  if(so && f.sort) so.value = f.sort;
  if(pp && f.perPage) pp.value = f.perPage;

  // Apply to runtime state
  try{ INV_PER_PAGE = Number(pp?.value || 50); }catch(e){ INV_PER_PAGE = 50; }
}

function _invoiceParamsForCurrentPage(append){
  const p = new URLSearchParams(location.search || "");
  const out = new URLSearchParams();

  out.set('per_page', String(INV_PER_PAGE));

  // When appending, use keyset cursor if available (faster than OFFSET on huge lists).
  if(append && INV_CURSOR){
    out.set('cursor', String(INV_CURSOR));
    out.set('page', String(INV_PAGE)); // UI hint only
    out.set('want_total', '0');
  }else{
    out.set('page', String(INV_PAGE));
    out.set('want_total', append ? '0' : '1');
  }

  // Keep Umsatz filter range in the invoice list as well
  const start = p.get('start'); const end = p.get('end');
  if(start) out.set('start', start);
  if(end) out.set('end', end);

  // Optional: allow server search via q param if user adds it manually
  const q = p.get('q');
  if(q) out.set('q', q);

  // Filters from UI
  const st = (document.getElementById('invStatusFilter')?.value || '').trim();
  if(st) out.set('status', st);

  const tm = (document.getElementById('invTaxModeFilter')?.value || '').trim();
  if(tm) out.set('tax_mode', tm);

  const s = (document.getElementById('invSort')?.value || '').trim();
  if(s && s.includes(':')){
    const parts = s.split(':');
    out.set('sort', parts[0]);
    out.set('dir', parts[1] || 'desc');
  }

  return out.toString();
}

function _updateInvoicePagerMeta(total, hasMore){
  try{
    const body = document.getElementById('invoiceTable');
    const meta = document.getElementById('invoicePagerMeta');
    const moreBtn = document.getElementById('btnInvoiceMore');
    const prevBtn = document.getElementById('btnInvoicePrev');
    const loaded = body ? body.querySelectorAll('tr').length : 0;
    if(meta) meta.textContent = `Seite ${INV_PAGE} · Geladen ${loaded} / ${Number(total||0)}`;

    if(prevBtn){
      prevBtn.classList.toggle('d-none', INV_PAGE <= 1);
      prevBtn.onclick = ()=>{ INV_PAGE = Math.max(1, INV_PAGE - 1); INV_CURSOR = ''; loadInvoices(true, false); };
    }
    if(moreBtn){
      moreBtn.classList.toggle('d-none', !hasMore);
      moreBtn.onclick = ()=>{ INV_PAGE = INV_PAGE + 1; loadInvoices(true, true); };
    }
  }catch(e){}
}

async function loadInvoices(silent, append){
    const body = document.getElementById('invoiceTable');
    if(!body) return;
    // Fresh loads (not append) reset cursor to keep pagination consistent.
    if(!append) INV_CURSOR = '';
    if(!silent && !append) body.innerHTML = '<tr><td colspan="9" class="text-muted">Lade…</td></tr>';

    // If we're not appending, load exactly the current page (default page 1).
    const res = await apiGet('/api/finance/invoices/list?' + _invoiceParamsForCurrentPage(!!append));
    if(!res.ok){
      body.innerHTML = `<tr><td colspan="9" class="text-muted">${escapeHtml(res.error || 'Keine Daten')}</td></tr>`;
      _updateInvoicePagerMeta(0, false);
      return;
    }
    const inv = res.invoices || [];
    const today = new Date();
    const html = inv.map(i=>{
      const gross = Number(i.gross_total||0);
      const paid = Number(i.paid_sum||0);
      const open = Math.max(0, gross - paid);
      const due = i.due_date || '';
      let dueBadge = due ? `<span class="small">${escapeHtml(due)}</span>` : '<span class="text-muted small">—</span>';
      try{
        if(due){
          const d = new Date(due);
          if(open > 0.01 && d.toString() !== 'Invalid Date' && d < today){
            dueBadge = `<span class="badge text-bg-danger">${escapeHtml(due)}</span>`;
          }
        }
      }catch(e){}

      const payBtn = (i.status !== 'cancelled') ? `<button class="btn btn-sm btn-outline-primary" type="button" onclick="openPayModal(${i.id})"><i class="bi bi-credit-card me-1"></i>Zahlung</button>` : '';
      const pdfBtn = (i.pdf_version_id) ? `<a class="btn btn-sm btn-outline-secondary" href="/docs/version/${i.pdf_version_id}/download" target="_blank"><i class="bi bi-filetype-pdf me-1"></i>PDF</a>` : '';

      const statusChip = `<span class="badge text-bg-${escapeHtml(i.status_tone||'secondary')}">${escapeHtml(i.status_label||i.status||'')}</span>`;

      return `
        <tr>
          <td class="text-muted">#${escapeHtml(i.invoice_no||i.id)}</td>
          <td class="small">${escapeHtml(i.invoice_date||'')}</td>
          <td>
            <div class="fw-semibold">${escapeHtml(i.customer_name||'—')}</div>
            <div class="small text-muted">${escapeHtml(i.buyer_reference||'')}</div>
          </td>
          <td class="text-end">${moneyFmt(gross, 'EUR')}</td>
          <td class="text-end">${moneyFmt(paid, 'EUR')}</td>
          <td class="text-end">${moneyFmt(open, 'EUR')}</td>
          <td>${dueBadge}</td>
          <td>${statusChip}</td>
          <td class="text-end">
            <div class="btn-group btn-group-sm">
              <button class="btn btn-neo-outline" type="button" onclick="openInvoice(${i.id})"><i class="bi bi-box-arrow-up-right"></i></button>
              ${payBtn}
              ${pdfBtn}
            </div>
          </td>
        </tr>
      `;
    }).join('');

    if(!append){
      body.innerHTML = html || '<tr><td colspan="9" class="text-muted">Keine Rechnungen.</td></tr>';
    }else{
      if(html) body.insertAdjacentHTML('beforeend', html);
    }

    // Keep internal page in sync with server (defensive)
    try{ if(res.page) INV_PAGE = Number(res.page); }catch(e){}
    try{ INV_CURSOR = (res.has_more && res.next_cursor) ? String(res.next_cursor) : ''; }catch(e){}
    _updateInvoicePagerMeta(res.total, !!res.has_more);
    tableFilterInit();
  }


  // Payment modal
  window.openPayModal = function(invoiceId, invoiceNo, suggestedOpen, bankMovementId=null, fixedAmount=null, fixedDate=null, fixedNote=null){
    document.getElementById('payInvoiceId').value = String(invoiceId);
    document.getElementById('payBankMovementId').value = bankMovementId ? String(bankMovementId) : '';
    document.getElementById('payInvoiceLabel').textContent = 'Rechnung ' + (invoiceNo || '');

    const amt = (fixedAmount !== null && fixedAmount !== undefined) ? Number(fixedAmount||0) : Number(suggestedOpen||0);
    document.getElementById('payAmount').value = String(amt.toFixed(2));

    const dateEl = document.getElementById('payDate');
    if(dateEl){
      if(fixedDate){ dateEl.value = String(fixedDate).slice(0,10); }
      else { setTodayIfEmpty(dateEl); }
    }

    const noteEl = document.getElementById('payNote');
    if(noteEl){ noteEl.value = fixedNote ? String(fixedNote).slice(0, 250) : ''; }

    const hint = document.getElementById('payHint');
    if(hint) hint.textContent = bankMovementId ? 'Bankbewegung wird automatisch zugeordnet.' : '';

    const m = new bootstrap.Modal(document.getElementById('payModal'));
    m.show();
  }

  document.getElementById('payForm')?.addEventListener('submit', async (e)=>{
    e.preventDefault();
    const fd = new FormData(e.target);
    const res = await apiPost('/api/finance/invoices/add_payment', fd);
    const hint = document.getElementById('payHint');
    if(res.ok){
      if(hint) hint.textContent = 'Gespeichert ✓';
      notify('Zahlung gespeichert', 'success');
      try{ bootstrap.Modal.getInstance(document.getElementById('payModal'))?.hide(); }catch(e){}
      loadInvoices(true);
    } else {
      if(hint) hint.textContent = 'Fehler: ' + (res.error || '');
      notify('Fehler: ' + (res.error || ''), 'danger');
    }
  });



// Finalize invoice (PDF + lock)
window.finalizeInvoice = async function(invoiceId){
  const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask('Rechnung finalisieren? Danach wird ein PDF erzeugt und die Rechnung wird gesperrt.', { kind: 'warning', okText: 'Finalisieren' }) : Promise.resolve(confirm('Rechnung finalisieren? Danach wird ein PDF erzeugt und die Rechnung wird gesperrt.')));
  if(!ok) return;
  const fd = new FormData();
  fd.append('csrf_token', window.CSRF_TOKEN);
  fd.append('invoice_id', String(invoiceId));
  const res = await apiPost('/api/finance/invoices/finalize', fd);
  if(res.ok){
    notify('Finalisiert ✓', 'success');
    loadInvoices(true);
    try{ await loadARSnapshot(); }catch(e){}
  } else {
    notify('Fehler: ' + (res.error || ''), 'danger');
  }
}
  
// Invoice detail modal
window.openInvDetail = async function(invoiceId, invoiceNo){
  const title = document.getElementById('invDetailTitle');
  const body = document.getElementById('invDetailBody');
  const comp = document.getElementById('invCompliance');
  const compList = document.getElementById('invComplianceList');
  const btnPdf = document.getElementById('btnInvPdf');
  const btnFin = document.getElementById('btnInvFinalize');
  const btnX = document.getElementById('btnInvXRechnung');
  const btnZx = document.getElementById('btnInvZugferdXml');
  const btnZp = document.getElementById('btnInvZugferdPdf');
  const btnChk = document.getElementById('btnInvEInvoiceCheck');
  const einv = document.getElementById('invEInvoice');

  if(title) title.textContent = 'Rechnung ' + (invoiceNo || '');
  if(body) body.textContent = 'Lade…';
  if(comp) comp.innerHTML = '';
  if(compList) compList.textContent = '';
  if(btnPdf) btnPdf.setAttribute('href', '/invoice/' + invoiceId + '/pdf');
  if(btnX) btnX.setAttribute('href', '/invoice/' + invoiceId + '/xrechnung.xml');
  if(btnZx) btnZx.setAttribute('href', '/invoice/' + invoiceId + '/zugferd.xml');
  if(btnZp) btnZp.setAttribute('href', '/invoice/' + invoiceId + '/zugferd.pdf');
  const runEInvCheck = async ()=>{
    if(einv) einv.innerHTML = '';
    try{
      const er = await apiGet('/api/finance/invoices/einvoice_validate?invoice_id=' + encodeURIComponent(String(invoiceId)));
      if(!er.ok) return;
      const xok = !!(er.xrechnung && er.xrechnung.ok);
      const zok = !!(er.zugferd && er.zugferd.ok);
      const badge = (ok, label)=>`<span class="badge text-bg-${ok?'success':'warning'} me-1">${label}: ${ok?'OK':'Hinweise'}</span>`;
      const lines = [];
      (er.xrechnung?.errors||[]).forEach(x=>lines.push('❌ XR: ' + x));
      (er.xrechnung?.warnings||[]).forEach(x=>lines.push('⚠️ XR: ' + x));
      (er.zugferd?.errors||[]).forEach(x=>lines.push('❌ ZF: ' + x));
      (er.zugferd?.warnings||[]).forEach(x=>lines.push('⚠️ ZF: ' + x));
      if(einv){
        einv.innerHTML = badge(xok,'XRechnung') + badge(zok,'ZUGFeRD') + (lines.length ? `<div class="text-muted small mt-1">${lines.slice(0,6).map(escapeHtml).join(' · ')}</div>` : '');
      }
    }catch(e){}
  };
  if(btnChk){ btnChk.onclick = runEInvCheck; }
  runEInvCheck();

  const m = new bootstrap.Modal(document.getElementById('invDetailModal'));
  m.show();

  // Detail
  const res = await apiGet('/api/finance/invoices/detail?invoice_id=' + encodeURIComponent(String(invoiceId)));
  if(!res.ok){
    if(body) body.textContent = 'Fehler: ' + (res.error || '');
    return;
  }

  const inv = res.invoice || {};
  const items = res.items || [];
  const pays = res.payments || [];

  // Compliance
  try{
    const cr = await apiGet('/api/finance/invoices/compliance?invoice_id=' + encodeURIComponent(String(invoiceId)));
    if(cr.ok){
      const level = cr.level || 'ok';
      const map = {ok:{cls:'success', txt:'Pflichtcheck: OK'}, warn:{cls:'warning', txt:'Pflichtcheck: Hinweise'}, fail:{cls:'danger', txt:'Pflichtcheck: Fehler'}};
      const meta = map[level] || map.ok;
      if(comp) comp.innerHTML = `<span class="badge text-bg-${meta.cls}">${meta.txt}</span>` + (inv.is_final ? ' <span class="badge text-bg-secondary">Final</span>' : '');
      const lines = [];
      (cr.missing||[]).forEach(x=>lines.push('❌ ' + x));
      (cr.warnings||[]).forEach(x=>lines.push('⚠️ ' + x));
      if(compList) compList.textContent = lines.join(' · ');
    }
  }catch(e){}

  // Buttons
  if(btnFin){
    if(inv.is_final || inv.status === 'cancelled'){
      btnFin.disabled = true;
    } else {
      btnFin.disabled = false;
      btnFin.onclick = async ()=>{
        await window.finalizeInvoice(invoiceId);
        try{ bootstrap.Modal.getInstance(document.getElementById('invDetailModal'))?.hide(); }catch(e){}
      };
    }
  }

  const itemsHtml = items.map(it=>`<tr><td>${escapeHtml(it.description||'')}</td><td>${escapeHtml(it.category||'')}</td><td class="text-end">${Number(it.qty||0).toFixed(2)}</td><td class="text-end">${Number(it.unit_price_net||0).toFixed(2)}</td><td class="text-end">${Number(it.vat_rate||0).toFixed(2)}%</td><td class="text-end">${Number(it.gross||0).toFixed(2)}</td></tr>`).join('') || '<tr><td colspan="6" class="text-muted">Keine Positionen</td></tr>';
  const payHtml = pays.map(p=>`<tr><td>${escapeHtml(p.date||'')}</td><td>${escapeHtml(p.method||'')}</td><td>${escapeHtml(p.note||'')}</td><td class="text-end">${Number(p.amount||0).toFixed(2)}</td></tr>`).join('') || '<tr><td colspan="4" class="text-muted">Noch keine Zahlungen</td></tr>';

  const custAddr = (inv.customer_address||'').trim();
  const custMeta = [inv.customer_vat_id ? ('USt‑ID: ' + inv.customer_vat_id) : '', inv.customer_email ? ('E‑Mail: ' + inv.customer_email) : '', inv.customer_phone ? ('Tel: ' + inv.customer_phone) : ''].filter(Boolean).join(' · ');
  const taxMap = {
    'standard': 'Standard',
    'small_business': 'Kleinunternehmer (§19)',
    'reverse_charge': 'Reverse Charge',
    'eu_b2b': 'EU B2B',
    'export': 'Ausfuhr/Drittland'
  };
  const taxLabel = taxMap[String(inv.tax_mode||'standard')] || String(inv.tax_mode||'Standard');

  if(body){
    body.innerHTML = `
      <div class="row g-3">
        <div class="col-md-6">
          <div class="small text-muted">Kunde</div>
          <div class="fw-semibold">${escapeHtml(inv.customer_name||'')}</div>
          ${custAddr ? `<div class="small text-muted">${escapeHtml(custAddr)}</div>` : ''}
          ${custMeta ? `<div class="small text-muted">${escapeHtml(custMeta)}</div>` : ''}
          <div class="small text-muted">Datum: ${escapeHtml(inv.invoice_date||'')} · Fällig: ${escapeHtml(inv.due_date||'—')} · Status: ${escapeHtml(inv.status||'')}</div>
          <div class="small text-muted">Steuerfall: ${escapeHtml(taxLabel)} ${inv.is_small_amount ? '· <span class="badge text-bg-secondary">Kleinbetrag</span>' : ''}</div>
        </div>
        <div class="col-md-6 text-md-end">
          <div class="small text-muted">Brutto</div>
          <div class="h4 mb-0">${Number(inv.gross_total||0).toFixed(2)} ${escapeHtml(inv.currency||'EUR')}</div>
          <div class="small text-muted">Netto ${Number(inv.net_total||0).toFixed(2)} · USt ${Number(inv.vat_total||0).toFixed(2)}</div>
        </div>
        <div class="col-12">
          <div class="fw-semibold mb-1">Positionen</div>
          <div class="table-responsive">
            <table class="table table-sm align-middle">
              <thead><tr><th>Beschreibung</th><th>Kategorie</th><th class="text-end">Menge</th><th class="text-end">Netto</th><th class="text-end">USt</th><th class="text-end">Brutto</th></tr></thead>
              <tbody>${itemsHtml}</tbody>
            </table>
          </div>
        </div>
        <div class="col-12">
          <div class="fw-semibold mb-1">Zahlungen</div>
          <div class="table-responsive">
            <table class="table table-sm align-middle">
              <thead><tr><th>Datum</th><th>Methode</th><th>Notiz</th><th class="text-end">Betrag</th></tr></thead>
              <tbody>${payHtml}</tbody>
            </table>
          </div>
        </div>
      </div>`;
  }
}

  // Cancel invoice
  window.cancelInvoice = async function(invoiceId){
    const ok = await (window.KMU_CONFIRM ? window.KMU_CONFIRM.ask('Rechnung stornieren? (Status = cancelled, OPOS wird geschlossen)', { kind: 'danger', okText: 'Stornieren' }) : Promise.resolve(confirm('Rechnung stornieren? (Status = cancelled, OPOS wird geschlossen)')));
    if(!ok) return;
    const fd = new FormData();
    fd.append('csrf_token', window.CSRF_TOKEN);
    fd.append('invoice_id', String(invoiceId));
    const res = await apiPost('/api/finance/invoices/cancel', fd);
    if(res.ok){
      notify('Rechnung storniert', 'success');
      loadInvoices(true);
    } else {
      notify('Fehler: ' + (res.error || ''), 'danger');
    }
  }

  // Chart
  (function initRevChart(){
    const ctx = document.getElementById('revChart');
    if(!ctx) return;
    const labels = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.series && window.UMSATZ_PAGE_CFG.series.labels) || []);
    const gross = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.series && window.UMSATZ_PAGE_CFG.series.gross) || []);
    const net = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.series && window.UMSATZ_PAGE_CFG.series.net) || []);
    new Chart(ctx, {
      type: 'line',
      data: {
        labels,
        datasets: [
          { label: 'Brutto', data: gross, tension: 0.25 },
          { label: 'Netto', data: net, tension: 0.25 },
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: true },
          tooltip: { enabled: true }
        },
        scales: {
          x: { ticks: { maxRotation: 0 } },
          y: { beginAtZero: true }
        }
      }
    });
  })();

  // Paid vs Open chart
  let payOpenChart = null;
  (function initPayOpen(){
    const ctx = document.getElementById('payOpenChart');
    if(!ctx) return;
    const labels = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.series && window.UMSATZ_PAGE_CFG.series.labels) || []);
    const cash = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.series && window.UMSATZ_PAGE_CFG.series.cash) || []);
    const openEnd = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.series && window.UMSATZ_PAGE_CFG.series.open_end) || []);
    payOpenChart = new Chart(ctx, {
      type: 'bar',
      data: {
        labels,
        datasets: [
          { label: 'Zahlungseingänge', data: cash, stack: 'stack1' },
          { label: 'Offen (Monatsende)', data: openEnd, stack: 'stack1' },
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: true } },
        scales: { x: { stacked: true, ticks: { maxRotation: 0 } }, y: { stacked: true, beginAtZero: true } }
      }
    });
  })();

  // Top customers chart
  (function initTopCustomers(){
    const ctx = document.getElementById('topCustomerChart');
    if(!ctx) return;
    const rows = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.analytics && window.UMSATZ_PAGE_CFG.analytics.top_customers) || []);
    const labels = (rows || []).map(r=>r.name);
    const values = (rows || []).map(r=>Number(r.gross||0));
    new Chart(ctx, {
      type: 'bar',
      data: { labels, datasets: [{ label: 'Umsatz (Brutto)', data: values }] },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { x: { ticks: { maxRotation: 0 } }, y: { beginAtZero: true } }
      }
    });
  })();

  // Category / Product toggle chart
  let catProdChart = null;
  const catRows = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.analytics && window.UMSATZ_PAGE_CFG.analytics.by_category) || []);
  const prodRows = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.analytics && window.UMSATZ_PAGE_CFG.analytics.by_product) || []);
  function renderCatProd(mode){
    const ctx = document.getElementById('catProdChart');
    if(!ctx) return;
    const rows = (mode === 'prod') ? (prodRows || []) : (catRows || []);
    const labels = rows.map(r=>r.name);
    const values = rows.map(r=>Number(r.gross||0));
    if(catProdChart){
      catProdChart.data.labels = labels;
      catProdChart.data.datasets[0].data = values;
      catProdChart.data.datasets[0].label = (mode==='prod') ? 'Produkte/Services (Brutto)' : 'Kategorien (Brutto)';
      catProdChart.update();
      return;
    }
    catProdChart = new Chart(ctx, {
      type: 'bar',
      data: { labels, datasets: [{ label: (mode==='prod') ? 'Produkte/Services (Brutto)' : 'Kategorien (Brutto)', data: values }] },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { x: { ticks: { maxRotation: 0 } }, y: { beginAtZero: true } }
      }
    });
  }
  (function initCatProd(){
    renderCatProd('cat');
    const b1 = document.getElementById('btnViewCat');
    const b2 = document.getElementById('btnViewProd');
    b1?.addEventListener('click', ()=>{ b1.classList.add('active'); b2?.classList.remove('active'); renderCatProd('cat'); });
    b2?.addEventListener('click', ()=>{ b2.classList.add('active'); b1?.classList.remove('active'); renderCatProd('prod'); });
  })();

  // VAT distribution chart
  (function initVatChart(){
    const ctx = document.getElementById('vatChart');
    if(!ctx) return;
    const rows = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.analytics && window.UMSATZ_PAGE_CFG.analytics.vat_dist) || []);
    const labels = (rows || []).map(r=>r.name);
    const values = (rows || []).map(r=>Number(r.vat||0));
    new Chart(ctx, {
      type: 'doughnut',
      data: { labels, datasets: [{ label: 'USt', data: values }] },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: true } }
      }
    });
  })();

  // Breakdown Explorer
  let breakdownChart = null;
  function fmtMoney(x){
    x = Number(x || 0);
    return x.toFixed(2);
  }
  function fmtMaybe(x){
    if(x === null || x === undefined) return '—';
    return fmtMoney(x);
  }
  async function loadBreakdown(){
    const dim = document.getElementById('breakdownDim')?.value || 'customer';
    const lim = document.getElementById('breakdownLimit')?.value || '20';
    const start = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.kpis && window.UMSATZ_PAGE_CFG.kpis.start) || "");
    const end = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.kpis && window.UMSATZ_PAGE_CFG.kpis.end) || "");
    const basis = window.REV_BASIS || "soll";
    const url = `/api/finance/umsatz/breakdown?basis=${encodeURIComponent(basis)}&dim=${encodeURIComponent(dim)}&limit=${encodeURIComponent(lim)}&start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`;
    const res = await apiGet(url);
    const body = document.getElementById('breakdownBody');
    if(!body) return;
    if(!res.ok){
      body.innerHTML = `<tr><td colspan="6" class="text-muted">${escapeHtml(res.error || 'Fehler')}</td></tr>`;
      return;
    }
    const rows = res.rows || [];
    body.innerHTML = rows.map(r=>{
      const label = r.label || '';
      return `
        <tr class="break-row" data-label="${escapeHtml(label)}">
          <td class="fw-semibold">${escapeHtml(label)}</td>
          <td class="text-end">${fmtMoney(r.gross)}</td>
          <td class="text-end">${fmtMoney(r.net)}</td>
          <td class="text-end">${fmtMaybe(r.paid)}</td>
          <td class="text-end">${fmtMaybe(r.open)}</td>
          <td class="text-end"><span class="badge text-bg-secondary">${Number(r.share_pct||0).toFixed(1)}%</span></td>
        </tr>`;
    }).join('') || '<tr><td colspan="6" class="text-muted">Keine Daten.</td></tr>';

    // Drilldown click -> filter invoice table
    document.querySelectorAll('#breakdownBody tr.break-row').forEach(tr=>{
      tr.addEventListener('click', ()=>{
        const lbl = tr.getAttribute('data-label') || '';
        const inp = document.getElementById('tableFilter');
        if(inp){
          inp.value = lbl;
          try{ inp.dispatchEvent(new Event('input')); }catch(e){}
          document.getElementById('dataTable')?.scrollIntoView({behavior:'smooth', block:'start'});
        }
      });
    });

    // Visual chart
    const c = document.getElementById('breakdownChart');
    if(!c) return;
    const labels = rows.slice(0, 10).map(r=>r.label);
    const values = rows.slice(0, 10).map(r=>Number(r.gross||0));
    if(breakdownChart){
      breakdownChart.data.labels = labels;
      breakdownChart.data.datasets[0].data = values;
      breakdownChart.update();
    } else {
      breakdownChart = new Chart(c, {
        type: 'bar',
        data: { labels, datasets: [{ label: 'Brutto', data: values }] },
        options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { ticks: { maxRotation: 0 } }, y: { beginAtZero: true } } }
      });
    }
  }
  document.getElementById('btnBreakdownReload')?.addEventListener('click', loadBreakdown);
  document.getElementById('breakdownDim')?.addEventListener('change', loadBreakdown);
  document.getElementById('breakdownLimit')?.addEventListener('change', loadBreakdown);



  // ===== Punkt 5: AR Snapshot / OPOS =====
  let agingChart = null;
  let __arCache = { open_invoices: [], aging: [], match_suggestions: [] };

  function dueLabel(it){
    const d = it.days_to_due;
    if(d === null || d === undefined) return '<span class="badge text-bg-secondary">—</span>';
    const days = Number(d);
    if(days > 0) return `<span class="badge text-bg-${it.ampel||'success'}">in ${days} Tg.</span>`;
    if(days === 0) return `<span class="badge text-bg-${it.ampel||'warning'}">heute</span>`;
    return `<span class="badge text-bg-${it.ampel||'danger'}">${Math.abs(days)} Tg. überfällig</span>`;
  }

  function reminderBadge(stage){
    stage = Number(stage || 0);
    if(stage <= 0) return '<span class="badge text-bg-secondary">0</span>';
    if(stage === 1) return '<span class="badge text-bg-warning">1</span>';
    if(stage === 2) return '<span class="badge text-bg-warning">2</span>';
    return '<span class="badge text-bg-danger">3</span>';
  }

  function renderOpenInvoices(rows){
    __arCache.open_invoices = rows || [];
    const body = document.getElementById('arOpenBody');
    if(!body) return;

    const q = (document.getElementById('arSearch')?.value || '').trim().toLowerCase();
    const filtered = (rows || []).filter(r=>{
      if(!q) return true;
      return String(r.invoice_no||'').toLowerCase().includes(q) || String(r.customer_name||'').toLowerCase().includes(q);
    });

    body.innerHTML = filtered.map(r=>{
      const next = r.next_installment;
      const instHtml = next ? `<span class="badge text-bg-secondary">${escapeHtml(next.due_date||'')} · ${Number(next.amount||0).toFixed(2)}€</span><div class="small text-muted">(${Number(next.count_open||0)} offen)</div>` : '<span class="text-muted">—</span>';

      const rem = Number(r.reminder_stage||0);
      const remBtn = `<button class="btn btn-sm btn-outline-warning" type="button" onclick="remindInvoice(${r.id})"><i class="bi bi-bell"></i></button>`;
      const rateBtn = `<button class="btn btn-sm btn-outline-secondary" type="button" onclick="openInstallmentModal(${r.id}, '${escapeHtml(String(r.invoice_no||''))}', ${Number(r.open_total||0).toFixed(2)})"><i class="bi bi-calendar2-week"></i></button>`;
      const payBtn = `<button class="btn btn-sm btn-primary" type="button" onclick="openPayModal(${r.id}, '${escapeHtml(String(r.invoice_no||''))}', ${Number(r.open_total||0).toFixed(2)})"><i class="bi bi-cash-coin me-1"></i>Zahlung</button>`;
      const detBtn = `<button class="btn btn-sm btn-outline-secondary" type="button" onclick="openInvDetail(${r.id}, '${escapeHtml(String(r.invoice_no||''))}')"><i class="bi bi-eye"></i></button>`;

      return `
        <tr>
          <td class="fw-semibold">${escapeHtml(r.invoice_no||'')}</td>
          <td>${escapeHtml(r.customer_name||'')}</td>
          <td class="text-muted small">${escapeHtml(r.invoice_date||'')}</td>
          <td>${dueLabel(r)}<div class="small text-muted">${escapeHtml(r.due_date||'')}</div></td>
          <td class="text-end fw-semibold">${Number(r.open_total||0).toFixed(2)} ${escapeHtml(r.currency||'EUR')}</td>
          <td>
            <div class="d-flex align-items-center gap-2">
              ${reminderBadge(rem)}
              ${remBtn}
            </div>
          </td>
          <td>${instHtml}</td>
          <td class="text-end">
            <div class="btn-group btn-group-sm" role="group">${detBtn}${rateBtn}${payBtn}</div>
          </td>
        </tr>`;
    }).join('') || '<tr><td colspan="8" class="text-muted">Keine offenen Posten.</td></tr>';
  }

  function renderAging(rows){
    __arCache.aging = rows || [];
    const body = document.getElementById('agingBody');
    if(!body) return;
    body.innerHTML = (rows||[]).map(r=>{
      return `<tr><td class="fw-semibold">${escapeHtml(r.label||'')}</td><td class="text-end">${Number(r.amount||0).toFixed(2)} €</td><td class="text-end">${Number(r.count||0)}</td><td class="text-end"><span class="badge text-bg-secondary">${Number(r.share_pct||0).toFixed(1)}%</span></td></tr>`;
    }).join('') || '<tr><td colspan="4" class="text-muted">Keine Daten.</td></tr>';

    // chart
    const ctx = document.getElementById('agingChart');
    if(!ctx) return;
    const labels = (rows||[]).map(r=>r.label);
    const values = (rows||[]).map(r=>Number(r.amount||0));
    if(agingChart){
      agingChart.data.labels = labels;
      agingChart.data.datasets[0].data = values;
      agingChart.update();
    } else {
      agingChart = new Chart(ctx, {
        type: 'bar',
        data: { labels, datasets: [{ label: 'Offen (EUR)', data: values }] },
        options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true } } }
      });
    }
  }

  function renderMatches(rows){
    __arCache.match_suggestions = rows || [];
    const body = document.getElementById('matchBody');
    if(!body) return;
    body.innerHTML = (rows||[]).map(r=>{
      const m = r.movement || {};
      const c = (r.candidates||[])[0] || null;
      if(!c) return '';
      const sugg = `<span class="fw-semibold">${escapeHtml(c.invoice_no||'')}</span> <span class="text-muted">(${escapeHtml(c.customer_name||'')})</span>`;
      const btn = `<button class="btn btn-sm btn-primary" type="button" onclick="openPayModal(${c.invoice_id}, '${escapeHtml(String(c.invoice_no||''))}', ${Number(c.open_total||0).toFixed(2)}, ${Number(m.id||0)}, ${Number(m.amount||0).toFixed(2)}, '${escapeHtml(String(m.booking_date||''))}', 'Abgleich: ${escapeHtml(String(m.counterparty_name||''))}')">Zuordnen</button>`;
      return `
        <tr>
          <td class="text-muted small">${escapeHtml(m.booking_date||'')}</td>
          <td>${escapeHtml(m.counterparty_name||m.description||'')}</td>
          <td class="text-end fw-semibold">${Number(m.amount||0).toFixed(2)} ${escapeHtml(m.currency||'EUR')}</td>
          <td>${sugg}<div class="small text-muted">Score: ${(Number(c.score||0)*100).toFixed(0)}%</div></td>
          <td class="text-end">${btn}</td>
        </tr>`;
    }).join('') || '<tr><td colspan="5" class="text-muted">Keine Vorschläge gefunden.</td></tr>';
  }

  async function loadARSnapshot(){
    const res = await apiGet('/api/finance/umsatz/ar_snapshot');
    if(!res.ok){
      document.getElementById('arOpenBody').innerHTML = `<tr><td colspan="8" class="text-muted">Fehler: ${escapeHtml(res.error||'')}</td></tr>`;
      document.getElementById('agingBody').innerHTML = `<tr><td colspan="4" class="text-muted">Fehler: ${escapeHtml(res.error||'')}</td></tr>`;
      document.getElementById('matchBody').innerHTML = `<tr><td colspan="5" class="text-muted">Fehler: ${escapeHtml(res.error||'')}</td></tr>`;
      return res;
    }
    renderOpenInvoices(res.open_invoices || []);
    renderAging(res.aging || []);
    renderMatches(res.match_suggestions || []);
    return res;
  }

  document.getElementById('btnArReload')?.addEventListener('click', ()=>loadARSnapshot());
  document.getElementById('arSearch')?.addEventListener('input', ()=>renderOpenInvoices(__arCache.open_invoices));

  window.remindInvoice = async function(invoiceId){
    const fd = new FormData();
    fd.append('csrf_token', window.CSRF_TOKEN);
    fd.append('invoice_id', String(invoiceId));
    const res = await apiPost('/api/finance/invoices/remind', fd);
    if(res.ok){
      notify('Mahnstufe gesetzt: ' + String(res.stage || ''), 'success');
      await loadARSnapshot();
    } else {
      notify('Fehler: ' + (res.error || ''), 'danger');
    }
  }

  // ===== Punkt 5: Ratenplan =====
  window.openInstallmentModal = function(invoiceId, invoiceNo, openAmt){
    document.getElementById('instInvoiceId').value = String(invoiceId);
    document.getElementById('instInvoiceLabel').textContent = 'Rechnung ' + (invoiceNo || '');
    document.getElementById('instOpen').textContent = Number(openAmt||0).toFixed(2);
    const first = document.getElementById('instFirstDue');
    if(first) setTodayIfEmpty(first);
    document.getElementById('instHint').textContent = '';
    const m = new bootstrap.Modal(document.getElementById('instModal'));
    m.show();
  }

  document.getElementById('instForm')?.addEventListener('submit', async (e)=>{
    e.preventDefault();
    const fd = new FormData(e.target);
    const res = await apiPost('/api/finance/invoices/installments/create', fd);
    const hint = document.getElementById('instHint');
    if(res.ok){
      if(hint) hint.textContent = 'Gespeichert ✓';
      notify('Ratenplan gespeichert', 'success');
      try{ bootstrap.Modal.getInstance(document.getElementById('instModal'))?.hide(); }catch(e){}
      await loadARSnapshot();
    } else {
      if(hint) hint.textContent = 'Fehler: ' + (res.error || '');
      notify('Fehler: ' + (res.error || ''), 'danger');
    }
  });

  // ===== Punkt 6: Ziele =====
  window.openGoalModal = function(scope){
    scope = (scope || 'month');
    document.getElementById('goalScope').value = scope;
    const wrap = document.getElementById('goalMonthWrap');
    if(wrap) wrap.style.display = (scope === 'year') ? 'none' : '';
    document.getElementById('goalTitle').textContent = (scope === 'year') ? 'Jahresziel setzen' : 'Monatsziel setzen';

    // Prefill
    const gross = document.getElementById('goalGross');
    const net = document.getElementById('goalNet');
    if(gross) gross.value = (scope === 'year') ? String(Number(((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.goals && window.UMSATZ_PAGE_CFG.goals.year_target) || 0)).toFixed(2)) : String(Number(((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.goals && window.UMSATZ_PAGE_CFG.goals.month_target) || 0)).toFixed(2));
    if(net) net.value = '';
    document.getElementById('goalHint').textContent = '';

    const m = new bootstrap.Modal(document.getElementById('goalModal'));
    m.show();
  }

  document.getElementById('goalForm')?.addEventListener('submit', async (e)=>{
    e.preventDefault();
    const fd = new FormData(e.target);
    const res = await apiPost('/api/finance/umsatz/goals/set', fd);
    const hint = document.getElementById('goalHint');
    if(res.ok){
      if(hint) hint.textContent = 'Gespeichert ✓';
      notify('Ziel gespeichert', 'success');
      // Ziele beeinflussen die Anzeige direkt -> einmal reload
      setTimeout(()=>{ window.location.reload(); }, 350);
    } else {
      if(hint) hint.textContent = 'Fehler: ' + (res.error || '');
      notify('Fehler: ' + (res.error || ''), 'danger');
    }
  });

  // ===== Punkt 6: Forecast Chart =====
  (function initForecast(){
    const ctx = document.getElementById('forecastChart');
    if(!ctx) return;
    const fc = ((window.UMSATZ_PAGE_CFG && window.UMSATZ_PAGE_CFG.forecast) || {});
    const labels = fc.labels || [];
    const base = (fc.base || []).map(Number);
    const best = (fc.best || []).map(Number);
    const worst = (fc.worst || []).map(Number);
    const pipe = (fc.pipeline || []).map(Number);

    new Chart(ctx, {
      data: {
        labels,
        datasets: [
          { type: 'line', label: 'Base', data: base, tension: 0.25 },
          { type: 'line', label: 'Best', data: best, tension: 0.25 },
          { type: 'line', label: 'Worst', data: worst, tension: 0.25 },
          { type: 'bar', label: 'Pipeline', data: pipe }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: true } },
        scales: { y: { beginAtZero: true } }
      }
    });
  })();

  // ===== Section nav active state (no-scroll UX) =====
  (function initSectionNav(){
    const btns = Array.from(document.querySelectorAll('a[data-secnav]'));
    const sections = btns.map(b=>document.querySelector(b.getAttribute('href'))).filter(Boolean);

    // smooth scroll
    btns.forEach(b=>b.addEventListener('click', (e)=>{
      const href = b.getAttribute('href');
      if(!href || !href.startsWith('#')) return;
      const el = document.querySelector(href);
      if(!el) return;
      e.preventDefault();
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      history.replaceState(null, '', href);
    }));

    if(!('IntersectionObserver' in window)) return;
    const obs = new IntersectionObserver((entries)=>{
      const vis = entries.filter(x=>x.isIntersecting).sort((a,b)=>b.intersectionRatio-a.intersectionRatio)[0];
      if(!vis) return;
      const id = '#' + (vis.target.id || '');
      btns.forEach(b=>{
        const active = b.getAttribute('href') === id;
        b.classList.toggle('active', active);
      });
    }, { root: null, threshold: [0.25, 0.5, 0.75], rootMargin: '-20% 0px -70% 0px' });

    sections.forEach(s=>obs.observe(s));
  })();
  // Initial load
  _syncInvoiceFilterUIFromUrl();

  (function(){
    const st = document.getElementById('invStatusFilter');
    const tm = document.getElementById('invTaxModeFilter');
    const so = document.getElementById('invSort');
    const pp = document.getElementById('invPerPage');

    const apply = ()=>{
      try{ INV_PER_PAGE = Number(pp?.value || 50); }catch(e){ INV_PER_PAGE = 50; }
      INV_PAGE = 1;
      INV_CURSOR = '';
      // keep URL shareable (no reload)
      _writeInvoiceFilterParams({
        status: (st?.value || ''),
        taxMode: (tm?.value || ''),
        sort: (so?.value || ''),
        perPage: (pp?.value || '')
      });
      loadInvoices(true, false);
    };

    st?.addEventListener('change', apply);
    tm?.addEventListener('change', apply);
    so?.addEventListener('change', apply);
    pp?.addEventListener('change', apply);
  })();

  loadInvoices(false, false);
  tableFilterInit();
  loadBreakdown();
  loadARSnapshot();


async function loadInvoiceProfile(){
  const res = await apiGet('/api/finance/company/invoice_profile/get');
  if(!res.ok) return null;
  const p = res.profile || {};
  const miss = (res.completeness && res.completeness.missing) ? res.completeness.missing : [];

  // fill fields if present
  const setVal = (id, v)=>{ const el=document.getElementById(id); if(el) el.value = v||''; };
  setVal('profCompanyName', p.company_name);
  setVal('profCompanyAddress', p.company_address);
  setVal('profVatId', p.vat_id);
  setVal('profTaxNo', p.tax_number);
  setVal('profBank', p.bank_name);
  setVal('profIban', p.iban);
  setVal('profBic', p.bic);
  setVal('profEmail', p.issuer_email);
  setVal('profPhone', p.issuer_phone);
  setVal('profEasId', p.issuer_endpoint_id);
  const easSel = document.getElementById('profEasScheme');
  if(easSel) easSel.value = (p.issuer_endpoint_scheme || 'EM');
  setVal('profTerms', String(p.payment_terms_days || 14));
  setVal('profFooter', p.footer_text);
  setVal('profSmallNote', p.small_business_note);

  const sb = document.getElementById('profSmallBiz');
  if(sb) sb.checked = !!p.small_business;

  // propagate default VAT behavior
  window.INV_SMALL_BIZ = !!p.small_business;
  window.INV_DEFAULT_VAT_RATE = window.INV_SMALL_BIZ ? 0 : 19;

  const comp = document.getElementById('profCompleteness');
  if(comp){
    comp.textContent = miss.length ? ('Fehlt: ' + miss.join(', ')) : 'Profil vollständig ✓';
  }

  return p;
}

// Open profile modal
document.getElementById('btnInvProfile')?.addEventListener('click', async ()=>{
  await loadInvoiceProfile();
  const m = new bootstrap.Modal(document.getElementById('invProfileModal'));
  m.show();
});

// Save profile
document.getElementById('invProfileForm')?.addEventListener('submit', async (e)=>{
  e.preventDefault();
  const fd = new FormData(e.target);
  const res = await apiPost('/api/finance/company/invoice_profile/update', fd);
  if(res.ok){
    notify('Rechnungsprofil gespeichert', 'success');
    try{ bootstrap.Modal.getInstance(document.getElementById('invProfileModal'))?.hide(); }catch(e){}
    await loadInvoiceProfile();
  } else {
    notify('Fehler: ' + (res.error || ''), 'danger');
  }
});

// Load once to set defaults
(function(){
  loadInvoiceProfile();
})();
  