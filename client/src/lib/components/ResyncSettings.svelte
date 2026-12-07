<script lang="ts">
  // What Lego remembers about an initiative's source extract. Resync fills it in by itself each time you apply;
  // here you can see and correct it: the status column, what each status word means, renamed headers, which side
  // owns a column, whether a blank cell clears a value, and what happens to rows the extract doesn't have.
  import { api, ApiError } from '$lib/api';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import Select from './Select.svelte';
  import { toast } from '$lib/toast.svelte';

  let { base, name, onclose, onsaved }: { base: string; name: string; onclose: () => void; onsaved?: () => void } = $props();

  type Outcome = 'open' | 'closed' | 'ignore';
  interface Settings { status_column?: string | null; words?: Record<string, Outcome>; aliases?: Record<string, string>; owners?: Record<string, 'lego' | 'source'>; blank_clears?: boolean; missing?: 'keep' | 'close' }
  const OUT = [{ value: 'open', label: 'Still open' }, { value: 'closed', label: 'Closed' }, { value: 'ignore', label: 'Leave as is' }];

  let cols = $state<{ key: string; label: string }[]>([]);
  let statusColumn = $state('');
  let words = $state<{ word: string; out: Outcome }[]>([]);
  let aliases = $state<{ header: string; key: string }[]>([]);
  let lego = $state<Record<string, boolean>>({});
  let blankClears = $state(false);
  let missing = $state<'keep' | 'close'>('keep');
  let newWord = $state('');
  let loaded = $state(false);
  let busy = $state(false);
  let err = $state('');

  $effect(() => {
    api.get<{ settings: Settings; columns: { key: string; label: string }[] }>(base + '/resync/settings').then((r) => {
      const s = r.settings ?? {};
      cols = r.columns;
      statusColumn = s.status_column ?? '';
      words = Object.entries(s.words ?? {}).map(([word, out]) => ({ word, out })).sort((a, b) => a.out.localeCompare(b.out) || a.word.localeCompare(b.word));
      aliases = Object.entries(s.aliases ?? {}).map(([header, key]) => ({ header, key }));
      lego = Object.fromEntries(Object.entries(s.owners ?? {}).map(([k, v]) => [k, v === 'lego']));
      blankClears = !!s.blank_clears; missing = s.missing ?? 'keep'; loaded = true;
    }).catch((e) => { err = e instanceof ApiError ? e.message : String(e); loaded = true; });
  });
  const owned = $derived([...cols, { key: 'owner', label: 'Owner (Lego field)' }, { key: 'due_date', label: 'Due date (Lego field)' }]);
  function addWord() {
    const w = newWord.trim();
    if (!w || words.some((x) => x.word.toLowerCase() === w.toLowerCase())) { newWord = ''; return; }
    words = [...words, { word: w, out: 'closed' }]; newWord = '';
  }
  async function save() {
    busy = true; err = '';
    try {
      await api.put(base + '/resync/settings', {
        status_column: statusColumn.trim() || null, missing, blank_clears: blankClears,
        words: Object.fromEntries(words.map((w) => [w.word, w.out])),
        aliases: Object.fromEntries(aliases.filter((a) => a.header.trim() && a.key).map((a) => [a.header, a.key])),
        owners: Object.fromEntries(Object.entries(lego).filter(([, v]) => v).map(([k]) => [k, 'lego'])),
      });
      toast('Resync settings saved', 'ok');
      onsaved?.(); onclose();
    } catch (e) { err = e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : String(e); } finally { busy = false; }
  }
</script>

<Modal title="Resync settings · {name}" {onclose} width={760} feature="Resync settings">
  {#if !loaded}<div class="skeleton" style="height:240px"></div>
  {:else}
    <p class="muted small">Lego fills these in each time you apply a resync. Change anything it got wrong; the next resync uses it.</p>

    <section>
      <h4>The extract</h4>
      <div class="grid2">
        <label class="field">Status column<input bind:value={statusColumn} placeholder="e.g. Remediation state" />
          <span class="hint">The header of the column with the source's status. Found by itself when it is called Status or State.</span></label>
        <label class="field">Rows not in the extract
          <Select bind:value={missing as any} label="Rows not in the extract" options={[{ value: 'keep', label: 'Keep them as they are' }, { value: 'close', label: 'Close them, like the source did' }]} /></label>
      </div>
      <label class="tog"><input type="checkbox" bind:checked={blankClears} /> A blank cell in the extract clears the value in Lego
        <span class="hint">Only for columns the source owns; never the identifying column or a required one. Off: a blank cell keeps what Lego has.</span></label>
    </section>

    <section>
      <h4>Status words <span class="muted">· {words.length}</span></h4>
      <p class="hint">What each value of the status column means. <b>Leave as is</b> never closes or reopens a row (e.g. “Risk accepted”, “Pending verification”).</p>
      {#if words.length}
        <div class="list">
          {#each words as w, i (w.word)}
            <div class="li"><span class="wd" class:c={w.out === 'closed'} class:ig={w.out === 'ignore'}>{w.word}</span>
              <div class="sel"><Select size="sm" bind:value={w.out as any} label="Meaning of {w.word}" options={OUT} /></div>
              <button type="button" class="x" aria-label="Forget {w.word}" title="Forget it: Lego guesses again next time" onclick={() => (words = words.filter((_, j) => j !== i))}><Icon name="x" size={13} /></button></div>
          {/each}
        </div>
      {:else}<p class="muted small">None yet: Lego guesses (closed, done, remediated, cancelled… mean closed) and remembers your choices on apply.</p>{/if}
      <div class="add"><input bind:value={newWord} placeholder="Add a word, e.g. Retired" onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addWord(); } }} />
        <button class="btn sm" type="button" onclick={addWord} disabled={!newWord.trim()}><Icon name="plus" size={12} />Add</button></div>
    </section>

    <section>
      <h4>Who owns each column</h4>
      <p class="hint">Source: the extract's value wins. Lego: edits made in Lego are kept; the extract only fills the column while it is empty.</p>
      <div class="own">
        {#each owned as c (c.key)}
          <div class="li"><span>{c.label}</span>
            <div class="seg" role="group" aria-label="Who owns {c.label}">
              <button type="button" class:on={!lego[c.key]} onclick={() => (lego[c.key] = false)}>Source</button>
              <button type="button" class:on={!!lego[c.key]} onclick={() => (lego[c.key] = true)}>Lego</button>
            </div></div>
        {/each}
      </div>
    </section>

    <section>
      <h4>Renamed headers <span class="muted">· {aliases.length}</span></h4>
      <p class="hint">Headers in the extract that go to a column with another name. Learned when you match a column by hand.</p>
      {#each aliases as a, i}
        <div class="li"><input class="hn" bind:value={a.header} aria-label="Header in the extract" /><Icon name="chevronRight" size={13} />
          <div class="sel"><Select size="sm" bind:value={a.key as any} label="Column" options={owned.map((c) => ({ value: c.key, label: c.label }))} /></div>
          <button type="button" class="x" aria-label="Remove" onclick={() => (aliases = aliases.filter((_, j) => j !== i))}><Icon name="x" size={13} /></button></div>
      {/each}
      <button class="btn ghost sm" type="button" onclick={() => (aliases = [...aliases, { header: '', key: cols[0]?.key ?? '' }])}><Icon name="plus" size={12} />Add a header name</button>
    </section>
  {/if}
  {#if err}<div class="field-error">{err}</div>{/if}
  {#snippet footer()}
    <button class="btn" onclick={onclose}>Cancel</button>
    <button class="btn primary" disabled={busy || !loaded} onclick={save}>{busy ? 'Saving…' : 'Save settings'}</button>
  {/snippet}
</Modal>

<style>
  section { padding: 12px 0; border-top: 1px solid var(--border-1); }
  section:first-of-type { border-top: 0; padding-top: 4px; }
  h4 { margin: 0 0 6px; font-size: var(--text-md); font-weight: 650; }
  .hint { display: block; color: var(--text-3); font-size: var(--text-sm); margin: 2px 0 8px; font-weight: 400; }
  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  @media (max-width: 640px) { .grid2 { grid-template-columns: 1fr; } }
  .tog { display: grid; grid-template-columns: auto 1fr; column-gap: 8px; align-items: start; font-weight: 550; }
  .tog .hint { grid-column: 2; }
  .list, .own { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 6px 16px; }
  .li { display: flex; align-items: center; gap: 8px; min-width: 0; margin-bottom: 4px; }
  .li > span:first-child { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .wd { padding: 2px 9px; border-radius: 999px; background: var(--wash-2); font-size: var(--text-sm); }
  .wd.c { background: color-mix(in srgb, #1f9d6b 13%, transparent); color: #157a52; }
  .wd.ig { background: var(--wash); color: var(--text-3); }
  .sel { width: 160px; flex: none; }
  .x { border: 0; background: none; color: var(--text-3); cursor: pointer; padding: 4px; border-radius: 6px; display: grid; place-items: center; }
  .x:hover { background: var(--wash-2); color: var(--text-1); }
  .add { display: flex; gap: 8px; margin-top: 8px; } .add input { width: 260px; }
  .own .seg { display: inline-flex; padding: 3px; flex: none; } .own .seg button { height: 26px; padding: 0 12px; font-size: var(--text-sm); }
  .hn { width: 200px; }
</style>
