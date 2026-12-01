import { useRef, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, type PPVCalendarEntry } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const inputClass = 'w-full rounded border border-gray-700 bg-[#0f0f14] px-3 py-2 text-sm text-white';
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
  const [name, setName] = useState('');
  const [theme, setTheme] = useState('');
  const [date, setDate] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const submitInFlight = useRef(false);
  const bookingInFlight = useRef(false);
  const [bookingId, setBookingId] = useState('');
  const [bookingError, setBookingError] = useState<{ id: string; message: string } | null>(null);
  const canSubmit = !!federationId && !!gameDate && date > gameDate && !!name.trim();

  async function announce(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!federationId || !canSubmit || submitInFlight.current) return;
    submitInFlight.current = true;
    setSaving(true);
    setSaveError('');
    try {
      await api.schedulePPV(worldId, federationId, { name: name.trim(), theme: theme.trim(), scheduled_date: date });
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
    if (!federationId || ppv.federation_id !== federationId || bookingInFlight.current) return;
    bookingInFlight.current = true;
    setBookingId(ppv.id);
    setBookingError(null);
    try {
      const show = await api.createShow(federationId, {
        name: ppv.name, show_type: 'ppv', game_date: ppv.scheduled_date,
      });
      await onRefresh();
      navigate(`/show/${show.id}/book`);
    } catch (err) {
      setBookingError({ id: ppv.id, message: getErrorMessage(err) });
    } finally {
      bookingInFlight.current = false;
      setBookingId('');
    }
  }

  return (
    <section aria-labelledby="ppv-calendar-title" className="mb-6 rounded-lg border border-gray-800 bg-[#1a1a24] p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="ppv-calendar-title" className="text-xl font-bold text-amber-400">PPV Calendar</h2>
          <p className="mt-1 text-sm text-gray-400">Upcoming pay-per-views across the universe</p>
        </div>
        {federationId && gameDate && (
          <button type="button" className={buttonClass} aria-expanded={open} disabled={saving}
            onClick={() => { setSaveError(''); setOpen(!open); }}>
            {open ? 'Close PPV planner' : 'Plan a PPV'}
          </button>
        )}
      </div>
      {open && federationId && gameDate && (
        <form className="mt-4 rounded border border-gray-800 bg-[#13131c] p-4" onSubmit={announce}>
          <fieldset disabled={saving} className="grid gap-3 sm:grid-cols-3">
            <label className="space-y-1 text-sm text-gray-300">
              <span>PPV name</span>
              <input className={inputClass} required maxLength={100} value={name} onChange={event => setName(event.target.value)} />
            </label>
            <label className="space-y-1 text-sm text-gray-300">
              <span>Theme</span>
              <input className={inputClass} maxLength={50} value={theme} onChange={event => setTheme(event.target.value)} />
            </label>
            <label className="space-y-1 text-sm text-gray-300">
              <span>PPV date</span>
              <input className={inputClass} type="date" required aria-describedby="ppv-date-help"
                value={date} onChange={event => setDate(event.target.value)} />
            </label>
          </fieldset>
          <p id="ppv-date-help" className="mt-3 text-sm text-gray-400">Pick a date after the current game date ({gameDate}).</p>
          <p className="mt-1 text-sm text-gray-400">You can build the card after announcing. PPVs with an empty card are canceled on show day.</p>
          {saveError && <p role="alert" className="mt-2 text-sm text-red-400">{saveError}</p>}
          <button type="submit" className={`mt-3 ${buttonClass}`} disabled={!canSubmit || saving}>
            {saving ? 'Announcing…' : 'Announce PPV'}
          </button>
        </form>
      )}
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
          <ol className="mt-4 grid max-h-96 gap-3 overflow-y-auto sm:grid-cols-2">
            {events.map(ppv => (
              <li key={ppv.id} className="min-w-0 break-words rounded border border-gray-800 bg-[#13131c] p-3">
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
                  <button type="button" className={`mt-3 ${buttonClass}`} disabled={!!bookingId}
                    onClick={() => void buildCard(ppv)}>
                    {bookingId === ppv.id ? 'Opening Card Builder…' : 'Build Card'}
                  </button>
                )}
                {bookingError?.id === ppv.id && <p role="alert" className="mt-2 text-sm text-red-400">{bookingError.message}</p>}
              </li>
            ))}
          </ol>
        ) : !error && <p className="mt-4 text-sm text-gray-400">No upcoming PPVs announced.</p>}
    </section>
  );
}
