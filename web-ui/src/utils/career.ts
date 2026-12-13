import type { CareerView } from '../api/client';

/** "cocky_technician" -> "Cocky technician". */
export function careerLabel(key: string): string {
  const words = key.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function isCareer(data: unknown): data is CareerView {
  return !!data && typeof data === 'object' && !!(data as CareerView).wrestler
    && Array.isArray((data as CareerView).moves) && !!(data as CareerView).options;
}
