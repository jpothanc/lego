<script lang="ts">
  import { glide } from '$lib/glide';
  // Give people access to streams or SWCIs: one or many of each. Somebody who isn't in Lego yet is added on the way.
  import { api, ApiError, qs } from '$lib/api';
  import { access, type AccessPerson, type AccessPlace } from '$lib/access.svelte';
  import { can, loadMyTeams, loadPeople, people, reloadMeta, session } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { Contact } from '$lib/work';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import SearchBox from './SearchBox.svelte';

  const req = $derived(access.req);
  const ROLES = {
    stream: [['risk_team', 'Risk team', 'Prioritises and verifies work; can be assigned initiatives'], ['risk_lead', 'Risk lead', 'Runs the stream: prioritises, signs off, adds people'],
      ['stream_lead', 'Stream lead', 'Like a risk lead, and appoints risk leads'], ['member', 'Member', 'Sees and works on the stream’s items']],
    swci: [['delegate', 'Delegate', 'Covers for the lead: sees and reports the same work'], ['lead', 'SWCI lead', 'Gets the work. The lead there is now stays as delegate']],
  } as const;
  let kind = $state<'stream' | 'swci'>('stream');
  let role = $state('');
  let who = $state<AccessPerson[]>([]);
  let where = $state<AccessPlace[]>([]);
  const roles = $derived(ROLES[kind].filter(([k]) => !req?.roles || kind === 'swci' || req.roles.includes(k)));
  const barred = (k: string) => kind === 'swci' && k === 'lead' && who.length > 1;

  let q = $state('');
  let hits = $state<AccessPerson[]>([]);
  let w = $state('');
  let all = $state<{ stream: AccessPlace[]; swci: AccessPlace[] } | null>(null);
  let adding = $state(false);      // showing the list of places
  let fresh = $state(false);       // typing in somebody by hand
  let name = $state('');
  let email = $state('');
  let login = $state('');
  let errs = $state<Record<string, string>>({});
  let bad = $state<{ user_id: string; id: number; error: string }[]>([]);
  let busy = $state(false);

  const suits = (k: 'stream' | 'swci') => (k === 'swci' ? 'delegate' : who.length && who.every((x) => x.level && x.level !== 'risk_member') ? 'member' : 'risk_team');
  $effect(() => {
    const r = req;
    if (!r) return;
    kind = r.kind; who = [...(r.people ?? [])]; where = [...(r.places ?? [])];
    role = ''; q = ''; w = ''; hits = []; errs = {}; bad = []; fresh = false; adding = !r.places?.length; all = null;
  });
  $effect(() => { if (req && (!role || !roles.some(([k]) => k === role) || barred(role))) role = roles.find(([k]) => k === suits(kind))?.[0] ?? roles[0]?.[0] ?? ''; });
  // The places the caller could choose, fetched when they want to add some.
  $effect(() => {
    if (!req || !adding || all) return;
    api.get<{ items: Contact[] }>('/api/v1/work/contacts').then((r) => {
      all = { stream: (session.me?.streams ?? []).map((s) => ({ id: s.id, name: s.name, color: s.color })), swci: r.items.filter((c) => c.can_manage || can('admin.users')).map((c) => ({ id: c.id, name: c.swci, sub: c.name })) };
    }).catch((e) => (errs = { all: String((e as Error).message) }));
  });
  $effect(() => {
    const s = q.trim();
    if (!req || fresh) return;
    const h = setTimeout(async () => {
      try { const r = await api.get<{ items: AccessPerson[] }>('/api/v1/directory/people' + qs({ q: s, limit: 12 })); if (q.trim() === s) hits = r.items; } catch { hits = []; }
    }, s ? 180 : 0);
    return () => clearTimeout(h);
  });
  const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();
  const isIn = (u: string) => who.some((x) => same(x.user_id, u));
  const known = (u: string) => people.items.some((x) => same(x.user_id, u));
  const initials = (n: string) => n.split(/\s+/).map((x) => x[0]).slice(0, 2).join('').toUpperCase();
  function toggle(p: AccessPerson) { who = isIn(p.user_id) ? who.filter((x) => !same(x.user_id, p.user_id)) : [...who, p]; errs = {}; bad = []; }
  const SHOW = 60;
  const found = $derived.by(() => { const s = w.trim().toLowerCase(); return (all?.[kind] ?? []).filter((x) => !s || `${x.name} ${x.sub ?? ''}`.toLowerCase().includes(s)); });
  const there = (id: number) => where.some((x) => x.id === id);
  function place(x: AccessPlace) { where = there(x.id) ? where.filter((y) => y.id !== x.id) : [...where, x]; errs = {}; bad = []; }
  const allIn = $derived(found.length > 0 && found.every((x) => there(x.id)));
  const takeAll = () => { where = allIn ? where.filter((y) => !found.some((x) => x.id === y.id)) : [...where, ...found.filter((x) => !there(x.id))]; bad = []; };
  function setKind(k: 'stream' | 'swci') { if (k !== kind) { kind = k; where = []; w = ''; adding = true; bad = []; errs = {}; role = ''; } }
  function byHand() { const s = q.trim(), one = /^\S+$/.test(s); errs = {}; fresh = true; login = one ? s.toLowerCase() : ''; name = one ? '' : s; email = s.includes('@') ? s : ''; }
  function keep() {
    const u = login.trim().toLowerCase();
    errs = { ...(name.trim() ? {} : { person: 'Give their name' }), ...(/^[a-z0-9][a-z0-9._@\\-]+$/i.test(u) ? {} : { person: 'Give their login (letters, digits, . _ - @)' }),
      ...(!email.trim() || /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim()) ? {} : { person: 'That email address isn’t valid' }) };
    if (errs.person) return;
    if (!isIn(u)) who = [...who, { user_id: u, display_name: name.trim(), email: email.trim() || null }];
    fresh = false; q = ''; name = ''; login = ''; email = '';
  }
  // Enter in the search takes the best match.
  function enter(e: KeyboardEvent) { if (e.key !== 'Enter' || !q.trim()) return; e.preventDefault(); const p = hits.find((h) => !isIn(h.user_id)); if (p) { toggle(p); q = ''; } else if (!hits.length) byHand(); }
  const MAX = 1000;
  const n = $derived(who.length * where.length);
  const ready = $derived(!!role && n > 0 && n <= MAX && !fresh);
  const plural = (k: number, s: string) => `${k} ${s}${k === 1 ? '' : s === 'person' ? '' : 's'}`.replace(/^(\d+) person$/, (m, d) => (d === '1' ? m : `${d} people`));
  const thing = $derived(kind === 'stream' ? 'stream' : 'SWCI');
  const label = $derived(roles.find(([k]) => k === role)?.[1] ?? '');

  async function save() {
    if (!ready) return;
    busy = true; errs = {}; bad = [];
    try {
      const r = await api.post<{ given: number; already: number; refused: number; created: string[]; errors: typeof bad }>('/api/v1/access', { kind, role, ids: where.map((x) => x.id),
        people: who.map((x) => ({ user_id: x.user_id, display_name: x.display_name, email: x.email || null })) });
      const said = [r.given ? (n === 1 ? `${who[0].display_name} is now ${label.toLowerCase()} of ${where[0].name}` : `Access given ${r.given} ${r.given === 1 ? 'time' : 'times'}`) : '', r.already ? `${r.already} had it already` : '', r.created.length ? `${r.created.length} added to Lego` : ''].filter(Boolean).join(' · ');
      bad = r.errors;
      if (said) toast(said, 'ok', 4000);
      const done = req?.ondone;
      if (!bad.length) access.req = null;
      loadPeople(); loadMyTeams(); reloadMeta(); done?.();
    } catch (e) { if (e instanceof ApiError) { errs = { all: Object.values(e.fieldErrors)[0] ?? e.message }; } else errs = { all: String(e) }; }
    finally { busy = false; }
  }
  const nameOf = (u: string) => who.find((x) => same(x.user_id, u))?.display_name ?? u;
  const placeOf = (id: number) => where.find((x) => x.id === id)?.name ?? '';
</script>

{#if req}
  <Modal title="Give access" onclose={() => (access.req = null)} width={900}>
    <div class="g">
      <section>
        <h4>Who <em>{who.length}</em>{#if who.length > 1}<button class="clr" onclick={() => (who = [])}>Clear</button>{/if}</h4>
        {#if who.length}<div class="chips">{#each who as p (p.user_id)}<span class="chip1"><span class="av s">{initials(p.display_name)}</span>{p.display_name}{#if !known(p.user_id)}<i>new</i>{/if}<button onclick={() => toggle(p)} aria-label="Remove {p.display_name}"><Icon name="x" size={12} /></button></span>{/each}</div>{/if}
        {#if fresh}
          <div class="hand"><input bind:value={name} placeholder="Full name *" aria-label="Full name" /><input bind:value={login} placeholder="Login *" aria-label="Login" class="mono" /><input bind:value={email} type="email" placeholder="Email, so they get notified" aria-label="Email" onkeydown={(e) => e.key === 'Enter' && keep()} />
            <div class="hb"><button class="btn sm" onclick={() => { fresh = false; errs = {}; }}>Back</button><button class="btn sm dark" onclick={keep}>Add person</button></div></div>
        {:else}
          <!-- svelte-ignore a11y_no_static_element_interactions -->
          <div class="find" onkeydown={enter}><SearchBox bind:value={q} placeholder="Name, login or email…" ariaLabel="Find people" /></div>
          <div class="list">
            {#each hits as h (h.user_id)}{@const on = isIn(h.user_id)}<button type="button" class="it" class:on aria-pressed={on} onclick={() => toggle(h)}><span class="av">{#if on}<Icon name="check" size={16} />{:else}{initials(h.display_name)}{/if}</span><span class="tx"><b>{h.display_name}</b><small>{h.user_id}{h.department ? ' · ' + h.department : ''}</small></span>{#if !known(h.user_id)}<span class="nw">New to Lego</span>{/if}</button>{/each}
            <button type="button" class="it add" onclick={byHand}><span class="av"><Icon name="plus" size={15} /></span><span class="tx"><b>{q.trim() ? `Add “${q.trim()}”` : 'Someone who isn’t listed'}</b><small>They don’t need to be in Lego yet</small></span></button>
          </div>
        {/if}
        {#if errs.person}<span class="field-error">{errs.person}</span>{/if}
      </section>

      <section>
        <h4>{#if req.places?.length}{kind === 'stream' ? 'Streams' : 'SWCIs'}{:else}<span class="tabs" use:glide role="group" aria-label="Access to"><button class:on={kind === 'stream'} onclick={() => setKind('stream')}>Streams</button><button class:on={kind === 'swci'} onclick={() => setKind('swci')}>SWCIs</button></span>{/if} <em>{where.length}</em>{#if where.length > 1}<button class="clr" onclick={() => { where = []; adding = true; }}>Clear</button>{/if}</h4>
        {#if where.length}<div class="chips">{#each where.slice(0, 40) as x (x.id)}<span class="chip1" class:swci={kind === 'swci'} title={x.sub}>{#if kind === 'stream'}<u style="background:{x.color ?? '#9ca3af'}"></u>{/if}{x.name}<button onclick={() => place(x)} aria-label="Remove {x.name}"><Icon name="x" size={12} /></button></span>{/each}{#if where.length > 40}<span class="chip1 p">and {where.length - 40} more</span>{/if}</div>{/if}
        {#if adding}
          <div class="find"><SearchBox bind:value={w} placeholder={kind === 'stream' ? 'Find a stream…' : 'SWCI or name…'} ariaLabel="Find where" />{#if found.length > 1}<button class="btn sm" onclick={takeAll}>{allIn ? 'None' : w.trim() ? `All ${found.length}` : 'All'}</button>{/if}</div>
          <div class="list">{#if !all}{#each Array(4) as _}<div class="skeleton" style="height:44px;border-radius:14px;margin:3px 8px"></div>{/each}{/if}
            {#each found.slice(0, SHOW) as x (x.id)}{@const on = there(x.id)}<button type="button" class="it" class:on aria-pressed={on} onclick={() => place(x)}><span class="av sq" style="--c:{x.color ?? '#64748b'}"><Icon name={on ? 'check' : kind === 'stream' ? 'team' : 'grid'} size={16} /></span><span class="tx"><b class:swci={kind === 'swci'}>{x.name}</b>{#if x.sub}<small>{x.sub}</small>{/if}</span></button>{:else}{#if all}<div class="nil">Nothing matches</div>{/if}{/each}
            {#if found.length > SHOW}<div class="nil">{found.length - SHOW} more: type to narrow</div>{/if}</div>
        {:else}<button class="more" onclick={() => (adding = true)}><Icon name="plus" size={14} />Add more {kind === 'stream' ? 'streams' : 'SWCIs'}</button>{/if}
      </section>
    </div>

    <div class="what"><h4>What they can do</h4>
      <div class="roles" class:two={roles.length === 2} role="radiogroup" aria-label="What they can do">{#each roles as [k, l, what] (k)}<button type="button" role="radio" aria-checked={role === k} class:on={role === k} disabled={barred(k)} title={barred(k) ? 'A SWCI has one lead: choose one person' : undefined} onclick={() => { role = k; errs = {}; bad = []; }}><b>{l}</b><small>{what}</small></button>{/each}</div>
      {#if errs.all}<span class="field-error">{errs.all}</span>{/if}
      {#if n > MAX}<span class="field-error">That is {n} at once; up to {MAX} please.</span>{/if}
      {#if bad.length}<div class="bad"><b>{bad.length} not given</b><ul>{#each bad.slice(0, 50) as x}<li><span>{nameOf(x.user_id)} · {placeOf(x.id)}</span>{x.error}</li>{/each}</ul></div>{/if}
    </div>
    {#snippet footer()}
      <span class="sum">{#if n}{plural(who.length, 'person')}, {plural(where.length, thing)}{:else}{who.length ? `Choose a ${thing}` : where.length ? 'Choose people' : ''}{/if}</span>
      <button class="btn" onclick={() => (access.req = null)}>{bad.length ? 'Close' : 'Cancel'}</button>
      <button class="btn primary" disabled={!ready || busy} onclick={save}>{busy ? 'Giving…' : 'Give access'}</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .g { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 16px; align-items: stretch; } section { display: flex; flex-direction: column; gap: 10px; min-width: 0; padding: 16px; border-radius: 20px; background: var(--wash-2); } h4 { display: flex; align-items: center; gap: 8px; min-height: 30px; margin: 0; font-size: var(--text-md); font-weight: 650; } h4 em { padding: 1px 9px; border-radius: 999px; background: var(--wash); color: var(--text-3); font-style: normal; font-size: 11.5px; } .clr { margin-left: auto; padding: 3px 8px; border: 0; border-radius: 8px; background: none; color: var(--text-3); font: inherit; font-weight: 500; cursor: pointer; } .clr:hover { background: var(--wash); color: var(--text-1); }
  .tabs { display: inline-flex; gap: 2px; padding: 3px; border-radius: 12px; background: var(--wash); } .tabs button { padding: 4px 12px; border: 0; border-radius: 9px; background: none; color: var(--text-3); font: inherit; font-weight: 600; cursor: pointer; } .tabs .on { background: var(--sel); color: var(--sel-fg); }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; max-height: 112px; overflow: auto; } .chip1 { display: inline-flex; align-items: center; gap: 7px; padding: 4px 5px 4px 10px; border-radius: 999px; background: var(--sel); color: var(--sel-fg); font-weight: 600; font-size: var(--text-md); } .chip1:has(.av) { padding-left: 4px; } .chip1.p { padding-right: 10px; } .chip1.swci { font-family: var(--font-mono); } .chip1 i { font-style: normal; font-size: 11px; font-weight: 600; opacity: .7; } .chip1 u { width: 9px; height: 9px; border-radius: 50%; } .chip1 button { display: grid; place-items: center; width: 20px; height: 20px; padding: 0; border: 0; border-radius: 50%; background: none; color: inherit; opacity: .65; cursor: pointer; } .chip1 button:hover { opacity: 1; background: color-mix(in srgb, var(--sel-fg) 22%, transparent); }
  .find { display: flex; align-items: center; gap: 8px; } .find > :global(.sb) { flex: 1; } .list { display: flex; flex-direction: column; gap: 2px; margin: 0 -8px; height: 232px; overflow: auto; } .it { flex: none; display: flex; align-items: center; gap: 12px; padding: 6px 8px; border: 0; border-radius: 14px; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; } .it:hover, .it:focus-visible { background: var(--wash); } .it.on { background: var(--sel-row); } .add, .add:hover { position: sticky; bottom: 0; margin-top: auto; background: var(--bg-elev); border-radius: 14px; }
  .av { flex: none; display: grid; place-items: center; width: 30px; height: 30px; border-radius: 50%; background: var(--wash); color: var(--text-2); font-size: 12px; font-weight: 700; } .av.s { width: 24px; height: 24px; font-size: 10px; background: color-mix(in srgb, var(--sel-fg) 18%, transparent); color: inherit; } .av.sq { border-radius: 10px; color: color-mix(in srgb, var(--c) 80%, var(--text-1)); background: color-mix(in srgb, var(--c) 14%, transparent); } .it.on .av { background: var(--mark); color: var(--mark-fg); } .tx { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.3; } .tx b { font-weight: 620; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .tx .swci { color: var(--accent); font-family: var(--font-mono); } .tx small { color: var(--text-4); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .nw { flex: none; padding: 3px 10px; border-radius: 999px; background: color-mix(in srgb, #1f9d6b 14%, transparent); color: color-mix(in srgb, #1f9d6b 80%, var(--text-1)); font-size: 11px; font-weight: 600; }
  .hand { display: flex; flex-direction: column; gap: 8px; } .hb { display: flex; justify-content: flex-end; gap: 8px; } .nil { padding: 22px 8px; text-align: center; color: var(--text-4); } .more { align-self: flex-start; display: inline-flex; align-items: center; gap: 7px; padding: 8px 12px; border: 0; border-radius: 12px; background: none; color: var(--text-2); font: inherit; font-weight: 600; cursor: pointer; } .more:hover { background: var(--wash); }
  .what { display: flex; flex-direction: column; gap: 8px; margin-top: 16px; } .roles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; } .roles.two { grid-template-columns: 1fr 1fr; } .roles button { display: flex; flex-direction: column; gap: 3px; padding: 12px 14px; border: 0; border-radius: 16px; background: var(--wash-2); color: var(--text-1); font: inherit; text-align: left; line-height: 1.35; cursor: pointer; transition: background .14s, color .14s; } .roles button:hover { background: var(--wash); } .roles button:disabled { opacity: .45; cursor: not-allowed; } .roles b { font-weight: 640; } .roles small { color: var(--text-3); } .roles .on, .roles .on:hover { background: var(--sel); color: var(--sel-fg); } .roles .on small { color: color-mix(in srgb, var(--sel-fg) 84%, transparent); }
  .bad { padding: 12px 16px; border-radius: 16px; background: var(--error-soft); color: var(--error); } .bad ul { margin: 6px 0 0; padding: 0; list-style: none; max-height: 130px; overflow: auto; } .bad li { display: flex; flex-wrap: wrap; gap: 2px 10px; padding: 3px 0; color: var(--text-2); } .bad li span { font-weight: 620; color: var(--text-1); } .sum { margin-right: auto; color: var(--text-3); }
  :global(:root body) .btn.dark { background: var(--sel); border-color: transparent; color: var(--sel-fg); box-shadow: none; }
  @media (max-width: 760px) { .g, .roles, .roles.two { grid-template-columns: minmax(0, 1fr); } .list { height: 190px; } }
</style>
