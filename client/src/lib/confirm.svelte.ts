/** App-wide confirmation dialogs (replaces window.confirm). */

export type ConfirmTone = 'default' | 'danger' | 'warn';

export interface ConfirmOptions {
  title: string;
  message: string;
  detail?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: ConfirmTone;
  /** User must type this exact string to enable Confirm (for irreversible actions). */
  requireText?: string;
}

export interface ConfirmRequest extends ConfirmOptions {
  id: number;
  resolve: (ok: boolean) => void;
}

export const confirmDialog = $state<{ current: ConfirmRequest | null }>({ current: null });

const queue: ConfirmRequest[] = [];
let seq = 0;

/** Show a branded confirm dialog. Resolves true if the user confirms. */
export function askConfirm(opts: ConfirmOptions): Promise<boolean> {
  return new Promise((resolve) => {
    const req: ConfirmRequest = {
      id: ++seq,
      tone: 'default',
      confirmLabel: opts.tone === 'danger' ? 'Delete' : 'Confirm',
      cancelLabel: 'Cancel',
      ...opts,
      resolve,
    };
    if (confirmDialog.current) queue.push(req);
    else confirmDialog.current = req;
  });
}

export function answerConfirm(ok: boolean) {
  const cur = confirmDialog.current;
  if (!cur) return;
  cur.resolve(ok);
  confirmDialog.current = queue.shift() ?? null;
}
