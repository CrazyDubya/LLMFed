import { Link } from 'react-router-dom';
import type { HouseShowReport, HypePackage, MatchChantData, QuarterHourPoint } from '../api/client';
import { eliminationLine, entryLine, type MatchOrder } from '../utils/matchOrder';
import { storySummary, type MatchStory } from '../utils/matchStory';
import ChantMeter from './ChantMeter';
import HouseShowReportPanel from './HouseShowReportPanel';
import QuarterHourChart from './QuarterHourChart';

export function crowdReactionColor(reaction: string | null | undefined): string {
  if (!reaction) return 'text-gray-400';
  if (reaction === 'pop') return 'text-green-400';
  if (reaction === 'heat') return 'text-red-400';
  if (reaction === 'rejected') return 'text-orange-400';
  if (reaction === 'silence') return 'text-gray-500';
  return 'text-yellow-400';
}

/** Per-segment crowd reaction label with consistent tone colors across all show views. */
export function CrowdReactionBadge({
  reaction,
  className = '',
}: {
  reaction: string | null | undefined;
  className?: string;
}) {
  if (!reaction) return null;
  const color = crowdReactionColor(reaction);
  return (
    <span className={className ? `${color} ${className}` : color}>
      {reaction}
    </span>
  );
}

/** Match storytelling notes: cage entry order, eliminations, and match story beats. */
export function MatchStoryNotes({
  story,
  order,
  compact = false,
}: {
  story?: MatchStory | null;
  order?: MatchOrder | null;
  compact?: boolean;
}) {
  const entries = entryLine(order);
  const eliminations = eliminationLine(order);
  const summary = storySummary(story);
  if (!entries && !eliminations && !summary) return null;

  const lineClass = compact ? 'mt-1 text-xs text-gray-300' : 'mt-2 text-sm text-gray-300';
  return (
    <>
      {entries && (
        <p className={lineClass}>
          <span className="font-semibold text-gray-400">Entrances:</span> {entries}
        </p>
      )}
      {eliminations && (
        <p className={lineClass}>
          <span className="font-semibold text-gray-400">Eliminated:</span>{' '}
          {eliminations}
        </p>
      )}
      {summary && (
        <p className={lineClass}>
          <span className="font-semibold text-gray-400">Story:</span> {summary}
        </p>
      )}
    </>
  );
}

/** Renders ChantMeter from serialized backend chant metadata. */
export function SegmentChantMeter({ chant }: { chant?: MatchChantData | null }) {
  if (!chant) return null;
  return (
    <ChantMeter
      matchId={chant.match_id}
      crowdHeat={chant.crowd_heat}
      rating={chant.rating}
      finishType={chant.finish_type}
      isTitleMatch={chant.is_title_match}
      stipulation={chant.stipulation}
      winnerName={chant.winner_name}
      fanMix={chant.fan_mix}
    />
  );
}

/** Post-show storytelling panels: quarter-hour viewer chart and house show report. */
export function PostShowStorytelling({
  quarterHours,
  houseReport,
  compact = false,
}: {
  quarterHours?: QuarterHourPoint[] | null;
  houseReport?: HouseShowReport | null;
  compact?: boolean;
}) {
  const hasQuarterHours = !!quarterHours && quarterHours.length > 0;
  if (!hasQuarterHours && !houseReport) return null;
  if (compact) {
    return (
      <div className="border-t border-gray-800 pt-2">
        {hasQuarterHours && <QuarterHourChart points={quarterHours} />}
        {houseReport && <HouseShowReportPanel report={houseReport} />}
      </div>
    );
  }
  return (
    <>
      {hasQuarterHours && <QuarterHourChart points={quarterHours} />}
      {houseReport && <HouseShowReportPanel report={houseReport} />}
    </>
  );
}

/** PPV "Previously on" hype packages for feuds settled on the card. */
export function HypePackagesSection({
  packages,
  className = 'space-y-2',
}: {
  packages?: HypePackage[] | null;
  className?: string;
}) {
  if (!packages || packages.length === 0) return null;
  return (
    <section aria-label="Previously on" className={className}>
      {packages.map(pkg => (
        <blockquote key={pkg.storyline_id} className="border-l-2 border-amber-500 pl-3 text-sm text-gray-200">
          <Link to={`/feuds/${pkg.storyline_id}`} className="block text-xs text-amber-300 hover:underline mb-1">
            Previously on {pkg.name}
          </Link>
          {pkg.text}
        </blockquote>
      ))}
    </section>
  );
}
