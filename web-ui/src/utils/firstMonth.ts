import type { FirstMonthView } from '../api/client';
import type { TabKey } from '../pages/promoterScreens';
import { TAB_LABELS } from '../pages/promoterScreens';

export function isFirstMonthView(data: unknown): data is FirstMonthView {
  return !!data && typeof data === 'object' && typeof (data as FirstMonthView).status === 'string';
}

/** The screen a goal or nudge points at, when the dashboard has one by that name. */
export function screenTab(screen: string | undefined): TabKey | null {
  return screen && screen in TAB_LABELS ? (screen as TabKey) : null;
}
