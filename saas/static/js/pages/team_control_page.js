(() => {
  const cfg = window.TEAM_CONTROL_CFG || {};
  const csrfToken = cfg.csrfToken || '';
  const initialTab = cfg.initialTab || 'team';
  const app = document.getElementById('teamControlApp');
  if (!app) return;

  const state = {
    data: null,
    activeTab: initialTab,
    query: '',
    roleKeys: [],
  };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmtDateTime = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso).slice(0, 10);
    return d.toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
  };
  const fmtMoney = (amount, currency = 'EUR') => {
    const n = Number(amount || 0);
    try {
      return new Intl.NumberFormat('de-DE', { style: 'currency', currency: currency || 'EUR' }).format(n);
    } catch {
      return `${n.toFixed(2)} ${currency || 'EUR'}`;
    }
  };
  const msg = (text, ok = true) => {
    const el = $('#teamMsg');
    if (!el) return;
    el.textContent = text || '';
    el.className = `small mb-2 ${ok ? 'text-success' : 'text-danger'}`;
  };
  const formDataFrom = (obj) => {
    const fd = new FormData();
    Object.entries(obj || {}).forEach(([k, v]) => {
      if (v === undefined || v === null) return;
      fd.append(k, String(v));
    });
    if (!fd.has('csrf_token')) fd.append('csrf_token', csrfToken);
    return fd;
  };
  async function post(url, obj) {
    const res = await fetch(url, { method: 'POST', body: formDataFrom(obj) });
    const j = await res.json().catch(() => ({ ok: false, error: 'Antwort ungültig' }));
    if (!j.ok) throw new Error(j.error || 'Aktion fehlgeschlagen');
    return j;
  }

  function activeRoleOptions(selected) {
    return state.roleKeys.map((role) => {
      const label = (state.data.presets?.[role]?.label) || role;
      return `<option value="${esc(role)}" ${role === selected ? 'selected' : ''}>${esc(label)}</option>`;
    }).join('');
  }

  function setKpis() {
    const ov = state.data?.overview || {};
    const map = {
      team_size: ov.team_size ?? 0,
      pending_invites: ov.pending_invites ?? 0,
      approval_queue: ov.approval_queue ?? 0,
      activity_30d: ov.activity_30d ?? 0,
    };
    Object.entries(map).forEach(([k, v]) => {
      const el = document.querySelector(`[data-kpi="${k}"]`);
      if (el) el.textContent = v;
    });
    const info = document.getElementById('teamControlInfoBar');
    if (info) {
      info.innerHTML = [
        { icon: 'bi-building', text: state.data?.company?.name || 'Firma', tone: '' },
        { icon: 'bi-diagram-3', text: `${ov.responsibilities || 0} aktive Verantwortungen`, tone: 'info' },
        { icon: 'bi-shield-lock', text: `${ov.approval_policies || 0} aktive Policies`, tone: 'success' },
        { icon: 'bi-person-badge', text: `Rolle: ${(state.data?.current_user_role || '').toUpperCase() || '—'}`, tone: '' },
      ].map((item) => `<span class="premium-info-pill ${item.tone ? `is-${item.tone}` : ''}"><i class="bi ${item.icon} me-1"></i>${esc(item.text)}</span>`).join('');
    }
  }

  function tabMatches(text) {
    const q = (state.query || '').trim().toLowerCase();
    if (!q) return true;
    return String(text || '').toLowerCase().includes(q);
  }

  function renderTabs() {
    $$('[data-tab]', app).forEach((btn) => {
      btn.classList.toggle('btn-primary', btn.dataset.tab === state.activeTab);
      btn.classList.toggle('btn-outline-secondary', btn.dataset.tab !== state.activeTab);
    });
    $$('[data-pane]', app).forEach((pane) => pane.classList.toggle('d-none', pane.dataset.pane !== state.activeTab));
  }

  function renderMembers() {
    const tbody = $('#teamMembersTable tbody');
    if (!tbody) return;
    const rows = (state.data?.members || []).filter((m) => tabMatches(`${m.email} ${m.title} ${m.department} ${m.team_label}`));
    tbody.innerHTML = rows.length ? '' : '<tr><td colspan="4" class="text-muted py-4 text-center">Keine Treffer.</td></tr>';
    rows.forEach((m) => {
      const tr = document.createElement('tr');
      const lastSeen = m.last_seen_at ? `Zuletzt online ${fmtDateTime(m.last_seen_at)}` : 'Noch keine Session-Daten';
      tr.innerHTML = `
        <td>
          <div class="fw-semibold">${esc(m.email || '—')}</div>
          <div class="small text-muted">${m.is_owner ? 'Owner' : `User-ID ${esc(m.user_id)}`} · ${esc(m.company_name || '')}</div>
        </td>
        <td>
          ${m.is_owner ? `<span class="badge text-bg-dark">Owner</span><div class="small text-muted mt-1">Primäre Unternehmensrolle</div>` : `
            <div class="row g-2">
              <div class="col-md-4"><select class="form-select form-select-sm" data-role>${activeRoleOptions(m.role || 'staff')}</select></div>
              <div class="col-md-4"><input class="form-control form-control-sm" data-title placeholder="Titel" value="${esc(m.title || '')}"></div>
              <div class="col-md-4"><input class="form-control form-control-sm" data-department placeholder="Abteilung" value="${esc(m.department || '')}"></div>
              <div class="col-12"><input class="form-control form-control-sm" data-team-label placeholder="Team Label" value="${esc(m.team_label || '')}"></div>
            </div>`}
        </td>
        <td>
          <div class="small">${esc(lastSeen)}</div>
          <div class="small text-muted">${Number(m.activity_30d || 0)} Aktivitäts-Events</div>
          ${m.is_active === false ? '<span class="badge text-bg-secondary">Inaktiv</span>' : '<span class="badge text-bg-success">Aktiv</span>'}
        </td>
        <td class="text-end">
          ${m.is_owner ? '<span class="text-muted small">Nicht änderbar</span>' : '<div class="btn-group btn-group-sm"><button class="btn btn-outline-primary" data-save>Speichern</button><button class="btn btn-outline-danger" data-remove>Entfernen</button></div>'}
        </td>`;
      if (!m.is_owner) {
        $('[data-save]', tr).addEventListener('click', async () => {
          try {
            await post('/api/settings/team/member_update', {
              membership_id: m.membership_id,
              role: $('[data-role]', tr).value,
              title: $('[data-title]', tr).value,
              department: $('[data-department]', tr).value,
              team_label: $('[data-team-label]', tr).value,
            });
            msg('Mitglied aktualisiert.');
            await load();
          } catch (e) { msg(e.message, false); }
        });
        $('[data-remove]', tr).addEventListener('click', async () => {
          if (!confirm(`Mitglied ${m.email || m.user_id} wirklich entfernen?`)) return;
          try {
            await post('/api/settings/roles/member_remove', { membership_id: m.membership_id });
            msg('Mitglied entfernt.');
            await load();
          } catch (e) { msg(e.message, false); }
        });
      }
      tbody.appendChild(tr);
    });

    const roleSelect = $('#memberAddRole');
    if (roleSelect) roleSelect.innerHTML = activeRoleOptions('staff');
    const respSelect = $('#responsibilityUser');
    const policyApprover = $('#policyApprover');
    const people = (state.data?.members || []).map((m) => ({ id: m.user_id, label: `${m.email || m.user_id}${m.is_owner ? ' (Owner)' : ''}` }));
    if (respSelect) respSelect.innerHTML = people.map((p) => `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join('');
    if (policyApprover) policyApprover.innerHTML = '<option value="0">Spezifischer Approver optional</option>' + people.map((p) => `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join('');
  }

  function renderResponsibilities() {
    const box = $('#responsibilityList');
    if (!box) return;
    const rows = (state.data?.responsibilities || []).filter((r) => tabMatches(`${r.user_email} ${r.label} ${r.scope_label} ${r.scope_key}`));
    box.innerHTML = rows.length ? '' : '<div class="text-muted small">Keine Verantwortungen gefunden.</div>';
    rows.forEach((r) => {
      const item = document.createElement('div');
      item.className = 'border rounded-4 p-3';
      item.innerHTML = `
        <div class="d-flex justify-content-between gap-3 flex-wrap">
          <div>
            <div class="fw-semibold">${esc(r.label || '')}</div>
            <div class="small text-muted">${esc(r.user_email || '')} · ${esc(r.scope_label || r.scope_type || '')}${r.scope_key ? ` · ${esc(r.scope_key)}` : ''}</div>
            ${r.note ? `<div class="small mt-1">${esc(r.note)}</div>` : ''}
          </div>
          <div class="text-end">
            ${r.is_primary ? '<span class="badge text-bg-primary me-1">Primär</span>' : ''}
            ${r.is_active ? '<span class="badge text-bg-success">Aktiv</span>' : '<span class="badge text-bg-secondary">Inaktiv</span>'}
            <div class="small text-muted mt-1">${r.target_value ? `${esc(r.target_value)} ${esc(r.target_unit || '')}` : 'ohne Zielwert'}</div>
          </div>
        </div>
        <div class="mt-2 d-flex gap-2 justify-content-end"><button class="btn btn-sm btn-outline-primary" data-edit>Bearbeiten</button><button class="btn btn-sm btn-outline-danger" data-delete>Löschen</button></div>`;
      $('[data-edit]', item).addEventListener('click', () => fillResponsibilityForm(r));
      $('[data-delete]', item).addEventListener('click', async () => {
        if (!confirm('Verantwortung wirklich löschen?')) return;
        try {
          await post('/api/settings/team/responsibility/delete', { responsibility_id: r.id });
          msg('Verantwortung gelöscht.');
          await load();
        } catch (e) { msg(e.message, false); }
      });
      box.appendChild(item);
    });
  }

  function fillResponsibilityForm(r) {
    const form = $('#responsibilityForm');
    if (!form) return;
    form.elements.responsibility_id.value = r.id || 0;
    form.elements.user_id.value = r.user_id || '';
    form.elements.label.value = r.label || '';
    form.elements.scope_type.value = r.scope_type || 'general';
    form.elements.scope_key.value = r.scope_key || '';
    form.elements.target_value.value = r.target_value || '';
    form.elements.target_unit.value = r.target_unit || '';
    form.elements.note.value = r.note || '';
    form.elements.is_primary.checked = !!r.is_primary;
    form.elements.is_active.checked = !!r.is_active;
  }

  function renderInvites() {
    const roleSelect = $('#inviteRole');
    if (roleSelect) roleSelect.innerHTML = activeRoleOptions('staff');
    const tbody = $('#invitesTable tbody');
    if (!tbody) return;
    const rows = (state.data?.invites || []).filter((i) => tabMatches(`${i.email} ${i.role} ${i.status} ${i.note}`));
    tbody.innerHTML = rows.length ? '' : '<tr><td colspan="5" class="text-muted py-4 text-center">Keine Einladungen.</td></tr>';
    rows.forEach((i) => {
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <td><div class="fw-semibold">${esc(i.email || '')}</div><div class="small text-muted">${fmtDateTime(i.created_at)}</div></td>
        <td><span class="badge text-bg-light border">${esc(i.role || 'staff')}</span></td>
        <td><span class="badge text-bg-${i.status === 'accepted' ? 'success' : i.status === 'cancelled' ? 'secondary' : 'warning'}">${esc(i.status || '')}</span></td>
        <td><div class="small">${esc(i.note || '—')}</div><div class="small text-muted">Ablauf: ${fmtDateTime(i.expires_at)}</div></td>
        <td class="text-end"><div class="btn-group btn-group-sm"><button class="btn btn-outline-primary" data-resend>Resend</button><button class="btn btn-outline-danger" data-cancel>Cancel</button></div></td>`;
      $('[data-resend]', tr).addEventListener('click', async () => {
        try {
          await post('/api/settings/team/invite_resend', { invite_id: i.id });
          msg('Einladung erneut bereitgestellt.');
          await load();
        } catch (e) { msg(e.message, false); }
      });
      $('[data-cancel]', tr).addEventListener('click', async () => {
        try {
          await post('/api/settings/team/invite_cancel', { invite_id: i.id });
          msg('Einladung storniert.');
          await load();
        } catch (e) { msg(e.message, false); }
      });
      tbody.appendChild(tr);
    });
  }

  function renderApprovals() {
    const policiesBox = $('#approvalPoliciesList');
    const policies = (state.data?.approval_policies || []).filter((p) => tabMatches(`${p.name} ${p.entity_label} ${p.required_role} ${p.fallback_role}`));
    if (policiesBox) {
      policiesBox.innerHTML = policies.length ? '' : '<div class="text-muted small">Keine Policies vorhanden.</div>';
      policies.forEach((p) => {
        const card = document.createElement('div');
        card.className = 'border rounded-4 p-3';
        card.innerHTML = `
          <div class="d-flex justify-content-between gap-3 flex-wrap">
            <div>
              <div class="fw-semibold">${esc(p.name || '')}</div>
              <div class="small text-muted">${esc(p.entity_label || p.entity_type || '')} · ${esc(p.required_role || '')} → ${esc(p.fallback_role || '')}</div>
              <div class="small mt-1">${fmtMoney(p.min_amount || 0, p.currency || 'EUR')} bis ${p.max_amount ? fmtMoney(p.max_amount, p.currency || 'EUR') : '∞'} · Auto-Approve bis ${fmtMoney(p.auto_approve_below || 0, p.currency || 'EUR')}</div>
              ${p.note ? `<div class="small mt-1">${esc(p.note)}</div>` : ''}
            </div>
            <div class="text-end">
              ${p.is_active ? '<span class="badge text-bg-success">Aktiv</span>' : '<span class="badge text-bg-secondary">Inaktiv</span>'}
              ${p.requires_two_step ? '<div class="small text-muted mt-1">2-Stufen-Freigabe</div>' : ''}
            </div>
          </div>
          <div class="mt-2 d-flex gap-2 justify-content-end"><button class="btn btn-sm btn-outline-primary" data-edit>Bearbeiten</button><button class="btn btn-sm btn-outline-danger" data-delete>Löschen</button></div>`;
        $('[data-edit]', card).addEventListener('click', () => fillPolicyForm(p));
        $('[data-delete]', card).addEventListener('click', async () => {
          if (!confirm('Policy wirklich löschen?')) return;
          try {
            await post('/api/settings/team/approval_policy/delete', { policy_id: p.id });
            msg('Policy gelöscht.');
            await load();
          } catch (e) { msg(e.message, false); }
        });
        policiesBox.appendChild(card);
      });
    }

    const tbody = $('#approvalRequestsTable tbody');
    if (!tbody) return;
    const requests = (state.data?.approval_requests || []).filter((r) => tabMatches(`${r.entity_label} ${r.status} ${r.requester_email} ${r.approver_email}`));
    tbody.innerHTML = requests.length ? '' : '<tr><td colspan="5" class="text-muted py-4 text-center">Keine Approval Requests.</td></tr>';
    requests.forEach((r) => {
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <td><div class="fw-semibold">${esc(r.entity_label || '')}</div><div class="small text-muted">${esc(r.entity_type || '')} · ${esc(r.requester_email || '—')}</div></td>
        <td><span class="badge text-bg-${r.status === 'pending' ? 'warning' : r.status === 'approved' ? 'success' : r.status === 'rejected' ? 'danger' : 'secondary'}">${esc(r.status || '')}</span></td>
        <td>${fmtMoney(r.amount_total || 0, r.currency || 'EUR')}</td>
        <td><div class="small">${esc(r.approver_email || r.fallback_role || '—')}</div><div class="small text-muted">${fmtDateTime(r.requested_at)}</div></td>
        <td class="text-end">${r.status === 'pending' ? '<div class="btn-group btn-group-sm"><button class="btn btn-outline-success" data-approve>Approve</button><button class="btn btn-outline-danger" data-reject>Reject</button></div>' : '<span class="text-muted small">abgeschlossen</span>'}</td>`;
      if (r.status === 'pending') {
        $('[data-approve]', tr).addEventListener('click', () => decideApproval(r.id, 'approved'));
        $('[data-reject]', tr).addEventListener('click', () => decideApproval(r.id, 'rejected'));
      }
      tbody.appendChild(tr);
    });
  }

  function fillPolicyForm(p) {
    const form = $('#approvalPolicyForm');
    if (!form) return;
    form.elements.policy_id.value = p.id || 0;
    form.elements.name.value = p.name || '';
    form.elements.entity_type.value = p.entity_type || 'expense';
    form.elements.currency.value = p.currency || 'EUR';
    form.elements.min_amount.value = p.min_amount || '';
    form.elements.max_amount.value = p.max_amount || '';
    form.elements.required_role.value = p.required_role || 'admin';
    form.elements.fallback_role.value = p.fallback_role || 'owner';
    form.elements.auto_approve_below.value = p.auto_approve_below || '';
    form.elements.approver_user_id.value = p.approver_user_id || 0;
    form.elements.note.value = p.note || '';
    form.elements.requires_two_step.checked = !!p.requires_two_step;
    form.elements.is_active.checked = !!p.is_active;
  }

  async function decideApproval(id, decision) {
    const note = window.prompt(decision === 'approved' ? 'Optionaler Entscheidungs-Hinweis:' : 'Ablehnungsgrund / Hinweis:', '') || '';
    try {
      await post('/api/settings/team/approval_request/decide', { approval_request_id: id, decision, note });
      msg(`Freigabe ${decision === 'approved' ? 'erteilt' : 'abgelehnt'}.`);
      await load();
    } catch (e) { msg(e.message, false); }
  }

  function renderPermissions() {
    const tbody = $('#permissionsTable tbody');
    if (!tbody) return;
    const groups = state.data?.permission_groups || [];
    const rows = [];
    groups.forEach((g) => (g.items || []).forEach((item) => rows.push({ section_title: g.section_title, ...item })));
    const filtered = rows.filter((r) => tabMatches(`${r.section_title} ${r.title} ${r.code}`));
    tbody.innerHTML = filtered.length ? '' : '<tr><td colspan="5" class="text-muted py-4 text-center">Keine Rechte-Matches.</td></tr>';
    filtered.forEach((row) => {
      const tr = document.createElement('tr');
      const selectedRole = state.roleKeys[0] || 'owner';
      tr.innerHTML = `
        <td><div class="fw-semibold">${esc(row.title || row.code)}</div><div class="small text-muted">${esc(row.code || '')}</div></td>
        <td>${esc(row.section_title || '')}</td>
        <td><select class="form-select form-select-sm" data-role>${activeRoleOptions(selectedRole)}</select></td>
        <td data-actions></td>
        <td class="text-end"><button class="btn btn-sm btn-outline-primary" data-save>Speichern</button></td>`;
      const renderActions = () => {
        const role = $('[data-role]', tr).value;
        const perm = row.roles?.[role] || {};
        const box = $('[data-actions]', tr);
        box.innerHTML = (state.data?.permission_actions || []).map((a) => `
          <label class="form-check form-check-inline mb-1 me-2">
            <input class="form-check-input" type="checkbox" data-action="${esc(a.key)}" ${perm[a.key] ? 'checked' : ''}>
            <span class="form-check-label small">${esc(a.label)}</span>
          </label>`).join('');
      };
      $('[data-role]', tr).addEventListener('change', renderActions);
      $('[data-save]', tr).addEventListener('click', async () => {
        const role = $('[data-role]', tr).value;
        const payload = { role, module_code: row.code };
        $$('[data-action]', tr).forEach((cb) => { payload[cb.dataset.action] = cb.checked ? '1' : '0'; });
        try {
          await post('/api/settings/team/permissions/save', payload);
          msg('Rechtematrix gespeichert.');
          await load();
        } catch (e) { msg(e.message, false); }
      });
      renderActions();
      tbody.appendChild(tr);
    });
  }

  function renderActivity() {
    const box = $('#activityFeed');
    if (!box) return;
    const rows = (state.data?.activity || []).filter((a) => tabMatches(`${a.summary} ${a.action} ${a.actor_email} ${a.member_email}`));
    box.innerHTML = rows.length ? '' : '<div class="text-muted">Keine Aktivitäten gefunden.</div>';
    rows.forEach((a) => {
      const item = document.createElement('div');
      item.className = 'border rounded-4 p-3';
      item.innerHTML = `
        <div class="d-flex justify-content-between gap-3 flex-wrap">
          <div>
            <div class="fw-semibold">${esc(a.summary || a.action || '')}</div>
            <div class="small text-muted">${esc(a.actor_email || 'System')} ${a.member_email ? `→ ${esc(a.member_email)}` : ''} · ${esc(a.entity_type || 'event')}</div>
          </div>
          <div class="small text-muted">${fmtDateTime(a.created_at)}</div>
        </div>
        ${a.meta_json ? `<pre class="small mb-0 mt-2" style="white-space:pre-wrap">${esc(JSON.stringify(a.meta_json, null, 2))}</pre>` : ''}`;
      box.appendChild(item);
    });
  }

  async function load() {
    msg('');
    const res = await fetch('/api/settings/team/control');
    const j = await res.json();
    if (!j.ok) throw new Error(j.error || 'Teamdaten konnten nicht geladen werden');
    state.data = j;
    state.roleKeys = Object.keys(j.presets || {});
    setKpis();
    renderMembers();
    renderResponsibilities();
    renderInvites();
    renderApprovals();
    renderPermissions();
    renderActivity();
    renderTabs();
  }

  $('#memberAddForm')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    try {
      const res = await fetch('/api/settings/team/member_add', { method: 'POST', body: fd });
      const j = await res.json();
      if (!j.ok) throw new Error(j.error || 'Mitglied konnte nicht hinzugefügt werden');
      ev.currentTarget.reset();
      msg(j.updated ? 'Mitglied existierte bereits – Daten wurden aktualisiert.' : 'Mitglied hinzugefügt.');
      await load();
    } catch (e) { msg(e.message, false); }
  });

  $('#responsibilityForm')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.currentTarget;
    try {
      await post('/api/settings/team/responsibility/save', Object.fromEntries(new FormData(form).entries()));
      form.reset();
      form.elements.responsibility_id.value = 0;
      form.elements.is_active.checked = true;
      msg('Verantwortung gespeichert.');
      await load();
    } catch (e) { msg(e.message, false); }
  });

  $('#inviteForm')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.currentTarget;
    try {
      const res = await fetch('/api/settings/team/invite_create', { method: 'POST', body: new FormData(form) });
      const j = await res.json();
      if (!j.ok) throw new Error(j.error || 'Einladung konnte nicht erstellt werden');
      form.reset();
      $('#inviteUrlBox').innerHTML = j.invite_url ? `<div class="alert alert-info py-2 mb-0"><div class="fw-semibold">Invite-Link</div><div>${esc(j.invite_url)}</div></div>` : '';
      msg('Einladung erstellt.');
      await load();
    } catch (e) { msg(e.message, false); }
  });

  $('#approvalPolicyForm')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.currentTarget;
    try {
      await post('/api/settings/team/approval_policy/save', Object.fromEntries(new FormData(form).entries()));
      form.reset();
      form.elements.policy_id.value = 0;
      form.elements.currency.value = 'EUR';
      form.elements.is_active.checked = true;
      msg('Approval Policy gespeichert.');
      await load();
    } catch (e) { msg(e.message, false); }
  });

  $('#teamSearch')?.addEventListener('input', (ev) => {
    state.query = ev.currentTarget.value || '';
    renderMembers();
    renderResponsibilities();
    renderInvites();
    renderApprovals();
    renderPermissions();
    renderActivity();
  });
  $('#teamReload')?.addEventListener('click', () => load().catch((e) => msg(e.message, false)));
  $$('[data-tab]', app).forEach((btn) => btn.addEventListener('click', () => {
    state.activeTab = btn.dataset.tab || 'team';
    renderTabs();
  }));

  load().catch((e) => msg(e.message, false));
})();
