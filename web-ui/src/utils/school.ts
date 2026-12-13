import type { SchoolView } from '../api/client';

export function isSchoolView(data: unknown): data is SchoolView {
  return !!data && typeof data === 'object' && Array.isArray((data as SchoolView).regions)
    && Array.isArray((data as SchoolView).scouted) && Array.isArray((data as SchoolView).enrolled);
}

export function money(n: number): string {
  return `$${Math.round(n).toLocaleString('en-US')}`;
}
