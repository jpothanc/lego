<script module lang="ts">
  import type { InitiativeLink } from '$lib/types';
  export interface IniDraft { name: string; note: string; priority: string; target_date: string; color: string; owners: string[]; links: InitiativeLink[]; active?: boolean; stream_id?: number | null }
</script>

<script lang="ts">
  // The fields of an initiative: used to create, edit and clone one.
  import type { Snippet } from 'svelte';
  import DatePicker from './DatePicker.svelte';
  import EmailChoice, { type Mail } from './EmailChoice.svelte';
  import Icon from './Icon.svelte';
  import SearchBox from './SearchBox.svelte';
  import Select from './Select.svelte';
  import { session } from '$lib/session.svelte';
  import { isoIn } from '$lib/work';

  let { f = $bindable(), errs = {}, people, added, email = $bindable(), draft, showActive = false, top, columns }:
    { f: IniDraft; errs?: Record<string, string>; people: { user_id: string; display_name: string; streams?: number[] }[]; added: string[]; email: boolean; draft: () => Promise<Mail>;
      showActive?: boolean; top?: Snippet; columns?: Snippet } = $props();

  const PRI = [['1', 'Critical', '#d92d3a'], ['2', 'High', '#c4501c'], ['3', 'Normal', '#4f6bed'], ['4', 'Low', '#64748b']] as const;
  const SWATCH = ['#e60000', '#c4501c', '#a86b00', '#1f8a5b', '#0d7f75', '#17739f', '#2563eb', '#4f46e5', '#c2366b', '#64748b'];
  const WHEN = [['1 month', 30], ['3 months', 91], ['6 months', 182], ['1 year', 365]] as const;
  let find = $state('');
  const who = $derived.by(() => { const w = find.trim().toLowerCase(); return people.filter(here).filter((p) => f.owners.includes(p.user_id) || !w || `${p.display_name} ${p.user_id}`.toLowerCase().includes(w)).slice(0, 40); });
  // Only people of the initiative's stream can be given it.
  const here = (p: { streams?: number[] }) => f.stream_id == null || !p.streams || p.streams.includes(f.stream_id);
  const streams = $derived(session.me?.streams ?? []);
  function setStream(v: string | null) {
    if (!v) return;
    f.stream_id = v === 'all' ? null : Number(v);
    f.owners = f.owners.filter((u) => { const p = people.find((x) => x.user_id === u); return !p || here(p); });
  }
  const toggle = (u: string) => (f.owners = f.owners.includes(u) ? f.owners.filter((x) => x !== u) : [...f.owners, u]);
  const initials = (n: string) => n.split(/\s+/).map((x) => x[0]).slice(0, 2).join('').toUpperCase();
  const name1 = $derived(people.find((m) => m.user_id === added[0])?.display_name ?? 'the assignee');
  function addLink() { f.links = [...f.links, { label: '', url: '' }]; }
  function dropLink(i: number) { f.links = f.links.length <= 1 ? [{ label: '', url: '' }] : f.links.filter((_, k) => k !== i); }
</script>

<div class="g">
  <div class="c">
    {#if top}{@render top()}{/if}
    <label class="field">Name <span class="req">*</span><input class="nm" bind:value={f.name} maxlength="160" class:invalid={!!errs.name} placeholder="e.g. Password rotation 2027" />{#if errs.name}<span class="field-error">{errs.name}</span>{/if}</label>
    <label class="field">What it is about<textarea bind:value={f.note} rows="4" placeholder="What has to be done, and why"></textarea>{#if errs.note}<span class="field-error">{errs.note}</span>{/if}</label>
    {#if columns}{@render columns()}{/if}
    <div class="field">Links
      <div class="links">{#each f.links as l, i}<div class="lk"><Icon name="link" size={14} /><input bind:value={l.label} placeholder="Label" aria-label="Link label" class:invalid={!!errs[`links[${i}].label`]} /><input bind:value={l.url} placeholder="https://…" aria-label="Link address" class:invalid={!!errs[`links[${i}].url`] || !!errs.links} /><button type="button" aria-label="Remove link" onclick={() => dropLink(i)}><Icon name="x" size={13} /></button></div>
        {#if errs[`links[${i}].label`] || errs[`links[${i}].url`]}<span class="field-error">{errs[`links[${i}].label`] || errs[`links[${i}].url`]}</span>{/if}{/each}</div>
      {#if errs.links}<span class="field-error">{errs.links}</span>{/if}
      {#if f.links.length < 20}<button type="button" class="more" onclick={addLink}><Icon name="plus" size={13} />Add link</button>{/if}</div>
  </div>
  <div class="c side">
    {#if streams.length > 1 || (streams.length && session.me?.sees_all_streams)}<div class="field">Stream<div class="mt"><Select value={f.stream_id === undefined ? null : f.stream_id === null ? 'all' : String(f.stream_id)} placeholder="Choose a stream…" onchange={setStream} label="Stream" invalid={!!errs.stream_id}
      options={[...(session.me?.sees_all_streams ? [{ value: 'all', label: 'Shared by all streams' }] : []), ...streams.map((s) => ({ value: String(s.id), label: s.name, color: s.color }))]} /></div>
      {#if errs.stream_id}<span class="field-error">{errs.stream_id}</span>{:else}<small class="why">{f.stream_id === undefined ? 'Who sees this initiative' : f.stream_id === null ? 'Every stream sees it, each only its own SWCIs' : 'Only this stream sees it'}</small>{/if}</div>{/if}
    <div class="field">Priority<div class="pri" role="radiogroup" aria-label="Priority">{#each PRI as [v, label, c] (v)}<button type="button" role="radio" aria-checked={f.priority === v} class:on={f.priority === v} style="--c:{c}" onclick={() => (f.priority = v)}><i></i>{label}</button>{/each}</div></div>
    <div class="field">Target date<div class="mt"><DatePicker bind:value={f.target_date} label="Target date" /></div>
      <div class="quick">{#each WHEN as [label, n]}<button type="button" class:on={f.target_date === isoIn(n)} onclick={() => (f.target_date = isoIn(n))}>{label}</button>{/each}</div></div>
    <div class="field">Assigned to {#if f.owners.length}<span class="n">{f.owners.length}</span>{/if}
      {#if people.length > 8}<div class="mt sb2"><SearchBox size="sm" bind:value={find} placeholder="Find a person…" ariaLabel="Find a person" /></div>{/if}
      <div class="ppl">{#each who as p (p.user_id)}{@const on = f.owners.includes(p.user_id)}<button type="button" aria-pressed={on} class:on onclick={() => toggle(p.user_id)}><span>{#if on}<Icon name="check" size={13} />{:else}{initials(p.display_name)}{/if}</span>{p.display_name}</button>{:else}<small>{people.some(here) ? 'Nobody matches' : 'No risk team people in this stream yet: add them under Administration → Users'}</small>{/each}</div>
      {#if errs.owners || errs.owner}<span class="field-error">{errs.owners || errs.owner}</span>{/if}</div>
    {#if added.length}<EmailChoice kind="initiative" who={added.length === 1 ? name1 : `the ${added.length} new assignees`} bind:value={email} {draft} />{/if}
    <div class="field">Colour<div class="sw">{#each SWATCH as c}<button type="button" style="--c:{c}" class:on={f.color.toLowerCase() === c} aria-label="Colour {c}" aria-pressed={f.color.toLowerCase() === c} onclick={() => (f.color = c)}></button>{/each}<label class="own" class:on={!SWATCH.includes(f.color.toLowerCase())} style="--c:{f.color}" title="Another colour"><Icon name="plus" size={13} /><input type="color" bind:value={f.color} aria-label="Another colour" /></label></div></div>
    {#if showActive}<label class="act"><span><b>Active</b><small>Switched off, it leaves Control Tower and Explorer</small></span><span class="tg"><input type="checkbox" role="switch" bind:checked={f.active} /><i></i></span></label>{/if}
  </div>
</div>

<style>
  .why { display: block; margin-top: 5px; color: var(--text-4); font-weight: 400; }
  .g { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 28px; } .c { display: flex; flex-direction: column; gap: 18px; min-width: 0; } .side { padding: 18px; border-radius: 20px; background: var(--wash-2); align-self: start; } .nm { font-size: 16px !important; font-weight: 600; } .mt { margin-top: 6px; } .sb2 { display: flex; } .n { padding: 1px 8px; border-radius: 999px; background: var(--wash); font-size: 11px; }
  .links { display: flex; flex-direction: column; gap: 6px; margin-top: 6px; max-height: 190px; overflow: auto; } .lk { display: grid; grid-template-columns: 16px minmax(70px, .5fr) minmax(0, 1fr) 30px; align-items: center; gap: 8px; color: var(--text-4); } .lk button { display: grid; place-items: center; width: 30px; height: 30px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--text-4); cursor: pointer; } .lk button:hover { background: var(--error-soft); color: var(--error); } .more { display: inline-flex; align-items: center; gap: 6px; margin-top: 8px; padding: 6px 10px; border: 0; border-radius: 10px; background: none; color: var(--text-3); font: inherit; cursor: pointer; } .more:hover { background: var(--wash); color: var(--text-1); }
  .pri { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; margin-top: 7px; } .pri button { display: flex; align-items: center; gap: 9px; padding: 10px 12px; border: 0; border-radius: 13px; background: var(--bg-elev); color: var(--text-2); font: inherit; font-weight: 600; cursor: pointer; transition: background .14s, color .14s, transform .14s; } .pri button:active { transform: scale(.97); } .pri i { width: 9px; height: 9px; border-radius: 50%; background: var(--c); } .pri .on { background: var(--c); color: #fff; } .pri .on i { background: #fff; }
  .quick { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 7px; } .quick button { padding: 4px 10px; border: 0; border-radius: 999px; background: var(--bg-elev); color: var(--text-3); font: inherit; font-size: var(--text-sm); cursor: pointer; } .quick button:hover { color: var(--text-1); } .quick .on { background: var(--sel); color: var(--sel-fg); }
  .ppl { display: flex; flex-wrap: wrap; gap: 6px; max-height: 150px; overflow: auto; margin-top: 7px; } .ppl button { display: inline-flex; align-items: center; gap: 8px; padding: 4px 13px 4px 4px; border: 0; border-radius: 999px; background: var(--bg-elev); color: var(--text-2); font: inherit; font-weight: 550; cursor: pointer; transition: background .14s, color .14s; } .ppl span { display: grid; place-items: center; width: 26px; height: 26px; border-radius: 50%; background: var(--wash); font-size: 10.5px; font-weight: 700; } .ppl .on { background: var(--sel); color: var(--sel-fg); } .ppl .on span { background: color-mix(in srgb, var(--sel-fg) 20%, transparent); } .ppl small { color: var(--text-4); font-weight: 400; }
  .sw { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; } .sw > * { position: relative; width: 26px; height: 26px; padding: 0; border: 0; border-radius: 50%; background: var(--c); cursor: pointer; transition: transform .14s; } .sw > *:hover { transform: scale(1.12); } .sw .on { box-shadow: 0 0 0 2px var(--bg-1), 0 0 0 4px var(--c); } .own:not(.on) { background: var(--wash); color: var(--text-3); } .own { display: grid; place-items: center; color: #fff; } .own input { position: absolute; inset: 0; width: 100% !important; height: 100% !important; opacity: 0; cursor: pointer; margin: 0 !important; }
  .act { display: flex; align-items: center; justify-content: space-between; gap: 14px; cursor: pointer; } .act b { display: block; } .act small { color: var(--text-4); } .tg { position: relative; flex: none; width: 38px; height: 22px; } .tg input { position: absolute; inset: 0; width: 100% !important; height: 100% !important; opacity: 0; } .tg i { position: absolute; inset: 0; border-radius: 999px; background: var(--border-3); pointer-events: none; transition: background .2s; } .tg i::after { content: ''; position: absolute; top: 3px; left: 3px; width: 16px; height: 16px; border-radius: 50%; background: #fff; transition: transform .22s cubic-bezier(.3, 1.4, .5, 1); } .tg input:checked + i { background: #1f9d6b; } .tg input:checked + i::after { transform: translateX(16px); } .tg input:focus-visible + i { outline: 2px solid var(--accent); outline-offset: 2px; }
  @media (max-width: 760px) { .g { grid-template-columns: minmax(0, 1fr); gap: 20px; } }
</style>
