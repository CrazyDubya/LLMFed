import { useRef, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router';
import { api, type PPVCalendarEntry } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { cx, inputClass } from './ui';

const fieldInputClass = cx(inputClass, 'text-sm');
const buttonClass = 'rounded border border-amber-800 bg-amber-900/50 px-3 py-1.5 text-sm font-medium text-amber-200 hover:bg-amber-900 disabled:opacity-50';
const displayLabel = (value: string) => value.replaceAll('_', ' ').replace(/^./, first => first.toUpperCase());

interface Props {
  worldId: string;
  federationId: string | null;
  gameDate?: string;
  events: PPVCalendarEntry[];
  error: Error | null;
  loading: boolean;
  refreshing: boolean;
  onRefresh: () => Promise<void>;
}

export default function PPVCalendarPanel({ worldId, federationId, gameDate, events, error, loading, refreshing, onRefresh }: Props) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [editingId, setEditingId] = useState('');
  const [name, setName] = useState('');
  const [theme, setTheme] = useState('');
  const [date, setDate] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const submitInFlight = useRef(false);
  const [bookingId, setBookingId] = useState('');
  const [withdrawingId, setWithdrawingId] = useState('');
  const [rowError, setRowError] = useState<{ id: string; message: string } | null>(null);
  const busy = saving || !!bookingId || !!withdrawingId;
  const canSubmit = !!federationId && !!gameDate && date > gameDate && !!name.trim();
  const canManage = (ppv: PPVCalendarEntry) =>
    !!federationId && !!gameDate && ppv.federation_id === federationId && ppv.scheduled_date > gameDate;

  function openEditor(ppv?: PPVCalendarEntry) {
    setOpen(true);
    setEditingId(ppv?.id ?? '');
    setName(ppv?.name ?? '');
    setDate(ppv?.scheduled_date ?? '');
    setSaveError('');
    setRowError(null);
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!federationId || !canSubmit || submitInFlight.current) return;
    submitInFlight.current = true;
    setSaving(true);
    setSaveError('');
    try {
      const data = { name: name.trim(), scheduled_date: date };
      if (editingId) {
        await api.editPPV(worldId, federationId, editingId, data);
      } else {
        await api.schedulePPV(worldId, federationId, { name: data.name, theme: theme.trim(), scheduled_date: date });
      }
      await onRefresh();
      setOpen(false);
      setName('');
      setTheme('');
      setDate('');
    } catch (err) {
      setSaveError(getErrorMessage(err));
    } finally {
      submitInFlight.current = false;
      setSaving(false);
    }
  }

  async function buildCard(ppv: PPVCalendarEntry) {
    if (!federationId || ppv.federation_id !== federationId || submitInFlight.current) return;
    submitInFlight.current = true;
    setBookingId(ppv.id);
    setRowError(null);
    try {
      const show = await api.openPPVShow(worldId, federationId, ppv.id);
      await onRefresh();
      navigate(`/show/${show.id}/book`);
    } catch (err) {
      setRowError({ id: ppv.id, message: getErrorMessage(err) });
    } finally {
      submitInFlight.current = false;
      setBookingId('');
    }
  }

  async function withdraw(ppv: PPVCalendarEntry) {
    if (!federationId || !canManage(ppv) || submitInFlight.current || !window.confirm(`Withdraw "${ppv.name}"?`)) return;
    submitInFlight.current = true;
    setWithdrawingId(ppv.id);
    setRowError(null);
    try {
      await api.withdrawPPV(worldId, federationId, ppv.id);
      if (editingId === ppv.id) setOpen(false);
      await onRefresh();
    } catch (err) {
      setRowError({ id: ppv.id, message: getErrorMessage(err) });
    } finally {
      submitInFlight.current = false;
      setWithdrawingId('');
    }
  }

  function renderEditor(editing: boolean) {
    return (
      <form className="mt-4 rounded border border-gray-800 bg-inset p-4" onSubmit={save}>
        <fieldset disabled={busy} className={`grid gap-3 ${editing ? 'sm:grid-cols-2' : 'sm:grid-cols-3'}`}>
          <label className="space-y-1 text-sm text-gray-300">
            <span>PPV name</span>
            <input className={fieldInputClass} required maxLength={100} value={name} onChange={event => setName(event.target.value)} />
          </label>
          {!editing && (
            <label className="space-y-1 text-sm text-gray-300">
              <span>Theme</span>
              <input className={fieldInputClass} maxLength={50} value={theme} onChange={event => setTheme(event.target.value)} />
            </label>
          )}
          <label className="space-y-1 text-sm text-gray-300">
            <span>PPV date</span>
            <input className={fieldInputClass} type="date" required aria-describedby="ppv-date-help"
              value={date} onChange={event => setDate(event.target.value)} />
          </label>
        </fieldset>
        <p id="ppv-date-help" className="mt-3 text-sm text-gray-400">Pick a date after the current game date ({gameDate}).</p>
        {!editing && <p className="mt-1 text-sm text-gray-400">You can build the card after announcing. PPVs with an empty card are canceled on show day.</p>}
        {saveError && <p role="alert" className="mt-2 text-sm text-red-400">{saveError}</p>}
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="submit" className={buttonClass} disabled={!canSubmit || busy}>
            {editing ? (saving ? 'Saving…' : 'Save changes') : (saving ? 'Announcing…' : 'Announce PPV')}
          </button>
          {editing && <button type="button" className={buttonClass} disabled={busy} onClick={() => setOpen(false)}>Cancel</button>}
        </div>
      </form>
    );
  }

  return (
    <section aria-labelledby="ppv-calendar-title" className="mb-6 rounded-lg border border-gray-800 bg-panel p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="ppv-calendar-title" className="heading-display text-xl font-bold text-amber-400">PPV Calendar</h2>
          <p className="mt-1 text-sm text-gray-400">Upcoming pay-per-views across the universe</p>
        </div>
        {federationId && gameDate && (
          <button type="button" className={buttonClass} aria-expanded={open && !editingId} disabled={busy}
            onClick={() => { if (open && !editingId) setOpen(false); else openEditor(); }}>
            {open && !editingId ? 'Close PPV planner' : 'Plan a PPV'}
          </button>
        )}
      </div>
      {open && !editingId && federationId && gameDate && renderEditor(false)}
      {error && (
        <div className="mt-3 space-y-2">
          <p role="alert" className="text-sm text-red-400">Could not load the PPV calendar: {getErrorMessage(error)}</p>
          <button type="button" className={buttonClass} disabled={refreshing} onClick={() => void onRefresh()}>
            Retry calendar
          </button>
        </div>
      )}
      {loading ? <p role="status" className="mt-4 text-sm text-gray-400">Loading PPV calendar…</p>
        : events.length > 0 ? (
          <ol tabIndex={0} aria-label="Upcoming pay-per-views" className="mt-4 grid max-h-96 gap-3 overflow-y-auto sm:grid-cols-2">
            {events.map(ppv => (
              <li key={ppv.id} className="min-w-0 break-words rounded border border-gray-800 bg-inset p-3">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
                  <time dateTime={ppv.scheduled_date} className="font-semibold text-amber-300">{ppv.scheduled_date}</time>
                  <span className="text-gray-400">{ppv.federation_name}</span>
                </div>
                <h3 className="mt-1 font-semibold text-white">{ppv.name}</h3>
                {ppv.theme && <p className="text-sm text-gray-400">{displayLabel(ppv.theme)}</p>}
                {ppv.announced_matches.length ? (
                  <ul className="mt-2 space-y-2 border-t border-gray-800 pt-2">
                    {ppv.announced_matches.map((match, index) => (
                      <li key={index} className="text-sm text-gray-200">
                        <span>{match.wrestler_names.join(' vs. ')}</span>
                        <span className="ml-2 text-xs text-gray-400">
                          {match.is_main_event ? 'Main event · ' : ''}{displayLabel(match.match_type)}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : <p className="mt-2 text-sm text-gray-500">No matches announced yet.</p>}
                {federationId && ppv.federation_id === federationId && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button type="button" className={buttonClass} disabled={busy} onClick={() => void buildCard(ppv)}>
                      {bookingId === ppv.id ? 'Opening Card Builder…' : 'Build Card'}
                    </button>
                    {canManage(ppv) && (
                      <>
                        <button type="button" className={buttonClass} disabled={busy}
                          aria-expanded={open && editingId === ppv.id} onClick={() => openEditor(ppv)}>Edit</button>
                        <button type="button" className={buttonClass} disabled={busy} onClick={() => void withdraw(ppv)}>
                          {withdrawingId === ppv.id ? 'Withdrawing…' : 'Withdraw'}
                        </button>
                      </>
                    )}
                  </div>
                )}
                {canManage(ppv) && open && editingId === ppv.id && renderEditor(true)}
                {rowError?.id === ppv.id && <p role="alert" className="mt-2 text-sm text-red-400">{rowError.message}</p>}
              </li>
            ))}
          </ol>
        ) : !error && <p className="mt-4 text-sm text-gray-400">No upcoming PPVs announced.</p>}
    </section>
  );
}
