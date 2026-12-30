import { Link } from 'react-router';
import type { ShowSummary } from '../../api/client';
import { Badge, EmptyState } from '../../components/ui';
import { formatDollars } from '../../utils/currency';
import { whenLabel } from '../../utils/showDates';

type ListedShow = Pick<ShowSummary, 'id' | 'name' | 'game_date' | 'venue' | 'show_type' | 'is_completed'
  | 'is_canceled' | 'overall_rating' | 'attendance' | 'gate_revenue' | 'region' | 'venue_cost'> & { booked_segments?: number };

const actionClass = 'inline-flex min-h-11 items-center rounded px-3 text-sm focus-visible:outline-2 '
  + 'focus-visible:outline-offset-2 focus-visible:outline-amber-400';
const primaryAction = `${actionClass} bg-accent font-semibold text-white hover:bg-accent-hover`;
const quietAction = `${actionClass} border border-gray-700 text-gray-200 hover:border-amber-600`;

/** A show is still bookable when it isn't over and its day hasn't passed. */
function isUpcoming(show: ListedShow, today: string): boolean {
  return !show.is_completed && !show.is_canceled && show.game_date >= today;
}

/** Your shows on the Shows screen: what's coming up first, then the record of past shows. */
export default function ShowsList({ shows, today, bookFormId }: {
  shows: ListedShow[];
  today: string;
  bookFormId: string;
}) {
  const upcoming = shows.filter(show => isUpcoming(show, today))
    .sort((a, b) => a.game_date.localeCompare(b.game_date));
  const past = shows.filter(show => !isUpcoming(show, today));
  const empty = upcoming.filter(show => show.booked_segments === 0).length;

  return (
    <div className="space-y-6">
      <section aria-labelledby="upcoming-shows" className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="upcoming-shows" className="heading-display text-lg font-semibold text-white">Coming up</h2>
          {empty > 0 && (
            <p className="text-sm text-red-300">
              {empty === 1 ? '1 show has' : `${empty} shows have`} nothing booked yet.
            </p>
          )}
        </div>
        {upcoming.length === 0 ? (
          <EmptyState
            title="No shows coming up"
            action={<a href={`#${bookFormId}`} className={primaryAction}>Book a show</a>}>
            Your fans hear nothing from you until you book one.
          </EmptyState>
        ) : upcoming.map(show => <UpcomingShow key={show.id} show={show} today={today} />)}
      </section>

      {past.length > 0 && (
        <section aria-labelledby="past-shows" className="space-y-3">
          <h2 id="past-shows" className="heading-display text-lg font-semibold text-white">Past shows</h2>
          {past.map(show => <PastShow key={show.id} show={show} />)}
        </section>
      )}
    </div>
  );
}

function UpcomingShow({ show, today }: { show: ListedShow; today: string }) {
  const booked = show.booked_segments;
  const isEmpty = booked === 0;
  const when = whenLabel(show.game_date, today);
  return (
    <article aria-labelledby={`show-${show.id}`}
      className={`paper rounded-lg border p-4 ${isEmpty ? 'border-red-800/70' : 'border-gray-800'}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 id={`show-${show.id}`} className="font-display text-lg font-normal uppercase tracking-wide text-gray-50 [font-synthesis:none]">{show.name}</h3>
            {isEmpty && <Badge tone="red">Empty card</Badge>}
          </div>
          <p className="text-sm text-gray-400">
            {when ? `${when} · ` : ''}{show.game_date}{show.venue ? ` · ${show.venue}` : ''}
            {show.region ? ` · ${show.region}` : ''} · {show.show_type}
          </p>
          <p className={`mt-1 text-sm ${isEmpty ? 'text-red-300' : 'text-gray-400'}`}>
            {isEmpty
              ? 'Nothing is booked. The show is cancelled if its day comes with an empty card.'
              : booked === undefined ? null : `${booked} ${booked === 1 ? 'segment' : 'segments'} booked`}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link to={`/show/${show.id}/book`} className={isEmpty ? primaryAction : quietAction}
            aria-label={`${isEmpty ? 'Build card' : 'Edit card'}: ${show.name}`}>
            {isEmpty ? 'Build card' : 'Edit card'}
          </Link>
          <Link to={`/show/${show.id}`} className={quietAction} aria-label={`View: ${show.name}`}>View</Link>
        </div>
      </div>
    </article>
  );
}

function PastShow({ show }: { show: ListedShow }) {
  return (
    <article aria-labelledby={`show-${show.id}`}
      className="paper flex flex-wrap items-center justify-between gap-3 rounded-lg border border-gray-800 p-4">
      <div className="min-w-0">
        <h3 id={`show-${show.id}`} className="font-display text-lg font-normal uppercase tracking-wide text-gray-50 [font-synthesis:none]">{show.name}</h3>
        <p className="text-sm text-gray-400">
          {show.game_date}{show.venue ? ` · ${show.venue}` : ''}{show.region ? ` · ${show.region}` : ''} · {show.show_type}
        </p>
      </div>
      <div className="flex items-center gap-3">
        {show.is_canceled ? (
          <span className="text-sm text-gray-400">
            {show.booked_segments === 0 ? 'Cancelled: nothing was booked' : 'Cancelled'}
          </span>
        ) : show.is_completed ? (
          <div className="text-right text-sm">
            <div className="text-amber-400">Rating: {show.overall_rating}</div>
            <div className="text-gray-400">Attendance: {show.attendance?.toLocaleString()}</div>
            {show.gate_revenue != null && (
              <div className="text-green-400">{formatDollars(show.gate_revenue)}</div>
            )}
            {show.venue_cost != null && <div className="text-gray-400">Room cost: {formatDollars(show.venue_cost)}</div>}
          </div>
        ) : (
          <span className="text-sm text-gray-400">Waiting to run</span>
        )}
        <Link to={`/show/${show.id}`} className={quietAction} aria-label={`View: ${show.name}`}>View</Link>
      </div>
    </article>
  );
}
