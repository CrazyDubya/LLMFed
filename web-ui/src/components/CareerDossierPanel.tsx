import { Link } from 'react-router-dom';
import type { CareerHubResponse, WrestlerGoal } from '../api/client';

const goalLabels = new Map([
  ['main_event_ppv', 'Main event a PPV'],
  ['have_5_star_match', 'Have a 5-star match'],
  ['5_star_match', 'Have a 5-star match'],
  ['win_first_title', 'Win my first title'],
  ['win_title', 'Win a title'],
  ['build_legacy', 'Build my legacy'],
  ['cement_legacy', 'Cement my legacy'],
  ['become_top_draw', 'Become a top draw'],
  ['make_it_to_main_event', 'Make it to the main event'],
  ['defeat_rival', 'Defeat my rival'],
  ['headline_biggest_show', 'Headline the biggest show'],
  ['mentor_next_generation', 'Mentor the next generation'],
  ['retirement_match', 'Have a retirement match'],
  ['win_title_at_crown_jewel', 'Win a title at Crown Jewel'],
]);

function goalLabel(type: string): string {
  return goalLabels.get(type) ?? type.replaceAll('_', ' ').replace(/^./, char => char.toUpperCase());
}

function formatWeeklySalary(amount: number): string {
  return `$${Math.round(amount).toLocaleString('en-US')}/wk`;
}

export interface CareerDossierPanelProps {
  wrestlerId: string;
  wrestler: {
    popularity?: number;
    morale?: number;
    experience_years?: number;
  } | null;
  career: {
    current_federation?: string | null;
    current_championships?: string[];
    win_loss?: { wins: number; losses: number; draws: number };
  } | null;
  hub: CareerHubResponse | null;
  goals: WrestlerGoal[] | null | undefined;
  onRetryGoals: () => void;
}

export default function CareerDossierPanel({
  wrestlerId,
  wrestler,
  career,
  hub,
  goals,
  onRetryGoals,
}: CareerDossierPanelProps) {
  const federationName = hub?.federation?.name ?? null;
  const isSigned = Boolean(hub?.contract || hub?.federation || career?.current_federation);
  const salaryWeekly = hub?.contract?.salary_weekly;

  const winLoss = hub?.win_loss ?? career?.win_loss ?? { wins: 0, losses: 0, draws: 0 };
  const recordText = `${winLoss.wins ?? 0}-${winLoss.losses ?? 0}-${winLoss.draws ?? 0}`;

  const championships = hub
    ? hub.championships
    : (career?.current_championships ?? []).map((name, idx) => ({
        id: `title-${idx}`,
        name,
        prestige: 50,
        defenses: 0,
      }));

  const storylines = hub?.active_storylines ?? [];

  return (
    <section
      aria-labelledby="career-dossier-heading"
      className="bg-panel border border-line shadow-poster"
    >
      <div className="px-4 py-3 border-b border-line flex items-center justify-between gap-2">
        <h2
          id="career-dossier-heading"
          className="font-display text-xl uppercase tracking-wide text-gray-100"
        >
          Career Dossier
        </h2>
        <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
          {isSigned ? 'Active Contract' : 'Free Agent'}
        </span>
      </div>

      <div className="p-4 space-y-5">
        {/* Federation & Contract Header */}
        <div className="pb-4 border-b border-line">
          <div className="flex items-baseline justify-between gap-2">
            <div className="font-display text-lg uppercase tracking-wide text-gray-100">
              {federationName ?? (isSigned ? 'Signed Promotion' : 'Free Agent')}
            </div>
            <Link
              to={`/wrestlers/${wrestlerId}`}
              className="text-xs text-amber-400 hover:text-amber-300 underline underline-offset-2 shrink-0"
            >
              Full Profile
            </Link>
          </div>
          <div className="text-xs text-gray-400 mt-1 tabular-nums">
            {isSigned
              ? `Signed Contract${salaryWeekly != null ? ` · ${formatWeeklySalary(salaryWeekly)}` : ''}`
              : 'Free Agent · Seeking Promotion'}
          </div>
        </div>

        {/* Compact 3-Stat Row */}
        <div className="grid grid-cols-3 gap-2">
          <div className="bg-inset border border-line p-2.5">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
              Popularity
            </div>
            <div className="font-display text-2xl text-gray-100 tabular-nums mt-0.5">
              {wrestler?.popularity ?? 0}
            </div>
          </div>
          <div className="bg-inset border border-line p-2.5">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
              Morale
            </div>
            <div className="font-display text-2xl text-gray-100 tabular-nums mt-0.5">
              {wrestler?.morale ?? 0}
            </div>
          </div>
          <div className="bg-inset border border-line p-2.5">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
              Record
            </div>
            <div className="font-display text-2xl text-gray-100 tabular-nums mt-0.5">
              {recordText}
            </div>
          </div>
        </div>

        {/* Championships */}
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-gray-400 mb-2">
            Championships
          </h3>
          {championships.length === 0 ? (
            <p className="text-xs text-gray-500">No championships currently held.</p>
          ) : (
            <ul className="space-y-2">
              {championships.map(title => (
                <li
                  key={title.id}
                  className="bg-inset border border-amber-700 px-3 py-2.5 flex items-center justify-between gap-2"
                >
                  <span className="font-display text-base uppercase tracking-wide text-gray-100">
                    {title.name}
                  </span>
                  <span className="px-1.5 py-0.5 bg-accent text-white text-[11px] font-semibold uppercase tracking-wider shrink-0">
                    Champ
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>

        {/* Active Storylines */}
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-gray-400 mb-2.5">
            Active Storylines
          </h3>
          {storylines.length === 0 ? (
            <p className="text-xs text-gray-500">No active storylines.</p>
          ) : (
            <ul className="space-y-2.5">
              {storylines.map(sl => {
                const heat = Math.max(0, Math.min(100, sl.heat ?? 0));
                const rivalNames = sl.rivals.map(r => r.name).join(' & ');
                const title = rivalNames ? `${sl.name} vs ${rivalNames}` : sl.name;
                return (
                  <li key={sl.id} className="bg-inset border border-line p-3">
                    <div className="flex items-center justify-between gap-2 mb-2">
                      <Link
                        to={`/feuds/${sl.id}`}
                        className="text-sm font-medium text-gray-100 hover:text-amber-300"
                      >
                        {title}
                      </Link>
                      <span className="text-xs font-semibold uppercase tracking-wider text-amber-400 tabular-nums shrink-0">
                        Heat {heat}/100
                      </span>
                    </div>
                    <div
                      className="w-full h-2 bg-panel border border-line overflow-hidden"
                      role="meter"
                      aria-label={`${title} heat`}
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={heat}
                    >
                      <div className="h-full bg-accent" style={{ width: `${heat}%` }} />
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        {/* Career Goals */}
        <section aria-labelledby="career-goals" className="border-t border-line pt-4">
          <h3 id="career-goals" className="text-xs font-semibold uppercase tracking-wider text-gray-400 mb-2.5">
            Career goals
          </h3>
          {goals === undefined ? (
            <p className="text-sm text-gray-400">Loading career goals…</p>
          ) : goals === null ? (
            <div className="flex flex-wrap items-center gap-3 text-sm">
              <p role="alert" className="text-gray-400">Could not load career goals.</p>
              <button
                type="button"
                className="text-amber-400 underline"
                onClick={onRetryGoals}
              >
                Retry
              </button>
            </div>
          ) : goals.length === 0 ? (
            <p className="text-sm text-gray-400">No active career goals.</p>
          ) : (
            <ul className="grid gap-2">
              {goals.map(goal => (
                <li key={goal.id} className="flex justify-between gap-3 bg-inset border border-line px-3 py-2 text-sm">
                  <span className="text-gray-300">{goalLabel(goal.goal_type)}</span>
                  <span className="font-semibold tabular-nums text-amber-400">{goal.progress}%</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </section>
  );
}
