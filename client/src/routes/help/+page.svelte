<script lang="ts">
  // Help: what Lego is, who uses it and for what, how work flows, and the words it uses.
  import Icon from '$lib/components/Icon.svelte';
  import { supportLink } from '$lib/session.svelte';

  const support = $derived(supportLink());

  const FLOW = [
    { icon: 'flag', title: 'Set up', who: 'Risk lead · Stream lead', text: 'An initiative holds the work for a theme or deadline: its columns, and one row per thing to fix, each on a SWCI.' },
    { icon: 'check', title: 'Prioritise', who: 'Risk lead · Risk team', text: 'Pick rows for each SWCI with a due date and a note. Notify SWCI leads emails each one only what changed.' },
    { icon: 'edit', title: 'Work', who: 'SWCI lead', text: 'Accept the item (or send it back with a reason), then keep its status current: in progress, blocked, completed.' },
    { icon: 'shield', title: 'Sign off', who: 'Risk lead', text: 'Check what the SWCI lead reported. Accept it, or send it back with a reason.' },
    { icon: 'eye', title: 'Verify', who: 'Risk team', text: 'Check the external system. Close the item when it really is fixed, or send it back if it is still open.' },
    { icon: 'award', title: 'Score', who: 'Everyone', text: 'Each SWCI gets a score each quarter for finishing what was due on time. Chases are shown beside it.' },
  ];

  const ACTORS = [
    { icon: 'settings', c: '#64748b', name: 'Admin', aim: 'Runs Lego.', does: ['Adds people and gives access', 'Sets up streams, crews and SWCIs', 'Settings, email and the audit log'], sees: 'Every stream' },
    { icon: 'team', c: '#7c3aed', name: 'Stream lead', aim: 'Owns a stream and its people.', does: ['Sets up and runs initiatives', 'Prioritises and signs off work', 'Sees who is doing what on the Team page'], sees: 'The streams they lead' },
    { icon: 'target', c: '#e60000', name: 'Risk lead', aim: 'Decides what gets fixed first, and by when.', does: ['Sets up initiatives and their columns', 'Prioritises work for each SWCI and chases it', 'Signs off what SWCI leads report'], sees: 'The streams they lead' },
    { icon: 'shield', c: '#2563eb', name: 'Risk team', aim: 'Drives the work day to day.', does: ['Drives the initiatives assigned to them, and edits initiatives in their stream', 'Prioritises work and chases SWCI leads', 'Verifies finished work in the external system and closes it'], sees: 'The streams they are members of' },
    { icon: 'layers', c: '#0f766e', name: 'Crew lead', aim: 'Follows a crew: a group of SWCIs in a stream.', does: ['Crew view: its SWCIs, initiatives and work in progress', 'Sees what is overdue, blocked or waiting', 'Keeps an eye on the crew’s scores'], sees: 'Their crews’ SWCIs' },
    { icon: 'apps', c: '#b45309', name: 'SWCI lead', aim: 'Owns an application (a SWCI) and fixes what is asked of it.', does: ['Accepts or sends back new work', 'Reports progress until done', 'Sees their SWCIs’ scores. Delegates can stand in.'], sees: 'My work and Inbox: only their SWCIs' },
  ];

  const TERMS = [
    ['Stream', 'A part of the organisation with its own SWCIs, people and work. A wall: you see the streams you are in.'],
    ['Crew', 'A group of SWCIs inside a stream, followed by a crew lead.'],
    ['SWCI', 'An application, by its ID (for example SWCI-1001). Each has a lead, and may have delegates.'],
    ['Initiative', 'A piece of remediation work for a theme or deadline, with its own columns and rows.'],
    ['Priority', 'A row given to a SWCI lead with a due date. It moves from new to done.'],
    ['Sign-off', 'A risk lead accepts what the SWCI lead reported as finished.'],
    ['Verify', 'The risk team checks the external system and closes the item there.'],
    ['Chase', 'A reminder from the risk team about work not reported yet. It lands in the SWCI lead’s inbox and email.'],
    ['Scorecard', 'Each SWCI’s on-time score per quarter, with a grade. The Crews view ranks crews by their SWCIs’ average.'],
    ['Escalation', 'Work long overdue and not reported: Lego tells the stream’s leads (if an admin turned it on).'],
    ['Badges', 'Earned per period: Top of the stream, Most improved, quarters on time in a row, and Clean sheet (nothing late, never chased).'],
  ];

  const TIPS = [
    ['pointer', 'Right-click', 'Right-click a row, card or person to see everything you can do with it.'],
    ['copy', 'Copy and CSV', 'Lists have Copy (paste into Excel or an email) and CSV export.'],
    ['refresh', 'Switch level', 'Hold more than one role? Switch between them from the top bar.'],
    ['bell', 'Live inbox', 'New work and chases arrive at once. Filter the inbox by type, such as Chases.'],
    ['message', 'Comments and @mentions', 'Open any item and comment. Type @ to bring someone in: they hear about it straight away.'],
    ['award', 'Quarter recap', 'When a quarter is final, SWCI leads and stream leads get their scores, changes and badges.'],
  ];
</script>

<div class="page dense help">
  <section class="hero card">
    <div class="hx">
      <span class="kick">Help · User guide</span>
      <h1>What is Lego?</h1>
      <p class="lead"><b>LEGO</b>: <b>L</b>andscape of <b>E</b>nterprise <b>G</b>overnance and <b>O</b>perational Risk.</p>
      <p>Lego is where the risk team decides <b>what each application (SWCI) fixes next, and by when</b>. SWCI leads report back as they go,
        the risk team checks the result, and every step is on record. Leads and crews see where things stand, and each SWCI is scored on finishing on time.</p>
      <nav class="jump"><a href="#flow">How it works</a><a href="#actors">Who uses it</a><a href="#terms">Words we use</a><a href="#tips">Tips</a>
        {#if support}<a class="sup" href={support} target="_blank" rel="noreferrer"><Icon name="message" size={12} />Get support</a>{/if}</nav>
    </div>
  </section>

  <section id="flow">
    <h2>How it works</h2>
    <ol class="flow">
      {#each FLOW as s, i (s.title)}
        <li class="card"><span class="n">{i + 1}</span><span class="ic"><Icon name={s.icon} size={15} /></span>
          <b>{s.title}</b><small>{s.who}</small><p>{s.text}</p></li>
      {/each}
    </ol>
  </section>

  <section id="actors">
    <h2>Who uses it</h2>
    <div class="actors">
      {#each ACTORS as a (a.name)}
        <article class="card actor" style="--c:{a.c}">
          <header><span class="av"><Icon name={a.icon} size={16} /></span><div><h3>{a.name}</h3><p>{a.aim}</p></div></header>
          <ul>{#each a.does as d}<li><Icon name="check" size={12} />{d}</li>{/each}</ul>
          <footer><Icon name="eye" size={12} />Sees: {a.sees}</footer>
        </article>
      {/each}
    </div>
    <p class="note">One person can hold more than one role: for example a SWCI lead who is also on the risk team, or an admin. Access comes from Administration → Users &amp; access.</p>
  </section>

  <section id="terms">
    <h2>Words we use</h2>
    <dl class="card terms">{#each TERMS as [t, d] (t)}<div><dt>{t}</dt><dd>{d}</dd></div>{/each}</dl>
  </section>

  <section id="tips">
    <h2>Tips</h2>
    <div class="tips">{#each TIPS as [icon, t, d] (t)}<div class="card tip"><span class="ic"><Icon name={icon} size={15} /></span><div><b>{t}</b><p>{d}</p></div></div>{/each}</div>
  </section>
</div>

<style>
  .help { max-width: 1120px; }
  section { margin-bottom: 22px; scroll-margin-top: 70px; }
  h2 { margin: 0 0 10px; font-size: 15px; font-weight: 700; letter-spacing: -.01em; }
  .hero { padding: 22px 24px; background: radial-gradient(120% 140% at 100% 0%, color-mix(in srgb, var(--accent) 9%, transparent), transparent 60%), var(--bg-elev); }
  .kick { display: inline-block; padding: 2px 10px; border-radius: 999px; background: var(--accent-soft); color: var(--accent); font-size: 11px; font-weight: 650; letter-spacing: .02em; }
  h1 { margin: 10px 0 4px; font-size: 24px; letter-spacing: -.025em; }
  .lead { margin: 0 0 10px; color: var(--text-2); font-size: 14px; }
  .lead b { color: var(--accent); }
  .hx > p:not(.lead) { max-width: 760px; margin: 0; color: var(--text-2); line-height: 1.55; }
  .jump { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 14px; }
  .jump a { padding: 4px 12px; border-radius: 999px; background: var(--wash-2); color: var(--text-2); font-size: var(--text-sm); font-weight: 550; text-decoration: none; }
  .jump a:hover { background: var(--sel); color: var(--sel-fg); }
  .jump .sup { display: inline-flex; align-items: center; gap: 5px; margin-left: auto; background: var(--accent-soft); color: var(--accent); }

  .flow { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 8px; margin: 0; padding: 0; list-style: none; }
  .flow li { position: relative; display: flex; flex-direction: column; gap: 2px; padding: 12px 12px 12px; }
  .flow .n { position: absolute; top: 10px; right: 12px; color: var(--text-4); font-size: 11px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .flow .ic { display: grid; place-items: center; width: 26px; height: 26px; margin-bottom: 6px; border-radius: 8px; background: var(--accent-soft); color: var(--accent); }
  .flow b { font-size: 13px; } .flow small { color: var(--text-4); font-size: 11px; }
  .flow p { margin: 6px 0 0; color: var(--text-3); font-size: var(--text-sm); line-height: 1.45; }

  .actors { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 10px; }
  .actor { display: flex; flex-direction: column; padding: 14px 16px; border-top: 3px solid var(--c); }
  .actor header { display: flex; gap: 10px; align-items: flex-start; }
  .av { flex: none; display: grid; place-items: center; width: 32px; height: 32px; border-radius: 10px; color: color-mix(in srgb, var(--c) 80%, var(--text-1)); background: color-mix(in srgb, var(--c) 13%, transparent); }
  h3 { margin: 0; font-size: 14px; } .actor header p { margin: 2px 0 0; color: var(--text-3); font-size: var(--text-sm); }
  .actor ul { display: flex; flex-direction: column; gap: 5px; margin: 12px 0; padding: 0; list-style: none; font-size: var(--text-md); color: var(--text-2); }
  .actor li { display: flex; gap: 7px; align-items: baseline; } .actor li :global(svg) { flex: none; color: var(--c); transform: translateY(1px); }
  .actor footer { display: flex; align-items: center; gap: 6px; margin-top: auto; padding-top: 10px; border-top: 1px solid var(--border-1); color: var(--text-4); font-size: 11.5px; }
  .note { margin: 10px 2px 0; color: var(--text-4); font-size: var(--text-sm); }

  .terms { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 0 24px; margin: 0; padding: 6px 16px; }
  .terms > div { display: grid; grid-template-columns: 90px 1fr; gap: 10px; padding: 9px 0; border-bottom: 1px solid var(--line-soft, var(--border-1)); }
  dt { font-weight: 650; font-size: var(--text-md); } dd { margin: 0; color: var(--text-3); font-size: var(--text-md); line-height: 1.45; }

  .tips { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 8px; }
  .tip { display: flex; gap: 10px; padding: 12px; } .tip b { font-size: 13px; } .tip p { margin: 3px 0 0; color: var(--text-3); font-size: var(--text-sm); line-height: 1.45; }
  .tip .ic { flex: none; display: grid; place-items: center; width: 28px; height: 28px; border-radius: 8px; background: var(--wash-2); color: var(--text-2); }
</style>
