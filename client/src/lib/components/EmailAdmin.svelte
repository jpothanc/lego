<script lang="ts">
  import { glide } from '$lib/glide';
  // Administration > Email: what is sent by itself beside how it looks, when reminders
  // go out as a timeline, the link and mail server, and everything that was sent.
  import { api, ApiError } from '$lib/api';
  import EmailAudit from './EmailAudit.svelte';
  import type { Mail } from './EmailChoice.svelte';
  import Icon from './Icon.svelte';
  import MailPreview from './MailPreview.svelte';
  import { ago } from '$lib/format';
  import { session } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';

  interface S {
    version: number; email_enabled: boolean; base_url: string; base_url_env: string | null; from_address: string; sendmail_path: string;
    mail_initiative: boolean; mail_work: boolean; mail_reminders: boolean; remind_before: number; remind_every: number; remind_late_every: number;
  }
  let s = $state<S | null>(null);
  let was = $state('');
  // The last 7 days in numbers; the rest is in the audit below.
  let week = $state<{ counts: Record<string, number>; items: { status: string; at: string }[] } | null>(null);
  let tick = $state(0);
  let error = $state('');
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);
  const KEYS = ['email_enabled', 'base_url', 'from_address', 'sendmail_path', 'mail_initiative', 'mail_work', 'mail_reminders', 'remind_before', 'remind_every', 'remind_late_every'] as const;
  const pick = (x: S) => Object.fromEntries(KEYS.map((k) => [k, x[k]]));
  // Escalation lives with the other Lego settings (Administration > Settings), shown and saved here beside the reminders.
  const ESC = 'chase.escalate_after';
  let esc = $state(0);
  let escWas = $state(0);
  let escVer = '';
  const escDirty = $derived(esc !== escWas);
  const dirty = $derived((!!s && JSON.stringify(pick(s)) !== was) || escDirty);
  function take(x: S) { s = x; was = JSON.stringify(pick(x)); if (session.me) session.me.mail = { on: x.email_enabled, initiative: x.mail_initiative, work: x.mail_work }; loadSamples(); }
  function takeEsc(x: { values: Record<string, unknown>; version: string }) { esc = escWas = Number(x.values[ESC] ?? 0); escVer = x.version; }
  async function loadLog() { try { week = await api.get('/api/v1/admin/mail/log?days=7'); } catch { /* the settings still work; next refresh retries */ } }
  async function load() {
    errs = {};
    try {
      const [m, g] = await Promise.all([api.get<S>('/api/v1/admin/notifications/settings'), api.get<{ values: Record<string, unknown>; version: string }>('/api/v1/admin/settings')]);
      take(m); takeEsc(g); error = ''; loadLog();
    } catch (e) { error = (e as Error).message; }
  }
  $effect(() => { load(); const t = setInterval(() => { if (document.visibilityState === 'visible') loadLog(); }, 15000); return () => clearInterval(t); });
  async function save() {
    if (!s) return;
    busy = true; errs = {};
    try {
      if (JSON.stringify(pick(s)) !== was) take(await api.patch<S>('/api/v1/admin/notifications/settings', { ...pick(s), version: s.version }));
      if (escDirty) takeEsc(await api.patch('/api/v1/admin/settings', { values: { [ESC]: esc }, version: escVer }));
      toast('Email settings saved');
    }
    catch (e) { if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error', 6000); if (e.status === 409) load(); } } finally { busy = false; }
  }
  const link = $derived(s ? (s.base_url_env ?? s.base_url.trim().replace(/\/+$/, '')) : '');
  const local = $derived(/^https?:\/\/(localhost|127\.)/.test(link));

  // ── the three emails, and how the chosen one looks ───────────────────
  const KIND = [
    { k: 'mail_initiative' as const, id: 'initiative', icon: 'flag', title: 'Initiative assigned', who: 'Risk team', what: 'When an initiative is assigned to them' },
    { k: 'mail_work' as const, id: 'work', icon: 'list', title: 'Items prioritised', who: 'SWCI lead, email group', what: 'Every item with its date; also when the lead or date changes' },
    { k: 'mail_reminders' as const, id: 'reminder', icon: 'clock', title: 'Reminders', who: 'SWCI lead, email group', what: 'Until the items are reported finished' },
  ];
  let shown = $state('initiative');
  let samples = $state<Record<string, Mail>>({});
  let big = $state(false);
  let noSample = $state('');
  async function loadSamples() {
    try { const r = await Promise.all(KIND.map((x) => api.get<Mail>(`/api/v1/admin/mail/sample/${x.id}`))); samples = Object.fromEntries(KIND.map((x, i) => [x.id, r[i]])); noSample = ''; }
    catch (e) { noSample = (e as Error).message; }
  }
  const look = $derived(samples[shown]);

  // ── reminders as a timeline ──────────────────────────────────────────
  const num = (v: string, lo: number, hi: number) => Math.max(lo, Math.min(hi, Math.round(Number(v) || 0)));
  const AFTER = 5;
  const line = $derived.by(() => {
    if (!s) return [];
    const first = s.remind_before, every = Math.max(1, s.remind_every), span = Math.min(14, Math.max(7, first + 1));
    return Array.from({ length: span + 1 + AFTER }, (_, i) => {
      const left = span - i, on = left > 0 ? left <= first && (first - left) % every === 0 : left === 0 ? true : !!s!.remind_late_every && (-left - 1) % s!.remind_late_every === 0;
      return { left, on, tip: left > 0 ? `${left} day${left === 1 ? '' : 's'} before` : left === 0 ? 'On the day' : `${-left} day${left === -1 ? '' : 's'} overdue` };
    });
  });
  const plan = $derived.by(() => {
    if (!s) return '';
    const n = s.remind_before, e = Math.max(1, s.remind_every), l = s.remind_late_every;
    return `${n ? `From ${n} day${n === 1 ? '' : 's'} before${n === 1 ? '' : e === 1 ? ', every day' : `, every ${e} days`}, and on the day.` : 'Only on the day.'} ${!l ? 'Nothing once overdue.' : `Once overdue, every ${l === 1 ? 'day' : `${l} days`}.`}`;
  });

  // ── sent and waiting ─────────────────────────────────────────────────
  let to = $state('');
  async function test() {
    busy = true;
    try { const r = await api.post<{ sent: string }>('/api/v1/admin/mail/test', { to: to.trim() }); toast(`Test email handed to the mail server for ${r.sent}`, 'ok', 5000); }
    catch (e) { const m = e instanceof ApiError ? Object.values(e.fieldErrors)[0] : ''; toast(m && m !== 'send failed' ? m : (e as Error).message, 'error', 8000); }
    finally { busy = false; tick++; loadLog(); }
  }
  const last = $derived(week?.items.find((l) => l.status === 'sent'));
</script>

{#snippet sw(on: boolean, label: string, set: (v: boolean) => void, large = false)}
  <label class="sw" class:large><input type="checkbox" role="switch" checked={on} aria-label={label} onchange={(e) => set(e.currentTarget.checked)} /><i></i></label>
{/snippet}
{#snippet step(k: 'remind_before' | 'remind_every' | 'remind_late_every', label: string, lo: number, hi: number, unit: string)}
  <div class="st"><span>{label}</span><div class="stp"><button type="button" aria-label="{label}: less" disabled={s![k] <= lo} onclick={() => (s![k] = num(String(s![k] - 1), lo, hi))}>−</button><input inputmode="numeric" aria-label={label} value={s![k]} onchange={(e) => { s![k] = num(e.currentTarget.value, lo, hi); e.currentTarget.value = String(s![k]); }} /><button type="button" aria-label="{label}: more" disabled={s![k] >= hi} onclick={() => (s![k] = num(String(s![k] + 1), lo, hi))}>+</button></div><small>{unit}</small></div>
{/snippet}

{#if error && !s}<div class="card empty"><strong>Couldn't load the email settings</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
{:else if !s}<div class="skeleton" style="height:96px;margin-bottom:14px"></div><div class="skeleton" style="height:480px"></div>
{:else}
  <section class="card hero">
    <span class="orb" class:on={s.email_enabled}><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6.5A1.5 1.5 0 0 1 4.5 5h15A1.5 1.5 0 0 1 21 6.5v11a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5zM3.5 6.5 12 13l8.5-6.5" /></svg></span>
    <div class="ht"><h2>{s.email_enabled ? 'Email is on' : 'Email is off'}</h2><p>{s.email_enabled ? (link ? `Links open ${link}` : 'Emails have no link yet') : 'Nothing leaves Lego, whatever is set below'}{#if s.email_enabled && last}, last sent {ago(last.at)}{/if}</p></div>
    <dl><div><dt>Sent, 7 days</dt><dd>{week?.counts.sent ?? '–'}</dd></div><div><dt>Waiting</dt><dd>{week?.counts.queued ?? '–'}</dd></div><div><dt>Failed</dt><dd class:bad={!!week?.counts.failed}>{week?.counts.failed ?? '–'}</dd></div></dl>
    {@render sw(s.email_enabled, 'Send emails', (v) => (s!.email_enabled = v), true)}
  </section>

  <div class="two">
    <div class="col">
      <section class="card pad">
        <h3>Sent automatically</h3>
        <div class="kinds">
          {#each KIND as x (x.id)}
            <div class="kind" class:sel={shown === x.id} class:off={!s[x.k]}>
              <button class="kb" onclick={() => (shown = x.id)} aria-pressed={shown === x.id} title="Show how it looks"><span class="ic"><Icon name={x.icon} size={18} /></span><span class="kt"><b>{x.title}</b><small>{x.what}</small><em><Icon name="user" size={11} />{x.who}</em></span></button>
              {@render sw(s[x.k], x.title, (v) => (s![x.k] = v))}
            </div>
          {/each}
        </div>
      </section>
      <section class="card pad" class:dim={!s.mail_reminders}>
        <h3>When reminders go out</h3>
        <ol class="tl" aria-label={plan}>
          {#each line as p (p.left)}<li class:on={p.on} class:due={p.left === 0} class:late={p.left < 0} title="{p.tip}: {p.on ? 'reminder' : 'nothing'}"><i>{#if p.on}<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18v12H3zM3.5 6.5 12 13l8.5-6.5" /></svg>{/if}</i><span>{p.left === 0 ? 'Due' : p.left > 0 ? p.left : '+' + -p.left}</span></li>{/each}
        </ol>
        <div class="steps">{@render step('remind_before', 'Start', 0, 60, s.remind_before === 1 ? 'day before' : 'days before')}{@render step('remind_every', 'Then every', 1, 30, s.remind_every === 1 ? 'day' : 'days')}{@render step('remind_late_every', 'Overdue, every', 0, 30, s.remind_late_every === 0 ? 'never' : s.remind_late_every === 1 ? 'day' : 'days')}</div>
        <div class="steps esc">
          <div class="st"><span>Escalate after</span><div class="stp"><button type="button" aria-label="Escalate after: less" disabled={esc <= 0} onclick={() => (esc = num(String(esc - 1), 0, 90))}>−</button><input inputmode="numeric" aria-label="Escalate after (days overdue)" value={esc} onchange={(e) => { esc = num(e.currentTarget.value, 0, 90); e.currentTarget.value = String(esc); }} /><button type="button" aria-label="Escalate after: more" disabled={esc >= 90} onclick={() => (esc = num(String(esc + 1), 0, 90))}>+</button></div><small>{esc === 0 ? 'never' : esc === 1 ? 'day overdue' : 'days overdue'}</small>{#if errs[ESC]}<span class="field-error">{errs[ESC]}</span>{/if}</div>
          <p class="hint ew">{esc ? `Still not reported ${esc} day${esc === 1 ? '' : 's'} after the date: the stream leads and risk leads get one email listing those items, once per item.` : 'Off: only the SWCI lead and email group are reminded. Set a number of days to also tell the stream leads and risk leads.'}</p>
        </div>
        <p class="hint">{plan} Between 7:00 and 19:00 server time, one email per person.</p>
      </section>
    </div>

    <section class="card mail">
      <div class="mh"><div class="seg" use:glide role="group" aria-label="Email">{#each KIND as x (x.id)}<button class:on={shown === x.id} aria-pressed={shown === x.id} onclick={() => (shown = x.id)}>{x.title}</button>{/each}</div><button class="btn ghost sm" disabled={!look} onclick={() => (big = true)} aria-label="Open larger" title="Open larger"><Icon name="maximize" size={14} /></button></div>
      {#if look}<div class="sub"><span class="av">L</span><div><b>{look.subject}</b><small>Lego &lt;{s.from_address}&gt; · sample</small></div></div><iframe title="How the email looks" sandbox="" srcdoc={look.html}></iframe>
      {:else if noSample}<div class="empty">{noSample}<br /><br /><button class="btn sm" onclick={loadSamples}>Retry</button></div>{:else}<div class="skeleton" style="margin:16px;flex:1;min-height:360px"></div>{/if}
    </section>
  </div>

  <section class="card pad">
    <h3>Link and mail server</h3>
    <div class="conn">
      <label class="field">Link to this Lego
        {#if s.base_url_env}<input value={s.base_url_env} disabled /><span class="hint">Set on the server (LEGO_BASE_URL), so it can't be changed here</span>
        {:else}<input bind:value={s.base_url} placeholder="https://lego.example.com" class:invalid={!!errs.base_url} />{#if errs.base_url}<span class="field-error">{errs.base_url}</span>{:else if !link}<span class="warn">Without it, emails have no link to click</span>{:else if local}<span class="warn">This address only works on this computer</span>{:else}<span class="hint">Set it once for each of DEV, UAT and production</span>{/if}{/if}</label>
      <label class="field">From address<input bind:value={s.from_address} placeholder="lego@example.com" class:invalid={!!errs.from_address} />{#if errs.from_address}<span class="field-error">{errs.from_address}</span>{:else}<span class="hint">Who emails come from</span>{/if}</label>
      <label class="field">Mail program<input bind:value={s.sendmail_path} placeholder="/usr/sbin/sendmail" /><span class="hint">sendmail on the server (Linux)</span></label>
      <div class="field">Try it<form class="t" onsubmit={(e) => { e.preventDefault(); test(); }}><input type="email" bind:value={to} placeholder="you@example.com" aria-label="Send a test email to" /><button class="btn" disabled={busy || dirty || !to.trim()} title={dirty ? 'Save first' : ''}>Send test</button></form><span class="hint">Works even while email is off</span></div>
    </div>
  </section>

  <EmailAudit {tick} onchanged={loadLog} />

  {#if dirty}<div class="dock"><span>You have unsaved changes</span><button class="btn sm" disabled={busy} onclick={load}>Undo</button><button class="btn primary sm" disabled={busy} onclick={save}>{busy ? 'Saving…' : 'Save'}</button></div>{/if}
{/if}

{#if big && look}<MailPreview title="{KIND.find((x) => x.id === shown)!.title}: sample" load={async () => look} onclose={() => (big = false)} />{/if}

<style>
  section { margin-bottom: 10px; } .pad { padding: 12px 14px 14px; } h3 { margin: 0 0 10px; font-size: 13px; } .dim { transition: opacity .2s; opacity: .5; }
  .hero { display: flex; align-items: center; flex-wrap: wrap; gap: 10px 16px; padding: 12px 14px; } .orb { flex: none; display: grid; place-items: center; width: 40px; height: 40px; border-radius: 12px; background: var(--wash); color: var(--text-4); transition: background .25s, color .25s; } .orb.on { background: var(--success-soft); color: var(--success); }
  .ht { flex: 1; min-width: 200px; } h2 { margin: 0; font-size: 16px; font-weight: 680; letter-spacing: -.02em; } .ht p { margin: 3px 0 0; color: var(--text-3); overflow-wrap: anywhere; }
  dl { display: flex; gap: 24px; margin: 0 10px 0 0; } dt { color: var(--text-4); font-size: var(--text-sm); } dd { margin: 2px 0 0; font-family: var(--font-display); font-size: 18px; font-weight: 660; letter-spacing: -.02em; line-height: 1.1; font-variant-numeric: tabular-nums; } dd.bad { color: var(--error); }
  .sw { position: relative; flex: none; display: inline-block; width: 40px; height: 24px; cursor: pointer; } .sw input { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: pointer; } .sw i { position: absolute; inset: 0; border-radius: 999px; background: var(--border-3); transition: background .2s; pointer-events: none; } .sw i::after { content: ''; position: absolute; top: 3px; left: 3px; width: 18px; height: 18px; border-radius: 50%; background: #fff; box-shadow: 0 1px 3px rgba(10, 14, 24, .3); transition: transform .24s cubic-bezier(.3, 1.4, .5, 1); } .sw input:checked + i { background: #1f9d6b; } .sw input:checked + i::after { transform: translateX(16px); } .sw input:focus-visible + i { outline: 2px solid var(--accent); outline-offset: 2px; }
  .sw.large { width: 58px; height: 34px; } .sw.large i::after { top: 4px; left: 4px; width: 26px; height: 26px; } .sw.large input:checked + i::after { transform: translateX(24px); }
  .two { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.08fr); gap: 14px; margin-bottom: 14px; } .two section { margin: 0; } .col { display: flex; flex-direction: column; gap: 14px; } .col section:last-child { flex: 1; }
  .kinds { display: flex; flex-direction: column; gap: 4px; margin: 0 -10px -8px; } .kind { display: flex; align-items: center; gap: 8px; padding-right: 8px; border-radius: 10px; transition: background .15s; } .kind:hover { background: var(--row-hover); } .kind.sel { background: var(--wash); }
  .kb { flex: 1; min-width: 0; display: flex; align-items: center; gap: 12px; padding: 8px 10px; border: 0; background: none; font: inherit; color: var(--text-1); text-align: left; cursor: pointer; } .ic { flex: none; display: grid; place-items: center; width: 34px; height: 34px; border-radius: 11px; background: var(--accent-soft); color: var(--accent); transition: background .15s, color .15s; } .sel .ic { background: var(--accent-strong); color: #fff; } .off .ic { background: var(--wash); color: var(--text-4); }
  .kt { min-width: 0; line-height: 1.4; } .kt b { display: block; font-size: 14px; } .kt small { display: block; color: var(--text-3); font-size: var(--text-md); } .kt em { display: inline-flex; align-items: center; gap: 4px; font-style: normal; font-size: var(--text-sm); color: var(--text-4); }
  .tl { display: flex; margin: 4px 0 18px; padding: 0; list-style: none; } .tl li { position: relative; flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: center; gap: 7px; font-size: var(--text-sm); color: var(--text-4); font-variant-numeric: tabular-nums; } .tl li + li::before { content: ''; position: absolute; top: 12px; right: 50%; width: 100%; height: 2px; background: var(--border-2); } .tl i { position: relative; z-index: 1; display: grid; place-items: center; width: 10px; height: 10px; margin: 8px 0; border-radius: 50%; background: var(--border-2); transition: all .22s cubic-bezier(.3, 1.4, .5, 1); }
  .tl .on i { width: 22px; height: 22px; margin: 2px 0; border-radius: 8px; background: #4f6bed; color: #fff; } .tl .due i { width: 26px; height: 26px; margin: 0; border-radius: 9px; background: var(--mark); color: var(--mark-fg); } .tl .late.on i { background: #e5484d; } .tl .on span { color: var(--text-2); font-weight: 650; } .tl .due span { color: var(--text-1); font-weight: 700; }
  .steps { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; } .st { display: flex; flex-direction: column; gap: 6px; min-width: 0; } .st span { font-size: var(--text-md); font-weight: 600; color: var(--text-2); } .st small { color: var(--text-4); } .stp { display: flex; align-items: center; border-radius: 10px; background: var(--wash); padding: 2px; } .stp button { flex: none; width: 26px; height: 26px; border: 0; border-radius: 8px; background: var(--bg-elev); color: var(--text-1); font: inherit; font-size: 16px; line-height: 1; cursor: pointer; box-shadow: var(--shadow-sm); } .stp button:disabled { opacity: .35; cursor: default; } .stp input { flex: 1; min-width: 0; width: 100%; border: 0 !important; background: none !important; box-shadow: none !important; padding: 0; text-align: center; font-family: var(--font-display); font-size: 15px; font-weight: 680; color: var(--text-1); }
  .esc { margin-top: 14px; padding-top: 14px; border-top: 1px solid var(--border-1); align-items: center; } .esc .ew { grid-column: span 2; margin: 0; }
  .hint { color: var(--text-4); font-weight: 400; font-size: var(--text-sm); margin: 0; } p.hint { margin-top: 14px; } .esc p.hint { margin-top: 0; } .warn { color: var(--warning); font-weight: 500; font-size: var(--text-sm); }
  .mail { display: flex; flex-direction: column; min-height: 440px; overflow: hidden; } .mh { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 10px 12px 8px; } 
  .sub { display: flex; align-items: center; gap: 12px; padding: 4px 18px 14px; line-height: 1.4; } .sub div { min-width: 0; } .sub b, .sub small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .sub small { color: var(--text-4); } .av { flex: none; display: grid; place-items: center; width: 36px; height: 36px; border-radius: 50%; background: #e60000; color: #fff; font-weight: 700; } iframe { flex: 1; width: 100%; min-height: 380px; border: 0; border-top: 1px solid var(--line-soft); background: #eef1f4; }
  .conn { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px 12px; } .t { display: flex; gap: 8px; } .t input { flex: 1; min-width: 0; }
  .dock { position: sticky; bottom: 16px; z-index: 6; display: flex; align-items: center; gap: 8px; width: fit-content; max-width: 100%; margin: 0 auto; padding: 8px 8px 8px 18px; border-radius: 999px; background: var(--bg-elev); box-shadow: var(--shadow-md), 0 0 0 1px var(--border-2); font-weight: 600; animation: up .25s cubic-bezier(.2, 1.1, .3, 1); } .dock span { margin-right: 10px; } @keyframes up { from { transform: translateY(16px); opacity: 0; } }
  @media (max-width: 1000px) { .two { grid-template-columns: minmax(0, 1fr); } } @media (max-width: 640px) { .tl span { font-size: 10px; } .tl .on i { width: 15px; height: 15px; margin: 5.5px 0; border-radius: 5px; } .tl .on:not(.due) svg { display: none; } dl { gap: 22px; margin: 0; } .hero .ht { min-width: 60%; } }
  @media (prefers-reduced-motion: reduce) { .tl i, .sw i, .sw i::after { transition: none; } .dock { animation: none; } }
</style>
