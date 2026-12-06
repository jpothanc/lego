<script lang="ts">
  // Administration > Settings: what used to be in app.yaml. What the server has fixed is shown, not editable.
  import { glide } from '$lib/glide';
  import { api, ApiError } from '$lib/api';
  import Icon from './Icon.svelte';
  import { ago } from '$lib/format';
  import { reloadMeta, session } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import { askConfirm } from '$lib/confirm.svelte';

  type V = Record<string, any>;
  interface S { values: V; defaults: V; locked: Record<string, string>; version: string; changed_at: string | null; changed_by: string | null; auth_mode: string; ldap_password: boolean; database: { server: string | null; name: string; schema: string | null } }
  let s = $state<S | null>(null);
  let v = $state<V>({});
  let error = $state('');
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);
  let origins = $state('');
  let day = $state('');
  let more = $state(false);
  const copy = (x: V): V => JSON.parse(JSON.stringify(x));
  function take(x: S) { s = x; v = copy(x.values); origins = x.values.cors_origins.join('\n'); errs = {}; day = ''; }
  async function load() { try { take(await api.get<S>('/api/v1/admin/settings')); error = ''; } catch (e) { error = (e as Error).message; } }
  $effect(() => { load(); });
  const now = $derived<V>({ ...v, cors_origins: origins.split(/[\s,]+/).filter(Boolean) });
  const changed = $derived(s ? Object.keys(s.values).filter((k) => JSON.stringify(now[k]) !== JSON.stringify(s!.values[k])) : []);
  async function save() {
    if (!s) return;
    const signIn = changed.includes('auth.passwords') ? (now['auth.passwords'] ? 'on' : 'off') : null;
    if (signIn === 'on' && !await askConfirm({
      title: 'Turn on password sign-in',
      message: 'Everyone signs in with their login name and a password.',
      detail: 'You will be asked to sign in straight after saving. People without a password choose one the first time they sign in. Forgotten passwords: Users & access > Reset password.',
      tone: 'warn',
      confirmLabel: 'Turn on',
    })) return;
    busy = true; errs = {};
    try {
      take(await api.patch<S>('/api/v1/admin/settings', { values: Object.fromEntries(changed.map((k) => [k, now[k]])), version: s.version }));
      toast(signIn === 'on' ? 'Password sign-in is on' : signIn === 'off' ? 'Password sign-in is off' : 'Settings saved');
      if (signIn) { location.reload(); return; }
      if (session.me?.features) session.me.features.risks = s!.values['features.risks'];
      if (session.me) session.me.support = s!.values['support.url'];
      await reloadMeta();
    } catch (e) {
      if (!(e instanceof ApiError)) toast((e as Error).message, 'error', 6000);
      else if (e.status === 409) { toast(e.message, 'error', 6000); await load(); }
      else { errs = e.fieldErrors; if (Object.keys(errs).length) { more = more || Object.keys(errs).some((k) => k.startsWith('directory.')); toast('Please fix the highlighted settings', 'error'); } else toast(e.message, 'error', 6000); }
    } finally { busy = false; }
  }
  function addDay() {
    const n = Math.round(Number(day));
    if (!n || n < 1 || n > 365) return;
    if (!v['policy.due_windows'].includes(n)) v['policy.due_windows'] = [...v['policy.due_windows'], n].sort((a, b) => a - b);
    day = '';
  }
  const ready = $derived(!!v['directory.ldap.url'] && !!v['directory.ldap.bind_dn'] && !!v['directory.ldap.base_dn'] && !!s?.ldap_password);
  const AD: [string, string, string, string][] = [
    ['directory.ldap.url', 'Server', 'ldaps://dc01.example.com:636', 'ldaps, so the password is encrypted on the way'],
    ['directory.ldap.base_dn', 'Search below', 'DC=corp,DC=example,DC=com', 'Where the people are'],
    ['directory.ldap.bind_dn', 'Service account', 'CN=lego-svc,OU=Service Accounts,…', 'Lego signs in as this account to search']];
  const ADV: [string, string][] = [['directory.ldap.user_id_attr', 'Login'], ['directory.ldap.display_name_attr', 'Name'], ['directory.ldap.email_attr', 'Email'], ['directory.ldap.department_attr', 'Department'], ['directory.ldap.page_size', 'Most results'], ['directory.ldap.timeout_seconds', 'Give up after (seconds)']];
</script>

{#snippet sw(k: string, label: string, hint: string)}
  <div class="row"><span><b>{label}</b><small>{#if s!.locked[k]}Set on the server ({s!.locked[k]}){:else}{hint}{/if}</small></span>
    <label class="sw"><input type="checkbox" role="switch" checked={v[k]} disabled={!!s!.locked[k]} aria-label={label} onchange={(e) => (v[k] = e.currentTarget.checked)} /><i></i></label></div>
{/snippet}
{#snippet text(k: string, label: string, ph: string, hint: string, num = false)}
  <label class="field">{label}<input value={v[k]} type={num ? 'number' : 'text'} placeholder={ph} disabled={!!s!.locked[k]} class:invalid={!!errs[k]} oninput={(e) => (v[k] = num ? Number(e.currentTarget.value) : e.currentTarget.value.trim())} />
    {#if errs[k]}<span class="field-error">{errs[k]}</span>{:else if s!.locked[k]}<span class="hint">Set on the server ({s!.locked[k]})</span>{:else if k === 'directory.ldap.url' && v[k].startsWith('ldap://')}<span class="warn">Not encrypted: the password could be read on the way</span>{:else if hint}<span class="hint">{hint}</span>{/if}</label>
{/snippet}

{#if error && !s}<div class="card empty"><strong>Couldn't load the settings</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
{:else if !s}<div class="skeleton" style="height:76px;margin-bottom:14px"></div><div class="skeleton" style="height:360px"></div>
{:else}
  <section class="card top">
    <div><span class="ic"><Icon name="grid" size={16} /></span><span><small>Database</small><b>{s.database.name}{s.database.schema ? ` · ${s.database.schema}` : ''}</b><em>{s.database.server ?? 'local file'}</em></span></div>
    <div><span class="ic" class:bad={s.auth_mode === 'dev'}><Icon name="shield" size={16} /></span><span><small>Sign-in</small><b>{s.values['auth.passwords'] ? 'Lego passwords' : s.auth_mode === 'dev' ? 'Development' : s.auth_mode === 'header' ? 'Company sign-in' : s.auth_mode}</b><em>{s.values['auth.passwords'] ? 'Login name and password, kept as a salted hash' : s.auth_mode === 'dev' ? 'Everyone is an admin here. Never for a shared server' : 'From the gateway in front of Lego'}</em></span></div>
    <div><span class="ic"><Icon name="history" size={16} /></span><span><small>Last change</small><b>{s.changed_at ? ago(s.changed_at) : 'None yet'}</b><em>{s.changed_by ?? 'Everything is as delivered'}</em></span></div>
  </section>

  <div class="two">
    <section class="card pad">
      <h3>Lego</h3>
      {@render sw('features.risks', 'Risk register', 'Risk Explorer, risk Control Tower, applications and risk reports. Off only hides them')}
      {@render sw('policy.require_reason_on_due_date_extension', 'Ask why a due date moves later', 'For risks. The reason is kept in the audit log')}
      <div class="row col"><span><b>Due soon</b><small>The steps shown for upcoming dates, in days</small></span>
        <div class="days">{#each v['policy.due_windows'] as n (n)}<span class="d">{n}<button type="button" aria-label="Remove {n} days" title="Remove" disabled={v['policy.due_windows'].length < 2} onclick={() => (v['policy.due_windows'] = v['policy.due_windows'].filter((x: number) => x !== n))}>×</button></span>{/each}
          {#if v['policy.due_windows'].length < 6}<form onsubmit={(e) => { e.preventDefault(); addDay(); }}><input inputmode="numeric" bind:value={day} placeholder="Days" aria-label="Days to add" onblur={addDay} /></form>{/if}</div>
        {#if errs['policy.due_windows']}<span class="field-error">{errs['policy.due_windows']}</span>{/if}</div>
      {@render text('support.url', 'Support', 'https://… or support@example.com', 'Shown as Get support in About and Help. Empty: no link')}
      <label class="field og">Other websites that may call Lego<textarea rows="2" bind:value={origins} disabled={!!s.locked.cors_origins} class:invalid={!!errs.cors_origins} placeholder="Usually none"></textarea>
        {#if errs.cors_origins}<span class="field-error">{errs.cors_origins}</span>{:else if s.locked.cors_origins}<span class="hint">Set on the server ({s.locked.cors_origins})</span>{:else}<span class="hint">One address per line. Not needed when Lego's pages and API share an address</span>{/if}</label>
      <h3 class="sub3">Sign-in</h3>
      {@render sw('auth.passwords', 'Require sign-in', 'Login name and password for everyone. Off: no sign-in, for testing')}
      {#if v['auth.passwords']}
        <label class="field">Stay signed in for (hours)<input type="number" min="1" max="168" value={v['auth.session_hours']} class:invalid={!!errs['auth.session_hours']} oninput={(e) => (v['auth.session_hours'] = Number(e.currentTarget.value))} />
          {#if errs['auth.session_hours']}<span class="field-error">{errs['auth.session_hours']}</span>{:else}<span class="hint">After that, people sign in again. Passwords: 10+ characters with upper and lower case, a number and a symbol. Five wrong tries lock a login for 15 minutes.</span>{/if}</label>
      {/if}
    </section>

    <section class="card pad">
      <div class="h"><h3>People search</h3><div use:glide class="small" role="group" aria-label="Where to look for people">{#each [['local', 'Lego users'], ['ldap', 'Active Directory']] as [k, label]}<button type="button" class:on={v['directory.provider'] === k} aria-pressed={v['directory.provider'] === k} disabled={!!s.locked['directory.provider']} onclick={() => (v['directory.provider'] = k)}>{label}</button>{/each}</div></div>
      {#if v['directory.provider'] === 'ldap'}
        <p class="st" class:ok={ready}><Icon name={ready ? 'check' : 'clock'} size={14} />{ready ? 'Everything needed is filled in' : !s.ldap_password ? 'The password is missing. Set LEGO_LDAP_BIND_PASSWORD on the server; it is never kept in the database' : 'Fill in all three, or Lego keeps using its own users'}</p>
        <div class="fs">{#each AD as [k, label, ph, hint] (k)}{@render text(k, label, ph, hint)}{/each}</div>
        <button type="button" class="more" aria-expanded={more} onclick={() => (more = !more)}><Icon name={more ? 'chevronDown' : 'chevronRight'} size={14} />Fields and limits</button>
        {#if more}<div class="fs g">{#each ADV as [k, label] (k)}{@render text(k, label, '', '', k.endsWith('size') || k.endsWith('seconds'))}{/each}</div><div class="fs">{@render text('directory.ldap.search_filter', 'Search filter', '', '{q} is replaced by what is typed')}</div>{/if}
      {:else}<p class="hint">People pickers find the people under Users &amp; access. Choose Active Directory to find everyone in the company.</p>{/if}
    </section>
  </div>

  {#if changed.length}<div class="dock"><span>{changed.length === 1 ? '1 unsaved change' : `${changed.length} unsaved changes`}</span><button class="btn sm" disabled={busy} onclick={() => take(s!)}>Undo</button><button class="btn primary sm" disabled={busy} onclick={save}>{busy ? 'Saving…' : 'Save'}</button></div>{/if}
{/if}

<style>
  .top { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; padding: 10px 14px; margin-bottom: 10px; } .top > div { display: flex; align-items: center; gap: 12px; min-width: 0; } .top > div > span:last-child { min-width: 0; line-height: 1.35; } .top small, .top b, .top em { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .top small, .top em { color: var(--text-4); font-size: var(--text-sm); font-style: normal; } .ic { flex: none; display: grid; place-items: center; width: 28px; height: 28px; border-radius: 8px; background: var(--sel); color: var(--sel-fg); } .ic.bad { background: color-mix(in srgb, var(--warning) 16%, transparent); color: var(--warning); } .top em { white-space: normal; }
  .sub3 { margin: 16px 0 2px; padding-top: 14px; border-top: 1px solid var(--border-1); font-size: 13px; color: var(--text-2); }
  .two { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 10px; align-items: start; margin-bottom: 10px; } .pad { padding: 12px 14px 12px; } h3 { margin: 0 0 8px; font-size: 13px; } .h { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; } .h h3 { margin: 0; }
  .row { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 7px 0; } .row b, .row small { display: block; } .row b { font-weight: 600; } .row small { color: var(--text-4); font-size: var(--text-sm); } .row.col { flex-direction: column; align-items: stretch; gap: 8px; } .days { display: flex; flex-wrap: wrap; gap: 6px; } .d { display: inline-flex; align-items: center; gap: 4px; height: 26px; padding: 0 3px 0 10px; border-radius: 999px; background: var(--sel); color: var(--sel-fg); font-weight: 650; font-variant-numeric: tabular-nums; } .d button { width: 22px; height: 22px; border: 0; border-radius: 50%; background: none; color: inherit; font: inherit; cursor: pointer; } .d button:hover:not(:disabled) { background: color-mix(in srgb, currentColor 14%, transparent); } .d button:disabled { opacity: .3; cursor: default; } .days input { width: 70px; height: 26px; border-radius: 999px; padding: 0 10px; } .og { margin-top: 10px; } textarea { resize: vertical; }
  .fs { display: grid; gap: 12px; } .fs.g { grid-template-columns: repeat(2, minmax(0, 1fr)); margin-bottom: 12px; } .hint { margin: 0; color: var(--text-4); font-size: var(--text-sm); font-weight: 400; } .warn { color: var(--warning); font-size: var(--text-sm); font-weight: 500; } .st { display: flex; align-items: flex-start; gap: 8px; margin: 0 0 12px; padding: 8px 12px; border-radius: 12px; background: var(--wash); color: var(--text-2); font-size: var(--text-md); } .st.ok { background: var(--success-soft); color: var(--success); } .more { display: inline-flex; align-items: center; gap: 6px; margin: 12px 0 8px -8px; padding: 5px 8px; border: 0; border-radius: 9px; background: none; color: var(--text-3); font: inherit; font-weight: 600; cursor: pointer; } .more:hover { background: var(--wash); }
  .sw { position: relative; flex: none; display: inline-block; width: 40px; height: 24px; cursor: pointer; } .sw input { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: pointer; } .sw i { position: absolute; inset: 0; border-radius: 999px; background: var(--border-3); transition: background .2s; pointer-events: none; } .sw i::after { content: ''; position: absolute; top: 3px; left: 3px; width: 18px; height: 18px; border-radius: 50%; background: #fff; box-shadow: 0 1px 3px rgba(10, 14, 24, .3); transition: transform .24s cubic-bezier(.3, 1.4, .5, 1); } .sw input:checked + i { background: #1f9d6b; } .sw input:checked + i::after { transform: translateX(16px); } .sw input:focus-visible + i { outline: 2px solid var(--accent); outline-offset: 2px; } .sw input:disabled + i { opacity: .5; }
  .dock { position: sticky; bottom: 16px; z-index: 6; display: flex; align-items: center; gap: 8px; width: fit-content; max-width: 100%; margin: 0 auto; padding: 8px 8px 8px 18px; border-radius: 999px; background: var(--bg-elev); box-shadow: var(--shadow-md), 0 0 0 1px var(--border-2); font-weight: 600; } .dock span { margin-right: 10px; }
  @media (max-width: 1000px) { .two { grid-template-columns: minmax(0, 1fr); } } @media (max-width: 760px) { .top { grid-template-columns: minmax(0, 1fr); } .fs.g { grid-template-columns: minmax(0, 1fr); } }
  @media (prefers-reduced-motion: reduce) { .sw i, .sw i::after { transition: none; } }
</style>
