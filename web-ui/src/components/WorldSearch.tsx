import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type SearchKind, type WorldSearch as WorldSearchView } from '../api/client';

const KIND_LABELS: Record<SearchKind, string> = {
  wrestler: 'Wrestler',
  promotion: 'Promotion',
  title: 'Title',
  show: 'Show',
  storyline: 'Feud',
  stable: 'Stable',
  press: 'Press',
};

const DELAY_MS = 250;

function typingInAField(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName);
}

export default function WorldSearch({ worldId }: { worldId: string }) {
  const [query, setQuery] = useState('');
  const [view, setView] = useState<WorldSearchView | null>(null);
  const [error, setError] = useState(false);
  const box = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === '/' && !e.metaKey && !e.ctrlKey && !e.altKey && !typingInAField(e.target)) {
        e.preventDefault();
        box.current?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      api.searchWorld(worldId, q, controller.signal)
        .then(v => { setView(v); setError(false); })
        .catch(() => { if (!controller.signal.aborted) setError(true); });
    }, DELAY_MS);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [worldId, query]);

  const clear = () => { setQuery(''); setView(null); };
  const active = query.trim().length >= 2;
  const open = active && (view !== null || error);

  return (
    <div className="relative w-full sm:w-64">
      <label htmlFor="world-search" className="sr-only">Search this world</label>
      <input
        id="world-search"
        ref={box}
        type="search"
        value={query}
        onChange={e => setQuery(e.target.value)}
        onKeyDown={e => { if (e.key === 'Escape') { clear(); box.current?.blur(); } }}
        placeholder="Search  (press /)"
        autoComplete="off"
        className="w-full rounded border border-gray-700 bg-gray-900 px-3 py-1.5 text-sm text-gray-100 placeholder-gray-500 focus:border-amber-500 focus:outline-none"
      />
      {open && (
        <div role="listbox" aria-label="Search results"
          className="absolute right-0 z-30 mt-1 max-h-96 w-full overflow-y-auto rounded border border-gray-700 bg-panel shadow-lg sm:w-80">
          {error && <p className="px-3 py-2 text-sm text-red-400">Search isn't working right now.</p>}
          {!error && view && view.results.length === 0 && (
            <p className="px-3 py-2 text-sm text-gray-400">Nothing matches "{view.query}".</p>
          )}
          {!error && view?.results.map(r => {
            const body = (
              <>
                <span className="text-gray-100">{r.label}</span>
                <span className="ml-2 text-xs text-gray-500">{KIND_LABELS[r.kind]}{r.detail ? ` · ${r.detail}` : ''}</span>
              </>
            );
            return r.path ? (
              <Link key={`${r.kind}-${r.id}`} to={r.path} onClick={clear} role="option" aria-selected={false}
                data-testid="search-result" className="block px-3 py-2 text-sm hover:bg-gray-800 focus:bg-gray-800 focus:outline-none">
                {body}
              </Link>
            ) : (
              <div key={`${r.kind}-${r.id}`} role="option" aria-selected={false} data-testid="search-result"
                className="px-3 py-2 text-sm">
                {body}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
