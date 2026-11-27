<script lang="ts">
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import { CITIES, citySnapshot, offsetLabel, type CityRegion } from '$lib/cities';

  let open = $state(false);
  let now = $state(new Date());

  $effect(() => {
    if (!open) return;
    now = new Date();
    const id = setInterval(() => (now = new Date()), 1000);
    return () => clearInterval(id);
  });

  const snaps = $derived(CITIES.map((c) => citySnapshot(c, now)));
  const regions: CityRegion[] = ['APAC', 'Europe', 'Americas'];
  const byRegion = $derived(
    Object.fromEntries(regions.map((r) => [r, snaps.filter((s) => s.region === r)])) as Record<CityRegion, typeof snaps>
  );

  const localLabel = $derived(
    now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
  );
</script>

<button
  class="btn ghost sm clock-btn"
  onclick={() => (open = true)}
  aria-haspopup="dialog"
  aria-expanded={open}
  title="World clock"
  aria-label="World clock"
>
  <Icon name="clock" size={15} />
</button>

{#if open}
  <Modal title="World clock" onclose={() => (open = false)} width={720} zIndex={70}>
    <div class="hero">
      <div class="hero-copy">
        <div class="eyebrow">Around the globe</div>
        <div class="hero-time mono">{localLabel}</div>
        <div class="muted small">Your local time</div>
      </div>
      <div class="orbit" aria-hidden="true">
        <span></span><span></span><span></span>
      </div>
    </div>

    <div class="regions">
      {#each regions as region}
        <section class="region">
          <h3>{region}</h3>
          <div class="grid">
            {#each byRegion[region] as s, i (s.id)}
              <article class="card phase-{s.phase}" style="--i:{i}">
                <div class="top">
                  <span class="name">{s.name}</span>
                  {#if s.dayOffset}<span class="day">{s.dayOffset}</span>{/if}
                </div>
                <div class="clock mono">{s.hms}</div>
                <div class="meta">
                  <span class="off">{offsetLabel(s.tz, now)}</span>
                  <span class="phase-label">{s.phase}</span>
                </div>
              </article>
            {/each}
          </div>
        </section>
      {/each}
    </div>
  </Modal>
{/if}

<style>
  .clock-btn { color: var(--text-2); }
  .clock-btn:hover { color: var(--text-1); }

  .hero {
    position: relative; overflow: hidden; margin: 0 0 18px;
    padding: 18px 20px; border-radius: var(--radius-md);
    background: var(--bg-2);
    border: 1px solid var(--border-1);
  }
  .eyebrow {
    font-size: 10px; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase;
    color: var(--text-3); margin-bottom: 4px;
  }
  .hero-time {
    font-size: 34px; font-weight: 650; letter-spacing: -0.03em; line-height: 1.1;
    font-variant-numeric: tabular-nums; color: var(--text-1);
  }
  .orbit {
    position: absolute; right: -20px; top: 50%; transform: translateY(-50%);
    width: 140px; height: 140px; pointer-events: none; opacity: 0.45;
  }
  .orbit span {
    position: absolute; inset: 0; border-radius: 50%;
    border: 1px solid color-mix(in srgb, var(--accent) 35%, transparent);
    animation: spin 18s linear infinite;
  }
  .orbit span:nth-child(2) { inset: 16px; animation-duration: 12s; animation-direction: reverse; opacity: 0.7; }
  .orbit span:nth-child(3) { inset: 34px; animation-duration: 8s; border-style: dashed; opacity: 0.55; }
  @keyframes spin { to { transform: rotate(360deg); } }

  .regions { display: flex; flex-direction: column; gap: 16px; }
  .region h3 {
    margin: 0 0 8px; font-size: 11px; font-weight: 700; letter-spacing: 0.08em;
    text-transform: uppercase; color: var(--text-4);
  }
  .grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px;
  }
  .card {
    position: relative; overflow: hidden; padding: 12px 12px 10px; border-radius: 12px;
    border: 1px solid var(--border-1);
    animation: rise 0.35s ease both; animation-delay: calc(var(--i) * 40ms);
    transition: transform 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
  }
  .card:hover {
    transform: translateY(-1px);
    border-color: var(--border-3);
    box-shadow: var(--shadow-sm);
  }
  @keyframes rise {
    from { opacity: 0; transform: translateY(6px); }
    to { opacity: 1; transform: none; }
  }
  .phase-night { background: color-mix(in srgb, #6366f1 14%, var(--bg-1)); }
  .phase-dawn { background: color-mix(in srgb, #f59e0b 16%, var(--bg-1)); }
  .phase-day { background: color-mix(in srgb, #22c55e 12%, var(--bg-1)); }
  .phase-dusk { background: color-mix(in srgb, #f97316 14%, var(--bg-1)); }

  .top { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 6px; }
  .name { font-size: var(--text-md); font-weight: 650; color: var(--text-1); }
  .day {
    font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
    color: var(--warning); background: var(--warning-soft); padding: 1px 6px; border-radius: 999px;
  }
  .clock {
    font-size: 22px; font-weight: 650; letter-spacing: -0.02em;
    font-variant-numeric: tabular-nums; color: var(--text-1); line-height: 1.15;
  }
  .meta {
    display: flex; justify-content: space-between; align-items: center; gap: 8px;
    margin-top: 8px; font-size: 10px; font-weight: 600; color: var(--text-4);
    text-transform: uppercase; letter-spacing: 0.04em;
  }
  .phase-label { opacity: 0.85; }

  @media (max-width: 560px) {
    .hero-time { font-size: 28px; }
    .orbit { display: none; }
    .clock { font-size: 20px; }
  }
</style>
