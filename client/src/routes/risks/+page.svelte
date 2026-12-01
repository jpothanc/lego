<script lang="ts">
  import DatePicker from '$lib/components/DatePicker.svelte';
  // Risk Explorer — server-side filtering, sorting and paging; the shared
  // DataGrid gives cell selection, copy, CSV, resize and in-place editing.
  // The URL is the state (shareable, drill-down target).
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, ApiError } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import EditCell, { type EditKind } from '$lib/components/EditCell.svelte';
  import FilterMenu from '$lib/components/FilterMenu.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import SearchBox from '$lib/components/SearchBox.svelte';
  import Select from '$lib/components/Select.svelte';
  import Fullscreen from '$lib/components/Fullscreen.svelte';
  import { pushEscape } from '$lib/escape';
  import { readFilters, toQuery, type Filters } from '$lib/filters';
  import { fmtDate, fmtValue, relDays } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { openQuickAdd, quick } from '$lib/quickadd.svelte';
  import { can, cat, myTeams, personName, riskLink, searchPeople, session, sev, stat, tagOf, teamOf, teamOptions, userOptions } from '$lib/session.svelte';
  import { copyText } from '$lib/grid';
  import { askConfirm } from '$lib/confirm.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { FieldDef, Page, Risk, SavedView } from '$lib/types';
  import RiskReviewPane from '$lib/components/RiskReviewPane.svelte';
  import ScoreChip from '$lib/components/ScoreChip.svelte';
  import { band, SCALE, scaleLabel } from '$lib/scoring';

  const meta = $derived(session.meta!);
  type ViewMode = 'grid' | 'review';

  function loadViewMode(): ViewMode {
    try {
      const v = localStorage.getItem('lego.explorer.view');
      if (v === 'grid' || v === 'review') return v;
    } catch { /* ignore */ }
    return 'grid';
  }
  let viewMode = $state<ViewMode>(loadViewMode());
  let selectedId = $state<number | null>(null);
  $effect(() => { try { localStorage.setItem('lego.explorer.view', viewMode); } catch { /* ignore */ } });

  // ── column model ──────────────────────────────────────────────────────
  type Col = GridColumn<Risk> & { custom?: boolean };
  const DEFAULT_COLS = ['risk_key', 'title', 'applications', 'severity_code', 'inherent_score', 'status_code', 'due_date', 'team', 'remediation_owner', 'tags'];
  const allCols = $derived.by<Col[]>(() => {
    const core: Col[] = [
      { key: 'risk_key', label: 'ID', width: 100, sortKey: 'risk_key' },
      { key: 'title', label: 'Title', width: 360, sortKey: 'title' },
      { key: 'applications', label: 'SWCI', width: 150, sortable: false, text: (r) => r.applications.map((a) => a.swci).join(', ') },
      { key: 'severity_code', label: 'Severity', width: 116, sortKey: 'severity', text: (r) => sev(r.severity_code)?.label ?? r.severity_code },
      { key: 'status_code', label: 'Status', width: 160, sortKey: 'status', text: (r) => stat(r.status_code)?.label ?? r.status_code },
      { key: 'category_code', label: 'Category', width: 140, sortKey: 'category', text: (r) => cat(r.category_code)?.label ?? r.category_code },
      { key: 'due_date', label: 'Due', width: 130, sortKey: 'due_date' },
      { key: 'team', label: 'Stream', width: 150, sortKey: 'team', text: (r) => r.team?.name ?? '' },
      { key: 'remediation_owner', label: 'Remediation owner', width: 160, sortKey: 'remediation_owner', text: (r) => personName(r.remediation_owner) },
      { key: 'risk_owner', label: 'Risk owner', width: 140, sortKey: 'risk_owner', text: (r) => personName(r.risk_owner) },
      { key: 'tags', label: 'Tags', width: 220, sortable: false, text: (r) => r.tags.map((t) => tagOf(t)?.label ?? t).join(', ') },
      { key: 'updated_at', label: 'Updated', width: 120, sortKey: 'updated_at', text: (r) => r.updated_at?.slice(0, 10) ?? '' },
      { key: 'created_at', label: 'Raised', width: 120, sortKey: 'created_at', text: (r) => r.created_at?.slice(0, 10) ?? '' },
      { key: 'source_ref', label: 'Source', width: 160, sortable: false },
      { key: 'inherent_score', label: 'Inherent', width: 116, sortKey: 'inherent_score', value: (r) => r.inherent_score, text: (r) => r.inherent_score ? `${r.inherent_score} ${band(r.inherent_score)?.label}` : '' },
      { key: 'residual_score', label: 'Residual', width: 116, sortKey: 'residual_score', value: (r) => r.residual_score, text: (r) => r.residual_score ? `${r.residual_score} ${band(r.residual_score)?.label}` : '' },
      { key: 'likelihood', label: 'Likelihood', width: 130, sortable: false, value: (r) => r.likelihood, text: (r) => r.likelihood ? scaleLabel('likelihood', r.likelihood) : '' },
      { key: 'impact', label: 'Impact', width: 130, sortable: false, value: (r) => r.impact, text: (r) => r.impact ? scaleLabel('impact', r.impact) : '' },
      { key: 'accepted_until', label: 'Accepted until', width: 130, sortKey: 'accepted_until', text: (r) => r.accepted_until ?? '' }
    ];
    const custom: Col[] = meta.fields.filter((f) => f.entity === 'risk' && f.active).map((f) => ({
      key: 'attr.' + f.key, label: f.label, width: 140, sortable: false, custom: true,
      value: (r: Risk) => r.attributes[f.key], text: (r: Risk) => fmtValue(r.attributes[f.key]).replace(/^—$/, '')
    }));
    return [...core, ...custom].map((c) => ({ ...c, editable: (r: Risk) => editable(r, c.key) }));
  });

  function loadCols(): string[] {
    try {
      const v = JSON.parse(localStorage.getItem('lego.explorer.cols') || 'null');
      if (Array.isArray(v) && v.length) {
        // Columns added in later releases appear once in saved layouts (then the
        // user's choice wins): Team (v2), Inherent score (v3).
        const ver = Number(localStorage.getItem('lego.explorer.cols.v')) || 1;
        if (ver < 2 && !v.includes('team')) {
          const at = v.indexOf('remediation_owner');
          v.splice(at >= 0 ? at : v.length, 0, 'team');
        }
        if (ver < 3 && !v.includes('inherent_score')) {
          const at = v.indexOf('severity_code');
          v.splice(at >= 0 ? at + 1 : v.length, 0, 'inherent_score');
        }
        localStorage.setItem('lego.explorer.cols.v', '3');
        return v;
      }
    } catch { /* ignore */ }
    return [...DEFAULT_COLS, ...meta.fields.filter((f) => f.entity === 'risk' && f.show_in_grid && f.active).map((f) => 'attr.' + f.key)];
  }
  let visible = $state<string[]>(loadCols());
  $effect(() => { try { localStorage.setItem('lego.explorer.cols', JSON.stringify(visible)); } catch { /* ignore */ } });
  const cols = $derived(visible.map((k) => allCols.find((c) => c.key === k)).filter(Boolean) as Col[]);

  // ── URL state ─────────────────────────────────────────────────────────
  const sp = $derived(page.url.searchParams);
  const filters = $derived(readFilters(sp));
  const sort = $derived(sp.get('sort') || '-severity,due_date');
  const pageNo = $derived(Number(sp.get('page') || 1));
  const pageSize = $derived(Number(sp.get('page_size') || 100));
  let groupBy = $state<string | null>(null);

  function nav(f: Filters, extra: Record<string, string | number | undefined> = {}) {
    goto('/risks' + toQuery(f, { sort: sort !== '-severity,due_date' ? sort : undefined, page_size: pageSize !== 100 ? pageSize : undefined, ...extra }),
      { replaceState: true, keepFocus: true, noScroll: true });
  }
  function setF(k: string, v: string | string[] | undefined) {
    const f = { ...filters };
    if (v === undefined || v === '' || (Array.isArray(v) && !v.length)) delete f[k]; else f[k] = v;
    nav(f);
  }
  const sel = (k: string) => (filters[k] as string[] | undefined) ?? [];
  const flag = (k: string) => filters[k] === 'true';
  const soon30 = new Date(Date.now() + 30 * 864e5).toISOString().slice(0, 10);

  let qInput = $state('');
  $effect(() => { qInput = (filters.q as string) || ''; });
  let qTimer: ReturnType<typeof setTimeout>;
  function onQ() { clearTimeout(qTimer); qTimer = setTimeout(() => setF('q', qInput.trim()), 300); }

  // ── data ──────────────────────────────────────────────────────────────
  let data = $state<Page<Risk> | null>(null);
  let error = $state<string | null>(null);
  let loading = $state(false);
  let ms = $state<number | null>(null);
  let reloadTick = $state(0);

  $effect(() => {
    void reloadTick; void quick.saved;
    const q = toQuery(filters, { sort, page: pageNo, page_size: pageSize });
    const ctl = new AbortController();
    loading = true;
    api.timed<Page<Risk>>('/api/v1/risks' + q, ctl.signal)
      .then((r) => { data = r.data; ms = r.ms; error = null; })
      .catch((e) => { if (e.name !== 'AbortError') error = e instanceof ApiError ? e.message : String(e); })
      .finally(() => { if (!ctl.signal.aborted) loading = false; });
    return () => ctl.abort();
  });
  const pages = $derived(data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1);
  const items = $derived(data?.items ?? []);

  // Keep selection valid when the page of results changes
  $effect(() => {
    if (!items.length) { selectedId = null; return; }
    if (selectedId == null || !items.some((r) => r.id === selectedId)) {
      selectedId = items[0].id;
    }
  });

  function selectRisk(id: number) { selectedId = id; }
  function reviewNav(delta: number) {
    if (!items.length || selectedId == null) return;
    const i = items.findIndex((r) => r.id === selectedId);
    if (i < 0) return;
    const next = Math.max(0, Math.min(items.length - 1, i + delta));
    selectedId = items[next].id;
    document.getElementById(`review-row-${selectedId}`)?.scrollIntoView({ block: 'nearest' });
  }
  function onReviewKey(e: KeyboardEvent) {
    if (viewMode !== 'review') return;
    const t = e.target as HTMLElement | null;
    if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return;
    if (e.key === 'ArrowDown' || e.key === 'j') { e.preventDefault(); reviewNav(1); }
    else if (e.key === 'ArrowUp' || e.key === 'k') { e.preventDefault(); reviewNav(-1); }
    else if (e.key === 'Enter' && selectedId != null) {
      e.preventDefault();
      window.location.href = `/risks/${selectedId}`;
    }
  }
  function onReviewChanged(r: Risk) {
    if (!data) return;
    data = { ...data, items: data.items.map((x) => (x.id === r.id ? r : x)) };
  }

  // ── in-place editing (double-click / F2 / Enter on an editable cell) ──
  let gridRef = $state<{ focusGrid: () => void } | null>(null);
  let editing = $state<{ id: number; key: string } | null>(null);
  let savingCell = $state<string | null>(null);
  let flash = $state<string | null>(null);
  const INLINE_TYPES = ['text', 'number', 'date', 'boolean', 'dropdown', 'url', 'user'];

  function fieldDef(key: string): FieldDef | undefined {
    return key.startsWith('attr.') ? meta.fields.find((f) => f.entity === 'risk' && f.key === key.slice(5)) : undefined;
  }
  function transitionsFor(r: Risk) {
    return meta.transitions.filter((t) => t.from_status === r.status_code && (!t.permission || can(t.permission))
      && meta.statuses.some((s) => s.code === t.to_status && s.active));
  }
  function editable(r: Risk, key: string): boolean {
    if (key === 'status_code') return can('risk.transition') && transitionsFor(r).length > 0;
    if (!can('risk.update')) return false;
    if (['severity_code', 'category_code', 'due_date', 'remediation_owner', 'risk_owner', 'source_ref', 'team', 'likelihood', 'impact'].includes(key)) return true;
    const fd = fieldDef(key);
    return !!fd && fd.active && INLINE_TYPES.includes(fd.data_type) && (!fd.categories || fd.categories.includes(r.category_code));
  }
  function editorFor(r: Risk, key: string): { kind: EditKind; value: any; allowCustom?: boolean; options?: { value: string; label: string; color?: string | null; hint?: string }[] } {
    switch (key) {
      case 'team':
        return { kind: 'select', value: r.assigned_team_id ? String(r.assigned_team_id) : '',
          options: [{ value: '', label: '— no team —' }, ...teamOptions(r.assigned_team_id)] };
      case 'remediation_owner': case 'risk_owner':
        return { kind: 'select', value: (r as any)[key] ?? '', allowCustom: true,
          options: [{ value: '', label: key === 'remediation_owner' ? '— unassigned —' : '— none —' }, ...userOptions((r as any)[key])] };
      case 'severity_code': return { kind: 'select', value: r.severity_code, options: meta.severities.filter((s) => s.active || s.code === r.severity_code).map((s) => ({ value: s.code, label: s.label, color: s.color })) };
      case 'category_code': return { kind: 'select', value: r.category_code, options: meta.categories.filter((c) => c.active || c.code === r.category_code).map((c) => ({ value: c.code, label: c.label })) };
      case 'status_code': return { kind: 'select', value: r.status_code, options: [
        { value: r.status_code, label: (stat(r.status_code)?.label ?? r.status_code) + ' (current)', color: stat(r.status_code)?.color },
        ...transitionsFor(r).map((t) => ({ value: t.to_status, label: (t.label || stat(t.to_status)?.label || t.to_status) + ' → ' + (stat(t.to_status)?.label ?? ''), color: stat(t.to_status)?.color }))] };
      case 'due_date': return { kind: 'date', value: r.due_date ?? '' };
      case 'likelihood': case 'impact':
        return { kind: 'select', value: (r as any)[key] ? String((r as any)[key]) : '',
          options: [{ value: '', label: '— not scored —' }, ...[...SCALE].reverse().map((n) => ({ value: String(n), label: scaleLabel(key, n) }))] };
    }
    const fd = fieldDef(key);
    if (fd) {
      const v = r.attributes[fd.key];
      if (fd.data_type === 'dropdown') return { kind: 'select', value: v ?? '', options: [{ value: '', label: '— none —' }, ...fd.options.map((o) => ({ value: o.value, label: o.label || o.value, color: o.color }))] };
      if (fd.data_type === 'boolean') return { kind: 'bool', value: !!v };
      if (fd.data_type === 'number') return { kind: 'number', value: v ?? '' };
      if (fd.data_type === 'date') return { kind: 'date', value: v ?? '' };
      return { kind: 'text', value: v ?? '' };
    }
    return { kind: 'text', value: (r as any)[key] ?? '' };
  }
  function endEdit() { editing = null; queueMicrotask(() => gridRef?.focusGrid()); }
  function replaceRow(updated: Risk) {
    if (!data) return;
    const i = data.items.findIndex((x) => x.id === updated.id);
    if (i >= 0) data.items[i] = updated;
  }

  let prompt = $state<{ r: Risk; key: string; value: any; title: string; needReason: boolean; needEvidence: boolean } | null>(null);
  let promptReason = $state('');
  let promptEvidence = $state('');

  async function saveCell(r: Risk, key: string, value: any) {
    endEdit();
    if (key === 'status_code') {
      const t = transitionsFor(r).find((x) => x.to_status === value);
      if (!t) return;
      if (t.requires_approval || t.requires_expiry) {
        // Approver / end date are picked on the risk page.
        goto(`/risks/${r.id}?move=${encodeURIComponent(value)}`);
        return;
      }
      if (t.requires_reason || t.requires_evidence) {
        promptReason = ''; promptEvidence = '';
        prompt = { r, key, value, title: t.label || ('Move to ' + (stat(value)?.label ?? value)), needReason: t.requires_reason, needEvidence: t.requires_evidence };
        return;
      }
      return send(r, key, value);
    }
    if (key === 'due_date' && meta.policy.require_reason_on_due_date_extension && r.due_date && (!value || value > r.due_date)) {
      promptReason = ''; promptEvidence = '';
      prompt = { r, key, value, title: 'Why is the due date moving out?', needReason: true, needEvidence: false };
      return;
    }
    return send(r, key, value);
  }
  async function send(r: Risk, key: string, value: any, reason?: string, evidence?: string) {
    const cellId = `${r.id}:${key}`;
    savingCell = cellId;
    try {
      let updated: Risk;
      if (key === 'status_code') {
        updated = await api.post<Risk>(`/api/v1/risks/${r.id}/transition`, { to_status: value, version: r.version, reason, evidence });
      } else {
        const body: Record<string, any> = { version: r.version, reason };
        if (key.startsWith('attr.')) body.attributes = { [key.slice(5)]: value };
        else if (key === 'team') body.assigned_team_id = value ? Number(value) : null;
        else if (key === 'likelihood' || key === 'impact') body[key] = value ? Number(value) : null;
        else body[key] = value;
        updated = await api.patch<Risk>(`/api/v1/risks/${r.id}`, body);
      }
      replaceRow(updated);
      prompt = null;
      flash = cellId; setTimeout(() => { if (flash === cellId) flash = null; }, 1200);
    } catch (e) {
      if (e instanceof ApiError) {
        if (e.status === 409) { toast(e.message, 'error', 6000); reloadTick++; prompt = null; }
        else if (prompt && (e.fieldErrors.reason || e.fieldErrors.evidence)) toast(Object.values(e.fieldErrors)[0], 'error');
        else { toast(Object.values(e.fieldErrors)[0] ?? e.message, 'error', 6000); prompt = null; }
      } else toast(String(e), 'error');
    } finally { savingCell = null; }
  }

  // ── sharing + row context menu ───────────────────────────────────────
  async function shareView() {
    const ok = await copyText(location.href);
    toast(ok ? 'Link to this view copied — anyone with access sees the same filters' : 'Copy failed', ok ? 'ok' : 'error', 3500);
  }
  async function copyLink(r: Risk) {
    const ok = await copyText(riskLink(r.risk_key));
    toast(ok ? `Link to ${r.risk_key} copied` : 'Copy failed', ok ? 'ok' : 'error', 2500);
  }
  let teamPick = $state<{ r: Risk; value: string | null } | null>(null);
  function rowMenu(r: Risk) {
    const items: { label: string; hint?: string; act: () => void; sep?: boolean; disabled?: boolean; head?: boolean }[] = [
      { label: 'Open', hint: 'Enter', act: () => goto(`/risks/${r.id}`) },
      { label: 'Open in new tab', act: () => window.open(`/risks/${r.id}`, '_blank') },
      { label: 'Copy link', act: () => copyLink(r) },
      { label: 'Copy ID  ' + r.risk_key, act: () => copyText(r.risk_key).then(() => toast('Copied ' + r.risk_key, 'ok', 1500)) },
      { label: 'Follow (changes to my inbox)', act: () => api.post(`/api/v1/risks/${r.id}/follow`, {})
          .then(() => toast(`Following ${r.risk_key}`, 'ok', 2000)).catch((e) => toast(e.message, 'error')) }
    ];
    if (can('risk.update')) {
      const me = session.me?.user_id;
      items.push({ label: 'Assignment', act: () => {}, head: true, sep: true });
      if (me && r.remediation_owner !== me) items.push({ label: 'Assign to me', act: () => send(r, 'remediation_owner', me) });
      items.push({ label: r.team ? `Move stream (${r.team.name})…` : 'Put in a stream…', act: () => (teamPick = { r, value: r.assigned_team_id ? String(r.assigned_team_id) : null }) });
      for (const tid of myTeams.ids) {
        const t = teamOf(tid);
        if (t && t.active && r.assigned_team_id !== tid) items.push({ label: `Send to ${t.name}`, act: () => send(r, 'team', String(tid)) });
      }
      if (r.remediation_owner) items.push({ label: 'Unassign person', act: () => send(r, 'remediation_owner', null) });
    }
    const moves = can('risk.transition') ? transitionsFor(r) : [];
    if (moves.length) {
      items.push({ label: 'Move to', act: () => {}, head: true, sep: true });
      for (const t of moves) items.push({ label: (t.label || stat(t.to_status)?.label || t.to_status) + ' → ' + (stat(t.to_status)?.label ?? ''), act: () => saveCell(r, 'status_code', t.to_status) });
    }
    if (can('risk.update')) {
      const sevs = meta.severities.filter((s) => s.active && s.code !== r.severity_code);
      if (sevs.length) {
        items.push({ label: 'Severity', act: () => {}, head: true, sep: true });
        for (const s of sevs) items.push({ label: s.label, act: () => send(r, 'severity_code', s.code) });
      }
    }
    if (can('risk.archive') || can('risk.update')) {
      items.push({
        label: 'Archive…', sep: true,
        act: async () => {
          if (!await askConfirm({
            title: `Archive ${r.risk_key}`,
            message: 'Move this risk to the archive?',
            detail: 'Admins can restore it from Administration → Archive.',
            tone: 'warn',
            confirmLabel: 'Archive risk',
          })) return;
          try {
            await api.del(`/api/v1/risks/${r.id}`);
            if (data) data = { ...data, items: data.items.filter((x) => x.id !== r.id), total: Math.max(0, data.total - 1) };
            toast(`${r.risk_key} archived`);
          } catch (e) {
            toast(e instanceof ApiError ? e.message : String(e), 'error');
          }
        },
      });
    }
    return items;
  }

  // ── grouping (current page) ──────────────────────────────────────────
  const GROUPS: Record<string, { label: string; get: (r: Risk) => string }> = {
    severity_code: { label: 'Severity', get: (r) => sev(r.severity_code)?.label ?? r.severity_code },
    status_code: { label: 'Status', get: (r) => stat(r.status_code)?.label ?? r.status_code },
    category_code: { label: 'Category', get: (r) => cat(r.category_code)?.label ?? r.category_code },
    swci: { label: 'Primary SWCI', get: (r) => r.applications[0] ? `${r.applications[0].swci} · ${r.applications[0].name}` : '—' },
    remediation_owner: { label: 'Remediation owner', get: (r) => r.remediation_owner ? personName(r.remediation_owner) : 'Unassigned' },
    team: { label: 'Stream', get: (r) => r.team?.name ?? 'No stream' }
  };
  const groupFn = $derived(groupBy && GROUPS[groupBy] ? GROUPS[groupBy].get : undefined);

  // ── selection + bulk ─────────────────────────────────────────────────
  let selected = $state<(string | number)[]>([]);
  $effect(() => { void filters; void pageNo; selected = []; });

  let bulkOpen = $state(false);
  let bulk = $state<{ remediation_owner: string; severity_code: string | null; due_date: string; add_tag: string | null; reason: string; team: string | null }>(
    { remediation_owner: '', severity_code: null, due_date: '', add_tag: null, reason: '', team: null });
  let bulkErr = $state<Record<string, string>>({});
  let bulkBusy = $state(false);
  async function applyBulk() {
    bulkBusy = true; bulkErr = {};
    const set: Record<string, string> = {};
    if (bulk.remediation_owner) set.remediation_owner = bulk.remediation_owner;
    if (bulk.severity_code) set.severity_code = bulk.severity_code;
    if (bulk.due_date) set.due_date = bulk.due_date;
    if (bulk.team) (set as any).assigned_team_id = Number(bulk.team);
    try {
      const r = await api.post<{ updated: number }>('/api/v1/risks/bulk', {
        ids: selected, set, add_tags: bulk.add_tag ? [bulk.add_tag] : [], reason: bulk.reason || undefined });
      toast(`Updated ${r.updated} of ${selected.length} risks`);
      bulkOpen = false; bulk = { remediation_owner: '', severity_code: null, due_date: '', add_tag: null, reason: '', team: null };
      reloadTick++;
    } catch (e) {
      if (e instanceof ApiError) { bulkErr = e.fieldErrors; if (!Object.keys(bulkErr).length) toast(e.message, 'error'); }
    } finally { bulkBusy = false; }
  }

  // ── saved views ──────────────────────────────────────────────────────
  let views = $state<SavedView[]>([]);
  let viewMenu = $state(false);
  let saveOpen = $state(false);
  let viewName = $state('');
  let viewShared = $state(false);
  async function loadViews() { try { views = (await api.get<{ items: SavedView[] }>('/api/v1/views')).items; } catch { views = []; } }
  $effect(() => { loadViews(); });
  function applyView(v: SavedView) {
    viewMenu = false;
    if (Array.isArray(v.definition.columns) && v.definition.columns.length) visible = v.definition.columns;
    groupBy = v.definition.group_by || null;
    goto('/risks' + toQuery(v.definition.filters || {}, { sort: v.definition.sort }), { replaceState: true });
  }
  async function saveView() {
    try {
      await api.post('/api/v1/views', { name: viewName, shared: viewShared,
        definition: { filters, sort, columns: visible, group_by: groupBy || undefined } });
      toast(`Saved view “${viewName}”`); saveOpen = false; viewName = ''; loadViews();
    } catch (e) { toast((e as Error).message, 'error'); }
  }
  async function deleteView(v: SavedView) {
    try { await api.del(`/api/v1/views/${v.id}`); loadViews(); } catch (e) { toast((e as Error).message, 'error'); }
  }

  let colsOpen = $state(false);
  function toggleCol(k: string) { visible = visible.includes(k) ? visible.filter((x) => x !== k) : [...visible, k]; }
  function moveCol(k: string, d: number) {
    const i = visible.indexOf(k); const j = i + d;
    if (i < 0 || j < 0 || j >= visible.length) return;
    const v = [...visible]; [v[i], v[j]] = [v[j], v[i]]; visible = v;
  }
  $effect(() => { if (viewMenu || colsOpen) return pushEscape(() => { viewMenu = false; colsOpen = false; }); });
  function closeMenus(e: MouseEvent) {
    const t = e.target as HTMLElement;
    if (!t.closest('.menu-wrap')) { viewMenu = false; colsOpen = false; }
  }

  const attrFilters = $derived(meta.fields.filter((f) => f.entity === 'risk' && f.active && f.filterable &&
    ['dropdown', 'multiselect', 'boolean'].includes(f.data_type)));
  const exportHref = (fmt: string) => api.href('/api/v1/risks/export' + toQuery(filters, { sort, format: fmt, columns: visible.join(',') }));
  const activeCount = $derived(Object.keys(filters).filter((k) => k !== 'q').length);
  const mine = $derived(flag('mine'));
  const EXTRA_KEYS = ['closed_within', 'application_id', 'owner', 'risk_owner', 'remediation_owner', 'region', 'business_area', 'due_from', 'due_to',
    'likelihood', 'impact', 'residual_likelihood', 'residual_impact', 'score_min', 'residual_min', 'unscored', 'accepted_within'];

  // ── due horizon slider (0–30 → due_within) ────────────────────────────
  const DUE_MAX = 30;
  const DUE_PRESETS = [0, 7, 14, 30];
  let dueSlide = $state<number | null>(null); // local while dragging; null = follow URL
  let dueTimer: ReturnType<typeof setTimeout> | undefined;
  const dueActive = $derived(filters.due_within !== undefined && filters.due_within !== '');
  const dueValue = $derived(dueSlide ?? (dueActive ? Number(filters.due_within) : DUE_MAX));
  const dueLabel = $derived(
    !dueActive && dueSlide === null
      ? 'Any due date'
      : dueValue === 0
        ? 'Due today'
        : `Due within ${dueValue} day${dueValue === 1 ? '' : 's'}`
  );

  function applyDue(days: number | null, immediate = false) {
    clearTimeout(dueTimer);
    dueTimer = undefined;
    const go = () => {
      dueTimer = undefined;
      const f = { ...filters };
      delete f.overdue; // mutually exclusive with due window
      if (days === null) {
        delete f.due_within;
        dueSlide = null;
      } else {
        f.due_within = String(days);
        f.open = 'true';
        dueSlide = days;
      }
      // Prefer due-date order when engaging the horizon.
      const nextSort = days !== null && (!sort || sort === '-severity,due_date') ? 'due_date' : sort;
      goto('/risks' + toQuery(f, {
        sort: nextSort && nextSort !== '-severity,due_date' ? nextSort : undefined,
        page_size: pageSize !== 100 ? pageSize : undefined,
        page: undefined,
      }), { replaceState: true, keepFocus: true, noScroll: true });
    };
    if (immediate) go();
    else dueTimer = setTimeout(go, 120);
  }
  function onDueInput(e: Event) {
    const n = Number((e.target as HTMLInputElement).value);
    dueSlide = n;
    applyDue(n);
  }
  function onDueCommit() {
    if (dueSlide === null) return;
    applyDue(dueSlide, true);
  }
  $effect(() => {
    // Re-sync local thumb when URL changes from elsewhere (chips, Clear, drill-in).
    void filters.due_within;
    if (dueTimer) return;
    dueSlide = null;
  });
</script>

<svelte:window onmousedown={closeMenus} />

<div class="page">
  <div class="page-head">
    <div>
      <h1>{mine ? 'My work (Explorer)' : 'Risk Explorer'}</h1>
      <div class="sub">
        {#if data}{data.total.toLocaleString()} risk{data.total === 1 ? '' : 's'}{#if ms !== null}&nbsp;· {ms} ms{/if}{:else}&nbsp;{/if}
        {#if mine}· where you are the risk or remediation owner{/if}
      </div>
    </div>
    <div class="row">
      <div class="menu-wrap">
        <button class="btn sm" onclick={() => (viewMenu = !viewMenu)}><Icon name="layers" size={14} />Views<Icon name="chevronDown" size={13} /></button>
        {#if viewMenu}
          <div class="pop">
            {#each views as v (v.id)}
              <div class="view-row">
                <button class="linkish" onclick={() => applyView(v)}>{v.name}</button>
                {#if v.shared}<span class="chip">shared</span>{/if}
                {#if v.mine}<button class="btn ghost sm" title="Delete view" onclick={() => deleteView(v)}><Icon name="trash" size={13} /></button>{/if}
              </div>
            {:else}<div class="muted small pad">No saved views yet.</div>{/each}
            <button class="btn sm wide" onclick={() => { viewMenu = false; saveOpen = true; }}><Icon name="save" size={13} />Save current view…</button>
          </div>
        {/if}
      </div>
      <div class="menu-wrap">
        <button class="btn sm" onclick={() => (colsOpen = !colsOpen)}><Icon name="columns" size={14} />Columns</button>
        {#if colsOpen}
          <div class="pop cols">
            {#each allCols as c (c.key)}
              <div class="col-row">
                <label><input type="checkbox" checked={visible.includes(c.key)} onchange={() => toggleCol(c.key)} />
                  {c.label}{#if c.custom}<span class="chip">custom</span>{/if}</label>
                {#if visible.includes(c.key)}
                  <span class="arrows"><button class="btn ghost sm" onclick={() => moveCol(c.key, -1)} aria-label="Move left">↑</button>
                    <button class="btn ghost sm" onclick={() => moveCol(c.key, 1)} aria-label="Move right">↓</button></span>
                {/if}
              </div>
            {/each}
            <button class="btn ghost sm wide" onclick={() => (visible = [...DEFAULT_COLS])}>Reset columns</button>
          </div>
        {/if}
      </div>
      <a class="btn sm" href={exportHref('csv')} download title="All matching risks, not just this page"><Icon name="download" size={14} />Export CSV</a>
      <a class="btn sm" href={exportHref('xlsx')} download title="All matching risks, not just this page"><Icon name="download" size={14} />Excel</a>
    </div>
  </div>

  <Fullscreen title={mine ? 'My work (Explorer)' : 'Risk Explorer'}>
    {#snippet children(full, toggle)}
  <div class="toolbar card">
    <SearchBox bind:value={qInput} oninput={onQ} onclear={() => { clearTimeout(qTimer); setF('q', ''); }}
      placeholder="Keyword: title, ID, SWCI, owner, CVE…" ariaLabel="Keyword" size="sm" />
    <FilterMenu label="Status" selected={sel('status')} onchange={(v) => setF('status', v)}
      options={meta.statuses.map((s) => ({ value: s.code, label: s.label, color: s.color }))} />
    <FilterMenu label="Severity" selected={sel('severity')} onchange={(v) => setF('severity', v)}
      options={meta.severities.map((s) => ({ value: s.code, label: s.label, color: s.color }))} />
    <FilterMenu label="Category" selected={sel('category')} onchange={(v) => setF('category', v)}
      options={meta.categories.map((c) => ({ value: c.code, label: c.label }))} />
    <FilterMenu label="Stream" selected={sel('team')} onchange={(v) => setF('team', v)}
      options={[...(session.meta?.teams ?? []).map((t) => ({ value: String(t.id), label: t.name, color: t.color })), { value: 'none', label: 'No stream' }]} />
    <FilterMenu label="Tag" selected={sel('tag')} onchange={(v) => setF('tag', v)}
      options={meta.tags.map((t) => ({ value: t.code, label: t.label, color: t.color }))} />
    <FilterMenu label="Initiative" selected={sel('initiative')} onchange={(v) => setF('initiative', v)}
      options={(meta.initiatives ?? []).filter((i) => i.active !== false).map((i) => ({ value: String(i.id), label: i.name, color: i.color }))} />
    {#each attrFilters as f (f.key)}
      <FilterMenu label={f.label} selected={sel('attr.' + f.key)} onchange={(v) => setF('attr.' + f.key, v)}
        options={f.data_type === 'boolean' ? [{ value: 'true', label: 'Yes' }, { value: 'false', label: 'No' }]
          : f.options.map((o) => ({ value: o.value, label: o.label || o.value }))} />
    {/each}
    <span class="sep"></span>
    {#each [['open', 'Open'], ['overdue', 'Overdue'], ['unassigned', 'Unassigned'], ['mine', 'Mine'], ...(myTeams.ids.length ? [['my_teams', 'My streams']] : []), ['awaiting_approval', 'Awaiting approval']] as [k, l]}
      <button class="btn sm toggle" class:on={flag(k)} onclick={() => setF(k, flag(k) ? undefined : 'true')}>{l}</button>
    {/each}
    <button class="btn sm toggle" class:on={filters.score_min === '15'} title="Inherent score 15 or more (likelihood × impact)"
      onclick={() => setF('score_min', filters.score_min === '15' ? undefined : '15')}>Score ≥ 15</button>
    <div class="grp"><Select size="sm" bind:value={groupBy} placeholder="Group by…" clearable label="Group by"
      options={Object.entries(GROUPS).map(([k, g]) => ({ value: k, label: 'Group: ' + g.label }))} /></div>
    {#if activeCount || filters.q}<button class="btn ghost sm" onclick={() => goto('/risks', { replaceState: true })}>Clear all</button>{/if}
    <span class="spacer"></span>
    <div class="seg" role="group" aria-label="Layout">
      <button type="button" class:on={viewMode === 'grid'} onclick={() => (viewMode = 'grid')} title="Full data grid">Grid</button>
      <button type="button" class:on={viewMode === 'review'} onclick={() => (viewMode = 'review')} title="List on the left, detail on the right">Quick review</button>
    </div>
    <button class="btn sm" onclick={shareView} title="Copy a link to this exact view (filters, sort)"><Icon name="link" size={14} />Share view</button>
    {#if !full}<button class="btn sm" onclick={toggle} title="Full screen — filters, grid and paging (Esc to exit)"><Icon name="maximize" size={14} />Full screen</button>{/if}
  </div>

  <div class="due-horizon card" class:on={dueActive || dueSlide !== null}>
    <div class="due-left">
      <Icon name="clock" size={15} />
      <div class="due-copy">
        <strong>{dueLabel}</strong>
        <span class="muted">Open items with a due date in this window</span>
      </div>
    </div>
    <div class="due-mid">
      <input
        class="due-range"
        type="range"
        min="0"
        max={DUE_MAX}
        step="1"
        value={dueValue}
        aria-label="Due within days"
        style={`--pct:${(dueValue / DUE_MAX) * 100}%`}
        oninput={onDueInput}
        onchange={onDueCommit}
      />
      <div class="due-scale" aria-hidden="true">
        <span>0</span><span>7</span><span>14</span><span>21</span><span>30</span>
      </div>
    </div>
    <div class="due-presets">
      {#each DUE_PRESETS as d}
        <button
          type="button"
          class="preset"
          class:on={(dueActive || dueSlide !== null) && dueValue === d}
          onclick={() => applyDue(d, true)}
        >{d === 0 ? 'Today' : `${d}d`}</button>
      {/each}
      <button type="button" class="preset clear" disabled={!dueActive && dueSlide === null} onclick={() => applyDue(null, true)}>Any</button>
    </div>
  </div>

  {#if Object.keys(filters).some((k) => EXTRA_KEYS.includes(k))}
    <div class="active-chips">
      {#each Object.entries(filters) as [k, v]}
        {#if EXTRA_KEYS.includes(k)}
          <span class="chip accent">{k.replace(/_/g, ' ')}: {Array.isArray(v) ? v.join(', ') : v}
            <button class="x" onclick={() => setF(k, undefined)} aria-label="Remove filter">×</button></span>
        {/if}
      {/each}
    </div>
  {/if}

  {#if selected.length && can('risk.update')}
    <div class="bulkbar">
      <b>{selected.length} selected</b>
      <button class="btn sm primary" onclick={() => (bulkOpen = true)}><Icon name="edit" size={13} />Bulk update…</button>
      <button class="btn ghost sm" onclick={() => (selected = [])}>Clear selection</button>
    </div>
  {/if}

  {#if viewMode === 'review'}
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
    <div class="review-split card" style="height:{full ? 'calc(100vh - 250px)' : 'calc(100vh - 330px)'}"
      tabindex="0" onkeydown={onReviewKey} role="region" aria-label="Quick review">
      <aside class="review-list">
        {#if error}
          <div class="empty"><strong>Couldn't load risks</strong>{error}</div>
        {:else if !data}
          <div class="pad">{#each Array(8) as _}<div class="skeleton" style="height:48px;margin-bottom:6px"></div>{/each}</div>
        {:else if !items.length}
          <div class="empty"><strong>No risks match</strong>Try removing a filter.</div>
        {:else}
          <div class="review-list-head muted small">
            {items.length} on this page
            <span class="hint-keys"><kbd>↑</kbd><kbd>↓</kbd> / <kbd>j</kbd><kbd>k</kbd></span>
          </div>
          <ul class="review-rows">
            {#each items as r (r.id)}
              <li>
                <button type="button" id={`review-row-${r.id}`} class="review-row" class:on={selectedId === r.id} class:late={r.is_overdue}
                  onclick={() => selectRisk(r.id)} ondblclick={() => goto(`/risks/${r.id}`)}>
                  <div class="rr-top">
                    <span class="mono key">{r.risk_key}</span>
                    <Badge kind="severity" code={r.severity_code} />
                    <Badge kind="status" code={r.status_code} />
                    <span class="due" class:late={r.is_overdue} class:soon={r.days_to_due !== null && r.days_to_due >= 0 && r.days_to_due <= 7}>
                      {fmtDate(r.due_date)}{#if r.days_to_due !== null}<small>{relDays(r.days_to_due)}</small>{/if}
                    </span>
                  </div>
                  <div class="rr-title">{r.title}</div>
                  <div class="rr-meta muted small">
                    {#if r.applications[0]}{r.applications[0].swci} · {/if}
                    {#if r.team}{r.team.name} · {/if}
                    {personName(r.remediation_owner) || 'unassigned'}
                  </div>
                </button>
              </li>
            {/each}
          </ul>
          <div class="pager compact">
            <button class="btn sm" disabled={pageNo <= 1} onclick={() => nav(filters, { page: pageNo - 1 })}>Prev</button>
            <span class="small">{pageNo}/{pages}</span>
            <button class="btn sm" disabled={pageNo >= pages} onclick={() => nav(filters, { page: pageNo + 1 })}>Next</button>
          </div>
        {/if}
      </aside>
      <div class="review-detail">
        <RiskReviewPane riskId={selectedId} onchanged={onReviewChanged} />
      </div>
    </div>
  {:else}
  <div class="card table-card">
    {#if error}
      <div class="empty"><strong>Couldn't load risks</strong>{error}</div>
    {:else if !data}
      <div style="padding:14px">{#each Array(10) as _}<div class="skeleton" style="height:26px;margin-bottom:6px"></div>{/each}</div>
    {:else}
      <DataGrid bind:this={gridRef} rows={data.items} columns={cols} rowKey={(r) => r.id} mode="server" {sort}
        onsort={(s) => nav(filters, { sort: s || undefined, page: undefined })}
        selectable={can('risk.update')} bind:selected {loading} groupBy={groupFn}
        onrowopen={(r) => goto(`/risks/${r.id}`)} onedit={(r, c) => (editing = { id: r.id, key: c.key })} {rowMenu}
        exportName="lego-risks-page" storageKey="explorer" height={full ? 'calc(100vh - 250px)' : 'calc(100vh - 330px)'} fullscreen={false} countLabel="on this page"
        >
        {#snippet toolbar()}
          <span class="hint"><kbd>Dbl-click</kbd>/<kbd>F2</kbd> edit · <kbd>Enter</kbd> open · drag or <kbd>Shift</kbd> to select · <kbd>Ctrl+C</kbd> copy · right-click for more</span>
        {/snippet}
        {#snippet empty()}
          <strong>No risks match</strong>Try removing a filter{#if can('risk.create')}, or <button class="linkbtn" onclick={() => openQuickAdd()}>add a risk</button>{/if}.
        {/snippet}
        {#snippet cell(r: Risk, c: GridColumn<Risk>)}
          {@const id = `${r.id}:${c.key}`}
          {#if editing?.id === r.id && editing?.key === c.key}
            {@const ed = editorFor(r, c.key)}
            <EditCell kind={ed.kind} value={ed.value} options={ed.options} allowCustom={ed.allowCustom}
              onsave={(v) => saveCell(r, c.key, v)} oncancel={endEdit} />
          {:else}
            <span class="cv" class:saving={savingCell === id} class:flash={flash === id}>
              {#if c.key === 'risk_key'}<a class="mono key" href="/risks/{r.id}">{r.risk_key}</a>
              {:else if c.key === 'title'}<a class="title" href="/risks/{r.id}" title={r.title}>{r.title}</a>
              {:else if c.key === 'applications'}
                {#each r.applications.slice(0, 2) as a}<a class="chip mono" href="/applications/{a.id}" title={a.name}>{a.swci}</a> {/each}
                {#if r.applications.length > 2}<span class="muted small">+{r.applications.length - 2}</span>{/if}
              {:else if c.key === 'severity_code'}<Badge kind="severity" code={r.severity_code} />
              {:else if c.key === 'status_code'}<Badge kind="status" code={r.status_code} />
              {:else if c.key === 'category_code'}{cat(r.category_code)?.label ?? r.category_code}
              {:else if c.key === 'due_date'}
                <span class="due" class:late={r.is_overdue} class:soon={r.days_to_due !== null && r.days_to_due >= 0 && r.days_to_due <= 7}>
                  {fmtDate(r.due_date)}{#if r.days_to_due !== null}<small>{relDays(r.days_to_due)}</small>{/if}</span>
              {:else if c.key === 'tags'}
                <span class="tags">{#each r.tags.slice(0, 3) as t}<Badge kind="tag" code={t} />{/each}
                  {#if r.tags.length > 3}<span class="muted small">+{r.tags.length - 3}</span>{/if}</span>
              {:else if c.key === 'remediation_owner'}{#if r.remediation_owner}<span title={r.remediation_owner}>{personName(r.remediation_owner)}</span>{:else}<span class="chip warn">unassigned</span>{/if}
              {:else if c.key === 'team'}{#if r.team}<span class="teampill" style="--c:{r.team.color ?? '#9ca3af'}">{r.team.name}</span>{:else}<span class="muted">—</span>{/if}
              {:else if c.key === 'risk_owner'}<span title={r.risk_owner ?? ''}>{personName(r.risk_owner)}</span>
              {:else if c.key === 'inherent_score'}<ScoreChip score={r.inherent_score} />
              {:else if c.key === 'residual_score'}<ScoreChip score={r.residual_score} />
              {:else if c.key === 'likelihood' || c.key === 'impact'}{#if (r as any)[c.key]}{scaleLabel(c.key, (r as any)[c.key])}{:else}<span class="muted">—</span>{/if}
              {:else if c.key === 'accepted_until'}{#if r.accepted_until}<span class:soonacc={r.accepted_until <= soon30}>{fmtDate(r.accepted_until)}</span>{:else}<span class="muted">—</span>{/if}
              {:else if c.key === 'updated_at' || c.key === 'created_at'}<span class="muted">{fmtDate(r[c.key])}</span>
              {:else if c.key.startsWith('attr.')}{fmtValue(r.attributes[c.key.slice(5)])}
              {:else}{fmtValue((r as any)[c.key])}{/if}
            </span>
          {/if}
        {/snippet}
      </DataGrid>
      <div class="pager">
        <span class="muted small">{data.total ? (data.page - 1) * data.page_size + 1 : 0}–{Math.min(data.total, data.page * data.page_size)} of {data.total.toLocaleString()}</span>
        <span class="spacer"></span>
        <div class="ps"><Select size="sm" value={String(pageSize)} label="Rows per page"
          options={[50, 100, 250, 500].map((n) => ({ value: String(n), label: `${n} / page` }))}
          onchange={(v) => nav(filters, { page_size: v ?? undefined, page: undefined })} /></div>
        <button class="btn sm" disabled={pageNo <= 1} onclick={() => nav(filters, { page: pageNo - 1 })}>Prev</button>
        <span class="small">Page {pageNo} of {pages}</span>
        <button class="btn sm" disabled={pageNo >= pages} onclick={() => nav(filters, { page: pageNo + 1 })}>Next</button>
      </div>
    {/if}
  </div>
  {/if}
    {/snippet}
  </Fullscreen>
</div>

{#if teamPick}
  <Modal title={`Assign ${teamPick.r.risk_key} to a team`} onclose={() => (teamPick = null)} width={420}>
    <p class="muted small">{teamPick.r.title}</p>
    <div class="field">Stream<div class="mt"><Select bind:value={teamPick.value} options={teamOptions(teamPick.r.assigned_team_id)} clearable autoOpen placeholder="No stream" /></div></div>
    {#snippet footer()}
      <button class="btn" onclick={() => (teamPick = null)}>Cancel</button>
      <button class="btn primary" onclick={() => { const t = teamPick!; teamPick = null; send(t.r, 'team', t.value); }}>Assign</button>
    {/snippet}
  </Modal>
{/if}

{#if prompt}
  <Modal title={prompt.title} onclose={() => (prompt = null)} width={460}>
    <p class="muted small">{prompt.r.risk_key} · {prompt.r.title}</p>
    {#if prompt.key === 'due_date'}
      <p class="small">Due date {fmtDate(prompt.r.due_date)} → <b>{prompt.value ? fmtDate(prompt.value) : 'none'}</b>. The reason is kept in the audit trail.</p>
    {/if}
    {#if prompt.needReason}
      <label class="field">Reason <span class="req">*</span>
        <!-- svelte-ignore a11y_autofocus -->
        <textarea bind:value={promptReason} rows="3" autofocus></textarea></label>
    {/if}
    {#if prompt.needEvidence}
      <label class="field" style="margin-top:10px">Evidence <span class="req">*</span>
        <textarea bind:value={promptEvidence} rows="3" placeholder="Link to test results, approval, change record…"></textarea></label>
    {/if}
    {#snippet footer()}
      <button class="btn" onclick={() => (prompt = null)}>Cancel</button>
      <button class="btn primary" disabled={(prompt!.needReason && !promptReason.trim()) || (prompt!.needEvidence && !promptEvidence.trim()) || !!savingCell}
        onclick={() => send(prompt!.r, prompt!.key, prompt!.value, promptReason.trim() || undefined, promptEvidence.trim() || undefined)}>Save</button>
    {/snippet}
  </Modal>
{/if}

{#if bulkOpen}
  <Modal title={`Bulk update ${selected.length} risks`} onclose={() => (bulkOpen = false)}>
    <p class="muted small">Only the fields you fill in are changed. Every change is recorded in each risk's history.</p>
    <div class="form">
      <div class="field">Remediation owner<div class="mt"><Select bind:value={bulk.remediation_owner} options={userOptions(bulk.remediation_owner)} remoteSearch={searchPeople} allowCustom clearable placeholder="— unchanged —" /></div></div>
      <div class="field">Severity
        <div class="mt"><Select bind:value={bulk.severity_code} placeholder="— unchanged —" clearable
          options={meta.severities.filter((s) => s.active).map((s) => ({ value: s.code, label: s.label, color: s.color }))} /></div></div>
      <label class="field">Due date<span class="dtp"><DatePicker bind:value={bulk.due_date} label="Due date" invalid={!!bulkErr.due_date} /></span></label>
      <div class="field">Move to stream
        <div class="mt"><Select bind:value={bulk.team} placeholder="— unchanged —" clearable options={teamOptions()} /></div></div>
      <div class="field">Add tag
        <div class="mt"><Select bind:value={bulk.add_tag} placeholder="—" clearable
          options={meta.tags.filter((t) => t.active).map((t) => ({ value: t.code, label: t.label, color: t.color }))} /></div></div>
      <label class="field span">Reason {#if bulk.due_date}<span class="req">*</span>{/if}
        <input bind:value={bulk.reason} placeholder="Why is this changing?" class:invalid={!!bulkErr.reason} />
        {#if bulkErr.reason}<span class="field-error">{bulkErr.reason}</span>{/if}</label>
    </div>
    {#snippet footer()}
      <button class="btn" onclick={() => (bulkOpen = false)}>Cancel</button>
      <button class="btn primary" disabled={bulkBusy} onclick={applyBulk}>{bulkBusy ? 'Applying…' : 'Apply to ' + selected.length}</button>
    {/snippet}
  </Modal>
{/if}

{#if saveOpen}
  <Modal title="Save view" onclose={() => (saveOpen = false)} width={420}>
    <p class="muted small">Saves the current filters, sort, columns and grouping.</p>
    <label class="field">Name<input bind:value={viewName} placeholder="e.g. Overdue critical — EMEA" /></label>
    {#if can('risk.read_all')}
      <label class="row small" style="margin-top:10px"><input type="checkbox" bind:checked={viewShared} />Share with everyone</label>
    {/if}
    {#snippet footer()}
      <button class="btn" onclick={() => (saveOpen = false)}>Cancel</button>
      <button class="btn primary" disabled={!viewName.trim()} onclick={saveView}>Save view</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .dtp { display: block; margin-top: 6px; font-weight: 400; }
  .toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 8px; margin-bottom: 10px; }
  .toolbar :global(.sb) { flex: 1 1 260px; min-width: 200px; }
  .sep { width: 1px; height: 20px; background: var(--border-2); margin: 0 2px; }
  .toggle.on { background: var(--accent-soft); border-color: var(--accent); color: var(--accent-muted); }
  .seg { display: inline-flex; border: 1px solid var(--border-2); border-radius: var(--radius-sm); overflow: hidden; flex: none; }
  .seg button { border: 0; background: none; padding: 4px 10px; font: inherit; font-size: var(--text-sm); color: var(--text-2); cursor: pointer; }
  .seg button + button { border-left: 1px solid var(--border-2); }
  .seg button.on { background: var(--row-selected); color: var(--text-1); font-weight: 600; }
  .review-split {
    display: grid; grid-template-columns: minmax(280px, 38%) 1fr; gap: 0; overflow: hidden;
    min-height: 360px; outline: none;
  }
  .review-list {
    display: flex; flex-direction: column; min-width: 0; border-right: 1px solid var(--border-1); background: var(--bg-1);
  }
  .review-list-head {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 8px 12px; border-bottom: 1px solid var(--border-1);
  }
  .hint-keys { display: inline-flex; gap: 3px; align-items: center; }
  .hint-keys kbd {
    font-family: var(--font-mono); font-size: 10px; border: 1px solid var(--border-2);
    border-radius: 3px; padding: 0 4px; color: var(--text-3);
  }
  .review-rows { list-style: none; margin: 0; padding: 0; overflow: auto; flex: 1; }
  .review-row {
    display: flex; flex-direction: column; gap: 4px; width: 100%; text-align: left;
    padding: 10px 12px; border: 0; border-bottom: 1px solid var(--border-1);
    background: transparent; color: inherit; font: inherit; cursor: pointer;
  }
  .review-row:hover { background: var(--row-hover); }
  .review-row.on { background: var(--row-selected); box-shadow: inset 3px 0 0 var(--accent); }
  .review-row.late .due { color: var(--error); }
  .rr-top { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .rr-title { font-weight: 560; font-size: var(--text-md); line-height: 1.3; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .rr-meta { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .review-detail { min-width: 0; overflow: auto; background: var(--bg-elev); }
  .pager.compact { justify-content: center; gap: 10px; border-top: 1px solid var(--border-1); }
  @media (max-width: 900px) {
    .review-split { grid-template-columns: 1fr; height: auto !important; }
    .review-list { max-height: 42vh; border-right: 0; border-bottom: 1px solid var(--border-1); }
  }
  .grp { width: 190px; }
  .active-chips { display: flex; flex-wrap: wrap; gap: 6px; margin: -2px 0 10px; }

  .due-horizon {
    display: grid; grid-template-columns: minmax(160px, 220px) 1fr auto; gap: 14px 18px;
    align-items: center; padding: 10px 14px; margin-bottom: 10px;
    transition: border-color 0.15s, background 0.15s;
  }
  .due-horizon.on {
    border-color: color-mix(in srgb, var(--due) 45%, var(--tile-border));
    background: var(--due-soft);
  }
  .due-left { display: flex; align-items: flex-start; gap: 10px; min-width: 0; }
  .due-left :global(svg) { flex: none; margin-top: 2px; color: var(--text-4); }
  .due-horizon.on .due-left :global(svg) { color: var(--due); }
  .due-copy { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
  .due-copy strong { font-size: var(--text-sm); color: var(--text-1); font-variant-numeric: tabular-nums; }
  .due-horizon.on .due-copy strong { color: var(--due); }
  .due-copy .muted { font-size: var(--text-xs); color: var(--text-4); line-height: 1.3; }
  .due-mid { min-width: 0; padding-top: 2px; }
  .due-range {
    -webkit-appearance: none; appearance: none; width: 100%; height: 18px; margin: 0; padding: 0;
    background: transparent; cursor: pointer;
  }
  .due-range:focus-visible { outline: none; }
  .due-range::-webkit-slider-runnable-track {
    height: 3px; border-radius: 999px; border: 0;
    background: linear-gradient(to right,
      var(--due) 0%,
      var(--due) var(--pct),
      var(--bg-3) var(--pct),
      var(--bg-3) 100%);
  }
  .due-range::-moz-range-track {
    height: 3px; border-radius: 999px; background: var(--bg-3); border: 0;
  }
  .due-range::-moz-range-progress {
    height: 3px; border-radius: 999px; background: var(--due);
  }
  .due-range::-webkit-slider-thumb {
    -webkit-appearance: none; appearance: none; width: 12px; height: 12px; margin-top: -4.5px;
    border-radius: 50%; background: var(--due); border: 0;
    box-shadow: 0 0 0 2px var(--bg-1), var(--shadow-sm); transition: transform 0.12s;
  }
  .due-range:active::-webkit-slider-thumb { transform: scale(1.08); }
  .due-range::-moz-range-thumb {
    width: 12px; height: 12px; border-radius: 50%; background: var(--due);
    border: 0; box-shadow: 0 0 0 2px var(--bg-1), var(--shadow-sm);
  }
  .due-horizon:not(.on) .due-range::-webkit-slider-runnable-track {
    background: var(--bg-2); border-color: var(--border-2);
  }
  .due-horizon:not(.on) .due-range::-webkit-slider-thumb,
  .due-horizon:not(.on) .due-range::-moz-range-thumb {
    background: var(--bg-1); border-color: var(--border-3);
  }
  .due-scale {
    display: flex; justify-content: space-between; margin-top: 2px;
    font-size: 10px; color: var(--text-4); font-variant-numeric: tabular-nums; padding: 0 1px;
  }
  .due-presets { display: flex; flex-wrap: wrap; gap: 5px; justify-content: flex-end; }
  .preset {
    height: 26px; padding: 0 10px; border-radius: 999px; border: 1px solid var(--border-2);
    background: var(--bg-1); color: var(--text-3); font: inherit; font-size: var(--text-xs);
    font-weight: 600; cursor: pointer; font-variant-numeric: tabular-nums;
  }
  .preset:hover:not(:disabled) { border-color: var(--border-3); color: var(--text-1); }
  .preset.on {
    background: var(--due-soft);
    border-color: color-mix(in srgb, var(--due) 45%, var(--border-2));
    color: var(--due);
  }
  .preset.clear:disabled { opacity: 0.4; cursor: default; }
  @media (max-width: 900px) {
    .due-horizon { grid-template-columns: 1fr; gap: 10px; }
    .due-presets { justify-content: flex-start; }
  }
  .x { border: 0; background: none; color: inherit; cursor: pointer; padding: 0 0 0 2px; font-size: 13px; }
  .bulkbar { display: flex; align-items: center; gap: 10px; padding: 8px 12px; margin-bottom: 10px; border-radius: var(--radius-md); background: var(--accent-soft); border: 1px solid var(--accent-glow); font-size: var(--text-md); }
  .table-card { overflow: hidden; }
  .hint { font-size: var(--text-sm); color: var(--text-4); }
  .hint kbd { font-family: var(--font-mono); font-size: var(--text-xs); border: 1px solid var(--border-2); border-radius: 3px; padding: 0 3px; }
  .cv { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .cv.saving { opacity: 0.45; }
  .cv.flash { animation: flash 1.2s ease-out; border-radius: 3px; }
  @keyframes flash { from { background: var(--success-soft); box-shadow: 0 0 0 4px var(--success-soft); } }
  .key { color: var(--text-3); font-size: var(--text-sm); }
  .title { color: var(--text-1); font-weight: 500; }
  a.key:hover, a.title:hover { color: var(--accent); }
  a.chip { text-decoration: none; }
  .due { display: inline-flex; gap: 6px; align-items: baseline; white-space: nowrap; }
  .due small { font-size: var(--text-xs); color: var(--text-4); }
  .due.soon small { color: var(--warning); }
  .due.late, .due.late small { color: var(--error); }
  .tags { display: inline-flex; gap: 4px; }
  .teampill { display: inline-flex; align-items: center; height: 20px; padding: 0 8px; border-radius: 999px; font-size: var(--text-sm); font-weight: 600;
    color: color-mix(in srgb, var(--c) 70%, var(--text-1)); background: color-mix(in srgb, var(--c) 12%, transparent); }
  .pager { display: flex; align-items: center; gap: 8px; padding: 8px 12px; border-top: 1px solid var(--border-1); }
  .ps { width: 120px; }
  .menu-wrap { position: relative; }
  .pop { position: absolute; right: 0; top: calc(100% + 4px); z-index: 30; min-width: 240px; max-height: 420px; overflow: auto; background: var(--bg-elev); border: 1px solid var(--border-2); border-radius: var(--radius-md); box-shadow: var(--shadow-md); padding: 6px; display: flex; flex-direction: column; gap: 2px; }
  .pop.cols { min-width: 270px; }
  .view-row, .col-row { display: flex; align-items: center; gap: 6px; padding: 3px 6px; border-radius: var(--radius-sm); font-size: var(--text-md); }
  .view-row:hover, .col-row:hover { background: var(--row-hover); }
  .col-row label { display: flex; align-items: center; gap: 8px; flex: 1; cursor: pointer; }
  .arrows { display: flex; }
  .arrows .btn { height: 20px; padding: 0 5px; }
  .linkish { flex: 1; text-align: left; background: none; border: 0; color: var(--text-1); font: inherit; cursor: pointer; padding: 4px 0; }
  .linkbtn { border: 0; background: none; color: var(--accent); font: inherit; cursor: pointer; padding: 0; }
  .wide { width: 100%; justify-content: center; margin-top: 4px; }
  .pad { padding: 8px; }
  .form { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 10px; }
  .form .span { grid-column: span 2; }
  .mt { margin-top: 4px; }
  .empty { padding: 36px 16px; text-align: center; color: var(--text-3); }
  @media (max-width: 720px) { .form { grid-template-columns: 1fr; } .form .span { grid-column: auto; } .hint { display: none; } }
</style>
