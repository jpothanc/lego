// Global Quick add drawer state. Any screen can open it, optionally preset
// (e.g. Application 360 presets its SWCI).
export interface QuickPreset { application?: { id: number; swci: string; name: string }; category_code?: string }

export const quick = $state({ open: false, preset: null as QuickPreset | null, saved: 0 });

export function openQuickAdd(preset: QuickPreset | null = null) {
  quick.preset = preset;
  quick.open = true;
}
