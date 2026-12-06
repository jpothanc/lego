<script lang="ts">
  // A stream's crews: groups of its SWCIs, each with a crew lead and members who follow those SWCIs on the
  // Crews screen. Admins and the stream's leads keep them here; the server enforces who may.
  import { api, ApiError } from '$lib/api';
  import { askConfirm } from '$lib/confirm.svelte';
  import { CREW_ROLE, crewLeads, type Crew } from '$lib/crews.svelte';
  import { people, personName, searchPeople, userOptions } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import FilterMenu from './FilterMenu.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import Select from './Select.svelte';

  type App = { id: number; swci: string; name: string; crew_id?: number | null };
  let { streamId, streamName, apps, canManage = false, onchange }:
    { streamId: number; streamName: string; apps: App[]; canManage?: boolean; onchange?: () => void } = $props();

  let list = $state<Crew[] | null>(null);
  let crewPeople = $state(new Set<string>());
  let error = $state<string | null>(null);
  async function load() {
    try { const r = await api.get<{ items: Crew[]; crew_people: string[] }>('/api/v1/crews'); list = r.items.filter((c) => c.stream_id === streamId); crewPeople = new Set(r.crew_people); }
    catch (e) { error = (e as Error).message; }
  }
  $effect(() => { void streamId; list = null; load(); });

  const crewOf = $derived(new Map(apps.map((a) => [a.id, a.crew_id ?? null])));
  const loose = $derived(apps.filter((a) => !crewOf.get(a.id)));

  // ── new crew ────────────────────────────────────────────────────
  let adding = $state(false);
  let newName = $state('');
  let busy = $state(false);
  let errs = $state<Record<string, string>>({});
  async function create() {
    busy = true; errs = {};
    try {
      const c = await api.post<Crew>('/api/v1/crews', { stream_id: streamId, name: newName });
      toast(`${c.name} added to ${streamName}`, 'ok', 2200);
      newName = ''; adding = false;
      await load(); open(c.id);
    } catch (e) { if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error'); } }
    finally { busy = false; }
  }

  // ── one crew: details, people, SWCIs ────────────────────────────
  let editId = $state<number | null>(null);
  const ed = $derived(list?.find((c) => c.id === editId) ?? null);
  let form = $state({ name: '', description: '', color: '', email: '', active: true });
  function open(id: number) {
    const c = list?.find((x) => x.id === id);
    if (!c) return;
    form = { name: c.name, description: c.description ?? '', color: c.color ?? '', email: c.email ?? '', active: c.active };
    errs = {}; pick = null; role = 'member'; who = ''; addApps = []; swciQ = ''; pasting = false; pasteText = '';
    mtab = 'people'; editId = id;
  }
  let mtab = $state<'people' | 'swcis' | 'details'>('people');
  let swciQ = $state('');
  const SWATCH = ['#0f766e', '#2563eb', '#e60000', '#c4501c', '#a86b00', '#1f8a5b', '#17739f', '#4f46e5', '#c2366b', '#64748b'];
  const dirty = $derived(!!ed && (form.name !== ed.name || form.description !== (ed.description ?? '') || form.color !== (ed.color ?? '')
    || form.email !== (ed.email ?? '') || form.active !== ed.active));
  async function save() {
    if (!ed) return;
    busy = true; errs = {};
    try {
      await api.patch(`/api/v1/crews/${ed.id}`, { version: ed.version, ...form });
      toast('Saved', 'ok', 1800); await changed();
    } catch (e) { if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error'); } }
    finally { busy = false; }
  }
  async function remove() {
    if (!ed) return;
    if (!await askConfirm({ title: 'Delete crew', message: `Delete ${ed.name}?`, tone: 'warn', confirmLabel: 'Delete',
      detail: `${ed.swci_count ? `Its ${ed.swci_count} SWCI${ed.swci_count > 1 ? 's stay' : ' stays'} in ${streamName}, in no crew. ` : ''}${ed.members.length ? 'Its people stop seeing them.' : ''}` })) return;
    try { await api.del(`/api/v1/crews/${ed.id}`); toast('Crew deleted', 'ok', 2000); editId = null; await changed(); }
    catch (e) { toast((e as Error).message, 'error'); }
  }

  let pick = $state<string | null>(null);
  let role = $state<'crew_lead' | 'member'>('member');
  let who = $state('');
  const isNew = $derived(!!pick && !people.items.some((p) => p.user_id.toLowerCase() === pick!.toLowerCase()));
  // People with the Crew access level first: they are who crews are for. Anyone else can still be picked.
  const isCrewPerson = (id: string) => crewPeople.has(id.toLowerCase());
  const personOpts = $derived(userOptions().filter((o) => !ed?.members.some((m) => m.user_id === o.value.toLowerCase()))
    .map((o) => (isCrewPerson(o.value) ? { ...o, hint: `Crew access · ${o.value}` } : o))
    .toSorted((a, b) => Number(isCrewPerson(b.value)) - Number(isCrewPerson(a.value))));
  async function addPerson() {
    if (!ed || !pick) return;
    busy = true; errs = {};
    try {
      await api.post(`/api/v1/crews/${ed.id}/members`, { user_id: pick, role, display_name: isNew ? who || undefined : undefined });
      toast(`${isNew ? who || pick : personName(pick)} added as ${CREW_ROLE[role].toLowerCase()}`, 'ok', 2200);
      pick = null; who = ''; role = 'member'; await changed();
    } catch (e) { if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error'); } }
    finally { busy = false; }
  }
  async function setRole(uid: string, r: string | null) {
    if (!ed || !r) return;
    try { await api.post(`/api/v1/crews/${ed.id}/members`, { user_id: uid, role: r }); await changed(); }
    catch (e) { toast((e as Error).message, 'error'); }
  }
  async function dropPerson(uid: string, name: string) {
    if (!ed) return;
    try { await api.del(`/api/v1/crews/${ed.id}/members/${encodeURIComponent(uid)}`); toast(`${name} removed`, 'ok', 1800); await changed(); }
    catch (e) { toast((e as Error).message, 'error'); }
  }

  let addApps = $state<string[]>([]);
  const inCrew = $derived(ed ? apps.filter((a) => crewOf.get(a.id) === ed.id) : []);
  const appOpts = $derived(ed ? apps.filter((a) => crewOf.get(a.id) !== ed.id).map((a) => {
    const other = list?.find((c) => c.id === crewOf.get(a.id));
    return { value: String(a.id), label: `${a.swci} · ${a.name}${other ? ` (now ${other.name})` : ''}` };
  }) : []);
  async function setApps(ids: number[], mode: 'add' | 'remove') {
    if (!ed || !ids.length) return;
    busy = true;
    try {
      const r = await api.put<{ changed: number }>(`/api/v1/crews/${ed.id}/swcis`, { application_ids: ids, mode });
      toast(mode === 'add' ? `${r.changed} SWCI${r.changed === 1 ? '' : 's'} put in ${ed.name}` : `Taken out of ${ed.name}`, 'ok', 2000);
      addApps = []; await changed();
    } catch (e) { toast((e as Error).message, 'error'); } finally { busy = false; }
  }
  // Paste SWCI codes (from Excel, an email…): any mix of new lines, commas, semicolons, tabs or spaces.
  let pasting = $state(false);
  let pasteText = $state('');
  const bySwci = $derived(new Map(apps.map((a) => [a.swci.trim().toLowerCase(), a])));
  const pasted = $derived.by(() => {
    const seen = new Set<string>(), found: App[] = [], unknown: string[] = [];
    for (const raw of pasteText.split(/[\s,;|]+/)) {
      const k = raw.trim().replace(/^["']|["']$/g, '').toLowerCase();
      if (!k || seen.has(k)) continue;
      seen.add(k);
      const a = bySwci.get(k);
      if (a) found.push(a); else unknown.push(raw.trim());
    }
    return { found, unknown, already: found.filter((a) => crewOf.get(a.id) === ed?.id), moving: found.filter((a) => crewOf.get(a.id) && crewOf.get(a.id) !== ed?.id) };
  });
  const toAdd = $derived(pasted.found.filter((a) => crewOf.get(a.id) !== ed?.id));
  async function addPasted() {
    if (!toAdd.length) return;
    await setApps(toAdd.map((a) => a.id), 'add');
    pasteText = ''; pasting = false;
  }

  async function changed() { await load(); onchange?.(); }
</script>

<section class="card span">
  <div class="card-head">
    <h3>Crews</h3>{#if list}<span class="count">{list.length}</span>{/if}
    <span class="spacer"></span>
    {#if list?.length}<a class="btn sm ghost" href="/crews"><Icon name="layers" size={13} />Crews screen</a>{/if}
    {#if canManage}<button class="btn sm primary" onclick={() => { adding = !adding; errs = {}; }}><Icon name="plus" size={13} />New crew</button>{/if}
  </div>
  {#if adding}
    <form class="add" onsubmit={(e) => { e.preventDefault(); create(); }}>
      <input bind:value={newName} placeholder="Crew name, e.g. Payments Crew" aria-label="Crew name" class:invalid={!!errs.name} maxlength="120" />
      <button class="btn primary" disabled={busy || !newName.trim()}>Add crew</button>
      <button type="button" class="btn ghost" onclick={() => (adding = false)}>Cancel</button>
      {#if errs.name}<span class="field-error">{errs.name}</span>{/if}
    </form>
  {/if}
  {#if error}<div class="none">{error}</div>
  {:else if !list}<div class="skeleton" style="height:80px;margin:10px 14px"></div>
  {:else}
    <div class="clist">
    {#each list as c (c.id)}
      {@const leads = c.members.filter((m) => m.role === 'crew_lead')}
      <div class="crow" class:off={!c.active} style="--c:{c.color ?? 'var(--border-3)'}">
        <span class="nm"><b>{c.name}</b>{#if !c.active}<span class="tag">inactive</span>{/if}
          {#if c.description}<small>{c.description}</small>{/if}</span>
        <span class="leads">
          {#each leads.slice(0, 3) as m (m.user_id)}<span class="ld" title="Crew lead · {m.display_name}"><i>{m.display_name.split(/\s+/).map((x) => x[0]).slice(0, 2).join('').toUpperCase()}</i>{leads.length === 1 ? m.display_name : m.display_name.split(/\s+/)[0]}</span>{/each}
          {#if leads.length > 3}<span class="more">+{leads.length - 3}</span>{/if}
          {#if !leads.length}<span class="nolead">No lead</span>{/if}
        </span>
        <span class="n" title="People in the crew"><Icon name="user" size={12} />{c.members.length}</span>
        <span class="n" title="SWCIs in the crew"><Icon name="apps" size={12} />{c.swci_count}</span>
        <span class="acts">
          <a class="ib" href="/crews?crew={c.id}" title="Progress" aria-label="Progress of {c.name}"><Icon name="dashboard" size={14} /></a>
          {#if c.can_manage}<button class="ib" onclick={() => open(c.id)} title="Manage" aria-label="Manage {c.name}"><Icon name="settings" size={14} /></button>{/if}
        </span>
      </div>
    {:else}
      <div class="none">No crews yet.{#if canManage}&nbsp;Add one to group SWCIs and give their crew lead a view of how they are doing.{/if}</div>
    {/each}
    </div>
    {#if list.length && apps.length}
      <div class="loose" class:ok={!loose.length}>
        {#if loose.length}<Icon name="alert" size={13} />{loose.length} of {apps.length} SWCIs are in no crew{#if loose.length <= 6}: {loose.map((a) => a.swci).join(', ')}{/if}
        {:else}<Icon name="check" size={13} />Every SWCI of {streamName} is in a crew{/if}
      </div>
    {/if}
  {/if}
</section>

{#if ed}
  {@const leadsOf = ed.members.filter((m) => m.role === 'crew_lead')}
  {@const membersOf = ed.members.filter((m) => m.role !== 'crew_lead')}
  <Modal title={ed.name} onclose={() => (editId = null)} width={700}>
    <div class="cm" style="--c:{form.color || ed.color || '#9ca3af'}">
      <div class="hero">
        <span class="mark">{ed.name.split(/\s+/).map((x) => x[0]).slice(0, 2).join('').toUpperCase()}</span>
        <div class="ht">
          <b>{ed.name}</b>
          <small>{streamName}{#if ed.description} · {ed.description}{/if}</small>
        </div>
        <span class="state" class:off={!ed.active}><i></i>{ed.active ? 'Active' : 'Inactive'}</span>
      </div>
      <div class="kp">
        <div><b>{leadsOf.length}</b><small>{leadsOf.length === 1 ? 'Crew lead' : 'Crew leads'}</small></div>
        <div><b>{membersOf.length}</b><small>{membersOf.length === 1 ? 'Member' : 'Members'}</small></div>
        <div><b>{inCrew.length}</b><small>SWCIs</small></div>
        <div class:warn={loose.length > 0}><b>{loose.length}</b><small>Stream SWCIs in no crew</small></div>
      </div>

      <div class="mt" role="tablist">
        {#each [['people', 'People', 'user', ed.members.length], ['swcis', 'SWCIs', 'apps', inCrew.length], ['details', 'Details', 'edit', null]] as [k, l, ic, n] (k)}
          <button role="tab" aria-selected={mtab === k} class:on={mtab === k} onclick={() => (mtab = k as typeof mtab)}><Icon name={ic as string} size={14} />{l}{#if n !== null}<em>{n}</em>{/if}</button>
        {/each}
      </div>

      {#if mtab === 'people'}
        <div class="pane">
          <div class="bar">
            <div class="grow"><Select bind:value={pick} options={personOpts} remoteSearch={searchPeople} allowCustom placeholder="Find a person, or type a login…" label="Person" /></div>
            <div class="seg2" role="radiogroup" aria-label="Role">
              <button role="radio" aria-checked={role === 'crew_lead'} class:on={role === 'crew_lead'} onclick={() => (role = 'crew_lead')}>Crew lead</button>
              <button role="radio" aria-checked={role === 'member'} class:on={role === 'member'} onclick={() => (role = 'member')}>Member</button>
            </div>
            <button class="btn sm primary" disabled={!pick || busy || (isNew && !who.trim())} onclick={addPerson}><Icon name="plus" size={13} />Add</button>
          </div>
          {#if isNew}<div class="newp"><Icon name="user" size={14} /><span><b>{pick}</b> isn't in Lego yet and will be added with Crew access.</span>
            <input bind:value={who} placeholder="Full name *" aria-label="Full name" class:invalid={!!errs.display_name} /></div>{/if}
          {#if errs.user_id || errs.display_name}<span class="field-error">{errs.user_id || errs.display_name}</span>{/if}

          {#each [['Crew leads', leadsOf], ['Members', membersOf]] as [label, group] (label)}
            {@const g = group as typeof ed.members}
            <div class="grp">
              <div class="gh">{label}<em>{g.length}</em></div>
              {#if g.length}
                <div class="pg">
                  {#each g as m (m.user_id)}
                    <div class="pc" class:lead={m.role === 'crew_lead'}>
                      <span class="av">{m.display_name.split(/\s+/).map((x) => x[0]).slice(0, 2).join('').toUpperCase()}</span>
                      <span class="who"><b>{m.display_name}</b><small>{m.user_id}</small></span>
                      <button class="flip" onclick={() => setRole(m.user_id, m.role === 'crew_lead' ? 'member' : 'crew_lead')}
                        title={m.role === 'crew_lead' ? 'Make a member' : 'Make crew lead'} aria-label={m.role === 'crew_lead' ? `Make ${m.display_name} a member` : `Make ${m.display_name} crew lead`}>
                        <Icon name={m.role === 'crew_lead' ? 'arrowLeft' : 'award'} size={13} /></button>
                      <button class="rm" onclick={() => dropPerson(m.user_id, m.display_name)} aria-label="Remove {m.display_name}" title="Remove from the crew"><Icon name="x" size={13} /></button>
                    </div>
                  {/each}
                </div>
              {:else}
                <div class="ghost">{label === 'Crew leads' ? 'No crew lead yet. Pick someone above and choose Crew lead.' : 'No members yet.'}</div>
              {/if}
            </div>
          {/each}
        </div>

      {:else if mtab === 'swcis'}
        <div class="pane">
          <div class="bar">
            {#if appOpts.length}<FilterMenu label={addApps.length ? `${addApps.length} chosen` : 'Choose SWCIs'} options={appOpts} bind:selected={addApps} />{/if}
            <button class="btn sm primary" disabled={busy || !addApps.length} onclick={() => setApps(addApps.map(Number), 'add')}><Icon name="plus" size={13} />Put in crew</button>
            <span class="spacer"></span>
            <button class="btn sm ghost" class:on={pasting} onclick={() => (pasting = !pasting)}><Icon name="list" size={13} />Paste</button>
            {#if loose.length}<button class="btn sm ghost" disabled={busy} onclick={() => setApps(loose.map((a) => a.id), 'add')} title="Every SWCI of the stream that is in no crew yet">All {loose.length} unassigned</button>{/if}
          </div>
          {#if pasting}
            <div class="paste">
              <textarea bind:value={pasteText} rows="4" placeholder={'Paste SWCI codes: one per line, or separated by commas or spaces\ne.g. AT-1, AT-2, AT-7'} aria-label="SWCI codes"></textarea>
              <div class="pf">
                {#if pasteText.trim()}
                  <span class="ok"><Icon name="check" size={13} /><b>{toAdd.length}</b> to add</span>
                  {#if pasted.moving.length}<span class="mv" title={pasted.moving.map((a) => a.swci).join(', ')}><b>{pasted.moving.length}</b> move from another crew</span>{/if}
                  {#if pasted.already.length}<span class="muted"><b>{pasted.already.length}</b> already in</span>{/if}
                  {#if pasted.unknown.length}<span class="bad" title={pasted.unknown.join(', ')}><Icon name="alert" size={13} /><b>{pasted.unknown.length}</b> not in {streamName}: {pasted.unknown.slice(0, 6).join(', ')}{pasted.unknown.length > 6 ? '…' : ''}</span>{/if}
                {:else}<span class="muted">Codes from Excel or an email work as they are.</span>{/if}
                <span class="spacer"></span>
                <button class="btn sm ghost" onclick={() => { pasteText = ''; pasting = false; }}>Cancel</button>
                <button class="btn sm primary" disabled={busy || !toAdd.length} onclick={addPasted}><Icon name="plus" size={13} />Add {toAdd.length || ''}</button>
              </div>
            </div>
          {/if}
          {#if inCrew.length > 8}
            <div class="find"><Icon name="search" size={13} /><input bind:value={swciQ} placeholder="Filter {inCrew.length} SWCIs" aria-label="Filter SWCIs" /></div>
          {/if}
          {#if inCrew.length}
            <div class="sg">
              {#each inCrew.filter((a) => !swciQ.trim() || `${a.swci} ${a.name}`.toLowerCase().includes(swciQ.trim().toLowerCase())) as a (a.id)}
                <div class="si"><b class="mono">{a.swci}</b><span>{a.name}</span>
                  <button onclick={() => setApps([a.id], 'remove')} aria-label="Take {a.swci} out" title="Take out of the crew"><Icon name="x" size={12} /></button></div>
              {/each}
            </div>
          {:else}
            <div class="ghost">No SWCIs yet. Choose them, paste a list, or take every unassigned one.</div>
          {/if}
        </div>

      {:else}
        <div class="pane form">
          <div class="two">
            <label class="field">Name<input bind:value={form.name} maxlength="120" class:invalid={!!errs.name} /></label>
            <label class="field">Shared mailbox<input bind:value={form.email} type="email" placeholder="crew@company.com" class:invalid={!!errs.email} /></label>
          </div>
          <label class="field">Description<input bind:value={form.description} maxlength="500" placeholder="What the crew looks after" /></label>
          <div class="field">Colour
            <div class="sw">
              {#each SWATCH as c}<button type="button" style="--s:{c}" class:on={form.color === c} aria-label="Colour {c}" aria-pressed={form.color === c} onclick={() => (form.color = c)}>{#if form.color === c}<Icon name="check" size={12} />{/if}</button>{/each}
              <label class="cus" title="Any colour"><input type="color" value={form.color || '#9ca3af'} oninput={(e) => (form.color = (e.target as HTMLInputElement).value)} aria-label="Any colour" /></label>
              {#if form.color}<button class="lk" type="button" onclick={() => (form.color = '')}>No colour</button>{/if}
            </div>
          </div>
          <label class="tg"><input type="checkbox" bind:checked={form.active} /><span class="track"><i></i></span><span><b>Active</b><small>{form.active ? 'Its people see it on the Crews screen' : 'Hidden from the Crews screen; SWCIs can’t be added'}</small></span></label>
          {#if errs.name || errs.email || errs.color}<span class="field-error">{errs.name || errs.email || errs.color}</span>{/if}
          <div class="sv"><span class="muted small">{dirty ? 'Unsaved changes' : 'Saved'}</span><button class="btn sm primary" disabled={busy || !dirty || !form.name.trim()} onclick={save}>Save details</button></div>
        </div>
      {/if}
    </div>
    {#snippet footer()}<button class="btn ghost danger" onclick={remove}><Icon name="trash" size={14} />Delete crew</button><span class="spacer"></span><a class="btn" href="/crews?crew={ed.id}"><Icon name="dashboard" size={14} />Progress</a><button class="btn primary" onclick={() => (editId = null)}>Done</button>{/snippet}
  </Modal>
{/if}

<style>
  .span { grid-column: 1 / -1; }
  .card-head { gap: 6px; } .spacer { flex: 1; }
  .count { padding: 0 7px; border-radius: 999px; background: var(--wash); color: var(--text-3); font-size: 11px; font-weight: 650; line-height: 18px; font-variant-numeric: tabular-nums; }
  .add { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; } .card > .add { padding: 10px 14px; border-top: 1px solid var(--border-1); }
  .add input { flex: 1; min-width: 200px; height: 30px; }
  .clist { display: flex; flex-direction: column; gap: 4px; padding: 4px 8px 8px; }
  .crow { position: relative; display: flex; align-items: center; gap: 10px; height: 40px; padding: 0 6px 0 14px; border-radius: 10px; background: var(--wash-2); transition: background .12s; }
  .crow::before { content: ''; position: absolute; left: 5px; top: 9px; bottom: 9px; width: 3px; border-radius: 3px; background: var(--c); }
  .crow:hover { background: var(--wash); }
  .crow.off { opacity: .6; }
  .nm { flex: 1 1 0; min-width: 90px; display: flex; align-items: baseline; gap: 8px; overflow: hidden; white-space: nowrap; }
  .nm b { font-weight: 640; font-size: var(--text-md); }
  .nm small { color: var(--text-4); font-size: var(--text-sm); overflow: hidden; text-overflow: ellipsis; }
  .tag { padding: 0 6px; border-radius: 6px; background: var(--wash); color: var(--text-3); font-size: 10.5px; font-weight: 600; text-transform: uppercase; letter-spacing: .03em; }
  .leads { flex: 0 1 auto; min-width: 0; display: flex; align-items: center; gap: 4px; overflow: hidden; }
  .ld { display: inline-flex; align-items: center; gap: 5px; height: 22px; padding: 0 8px 0 2px; border-radius: 999px; background: var(--bg-elev); font-size: var(--text-sm); color: var(--text-2); white-space: nowrap; box-shadow: inset 0 0 0 1px var(--border-1); }
  .ld i { display: grid; place-items: center; width: 18px; height: 18px; border-radius: 50%; background: var(--sel); color: var(--sel-fg); font-size: 9px; font-style: normal; font-weight: 700; }
  .more, .nolead { font-size: var(--text-sm); color: var(--text-4); white-space: nowrap; } .nolead { color: #b45309; }
  .n { flex: none; display: inline-flex; align-items: center; gap: 4px; min-width: 38px; justify-content: flex-end; color: var(--text-2); font-size: var(--text-sm); font-weight: 600; font-variant-numeric: tabular-nums; }
  .n :global(svg) { color: var(--text-4); }
  .acts { flex: none; display: flex; gap: 2px; }
  .ib { display: grid; place-items: center; width: 28px; height: 28px; padding: 0; border: 0; border-radius: 8px; background: none; color: var(--text-3); cursor: pointer; text-decoration: none; transition: background .12s, color .12s; }
  .ib:hover { background: var(--bg-elev); color: var(--text-1); text-decoration: none; }
  .none { padding: 12px 6px; color: var(--text-3); }
  .loose { display: flex; align-items: center; gap: 6px; margin: 0 8px 8px; padding: 6px 10px; border-radius: 8px; background: color-mix(in srgb, #b45309 8%, transparent); color: #b45309; font-size: var(--text-sm); }
  .loose.ok { background: color-mix(in srgb, var(--success) 8%, transparent); }
  .loose.ok { color: var(--success); }
  /* ── manage window ── */
  .cm { display: flex; flex-direction: column; gap: 8px; margin-top: -6px; }
  .hero { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-radius: 12px;
    background: linear-gradient(120deg, color-mix(in srgb, var(--c) 16%, var(--bg-elev)), color-mix(in srgb, var(--c) 4%, var(--bg-elev)) 70%);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--c) 22%, transparent); }
  .mark { flex: none; display: grid; place-items: center; width: 30px; height: 30px; border-radius: 9px; background: var(--c); color: #fff; font-size: 11.5px; font-weight: 750; letter-spacing: .02em; box-shadow: 0 6px 14px -6px color-mix(in srgb, var(--c) 70%, transparent); }
  .ht { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.3; }
  .ht b { font-size: 14px; font-weight: 700; letter-spacing: -.015em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .ht small { color: var(--text-3); font-size: var(--text-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .state { flex: none; display: inline-flex; align-items: center; gap: 6px; height: 24px; padding: 0 10px; border-radius: 999px; background: var(--bg-elev); color: var(--success); font-size: 11.5px; font-weight: 650; box-shadow: inset 0 0 0 1px var(--border-1); }
  .state i { width: 7px; height: 7px; border-radius: 50%; background: currentColor; box-shadow: 0 0 0 3px color-mix(in srgb, currentColor 18%, transparent); }
  .state.off { color: var(--text-4); }
  .kp { display: flex; flex-wrap: wrap; gap: 5px; }
  .kp > div { display: inline-flex; align-items: baseline; gap: 5px; height: 24px; padding: 0 9px; border-radius: 999px; background: var(--wash-2); box-shadow: inset 0 0 0 1px var(--border-1); line-height: 24px; }
  .kp b { font-size: 12.5px; font-weight: 720; font-variant-numeric: tabular-nums; }
  .kp small { color: var(--text-3); font-size: 11.5px; white-space: nowrap; }
  .kp .warn b { color: #b45309; }
  .mt { display: flex; gap: 2px; padding: 3px; border-radius: 11px; background: var(--wash-2); box-shadow: inset 0 0 0 1px var(--border-1); }
  .mt button { flex: 1; display: inline-flex; align-items: center; justify-content: center; gap: 6px; height: 26px; border: 0; border-radius: 7px; background: none; color: var(--text-3); font: inherit; font-size: 12px; font-weight: 620; cursor: pointer; transition: background .15s, color .15s, box-shadow .15s; }
  .mt button:hover { color: var(--text-1); }
  .mt button.on { background: var(--bg-elev); color: var(--text-1); box-shadow: 0 1px 2px rgba(10, 12, 20, .08), 0 4px 10px -4px rgba(10, 12, 20, .14), inset 0 0 0 1px var(--border-1); }
  .mt button.on :global(svg) { color: var(--c); }
  .mt em { min-width: 18px; padding: 0 5px; border-radius: 999px; background: var(--wash); color: var(--text-3); font-style: normal; font-size: 10.5px; font-weight: 700; line-height: 17px; text-align: center; font-variant-numeric: tabular-nums; }
  .mt button.on em { background: color-mix(in srgb, var(--c) 16%, transparent); color: color-mix(in srgb, var(--c) 70%, var(--text-1)); }
  .pane { display: flex; flex-direction: column; gap: 8px; min-height: 200px; animation: fade .18s ease-out; }
  @keyframes fade { from { opacity: 0; transform: translateY(3px); } }
  .bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .grow { flex: 1; min-width: 180px; }
  .seg2 { flex: none; display: inline-flex; padding: 2px; border-radius: 9px; background: var(--wash-2); box-shadow: inset 0 0 0 1px var(--border-1); }
  .seg2 button { height: 26px; padding: 0 10px; border: 0; border-radius: 7px; background: none; color: var(--text-3); font: inherit; font-size: 12px; font-weight: 620; cursor: pointer; }
  .seg2 button.on { background: var(--bg-elev); color: var(--text-1); box-shadow: 0 1px 2px rgba(10, 12, 20, .1), inset 0 0 0 1px var(--border-1); }
  .newp { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; padding: 8px 10px; border-radius: 10px; background: var(--accent-soft); color: var(--text-2); font-size: var(--text-sm); }
  .newp input { flex: 1 1 180px; height: 28px; }
  .grp { display: flex; flex-direction: column; gap: 4px; }
  .gh { display: flex; align-items: center; gap: 6px; font-size: 10.5px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--text-4); }
  .gh em { padding: 0 6px; border-radius: 999px; background: var(--wash); font-style: normal; letter-spacing: 0; color: var(--text-3); line-height: 16px; }
  .pg { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 4px; }
  .pc { display: flex; align-items: center; gap: 7px; height: 32px; padding: 0 2px 0 5px; border-radius: 8px; background: var(--bg-elev); box-shadow: inset 0 0 0 1px var(--border-1); transition: box-shadow .12s, transform .12s; }
  .pc:hover { box-shadow: inset 0 0 0 1px var(--border-3), 0 4px 12px -8px rgba(10, 12, 20, .3); }
  .pc .av { flex: none; display: grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; background: var(--wash); color: var(--text-2); font-size: 9px; font-weight: 700; }
  .pc.lead .av { background: var(--c); color: #fff; }
  .pc .who { flex: 1; min-width: 0; display: flex; align-items: baseline; gap: 6px; line-height: 1.2; }
  .pc .who b { flex: 0 1 auto; min-width: 0; font-size: 12.5px; font-weight: 620; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .pc .who small { flex: 0 10 auto; min-width: 0; color: var(--text-4); font-size: 10.5px; font-family: var(--font-mono, monospace); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .flip, .rm { flex: none; display: grid; place-items: center; width: 22px; height: 22px; padding: 0; border: 0; border-radius: 7px; background: none; color: var(--text-4); cursor: pointer; opacity: 0; transition: opacity .12s, background .12s, color .12s; }
  .pc:hover :is(.flip, .rm), :is(.flip, .rm):focus-visible { opacity: 1; }
  .flip:hover { background: var(--wash); color: var(--text-1); }
  .rm:hover { background: var(--error-soft); color: var(--error); }
  @media (hover: none) { .flip, .rm { opacity: 1; } }
  .ghost { padding: 8px 10px; border-radius: 8px; border: 1px dashed var(--border-2); color: var(--text-4); font-size: var(--text-sm); text-align: center; }
  .paste { display: flex; flex-direction: column; gap: 8px; padding: 8px; border-radius: 12px; background: var(--wash-2); box-shadow: inset 0 0 0 1px var(--border-1); }
  .paste textarea { width: 100%; resize: vertical; min-height: 80px; font-family: var(--font-mono, monospace); font-size: var(--text-md); background: var(--bg-elev); }
  .pf { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 12px; font-size: var(--text-sm); color: var(--text-2); }
  .pf > span { display: inline-flex; align-items: center; gap: 5px; } .pf .ok { color: var(--success); } .pf .mv { color: #b45309; } .pf .bad { color: var(--error); }
  .find { display: flex; align-items: center; gap: 6px; height: 30px; padding: 0 10px; border-radius: 9px; background: var(--wash-2); color: var(--text-4); }
  .find input { flex: 1; height: 28px !important; padding: 0 !important; border: 0 !important; background: none !important; box-shadow: none !important; }
  .sg { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 4px; max-height: 300px; overflow: auto; padding: 1px; }
  .si { display: flex; align-items: center; gap: 7px; height: 26px; padding: 0 2px 0 8px; border-radius: 7px; background: var(--bg-elev); box-shadow: inset 0 0 0 1px var(--border-1); font-size: var(--text-sm); }
  .si b { flex: none; color: var(--accent); font-weight: 680; font-size: 11.5px; }
  .si span { flex: 1; min-width: 0; color: var(--text-3); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .si button { flex: none; display: grid; place-items: center; width: 20px; height: 20px; padding: 0; border: 0; border-radius: 6px; background: none; color: var(--text-4); cursor: pointer; opacity: 0; transition: opacity .12s; }
  .si:hover button, .si button:focus-visible { opacity: 1; } .si button:hover { background: var(--error-soft); color: var(--error); }
  @media (hover: none) { .si button { opacity: 1; } }
  .form { gap: 12px; }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .field { display: flex; flex-direction: column; gap: 4px; font-size: var(--text-sm); color: var(--text-3); font-weight: 600; }
  .field input { height: 32px; }
  .sw { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; margin-top: 4px; }
  .sw > button { display: grid; place-items: center; width: 24px; height: 24px; padding: 0; border: 0; border-radius: 50%; background: var(--s); color: #fff; cursor: pointer; transition: transform .14s, box-shadow .14s; }
  .sw > button:hover { transform: scale(1.12); } .sw > button.on { box-shadow: 0 0 0 2px var(--bg-1), 0 0 0 4px var(--s); }
  .cus { display: grid; place-items: center; width: 24px; height: 24px; border-radius: 50%; overflow: hidden; background: conic-gradient(#e60000, #a86b00, #1f8a5b, #17739f, #4f46e5, #c2366b, #e60000); cursor: pointer; }
  .cus input { opacity: 0; width: 24px; height: 24px; cursor: pointer; }
  .lk { border: 0; background: none; padding: 0 4px; color: var(--text-3); font: inherit; font-size: var(--text-sm); cursor: pointer; } .lk:hover { color: var(--accent); }
  .tg { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 10px; background: var(--wash-2); cursor: pointer; }
  .tg input { position: absolute; opacity: 0; pointer-events: none; }
  .track { flex: none; position: relative; width: 34px; height: 20px; border-radius: 999px; background: var(--border-3); transition: background .18s; }
  .track i { position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%; background: #fff; box-shadow: 0 1px 3px rgba(0, 0, 0, .25); transition: transform .2s cubic-bezier(.3, 1.4, .5, 1); }
  .tg input:checked + .track { background: #1f9d6b; } .tg input:checked + .track i { transform: translateX(14px); }
  .tg input:focus-visible + .track { box-shadow: 0 0 0 4px var(--ring); }
  .tg > span:last-child { display: flex; flex-direction: column; line-height: 1.3; } .tg b { font-weight: 620; font-size: var(--text-md); } .tg small { color: var(--text-4); font-size: var(--text-sm); }
  .sv { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding-top: 10px; border-top: 1px solid var(--border-1); }
  .btn.on { background: var(--wash); }
  .danger { color: var(--error); }
  @media (max-width: 640px) { .two { grid-template-columns: 1fr; } .leads { display: none; } }
</style>
