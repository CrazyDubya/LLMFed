import type { BrandsView } from '../api/client';

export const DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

export function isBrandsView(data: unknown): data is BrandsView {
  return !!data && typeof data === 'object' && typeof (data as BrandsView).split === 'boolean'
    && Array.isArray((data as BrandsView).brands) && Array.isArray((data as BrandsView).unassigned);
}
