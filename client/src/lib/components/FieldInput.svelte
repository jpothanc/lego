<script lang="ts">
  import DatePicker from './DatePicker.svelte';
  // Renders one custom field from its metadata definition.
  import type { FieldDef } from '$lib/types';
  import Select from './Select.svelte';

  let { def, value = $bindable(), error }: { def: FieldDef; value: any; error?: string } = $props();

  const uid = 'f-' + def.key + '-' + Math.random().toString(36).slice(2, 7);
  function toggle(v: string) {
    const cur: string[] = Array.isArray(value) ? [...value] : [];
    const i = cur.indexOf(v);
    if (i >= 0) cur.splice(i, 1); else cur.push(v);
    value = cur;
  }
</script>

<div class="field" class:has-error={!!error} role="group" aria-label={def.label}>
  <label for={uid}>{def.label}{#if def.required}<span class="req"> *</span>{/if}</label>
  {#if def.data_type === 'text' || def.data_type === 'user'}
    <input id={uid} type="text" bind:value placeholder={def.data_type === 'user' ? 'user id' : ''}
      maxlength={def.validation?.max_length} class:invalid={!!error} />
  {:else if def.data_type === 'url'}
    <input id={uid} type="url" bind:value placeholder="https://" class:invalid={!!error} />
  {:else if def.data_type === 'number'}
    <input id={uid} type="number" step="any" bind:value min={def.validation?.min} max={def.validation?.max} class:invalid={!!error} />
  {:else if def.data_type === 'date'}
    <span class="sel"><DatePicker id={uid} bind:value invalid={!!error} /></span>
  {:else if def.data_type === 'boolean'}
    <span class="yn" role="radiogroup" aria-label={def.label}>
      <button type="button" id={uid} role="radio" aria-checked={value === true} class:on={value === true} onclick={() => (value = value === true && !def.required ? null : true)}>Yes</button>
      <button type="button" role="radio" aria-checked={value === false} class:on={value === false} onclick={() => (value = value === false && !def.required ? null : false)}>No</button>
    </span>
  {:else if def.data_type === 'dropdown'}
    <span class="sel"><Select bind:value invalid={!!error} clearable placeholder="Choose…"
      options={def.options.map((o) => ({ value: o.value, label: o.label || o.value, color: o.color }))} /></span>
  {:else if def.data_type === 'multiselect'}
    <span class="multi">
      {#each def.options as o}
        <button type="button" class="chip" class:accent={Array.isArray(value) && value.includes(o.value)}
          onclick={() => toggle(o.value)}>{o.label || o.value}</button>
      {/each}
    </span>
  {/if}
  {#if error}<span class="field-error">{error}</span>
  {:else if def.help_text}<span class="hint">{def.help_text}</span>{/if}
</div>

<style>
  .yn { display: flex; width: fit-content; margin-top: 6px; padding: 3px; border-radius: 13px; background: var(--wash); } .yn button { min-width: 64px; padding: 7px 16px; border: 0; border-radius: 10px; background: none; color: var(--text-3); font: inherit; font-weight: 600; cursor: pointer; } .yn .on { background: var(--bg-elev); color: var(--text-1); box-shadow: var(--shadow-sm); }
  .multi .chip { height: 32px; padding: 0 13px; border-radius: 999px; cursor: pointer; } .multi .chip.accent { background: var(--sel); color: var(--sel-fg); box-shadow: none; }
  .multi { display: flex; flex-wrap: wrap; gap: 5px; padding: 3px 0; margin-top: 4px; }
  .hint { display: block; margin-top: 3px; }
  .sel { display: block; margin-top: 4px; font-weight: 400; }
  .field-error { display: block; margin-top: 3px; }
  .multi .chip { cursor: pointer; font: inherit; font-size: var(--text-sm); }
  .hint { font-weight: 400; color: var(--text-4); }
  .field > input:not([type='checkbox']) { display: block; width: 100%; margin-top: 4px; font-weight: 400; }
</style>
