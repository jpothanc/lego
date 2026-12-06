<script lang="ts">
  // "Notify SWCI leads": email each person only what changed since their last email (new, changed, removed).
  // Everything is already in Lego in real time; only the email waits for this.
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import { api, ApiError } from '$lib/api';
  import { ago } from '$lib/format';
  import { toast } from '$lib/toast.svelte';

  interface Line { id: number; change: 'new' | 'changed' | 'removed' | 'handed_over'; swci: string; label: string; title: string; due: string; was: string; note: string | null }
  interface App { application: { id: number; swci: string; name: string }; new: number; changed: number; removed: number; items: Line[]; people: { email: string; name: string; lines: Line[] }[]; since: string | null }
  interface Notices { items: App[]; total: number; people: number; on: boolean; off_reason: string | null }
  interface Person { email: string; name: string; count: number; subject: string; html: string }

  let { appId = null, onclose, ondone }: { appId?: number | null; onclose: () => void; ondone: () => void } = $props();

  let d = $state<Notices | null>(null);
  let error = $state('');
  let chosen = $state<number[]>([]);
  let message = $state('');
  let open = $state<number | null>(null);
  let people = $state<Person[] | null>(null);
  let who = $state<string | null>(null);
  let busy = $state(false);

  async function load() {
    try {
      d = await api.get<Notices>('/api/v1/work/notices' + (appId ? `?app_id=${appId}` : ''));
      chosen = d.items.map((x) => x.application.id);
      open = d.items.length === 1 ? d.items[0].application.id : null;
      error = '';
    } catch (e) { error = (e as Error).message; }
  }
  $effect(() => { load(); });

  let seq = 0;
  async function preview() {
    const n = ++seq;
    if (!chosen.length) { people = []; return; }
    try {
      const r = await api.post<{ people: Person[] }>('/api/v1/work/notices/preview', { app_ids: chosen, message: message.trim() || undefined });
      if (n !== seq) return;
      people = r.people;
      if (!people.some((p) => p.email === who)) who = people[0]?.email ?? null;
    } catch { if (n === seq) people = []; }
  }
  let t: ReturnType<typeof setTimeout>;
  $effect(() => { void chosen; void message; if (!d) return; clearTimeout(t); t = setTimeout(preview, 250); return () => clearTimeout(t); });

  const toggle = (id: number) => { chosen = chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id]; };
  const items = $derived((d?.items ?? []).filter((x) => chosen.includes(x.application.id)).reduce((n, x) => n + x.items.length, 0));
  const shown = $derived(people?.find((p) => p.email === who) ?? null);
  const CH: Record<string, [string, string]> = { new: ['New', '#2c6bd6'], changed: ['Changed', '#a87400'], removed: ['Removed', '#c4501c'], handed_over: ['Handed over', '#64748b'] };

  async function send() {
    busy = true;
    try {
      const r = await api.post<{ sent: string[]; failed: { email: string; error: string }[]; items: number }>('/api/v1/work/notices/send',
        { app_ids: chosen, message: message.trim() || undefined });
      toast(`Emailed ${r.sent.length} ${r.sent.length === 1 ? 'person' : 'people'} about ${r.items} ${r.items === 1 ? 'change' : 'changes'}`, 'ok', 5000);
      if (r.failed.length) toast(`Not sent to ${r.failed.map((f) => f.email).join(', ')}: ${r.failed[0].error}`, 'error', 9000);
      ondone();
    } catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error', 6000); }
    finally { busy = false; }
  }
</script>

<Modal title="Notify SWCI leads" {onclose} width={1020}>
  {#if error}<div class="empty"><strong>Couldn't load the changes</strong>{error}</div>
  {:else if !d}<div class="skeleton" style="height:360px"></div>
  {:else if !d.items.length}<div class="empty"><span class="ok"><Icon name="check" size={18} /></span><strong>Nothing new to email</strong>Every SWCI lead has been emailed about their work as it stands.</div>
  {:else}
    <p class="lead">They already see all of this in Lego. This email tells each person <b>only what changed</b> since their last one.{#if !d.on} <span class="off"><Icon name="alert" size={13} />{d.off_reason}</span>{/if}</p>
    <div class="g">
      <section class="apps">
        <h4>Changes <small>{items} in {chosen.length} of {d.items.length} {d.items.length === 1 ? 'SWCI' : 'SWCIs'}</small></h4>
        <div class="al">
          {#each d.items as a (a.application.id)}{@const on = chosen.includes(a.application.id)}
            <div class="ap" class:off={!on}>
              <div class="ah">
                <input type="checkbox" checked={on} onchange={() => toggle(a.application.id)} aria-label="Include {a.application.swci}" />
                <button class="ab" onclick={() => (open = open === a.application.id ? null : a.application.id)} aria-expanded={open === a.application.id}>
                  <span class="mono sw">{a.application.swci}</span><span class="nm">{a.application.name}</span>
                  {#if a.new}<em style="--c:#2c6bd6">{a.new} new</em>{/if}{#if a.changed}<em style="--c:#a87400">{a.changed} changed</em>{/if}{#if a.removed}<em style="--c:#c4501c">{a.removed} removed</em>{/if}
                  <Icon name={open === a.application.id ? 'chevronDown' : 'chevronRight'} size={13} /></button>
              </div>
              {#if open === a.application.id}
                <ul class="ls">{#each a.items as x (x.id)}<li><span class="ch" style="--c:{CH[x.change][1]}">{CH[x.change][0]}</span><b>{x.label}</b><span class="tt" title={x.title}>{x.title}</span><span class="was">{x.was || `due ${x.due}`}</span></li>{/each}</ul>
                <small class="since">{a.since ? `Oldest unsent: ${ago(a.since)}` : ''}</small>
              {/if}
            </div>
          {/each}
        </div>
        <label class="field">Message at the top <span class="hint">optional</span>
          <textarea bind:value={message} rows="2" maxlength="2000" placeholder="e.g. Updated after this morning's review"></textarea></label>
      </section>
      <section class="pv">
        <h4>Who gets what <small>{people ? `${people.length} ${people.length === 1 ? 'person' : 'people'}` : '…'}</small></h4>
        <div class="pp">{#each people ?? [] as p (p.email)}<button class:on={who === p.email} onclick={() => (who = p.email)}><b>{p.name}</b><small>{p.email}</small><span class="n">{p.count}</span></button>
          {:else}{#if people}<p class="hint">Nobody to email: these SWCIs have no lead or group with an address.</p>{/if}{/each}</div>
        <div class="mail">{#if shown}<div class="sj"><span>Subject</span><b>{shown.subject}</b></div>{#key shown.html}<iframe title="Email preview" sandbox="" srcdoc={shown.html}></iframe>{/key}{/if}</div>
      </section>
    </div>
  {/if}
  {#snippet footer()}
    <span class="spacer"></span>
    <button class="btn" onclick={onclose}>{d?.items.length ? 'Cancel' : 'Close'}</button>
    {#if d?.items.length}<button class="btn primary" disabled={busy || !d.on || !people?.length} onclick={send}><Icon name="send" size={13} />{busy ? 'Sending…' : `Send to ${people?.length ?? 0} ${people?.length === 1 ? 'person' : 'people'}`}</button>{/if}
  {/snippet}
</Modal>

<style>
  .lead { margin: 0 0 12px; color: var(--text-2); font-size: var(--text-md); }
  .off { display: inline-flex; align-items: center; gap: 5px; margin-left: 6px; color: var(--warning); font-weight: 600; }
  .g { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.05fr); gap: 12px; }
  section { display: flex; flex-direction: column; gap: 8px; min-width: 0; padding: 12px; border-radius: 14px; background: var(--wash-2); }
  h4 { display: flex; align-items: baseline; gap: 8px; margin: 0; font-size: var(--text-md); } h4 small { color: var(--text-4); font-weight: 500; }
  .al { display: flex; flex-direction: column; gap: 4px; max-height: 340px; overflow: auto; }
  .ap { border-radius: 10px; background: var(--bg-elev); } .ap.off { opacity: .55; }
  .ah { display: flex; align-items: center; gap: 8px; padding: 0 0 0 10px; }
  .ab { flex: 1; min-width: 0; display: flex; align-items: center; gap: 7px; height: 34px; padding: 0 10px 0 0; border: 0; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; }
  .sw { color: var(--accent); font-weight: 650; } .nm { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-3); font-size: var(--text-sm); }
  em { flex: none; padding: 1px 7px; border-radius: 999px; background: color-mix(in srgb, var(--c) 12%, transparent); color: color-mix(in srgb, var(--c) 80%, var(--text-1)); font-style: normal; font-size: 11px; font-weight: 650; }
  .ls { margin: 0; padding: 2px 10px 8px 34px; list-style: none; display: flex; flex-direction: column; gap: 3px; font-size: var(--text-sm); }
  .ls li { display: flex; align-items: baseline; gap: 7px; min-width: 0; }
  .ch { flex: none; min-width: 66px; color: var(--c); font-weight: 650; } .ls b { flex: none; } .tt { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-3); }
  .was { flex: none; color: var(--text-2); font-variant-numeric: tabular-nums; }
  .since { padding: 0 10px 8px 34px; color: var(--text-4); font-size: 11px; display: block; }
  textarea { width: 100%; margin-top: 4px; }
  .pp { display: flex; flex-wrap: wrap; gap: 6px; max-height: 92px; overflow: auto; }
  .pp button { display: inline-flex; align-items: center; gap: 7px; padding: 4px 6px 4px 10px; border: 0; border-radius: 10px; background: var(--bg-elev); color: var(--text-1); font: inherit; font-size: var(--text-sm); cursor: pointer; }
  .pp button.on { background: var(--sel); color: var(--sel-fg); } .pp small { color: var(--text-4); } .pp .on small { color: color-mix(in srgb, var(--sel-fg) 75%, transparent); }
  .pp .n { min-width: 20px; padding: 0 6px; border-radius: 999px; background: var(--wash); text-align: center; font-weight: 650; }
  .mail { display: flex; flex-direction: column; min-height: 0; height: 330px; }
  .sj { display: flex; gap: 8px; align-items: baseline; padding: 7px 10px; border: 1px solid var(--border-1); border-bottom: 0; border-radius: 12px 12px 0 0; background: var(--bg-elev); font-size: var(--text-sm); }
  .sj span { color: var(--text-4); } .sj b { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  iframe { flex: 1; width: 100%; border: 1px solid var(--border-1); border-radius: 0 0 12px 12px; background: #fff; }
  .empty { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 40px 16px; color: var(--text-3); text-align: center; } .empty strong { color: var(--text-1); }
  .ok { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 12px; background: var(--success-soft); color: var(--success); }
  .spacer { flex: 1; }
  @media (max-width: 760px) { .g { grid-template-columns: minmax(0, 1fr); } .mail { height: 300px; } }
</style>
