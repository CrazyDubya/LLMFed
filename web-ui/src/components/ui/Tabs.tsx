import { useRef, type KeyboardEvent, type ReactNode } from 'react';
import { cx } from './cx';

export interface TabItem<K extends string> {
  key: K;
  label: ReactNode;
  /** Small count shown after the label, e.g. pending offers. */
  count?: number;
}

export interface TabsProps<K extends string> {
  tabs: ReadonlyArray<TabItem<K>>;
  active: K;
  onChange: (key: K) => void;
  /** Accessible name for the tab list. */
  label: string;
  /** Prefix for tab and panel ids; pair panels with tabPanelProps(). */
  idPrefix?: string;
  className?: string;
}

/**
 * A row of tabs with the ARIA tabs pattern: role=tablist/tab, aria-selected,
 * roving tabindex and arrow-key, Home and End navigation.
 */
export function Tabs<K extends string>({ tabs, active, onChange, label, idPrefix = 'tab', className }: TabsProps<K>) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const current = tabs.findIndex(t => t.key === active);
    let next = -1;
    if (e.key === 'ArrowRight') next = (current + 1) % tabs.length;
    else if (e.key === 'ArrowLeft') next = (current - 1 + tabs.length) % tabs.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = tabs.length - 1;
    if (next < 0) return;
    e.preventDefault();
    onChange(tabs[next].key);
    refs.current[next]?.focus();
  }

  return (
    <div role="tablist" aria-label={label} onKeyDown={onKeyDown} className={cx('flex flex-wrap gap-1', className)}>
      {tabs.map((t, i) => {
        const selected = t.key === active;
        return (
          <button
            key={t.key}
            ref={el => { refs.current[i] = el; }}
            type="button"
            role="tab"
            id={`${idPrefix}-${t.key}`}
            aria-selected={selected}
            aria-controls={`${idPrefix}-panel-${t.key}`}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(t.key)}
            className={cx(
              'px-4 py-2 rounded-t text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-amber-400',
              selected ? 'bg-panel text-amber-400 border-b-2 border-amber-500' : 'text-gray-400 hover:text-gray-200',
            )}
          >
            {t.label}
            {t.count ? <>{' '}<span className="ml-1 rounded-full bg-amber-600 px-1.5 text-xs text-white">{t.count}</span></> : null}
          </button>
        );
      })}
    </div>
  );
}

/** Props for the panel that belongs to the active tab. */
export function tabPanelProps(key: string, idPrefix = 'tab', className?: string) {
  return {
    role: 'tabpanel' as const,
    id: `${idPrefix}-panel-${key}`,
    'aria-labelledby': `${idPrefix}-${key}`,
    tabIndex: 0,
    className: cx('focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400', className),
  };
}
