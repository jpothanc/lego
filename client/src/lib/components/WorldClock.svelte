<script lang="ts">
  import { glide } from '$lib/glide';
  // Local times around the world. Pin the cities you work with; drag the slider to find a time that suits everyone.
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import SearchBox from './SearchBox.svelte';
  import { apart, CITIES, DEFAULT_PINS, phaseForHour, REGIONS, snapshot, type City, type Snap } from '$lib/cities';

  let open = $state(false);
  let now = $state(new Date());
  let tab = $state('pins');
  let q = $state('');
  let shift = $state(0);      // minutes from now, for planning
  let pins = $state<string[]>(DEFAULT_PINS);
  try { const s = JSON.parse(localStorage.getItem('lego.clock') ?? 'null'); if (Array.isArray(s)) pins = s.filter((x) => CITIES.some((c) => c.id === x)); } catch { /* storage blocked */ }

  $effect(() => {
    if (!open) return;
    now = new Date(); shift = 0; q = '';
    const id = setInterval(() => (now = new Date()), 1000);
    return () => clearInterval(id);
  });
  const here = Intl.DateTimeFormat().resolvedOptions().timeZone;
  // The tiles show minutes, so they are worked out once a minute.
  const minute = $derived(Math.floor(now.getTime() / 60000));
  const at = $derived(new Date((minute + shift) * 60000));
  const me = $derived(snapshot(here, at));
  const snaps = $derived.by(() => { const m = new Map<string, Snap>(); if (open) for (const c of shown) if (!m.has(c.tz)) m.set(c.tz, snapshot(c.tz, at)); return m; });
  const shown = $derived.by(() => {
    const w = q.trim().toLowerCase();
    if (w) return CITIES.filter((c) => `${c.name} ${c.country} ${c.region}`.toLowerCase().includes(w));
    if (tab === 'pins') return pins.map((p) => CITIES.find((c) => c.id === p)).filter((c): c is City => !!c);
    return CITIES.filter((c) => c.region === tab);
  });
  const count = (r: string) => CITIES.filter((c) => c.region === r).length;
  function pin(c: City) { pins = pins.includes(c.id) ? pins.filter((x) => x !== c.id) : [...pins, c.id]; try { localStorage.setItem('lego.clock', JSON.stringify(pins)); } catch { /* storage blocked */ } }
  const ICON = { night: 'moon', dawn: 'sun', day: 'sun', dusk: 'sun' };
  const hms = $derived(now.toLocaleTimeString('en-GB', { hour12: false }));
  const working = $derived(shown.filter((c) => snaps.get(c.tz)?.work).length);
  const moved = $derived(`${shift > 0 ? '+' : '−'}${Math.floor(Math.abs(shift) / 60)} h${shift % 60 ? ` ${Math.abs(shift % 60)} m` : ''}`);
  // 24 hours of a place, starting at its midnight, for the little day bar.
  const day = Array.from({ length: 24 }, (_, h) => phaseForHour(h));
</script>

<button class="btn ghost sm clock-btn" onclick={() => (open = true)} aria-haspopup="dialog" aria-expanded={open} title="World clock" aria-label="World clock"><Icon name="clock" size={15} /></button>

{#if open}
  <Modal title="World clock" onclose={() => (open = false)} width={940} zIndex={70}>
    <div class="hero p-{me.phase}">
      <div class="t"><small>{shift ? 'Your time then' : 'Your time'} · {here.split('/').pop()?.replace(/_/g, ' ')}</small>
        <div class="big">{#if shift}{me.hm}{:else}{hms.slice(0, 5)}<i>{hms.slice(5)}</i>{/if}</div><small>{at.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' })}</small></div>
      <div class="plan"><div class="pl"><b>{shift ? moved : 'Now'}</b><span>{working} of {shown.length} {shown.length === 1 ? 'city' : 'cities'} in office hours</span>{#if shift}<button onclick={() => (shift = 0)}>Back to now</button>{/if}</div>
        <input type="range" min="-720" max="720" step="30" bind:value={shift} aria-label="Move the time, to plan a meeting" aria-valuetext={shift ? moved : 'Now'} style="--p:{((shift + 720) / 1440) * 100}%" />
        <div class="sc" aria-hidden="true"><span>−12 h</span><span>−6 h</span><span>Now</span><span>+6 h</span><span>+12 h</span></div></div>
    </div>

    <div class="bar">
      <div class="tabs" use:glide role="group" aria-label="Cities">
        <button class:on={!q && tab === 'pins'} onclick={() => { tab = 'pins'; q = ''; }}>My cities<em>{pins.length}</em></button>
        {#each REGIONS as r}<button class:on={!q && tab === r} onclick={() => { tab = r; q = ''; }}>{r}<em>{count(r)}</em></button>{/each}
      </div>
      <div class="find"><SearchBox size="sm" bind:value={q} placeholder="Find a city or country…" ariaLabel="Find a city" /></div>
    </div>

    <div class="grid">
      {#each shown as c (c.id)}{@const s = snaps.get(c.tz)}{@const on = pins.includes(c.id)}
        {#if s}<article class="c p-{s.phase}">
          <header><span class="ph"><Icon name={ICON[s.phase]} size={14} /></span><span class="nm"><b>{c.name}</b><small>{c.country}</small></span>
            <button class="pin" class:on aria-pressed={on} onclick={() => pin(c)} aria-label="{on ? 'Remove' : 'Add'} {c.name} {on ? 'from' : 'to'} my cities" title={on ? 'Remove from my cities' : 'Add to my cities'}><Icon name={on ? 'check' : 'plus'} size={14} /></button></header>
          <div class="now"><b>{s.hm}</b>{#if s.weekday !== me.weekday}<em>{s.weekday}</em>{/if}</div>
          <div class="day" aria-hidden="true">{#each day as p}<i class="d-{p}"></i>{/each}<u style="left:{((s.hour * 60 + s.minute) / 1440) * 100}%"></u></div>
          <footer><span>{apart(s.offset - me.offset)}</span>{#if s.work}<span class="ok">Office hours</span>{/if}</footer>
        </article>{/if}
      {:else}<div class="nil">{q ? `No city matches “${q}”` : 'No cities yet. Open a region and press + on the ones you want here.'}</div>{/each}
    </div>
  </Modal>
{/if}

<style>
  .clock-btn { color: var(--text-2); } .clock-btn:hover { color: var(--text-1); }
  .p-night { --c: #4f6bed; } .p-dawn { --c: #d9822b; } .p-day { --c: #d39a00; } .p-dusk { --c: #c2506b; }
  .hero { display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: center; gap: 36px; padding: 20px 24px; border-radius: 22px; background: var(--wash-2); } .t small { color: var(--text-3); } .big { font-size: 46px; font-weight: 700; letter-spacing: -.035em; line-height: 1.1; font-variant-numeric: tabular-nums; } .big i { font-style: normal; font-size: 24px; color: var(--text-4); font-weight: 600; }
  .plan { min-width: 0; } .pl { display: flex; align-items: center; gap: 10px; min-height: 30px; } .pl b { padding: 4px 13px; border-radius: 999px; background: var(--sel); color: var(--sel-fg); font-variant-numeric: tabular-nums; white-space: nowrap; } .pl span { color: var(--text-3); } .pl button { margin-left: auto; padding: 5px 12px; border: 0; border-radius: 10px; background: var(--wash); color: var(--text-1); font: inherit; font-weight: 600; cursor: pointer; white-space: nowrap; }
  .plan input { -webkit-appearance: none; appearance: none; display: block; width: 100% !important; height: 24px !important; margin: 10px 0 2px !important; padding: 0 !important; border: 0 !important; background: none !important; box-shadow: none !important; cursor: grab; } .plan input:active { cursor: grabbing; } .plan input::-webkit-slider-runnable-track { height: 8px; border-radius: 99px; background: var(--border-2); } .plan input::-webkit-slider-thumb { -webkit-appearance: none; width: 24px; height: 24px; margin-top: -8px; border: 0; border-radius: 50%; background: var(--mark); box-shadow: 0 0 0 4px var(--bg-1); } .plan input::-moz-range-track { height: 8px; border-radius: 99px; background: var(--border-2); } .plan input::-moz-range-thumb { width: 24px; height: 24px; border: 0; border-radius: 50%; background: var(--mark); } .plan input:focus-visible { outline: 2px solid var(--focus) !important; outline-offset: 3px; border-radius: 12px; } .sc { display: flex; justify-content: space-between; color: var(--text-4); font-size: 11px; }
  .bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; margin: 16px 0 12px; } .tabs { display: flex; gap: 4px; padding: 4px; border-radius: 15px; background: var(--wash-2); overflow-x: auto; scrollbar-width: none; max-width: 100%; } .tabs button { flex: none; display: inline-flex; align-items: center; gap: 7px; padding: 7px 13px; border: 0; border-radius: 11px; background: none; color: var(--text-3); font: inherit; font-weight: 600; cursor: pointer; transition: background .14s, color .14s; } .tabs button:hover { color: var(--text-1); } .tabs em { font-style: normal; font-size: 11.5px; opacity: .6; } .tabs .on, .tabs .on:hover { background: var(--sel); color: var(--sel-fg); } .find { display: flex; width: 220px; } .find > :global(*) { flex: 1; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 10px; align-content: start; height: min(540px, 57vh); overflow: auto; margin: 0 -6px; padding: 0 6px 4px; } .c { display: flex; flex-direction: column; gap: 8px; padding: 13px 15px 12px; border-radius: 20px; background: var(--wash-2); transition: background .14s; } .c:hover { background: var(--wash); } .c header { display: flex; align-items: center; gap: 10px; padding: 0; } .ph { flex: none; display: grid; place-items: center; width: 28px; height: 28px; border-radius: 10px; color: color-mix(in srgb, var(--c) 82%, var(--text-1)); background: color-mix(in srgb, var(--c) 16%, transparent); } .nm { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.25; } .nm b { font-weight: 640; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .nm small { color: var(--text-4); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .pin { flex: none; display: grid; place-items: center; width: 28px; height: 28px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--text-4); cursor: pointer; transition: background .14s, color .14s; } .pin:hover { background: var(--bg-elev); color: var(--text-1); } .pin.on { color: var(--text-1); background: var(--bg-elev); }
  .now { display: flex; align-items: baseline; gap: 8px; } .now b { font-size: 30px; font-weight: 700; letter-spacing: -.03em; line-height: 1.05; font-variant-numeric: tabular-nums; } .now em { padding: 2px 9px; border-radius: 999px; background: var(--wash); color: var(--text-2); font-style: normal; font-size: 11.5px; font-weight: 650; }
  .day { position: relative; display: flex; height: 6px; border-radius: 99px; } .day i { flex: 1; } .day i:first-child { border-radius: 99px 0 0 99px; } .day i:nth-child(24) { border-radius: 0 99px 99px 0; } .d-night { background: color-mix(in srgb, #4f6bed 26%, var(--bg-1)); } .d-dawn { background: color-mix(in srgb, #e8a063 42%, var(--bg-1)); } .d-day { background: color-mix(in srgb, #f0bf3c 62%, var(--bg-1)); } .d-dusk { background: color-mix(in srgb, #d77b8f 42%, var(--bg-1)); } .day u { position: absolute; top: -3px; width: 12px; height: 12px; margin-left: -6px; border-radius: 50%; background: var(--mark); box-shadow: 0 0 0 2.5px var(--bg-1); }
  .c footer { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 0; min-height: 22px; color: var(--text-3); font-size: var(--text-md); } .ok { padding: 2px 10px; border-radius: 999px; background: color-mix(in srgb, #1f9d6b 14%, transparent); color: color-mix(in srgb, #1f9d6b 82%, var(--text-1)); font-size: 11.5px; font-weight: 620; white-space: nowrap; } .nil { grid-column: 1 / -1; padding: 60px 16px; text-align: center; color: var(--text-4); }
  @media (max-width: 760px) { .hero { grid-template-columns: minmax(0, 1fr); gap: 14px; padding: 16px 18px; } .big { font-size: 38px; } .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); height: auto; overflow: visible; } .find { width: 100%; } .c { padding: 12px; } .ph { display: none; } .now b { font-size: 25px; } .c footer { flex-direction: column; align-items: flex-start; gap: 4px; } .pl span { font-size: var(--text-sm); } }
</style>
