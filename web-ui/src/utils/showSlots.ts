import type { SlotFormat } from '../api/client';

export function matchFormatLabel(type: string) {
  return type.replaceAll('_', ' ').replace(/\b\w/g, letter => letter.toUpperCase());
}

export function formatSlot(type: string, slot: SlotFormat, minutes: number) {
  const format = slot.match_type ? ` · ${matchFormatLabel(slot.match_type)}` : '';
  return `Empty ${type} slot${format} · ${minutes} min`;
}
