// "Give access": one dialog for the whole app, opened from right-click menus and buttons, with
// whatever was selected there (people, streams or SWCIs) already filled in.
export interface AccessPlace { id: number; name: string; sub?: string; color?: string | null }
export interface AccessPerson { user_id: string; display_name: string; email?: string | null; department?: string | null; level?: string | null }
export interface AccessRequest { kind: 'stream' | 'swci'; places?: AccessPlace[]; people?: AccessPerson[]; /** roles the caller may give; all if absent */ roles?: string[]; ondone?: () => void }
export const access = $state<{ req: AccessRequest | null }>({ req: null });
export const giveAccess = (r: AccessRequest) => { access.req = r; };
/** What a right-click is about: the whole selection if the row is part of it, otherwise just the row. */
export const picked = <T>(row: T, all: T[], selected: (string | number)[], key: (r: T) => string | number): T[] =>
  selected.includes(key(row)) ? all.filter((r) => selected.includes(key(r))) : [row];
