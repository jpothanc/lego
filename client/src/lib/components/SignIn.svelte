<script lang="ts">
  // Password sign-in. Step 1: login name and password. The first time (or after an admin cleared it),
  // step 2: choose a password against the rules. Either way the server sets an HttpOnly session cookie.
  import { untrack } from 'svelte';
  import { api, ApiError } from '$lib/api';
  import { strong } from '$lib/password';
  import Icon from './Icon.svelte';
  import PasswordRules from './PasswordRules.svelte';

  let { onsigned, again = false }: { onsigned: () => void; again?: boolean } = $props();

  type Step = 'login' | 'choose';
  let step = $state<Step>('login');
  let login = $state('');
  let password = $state('');
  let confirm = $state('');
  let show = $state(false);
  let busy = $state(false);
  let error = $state('');
  let errs = $state<Record<string, string>>({});
  let who = $state('');
  let loginEl = $state<HTMLInputElement>();
  let pwEl = $state<HTMLInputElement>();

  try { login = localStorage.getItem('lego.login') ?? ''; } catch { /* storage blocked */ }
  // Place the cursor when the screen opens or the step changes, never while typing: a remembered
  // login name goes straight to the password; otherwise start in the login name.
  $effect(() => {
    const s = step, l = loginEl, p = pwEl;
    untrack(() => (s === 'login' && !login ? l : p)?.focus());
  });

  const canChoose = $derived(strong(password, login) && password === confirm);

  async function submit(e: Event) {
    e.preventDefault();
    if (busy) return;
    error = ''; errs = {};
    if (!login.trim()) { errs = { login: 'Enter your login name' }; return; }
    busy = true;
    try {
      if (step === 'login') {
        const r = await api.post<{ state: string; login?: string; display_name?: string }>('/api/v1/auth/login', { login: login.trim().toLowerCase(), password: password || null });
        if (r.state === 'set_password') {
          who = r.display_name ?? ''; login = r.login ?? login; step = 'choose'; password = ''; confirm = '';
          return;
        }
      } else {
        await api.post('/api/v1/auth/password', { login: login.trim().toLowerCase(), password, confirm });
      }
      try { localStorage.setItem('lego.login', login.trim().toLowerCase()); } catch { /* storage blocked */ }
      onsigned();
    } catch (x) {
      if (x instanceof ApiError) { errs = x.fieldErrors; error = Object.keys(errs).length ? '' : x.message; }
      else error = (x as Error).message;
      if (step === 'login') { password = ''; pwEl?.focus(); }
    } finally { busy = false; }
  }

  function back() { step = 'login'; password = ''; confirm = ''; error = ''; errs = {}; }
</script>

<div class="veil" class:again>
  <form class="box" onsubmit={submit} autocomplete="on">
    <div class="head">
      <svg width="38" height="38" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="10" fill="#e60000"/><rect x="7" y="13" width="18" height="11" rx="2" fill="#fff"/><circle cx="12" cy="11" r="2.6" fill="#fff"/><circle cx="20" cy="11" r="2.6" fill="#fff"/></svg>
      <div>
        <h1>{step === 'choose' ? 'Choose your password' : again ? 'Sign in again' : 'Sign in to Lego'}</h1>
        <p>{step === 'choose' ? `Welcome${who ? ', ' + who : ''}. This is your first sign-in, or your password was reset.` : again ? 'Your sign-in ended. Sign in to carry on where you were.' : 'Use your login name, the short one you use for Windows.'}</p>
      </div>
    </div>

    {#if step === 'login'}
      <label class="field">Login name
        <input bind:this={loginEl} bind:value={login} name="username" autocomplete="username" autocapitalize="off" spellcheck="false" class="mono" placeholder="e.g. jpark" maxlength="128" class:invalid={!!errs.login} />
        {#if errs.login}<span class="field-error">{errs.login}</span>{/if}</label>
      <label class="field">Password
        <span class="pw"><input bind:this={pwEl} bind:value={password} name="password" type={show ? 'text' : 'password'} autocomplete="current-password" maxlength="256" class:invalid={!!errs.password} />
          <button type="button" class="eye" onclick={() => (show = !show)} aria-label={show ? 'Hide password' : 'Show password'} title={show ? 'Hide' : 'Show'}><Icon name={show ? 'eyeOff' : 'eye'} size={15} /></button></span>
        {#if errs.password}<span class="field-error">{errs.password}</span>{:else}<span class="hint">First time? Leave it empty and you'll choose one.</span>{/if}</label>
    {:else}
      <div class="as"><span class="mono">{login}</span><button type="button" class="link" onclick={back}>Not you?</button></div>
      <label class="field">New password
        <span class="pw"><input bind:this={pwEl} bind:value={password} name="new-password" type={show ? 'text' : 'password'} autocomplete="new-password" maxlength="128" class:invalid={!!errs.password} />
          <button type="button" class="eye" onclick={() => (show = !show)} aria-label={show ? 'Hide password' : 'Show password'} title={show ? 'Hide' : 'Show'}><Icon name={show ? 'eyeOff' : 'eye'} size={15} /></button></span>
        {#if errs.password}<span class="field-error">{errs.password}</span>{/if}</label>
      <PasswordRules {password} {login} />
      <label class="field">Type it again
        <input bind:value={confirm} type={show ? 'text' : 'password'} autocomplete="new-password" maxlength="128" class:invalid={!!errs.confirm || (!!confirm && confirm !== password)} />
        {#if errs.confirm}<span class="field-error">{errs.confirm}</span>{:else if confirm && confirm !== password}<span class="field-error">Not the same yet</span>{/if}</label>
    {/if}

    {#if error}<div class="err" role="alert"><Icon name="alert" size={14} />{error}</div>{/if}

    <button class="btn primary go" type="submit" disabled={busy || (step === 'choose' && !canChoose)}>
      {busy ? (step === 'choose' ? 'Saving…' : 'Signing in…') : step === 'choose' ? 'Set password and sign in' : 'Sign in'}</button>
    <p class="foot">Forgot your password? Ask a Lego admin to reset it, then sign in and choose a new one.</p>
    <p class="credit">Lego v{__APP_VERSION__} · Developed by Jessish Pothancheri</p>
  </form>
</div>

<style>
  .veil { position: fixed; inset: 0; z-index: 200; display: grid; place-items: center; padding: 16px; background: var(--bg-0, var(--bg-1)); overflow-y: auto; }
  .veil.again { background: color-mix(in srgb, var(--bg-0, #000) 55%, transparent); backdrop-filter: blur(6px); }
  .box { width: min(400px, 100%); display: flex; flex-direction: column; gap: 14px; padding: 26px 26px 18px; border: 1px solid var(--border-1); border-radius: 18px; background: var(--bg-1); box-shadow: 0 20px 50px rgba(0, 0, 0, .14); }
  .head { display: flex; gap: 13px; align-items: flex-start; margin-bottom: 4px; }
  .head svg { flex: none; }
  h1 { margin: 0; font-size: 18px; font-weight: 680; letter-spacing: -.01em; color: var(--text-1); }
  .head p { margin: 3px 0 0; font-size: var(--text-sm); color: var(--text-3); line-height: 1.4; }
  .pw { position: relative; display: block; }
  .pw input { width: 100%; padding-right: 36px; margin-top: 4px; }
  .eye { position: absolute; right: 4px; top: calc(50% + 2px); transform: translateY(-50%); width: 28px; height: 26px; border: 0; border-radius: 7px; background: none; color: var(--text-3); display: grid; place-items: center; cursor: pointer; }
  .eye:hover { background: var(--wash-2); color: var(--text-1); }
  .as { display: flex; align-items: center; justify-content: space-between; padding: 7px 11px; border-radius: 10px; background: var(--wash-1, var(--wash-2)); font-weight: 600; }
  .link { border: 0; background: none; color: var(--accent); font: inherit; font-size: var(--text-sm); cursor: pointer; padding: 0; }
  .err { display: flex; gap: 7px; align-items: flex-start; padding: 8px 11px; border-radius: 10px; background: color-mix(in srgb, var(--error) 9%, transparent); color: var(--error); font-size: var(--text-sm); line-height: 1.4; }
  .go { height: 34px; justify-content: center; font-weight: 640; }
  .foot { margin: 2px 0 0; text-align: center; font-size: 11.5px; color: var(--text-4); line-height: 1.4; }
  .credit { margin: 0; padding-top: 12px; border-top: 1px solid var(--border-1); text-align: center; font-size: 11px; color: var(--text-4); }
</style>
