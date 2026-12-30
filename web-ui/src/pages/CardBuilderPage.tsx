import { useState, useEffect, useRef } from 'react';
import AngleGroup from '../components/AngleGroup';
import CopyLastCard from '../components/CopyLastCard';
import FormStrip from '../components/FormStrip';
import { useFederationForm } from '../hooks/useFederationForm';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, Navigate, useParams } from 'react-router';
import { useGame } from '../context/GameContext';
import { api, STAKES_LABELS, type AngleKind, type HypePackage, type JointShowInfo, type MatchStakes, type ShowSummary, type SlotFormat } from '../api/client';
import { useWorldSocket } from '../hooks/useWorldSocket';
import ForecastPanel from '../components/ForecastPanel';
import LengthSweetSpot from '../components/LengthSweetSpot';
import BenefitPanel from '../components/BenefitPanel';
import CommissionPanel from '../components/CommissionPanel';
import CelebrityPanel from '../components/CelebrityPanel';
import CinematicPicker from '../components/CinematicPicker';
import DraftCardPanel from '../components/DraftCardPanel';
import ProvenanceBadge from '../components/ProvenanceBadge';
import { getErrorMessage } from '../utils/errors';
import { formatMatchup, type MatchParticipant } from '../utils/matchup';
import { formatPromo, formatPromoTurn, type PromoDetails } from '../utils/promo';
import { formatSlot, matchFormatLabel } from '../utils/showSlots';
import { stakesFor } from '../utils/stakes';
import { formatSurprise, surpriseLeakNote, type SurpriseDetails } from '../utils/surprise';
import RoadAgentsPanel from '../components/RoadAgentsPanel';
import { PageShell, Skeleton } from '../components/ui';
import { useDocumentTitle } from '../hooks/useDocumentTitle';

interface MatchFormatInfo {
  label: string;
  count: number;
  /** Most wrestlers allowed, when the format takes a range. */
  max?: number;
  /** Finishes this format allows; all four when missing. */
  finishes?: string[];
  hint?: string;
  /** Takes an even number of wrestlers (two equal teams). */
  even?: boolean;
}

/** Bigger matches a run-in can be booked in (game_service.interference_service). */
const RUN_IN_MATCHES = new Set<string>(['tag_team', 'mixed_tag', 'handicap', 'triple_threat', 'fatal_four_way']);

/** Angles that take a group on each side, up to six people (game_service.angle_service). */
const GROUP_ANGLES = new Set<string>(['backstage', 'interview', 'attack', 'celebration']);

const MATCH_FORMATS: Record<string, MatchFormatInfo> = {
  singles: { label: 'Singles', count: 2 },
  tag_team: { label: 'Tag Team', count: 4 },
  mixed_tag: { label: 'Mixed Tag', count: 4,
    hint: 'Gimmick match: each team is a man and a woman. Pick one team, then the other.' },
  triple_threat: { label: 'Triple Threat', count: 3 },
  fatal_four_way: { label: 'Fatal Four Way', count: 4 },
  handicap: { label: 'Handicap (2-on-1 or 3-on-1)', count: 3, max: 4,
    hint: 'The first wrestler you pick works alone against the rest.' },
  i_quit: { label: 'I Quit', count: 2, finishes: ['i_quit'], hint: 'It only ends when someone says "I quit".' },
  last_man_standing: { label: 'Last Man Standing', count: 2, finishes: ['ten_count'],
    hint: 'It only ends when someone can\'t answer a ten count.' },
  six_way: { label: 'Six-way', count: 6, finishes: ['pinfall', 'submission'], hint: 'One fall to a finish, no eliminations.' },
  eight_way: { label: 'Eight-way', count: 8, finishes: ['pinfall', 'submission'], hint: 'One fall to a finish, no eliminations.' },
  war_games: { label: 'War Games', count: 6, max: 10, even: true, finishes: ['pinfall', 'submission'],
    hint: 'Two teams of three, four or five. Pick one whole team, then the other. Nobody can win until everyone is in.' },
  elimination_chamber: { label: 'Elimination Chamber', count: 6, finishes: ['pinfall', 'submission'],
    hint: 'The first two you pick start; the rest come out of the pods in the order you pick them.' },
  gauntlet: { label: 'Gauntlet', count: 3, max: 6, finishes: ['pinfall', 'submission'],
    hint: 'The first wrestler you pick faces the rest one at a time, in the order you pick them, and has to beat them all.' },
};
type MatchFormat = keyof typeof MATCH_FORMATS;

const FINISH_LABELS: Record<string, string> = {
  pinfall: 'Pinfall',
  submission: 'Submission',
  count_out: 'Count Out',
  disqualification: 'Disqualification',
  i_quit: 'I Quit',
  ten_count: 'Ten Count',
};
const NORMAL_FINISHES = ['pinfall', 'submission', 'count_out', 'disqualification'];

interface Wrestler {
  id: string;
  name: string;
  popularity: number;
  alignment: string;
  is_npc: boolean;
  condition: number;
  is_injured: boolean;
}

interface Segment extends PromoDetails, Omit<SurpriseDetails, 'is_completed' | 'promo_speaker'> {
  id: string;
  position: number;
  segment_type: string;
  match_id: string | null;
  slot?: SlotFormat | null;
  planned_duration_minutes: number;
  is_completed: boolean;
  participants: MatchParticipant[];
  booked_by_federation_id?: string | null;
  angle_kind?: AngleKind | null;
  partners?: string[] | null;
  against?: string[] | null;
  ends?: 'clean' | 'brawl' | null;
  match_type?: string | null;
  stipulation?: string | null;
  is_title_match?: boolean | null;
  championship_id?: string | null;
  planned_winner_id?: string | null;
  planned_finish?: string | null;
}

/** Same fallback the ratings use when a segment has no length yet. */
const DEFAULT_SEGMENT_MINUTES = 10;

function segmentMinutes(seg: Pick<Segment, 'planned_duration_minutes'>): number {
  return seg.planned_duration_minutes || DEFAULT_SEGMENT_MINUTES;
}

function segmentStartMinutes(segments: Pick<Segment, 'planned_duration_minutes'>[]): number[] {
  let minute = 0;
  return segments.map(seg => {
    const start = minute;
    minute += segmentMinutes(seg);
    return start;
  });
}

function formatClock(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const rest = String(minutes % 60).padStart(2, '0');
  return `${hours}:${rest}`;
}

type CardShow = Pick<ShowSummary, 'name' | 'game_date' | 'venue' | 'is_completed' | 'is_canceled' | 'federation_id'> & Partial<Pick<ShowSummary, 'show_type'>>
  & { world_id: string };

function MatchupHistory({ worldId, first, second }: { worldId: string; first: Wrestler; second: Wrestler }) {
  const { data, isError, isPending, refetch } = useQuery({
    queryKey: ['matchup-history', worldId, first.id, second.id],
    queryFn: ({ signal }) => api.getMatchupHistory(worldId, first.id, second.id, signal),
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });

  return (
    <section aria-labelledby="matchup-history-heading" className="rounded border border-gray-700 bg-surface p-3 text-sm">
      <h3 id="matchup-history-heading" className="font-semibold text-white">Matches featuring both</h3>
      {isError ? (
        <div role="alert" className="mt-2 text-red-400">
          Could not load matchup history.{' '}
          <button type="button" onClick={() => void refetch()} className="underline">Retry</button>
        </div>
      ) : isPending ? (
        <p role="status" className="mt-2 text-gray-400">Loading matchup history…</p>
      ) : data.total_matches === 0 ? (
        <p className="mt-2 text-gray-400">No completed matches feature both wrestlers yet.</p>
      ) : (
        <>
          <p className="mt-1 text-gray-400">
            {data.total_matches} completed {data.total_matches === 1 ? 'match' : 'matches'}, including tag and multi-person matches.
          </p>
          <dl className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3">
            {[
              [`${first.name} wins`, data.a_wins],
              [`${second.name} wins`, data.b_wins],
              ['Draws', data.draws],
              ['Wins by someone else', data.other_wins],
              ['Average rating', data.avg_match_rating ? `${data.avg_match_rating.toFixed(2)} / 5` : '—'],
              ['Best rating', data.best_match_rating ? `${data.best_match_rating.toFixed(2)} / 5` : '—'],
            ].map(([label, value], index) => (
              <div key={index}>
                <dt className="text-gray-400">{label}</dt>
                <dd className="font-medium text-amber-300">{value}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </section>
  );
}

export default function CardBuilderPage() {
  const { showId } = useParams<{ showId: string }>();
  const { worldId, federationId } = useGame();
  if (!worldId || !showId) return <Navigate to="/setup" replace />;
  return <CardBuilder key={JSON.stringify([worldId, showId, federationId])} showId={showId} federationId={federationId} />;
}

function CardBuilder({ showId, federationId }: { showId: string; federationId: string | null }) {
  const queryClient = useQueryClient();
  const { worldId } = useGame();

  const [show, setShow] = useState<CardShow | null>(null);
  useDocumentTitle('Card Builder', show?.name);
  const [brandName, setBrandName] = useState<string | null>(null);
  const [segments, setSegments] = useState<Segment[]>([]);
  const [joint, setJoint] = useState<JointShowInfo | null>(null);
  const [hype, setHype] = useState<HypePackage[]>([]);
  const [roster, setRoster] = useState<Wrestler[]>([]);
  const [championships, setChampionships] = useState<any[]>([]);

  // Match booking form
  const [editingSegmentId, setEditingSegmentId] = useState<string | null>(null);
  const editingSegment = segments.find(segment => segment.id === editingSegmentId) ?? null;
  const editingMatch = editingSegment?.segment_type === 'match' ? editingSegment : null;
  const editingPromo = editingSegment?.segment_type === 'promo' ? editingSegment : null;
  const editingAngle = editingSegment && ['backstage', 'interview', 'angle'].includes(editingSegment.segment_type)
    ? editingSegment : null;
  const editingPromoOrAngle = editingPromo || editingAngle;

  const [selectedWrestlers, setSelectedWrestlers] = useState<string[]>([]);
  const [participantSearch, setParticipantSearch] = useState('');
  const [matchType, setMatchType] = useState<string>('singles');
  const [matchSlotId, setMatchSlotId] = useState<string | null>(null);
  const matchSlot = segments.find(segment => segment.id === matchSlotId && segment.slot);
  const activeMatchType = matchSlot?.slot?.match_type || matchType;
  const standardFormat: MatchFormatInfo | undefined = MATCH_FORMATS[activeMatchType as MatchFormat];
  const count = standardFormat?.count ?? 2;
  const maxCount = standardFormat?.max ?? count;
  const label = standardFormat?.label ?? matchFormatLabel(activeMatchType);
  const variableCount = !standardFormat;
  const hasRequiredParticipants = variableCount ? selectedWrestlers.length >= count
    : selectedWrestlers.length >= count && selectedWrestlers.length <= maxCount
      && (!standardFormat?.even || selectedWrestlers.length % 2 === 0);
  const allowedFinishes = standardFormat?.finishes ?? NORMAL_FINISHES;
  const [plannedWinner, setPlannedWinner] = useState('');
  const [plannedFinish, setPlannedFinish] = useState('pinfall');
  const [stipulation, setStipulation] = useState('');
  const [stakes, setStakes] = useState<MatchStakes | ''>('');
  const [runInHelper, setRunInHelper] = useState('');
  const [unifyWith, setUnifyWith] = useState('');
  const [kickoff, setKickoff] = useState(false);
  const [refereeId, setRefereeId] = useState('');
  const [film, setFilm] = useState<{ story: string; place: string } | null>(null);
  const [matchMinutes, setMatchMinutes] = useState<number | null>(null);
  const [runInHelps, setRunInHelps] = useState('');
  // Stakes need a one-on-one match: exactly two wrestlers on opposite sides.
  const stakesAllowed = selectedWrestlers.length === 2 && maxCount === 2 && activeMatchType !== 'tag_team';
  // Teams and stables can put themselves on the line when the match has two sides.
  const runInAllowed = stakesAllowed || (RUN_IN_MATCHES.has(activeMatchType) && selectedWrestlers.length > 2);
  const stakesOpen = stakesFor(activeMatchType, selectedWrestlers.length, stakesAllowed);
  const chosenStakes = stakes && stakesOpen.includes(stakes) ? stakes : '';
  const [isTitleMatch, setIsTitleMatch] = useState(false);
  const [selectedChampionship, setSelectedChampionship] = useState('');
  const missingChampionship = isTitleMatch && !championships.some(c => c.id === selectedChampionship);
  // Champion against champion: the other title can go on the line and retire into the chosen one.
  const unifyOptions = isTitleMatch && selectedChampionship && activeMatchType === 'singles' && stakesAllowed
    ? championships.filter(c => c.id !== selectedChampionship && !c.is_tag_team && c.current_holder_id
      && selectedWrestlers.includes(c.current_holder_id))
    : [];
  // The creative plan's next challenger for the chosen title, as a hint (a failed read shows nothing).
  const { data: plan } = useQuery({
    queryKey: ['federation-vision', federationId],
    queryFn: ({ signal }) => api.getFederationVision(federationId as string, signal),
    enabled: isTitleMatch && Boolean(federationId),
    retry: false,
  });
  // The promotion's referees, to pick who works this match: read once two wrestlers are picked
  // (a failed read hides the picker).
  const { data: refRoster } = useQuery({
    queryKey: ['referees', federationId],
    queryFn: ({ signal }) => api.getReferees(federationId as string, signal),
    enabled: Boolean(federationId) && selectedWrestlers.length >= 2,
    retry: false,
  });
  const activeReferees = Array.isArray(refRoster?.referees) ? refRoster.referees.filter(r => r.active) : [];
  const planChallenger = isTitleMatch && selectedChampionship
    ? plan?.title_pipelines?.find(p => p.championship_id === selectedChampionship)?.next_challengers?.[0]
    : undefined;

  // Promo booking form
  const [promoMode, setPromoMode] = useState(false);
  const [promoSlotId, setPromoSlotId] = useState<string | null>(null);
  const promoSlot = segments.find(segment => segment.id === promoSlotId && segment.slot);
  const [promoWrestler, setPromoWrestler] = useState('');
  const [promoTarget, setPromoTarget] = useState('');
  const [promoTurn, setPromoTurn] = useState('');
  const [segmentKind, setSegmentKind] = useState<'promo' | AngleKind>('promo');
  const [surprise, setSurprise] = useState(false);
  const [signingEnds, setSigningEnds] = useState<'clean' | 'brawl'>('clean');
  const isAngle = segmentKind !== 'promo' && !promoSlotId && !editingPromo;
  const needsTarget = isAngle && segmentKind !== 'interview' && segmentKind !== 'celebration';
  const [group, setGroup] = useState<{ partners: string[]; against: string[] }>({ partners: [], against: [] });
  const canGroup = isAngle && !surprise && GROUP_ANGLES.has(segmentKind);
  const cast = { partners: group.partners.filter(id => id !== promoWrestler && id !== promoTarget),
    against: promoTarget ? group.against.filter(id => id !== promoWrestler && id !== promoTarget) : [] };
  const castSize = cast.partners.length + cast.against.length + (promoWrestler ? 1 : 0) + (promoTarget ? 1 : 0);
  const { data: legends } = useQuery({
    queryKey: ['surprise-legends', worldId],
    queryFn: ({ signal }) => api.getWorldHistory(worldId!, signal),
    enabled: Boolean(worldId) && isAngle && surprise,
    select: history => history.legends,
  });
  const promoTurnOptions = roster.filter(w => w.is_npc && (w.id === promoWrestler || w.id === promoTarget))
    .flatMap(w => (['face', 'heel'] as const)
      .filter(alignment => alignment !== w.alignment)
      .map(alignment => ({
        value: `${w.id}:${alignment}`, wrestlerId: w.id, alignment, label: `${w.name} turns ${alignment}`,
      })));
  const selectedTurn = promoTurnOptions.find(option => option.value === promoTurn);
  const updatePromoCast = (speaker: string, target: string) => {
    setPromoWrestler(speaker);
    setPromoTarget(target);
    if (selectedTurn?.wrestlerId !== speaker && selectedTurn?.wrestlerId !== target) setPromoTurn('');
  };

  const [loading, setLoading] = useState(true);
  const [booking, setBooking] = useState(false);
  const [removingId, setRemovingId] = useState<string | null>(null);
  const [moving, setMoving] = useState(false);
  const removing = useRef(false);
  const [error, setError] = useState('');
  const [presetStatus, setPresetStatus] = useState<'saving' | 'saved' | null>(null);
  const form = useFederationForm(federationId);
  const saveInFlight = useRef(false);
  const bookingInFlight = useRef(false);
  const liveRefresh = useRef<AbortController | null>(null);

  const loadData = async () => {
    liveRefresh.current?.abort();
    setLoading(true);
    setShow(null);
    setError('');
    try {
      const card = await api.getShowCard(showId);
      if (!card.show.is_completed && !card.show.is_canceled) {
        if (!federationId) {
          setError('Booking requires a promoter federation.');
          return;
        }
        const [rost, champs] = await Promise.all([
          api.getRoster(federationId),
          api.getChampionships(federationId),
        ]);
        // A brand's show can only use that brand's wrestlers (and new signings with no brand yet).
        const onBrand: string[] | null = Array.isArray(card.brand_wrestler_ids) ? card.brand_wrestler_ids : null;
        setRoster(rost.filter((w: Wrestler) => !w.is_injured && (!onBrand || onBrand.includes(w.id))));
        setChampionships(champs);
      }
      setShow(card.show);
      setBrandName(typeof card.brand_name === 'string' ? card.brand_name : null);
      setSegments(card.segments);
      setJoint(card.joint ?? null);
      setHype(Array.isArray(card.hype) ? card.hype : []);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
    return () => liveRefresh.current?.abort();
  }, [showId, federationId]);

  const pendingShow = show?.is_completed === false && !show.is_canceled ? show : null;
  const canDraft = Boolean(pendingShow && federationId && pendingShow.federation_id === federationId);
  // On a joint supershow each promoter books and removes only their own half;
  // segments with no marker are the host's.
  const bookedBy = (seg: Segment) => seg.booked_by_federation_id ?? show?.federation_id ?? null;
  const canRemoveSegment = (seg: Segment) => !seg.is_completed && (joint
    ? Boolean(pendingShow && federationId && bookedBy(seg) === federationId)
    : canDraft);
  const canEditSegment = (seg: Segment) => !seg.slot && canRemoveSegment(seg)
    && ['match', 'promo', 'backstage', 'interview', 'angle'].includes(seg.segment_type);
  const refreshCard = async () => {
    liveRefresh.current?.abort();
    const controller = new AbortController();
    liveRefresh.current = controller;
    try {
      const card = await api.getShowCard(showId, controller.signal);
      if (controller.signal.aborted) return;
      setShow(card.show);
      setSegments(card.segments);
      setJoint(card.joint ?? null);
      setHype(Array.isArray(card.hype) ? card.hype : []);
    } catch {
      // Keep the current card visible and retry on the next eligible frame.
    }
  };

  useWorldSocket(pendingShow?.world_id ?? null, {
    onMessage: event => {
      if (!pendingShow || (event.world_id && event.world_id !== pendingShow.world_id)) return;
      if (event.type === 'connected' ||
          (event.type === 'tick' && (!event.game_date || event.game_date >= pendingShow.game_date))) {
        void refreshCard();
      }
    },
  });

  const toggleWrestler = (id: string) => {
    if (id === plannedWinner) setPlannedWinner('');
    setSelectedWrestlers(prev => {
      if (prev.includes(id)) return prev.filter(w => w !== id);
      if (!variableCount && prev.length >= maxCount) return prev;
      return [...prev, id];
    });
  };

  const resetMatchForm = () => {
    setSelectedWrestlers([]);
    setParticipantSearch('');
    setMatchType('singles');
    setPlannedWinner('');
    setPlannedFinish('pinfall');
    setStipulation('');
    setStakes('');
    setRunInHelper('');
    setRunInHelps('');
    setMatchMinutes(null);
    setIsTitleMatch(false);
    setSelectedChampionship('');
    setUnifyWith('');
    setKickoff(false);
    setRefereeId('');
    setFilm(null);
    setMatchSlotId(null);
  };

  const resetPromoForm = () => {
    setPromoWrestler('');
    setPromoTarget('');
    setPromoTurn('');
    setGroup({ partners: [], against: [] });
    setSurprise(false);
    setSigningEnds('clean');
    setSegmentKind('promo');
    setPromoMode(false);
    setPromoSlotId(null);
  };

  const cancelEdit = () => {
    setEditingSegmentId(null);
    resetMatchForm();
    resetPromoForm();
  };

  const startEditSegment = (seg: Segment) => {
    if (!canEditSegment(seg)) return;
    setEditingSegmentId(seg.id);
    setMatchSlotId(null);
    setPromoSlotId(null);
    setError('');
    if (seg.segment_type === 'match') {
      setPromoMode(false);
      setMatchType(seg.match_type || 'singles');
      setSelectedWrestlers(seg.participants.map(p => p.wrestler_id));
      setParticipantSearch('');
      setPlannedWinner(seg.planned_winner_id || '');
      setPlannedFinish(seg.planned_finish || 'pinfall');
      setStipulation(seg.stipulation || '');
      setStakes('');
      setIsTitleMatch(Boolean(seg.is_title_match));
      setSelectedChampionship(seg.championship_id || '');
    } else if (seg.segment_type === 'promo') {
      setPromoMode(true);
      setSegmentKind('promo');
      setPromoWrestler(seg.promo_speaker?.wrestler_id || '');
      setPromoTarget(seg.promo_target?.wrestler_id || '');
      setPromoTurn(seg.promo_turn_wrestler_id && seg.promo_turn_alignment
        ? `${seg.promo_turn_wrestler_id}:${seg.promo_turn_alignment}` : '');
      setSurprise(false);
    } else {
      const kind: AngleKind = seg.angle_kind
        || (seg.segment_type === 'angle' ? 'attack' : seg.segment_type as AngleKind);
      setPromoMode(true);
      setSegmentKind(kind);
      setPromoWrestler(seg.promo_speaker?.wrestler_id || '');
      setPromoTarget(seg.promo_target?.wrestler_id || '');
      setPromoTurn('');
      setSurprise(Boolean(seg.surprise_type));
      setGroup({ partners: seg.partners ?? [], against: seg.against ?? [] });
      setSigningEnds(seg.ends ?? 'clean');
    }
  };

  const bookMatch = async () => {
    if (bookingInFlight.current || !hasRequiredParticipants || missingChampionship || removing.current || (matchSlotId && !matchSlot)) return;
    bookingInFlight.current = true;
    setBooking(true);
    setError('');
    try {
      const resolvedFinish = allowedFinishes.includes(plannedFinish) ? plannedFinish : allowedFinishes[0];
      if (editingMatch) {
        await api.updateShowSegment(showId, editingMatch.id, {
          participant_ids: selectedWrestlers,
          match_type: activeMatchType,
          planned_winner_id: plannedWinner || null,
          planned_finish: resolvedFinish,
          stipulation: stipulation || null,
          is_title_match: isTitleMatch,
          championship_id: isTitleMatch ? selectedChampionship : null,
        });
        setEditingSegmentId(null);
      } else {
        await api.bookMatch(showId, {
          participant_ids: selectedWrestlers,
          match_type: activeMatchType,
          planned_winner_id: plannedWinner || undefined,
          planned_finish: resolvedFinish,
          stipulation: stipulation || undefined,
          stakes: chosenStakes || undefined,
          interference: runInAllowed && runInHelper && selectedWrestlers.includes(runInHelps)
            ? { helper_id: runInHelper, helps_id: runInHelps } : undefined,
          planned_duration_minutes: matchMinutes ?? undefined,
          is_title_match: isTitleMatch,
          championship_id: isTitleMatch ? selectedChampionship : undefined,
          unify_championship_id: unifyWith && unifyOptions.some(c => c.id === unifyWith) ? unifyWith : undefined,
          kickoff: kickoff && show?.show_type === 'ppv' ? true : undefined,
          referee_id: refereeId && activeReferees.some(r => r.id === refereeId) ? refereeId : undefined,
          cinematic: film && ['singles', 'tag_team'].includes(activeMatchType) ? film : undefined,
          slot_id: matchSlotId ?? undefined,
        });
      }
      // Reset form and reload
      resetMatchForm();
      await loadData();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      bookingInFlight.current = false;
      setBooking(false);
    }
  };

  const removeSegment = async (segmentId: string) => {
    const seg = segments.find(s => s.id === segmentId);
    if (!seg || !canRemoveSegment(seg) || booking || removing.current) return;
    removing.current = true;
    setRemovingId(segmentId);
    setError('');
    try {
      await api.removeShowSegment(showId, segmentId);
      if (segmentId === editingSegmentId) cancelEdit();
      setSegments(current => current.filter(segment => segment.id !== segmentId));
      await refreshCard();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      removing.current = false;
      setRemovingId(null);
    }
  };

  // Only the promoter who owns the show sets its running order, and only before it runs.
  const canReorder = canDraft && segments.length > 1 && !segments.some(seg => seg.is_completed);
  const moveSegment = async (index: number, step: -1 | 1) => {
    const target = index + step;
    if (!canReorder || moving || booking || removingId !== null || target < 0 || target >= segments.length) return;
    const before = segments;
    const next = [...segments];
    [next[index], next[target]] = [next[target], next[index]];
    setSegments(next);
    setMoving(true);
    setError('');
    try {
      const card = await api.reorderCard(showId, next.map(seg => seg.id));
      setSegments(card.segments);
    } catch (err) {
      setSegments(before);
      setError(getErrorMessage(err));
    } finally {
      setMoving(false);
    }
  };
  const startMinutes = segmentStartMinutes(segments);
  const runningTime = segments.reduce((total, seg) => total + segmentMinutes(seg), 0);

  const bookedIds = new Set(
    segments
      .filter(seg => seg.id !== editingSegmentId)
      .flatMap(seg => seg.participants.map(p => p.wrestler_id)),
  );

  const availableRoster = roster.filter(w => !bookedIds.has(w.id));
  const normalizedParticipantSearch = participantSearch.trim().toLowerCase();
  const selectedWrestlerIds = new Set(selectedWrestlers);
  const matchingAvailableRoster = normalizedParticipantSearch
    ? availableRoster.filter(w => w.name.toLowerCase().includes(normalizedParticipantSearch))
    : availableRoster;
  const visibleRoster = normalizedParticipantSearch
    ? availableRoster.filter(w => selectedWrestlerIds.has(w.id) || w.name.toLowerCase().includes(normalizedParticipantSearch))
    : availableRoster;
  const firstSelected = availableRoster.find(w => w.id === selectedWrestlers[0]);
  const secondSelected = availableRoster.find(w => w.id === selectedWrestlers[1]);
  const selectedMatchup = formatMatchup(selectedWrestlers.map((id, index) => ({
    wrestler_id: id,
    name: roster.find(w => w.id === id)?.name || '???',
    role: 'competitor',
    team: activeMatchType === 'tag_team' || activeMatchType === 'mixed_tag' ? Math.floor(index / 2)
      : activeMatchType === 'war_games' ? (index < selectedWrestlers.length / 2 ? 0 : 1) : null,
  })));

  if (loading) {
    return (
      <PageShell mainClassName="p-6">
        <Skeleton lines={6} className="mx-auto max-w-3xl" label="Loading the card" />
      </PageShell>
    );
  }

  if (!show) {
    return (
      <PageShell mainClassName="p-6">
        <div className="max-w-6xl mx-auto">
          <p role="alert" className="bg-red-900/30 border border-red-800 rounded p-3 text-red-400 text-sm">
            {error}
          </p>
          <Link to="/promoter/shows" className="mt-4 inline-flex min-h-11 items-center text-sm text-gray-400 hover:text-gray-200">
            Back to your shows
          </Link>
        </div>
      </PageShell>
    );
  }

  const isClosed = show.is_completed || show.is_canceled;
  const ownsShow = federationId !== null && federationId === show.federation_id;
  const slotsCount = segments.filter(segment => segment.slot).length;
  const partner = joint && federationId
    ? (joint.host.federation_id === federationId ? joint.guest : joint.host)
    : null;
  const myBooked = joint && federationId
    ? segments.filter(seg => !seg.slot && bookedBy(seg) === federationId).length
    : 0;

  const saveAsPreset = async () => {
    if (!ownsShow || saveInFlight.current) return;
    saveInFlight.current = true;
    setPresetStatus('saving');
    setError('');
    try {
      await api.saveShowPreset(showId);
      await queryClient.invalidateQueries({ queryKey: ['show-presets', federationId] });
      setPresetStatus('saved');
    } catch (err) {
      setPresetStatus(null);
      setError(getErrorMessage(err));
    } finally {
      saveInFlight.current = false;
    }
  };

  const chooseMatchSlot = (id: string | null) => {
    setEditingSegmentId(null);
    setMatchSlotId(id);
    setSelectedWrestlers([]);
    setPlannedWinner('');
  };

  const header = (
    <header className="bg-panel border-b border-gray-800 px-6 py-4">
      <div className="max-w-6xl mx-auto flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-amber-400">
            Card Builder: {show.name}
          </h1>
          <p className="text-sm text-gray-400">
            {show.game_date} | {show.venue} | {segments.length - slotsCount} segments booked
            {slotsCount > 0 && ` | ${slotsCount} empty ${slotsCount === 1 ? 'slot' : 'slots'}`}
            {brandName && ` | ${brandName} brand: its wrestlers and new signings only`}
          </p>
        </div>
        <div className="flex gap-3">
          {canDraft && !joint && <CopyLastCard showId={showId} onCopied={() => { void refreshCard(); }} />}
          {ownsShow && <button type="button" onClick={saveAsPreset} disabled={presetStatus === 'saving'}
            className="rounded border border-amber-700 px-4 py-2 text-sm text-amber-300 hover:border-amber-500 disabled:opacity-50">
            {presetStatus === 'saving' ? 'Saving…' : 'Save as Preset'}
          </button>}
          <Link
            to={`/show/${showId}`}
            className="px-4 py-2 bg-panel border border-gray-700 hover:border-gray-500 text-gray-300 rounded text-sm"
          >
            View Show
          </Link>
          <Link to="/promoter/shows" className="inline-flex min-h-11 items-center text-sm text-gray-400 hover:text-gray-200">
            Back to your shows
          </Link>
        </div>
      </div>
    </header>
  );

  return (
    <PageShell header={header}>

      {presetStatus === 'saved' && (
        <p role="status" className="max-w-6xl mx-auto px-6 mt-4 text-sm text-green-400">
          Preset saved. Use it under Book New Show in the promoter dashboard.
        </p>
      )}
      {joint && partner && (
        <section aria-label="Joint supershow" className="max-w-6xl mx-auto px-6 mt-4">
          <p className="rounded border border-amber-800 bg-amber-900/20 p-3 text-sm text-amber-200">
            Joint supershow with {partner.name}. Each promoter books {joint.segments_each} segments
            {!isClosed && `, and you've booked ${myBooked} of yours`}. {joint.guest.name} takes {joint.guest_share}% of the gate.
            {!isClosed && myBooked >= joint.segments_each && ' Your half is full.'}
          </p>
        </section>
      )}
      {isClosed && (
        <p className="max-w-6xl mx-auto px-6 mt-4 text-sm text-gray-400">
          This show is {show.is_canceled ? 'canceled' : 'complete'}. Its card can no longer be edited.
        </p>
      )}

      {error && (
        <div className="max-w-6xl mx-auto px-6 mt-4">
          <div role="alert" className="bg-red-900/30 border border-red-800 rounded p-3 text-red-400 text-sm">
            {error}
          </div>
        </div>
      )}

      <div className="max-w-6xl mx-auto px-6 mt-6 grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Current Card */}
        <div>
          <div className="mb-3 flex items-baseline justify-between gap-3">
            <h2 className="heading-display text-lg font-semibold text-white">Current Card</h2>
            {segments.length > 0 && (
              <span data-testid="card-running-time" className="text-sm text-gray-400">
                Running time {formatClock(runningTime)}
              </span>
            )}
          </div>
          {hype.length > 0 && (
            <section aria-label="Previously on" className="mb-3 space-y-2">
              {hype.map(pkg => (
                <blockquote key={pkg.storyline_id} className="border-l-2 border-amber-500 pl-3 text-sm text-gray-200">
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <Link to={`/feuds/${pkg.storyline_id}`} className="text-xs text-amber-300 hover:underline">
                      Previously on {pkg.name}
                    </Link>
                    {pkg.source && <ProvenanceBadge source={pkg.source} />}
                  </div>
                  {pkg.text}
                </blockquote>
              ))}
            </section>
          )}
          <div className="space-y-2">
            {segments.length === 0 ? (
              <>
                <div className="bg-panel rounded border border-gray-800 p-6 text-center text-gray-500">
                  No matches booked yet.{!isClosed && ' Use the form to add matches.'}
                </div>
                {canDraft && (
                  <DraftCardPanel
                    showId={showId}
                    roster={roster}
                    onBooked={card => {
                      setShow(card.show);
                      setSegments(card.segments);
                      setJoint(card.joint ?? null);
                    }}
                  />
                )}
              </>
            ) : (
              segments.map((seg, idx) => {
                const segmentName = seg.slot ? formatSlot(seg.segment_type, seg.slot, seg.planned_duration_minutes) : seg.segment_type === 'promo'
                  ? formatPromo(seg)
                  : formatMatchup(seg.participants) || seg.description || (seg.match_id ? 'Match' : seg.segment_type);
                const promoTurnText = formatPromoTurn(seg);
                const surpriseText = formatSurprise(seg);
                const leakNote = surpriseLeakNote(seg);
                return (
                  <div
                    key={seg.id}
                    className="bg-panel rounded border border-gray-800 px-4 py-3 flex items-center justify-between"
                  >
                    <div className="flex items-center gap-3">
                      <span className="text-gray-500 text-xs font-mono w-6">#{idx + 1}</span>
                      <span className="text-gray-500 text-xs font-mono w-10" title="Starts at">
                        {formatClock(startMinutes[idx])}
                      </span>
                      <span className={`px-2 py-0.5 rounded text-xs ${
                        seg.segment_type === 'match' ? 'bg-amber-900/50 text-amber-300' :
                        'bg-purple-900/50 text-purple-300'
                      }`}>
                        {seg.segment_type}
                      </span>
                      <span className="text-gray-300 text-sm">
                        {segmentName}
                        {promoTurnText && <span className="block text-purple-300">{promoTurnText}</span>}
                        {surpriseText && <span className="block text-amber-300" data-testid="surprise-label">{surpriseText}</span>}
                        {leakNote && <span className="block text-red-300 text-xs" data-testid="surprise-leak">{leakNote}</span>}
                      </span>
                      {partner && bookedBy(seg) === partner.federation_id && (
                        <span className="text-xs text-gray-500">{partner.name}'s half</span>
                      )}
                    </div>
                    {!isClosed && ownsShow && seg.slot && ['match', 'promo'].includes(seg.segment_type) && (
                      <button type="button" disabled={booking || removingId !== null} className="shrink-0 text-sm text-amber-300 disabled:opacity-50"
                        onClick={() => {
                          if (seg.segment_type === 'match') chooseMatchSlot(seg.id);
                          else {
                            setPromoSlotId(seg.id);
                            setPromoMode(true);
                          }
                        }}>
                        Fill Slot
                      </button>
                    )}
                    {canReorder && (
                      <span className="ml-3 flex shrink-0 gap-1">
                        <button
                          type="button"
                          aria-label={`Move ${segmentName} up`}
                          onClick={() => void moveSegment(idx, -1)}
                          disabled={idx === 0 || moving || booking || removingId !== null}
                          className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-300 hover:bg-gray-800 disabled:opacity-30"
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          aria-label={`Move ${segmentName} down`}
                          onClick={() => void moveSegment(idx, 1)}
                          disabled={idx === segments.length - 1 || moving || booking || removingId !== null}
                          className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-300 hover:bg-gray-800 disabled:opacity-30"
                        >
                          ↓
                        </button>
                      </span>
                    )}
                    {canEditSegment(seg) && (
                      <button
                        type="button"
                        aria-label={`Edit ${segmentName}`}
                        onClick={() => startEditSegment(seg)}
                        disabled={booking || removingId !== null}
                        className={`ml-3 shrink-0 rounded border px-2 py-1 text-xs disabled:opacity-50 ${
                          editingSegmentId === seg.id
                            ? 'border-amber-500 bg-amber-900/40 text-amber-200'
                            : 'border-gray-700 text-amber-300 hover:bg-gray-800'
                        }`}
                      >
                        Edit
                      </button>
                    )}
                    {canRemoveSegment(seg) ? (
                      <button
                        type="button"
                        aria-label={`Remove ${segmentName}`}
                        onClick={() => void removeSegment(seg.id)}
                        disabled={booking || removingId !== null}
                        className="ml-3 shrink-0 rounded border border-red-900 px-2 py-1 text-xs text-red-300 hover:bg-red-900/30 disabled:opacity-50"
                      >
                        {removingId === seg.id ? 'Removing…' : 'Remove'}
                      </button>
                    ) : seg.is_completed && (
                      <span className="text-green-400 text-xs">Done</span>
                    )}
                  </div>
                );
              })
            )}
          </div>
          {canDraft && segments.some(seg => seg.match_id && !seg.is_completed) && (
            <ForecastPanel showId={showId} cardKey={segments.map(seg => `${seg.id}:${seg.position}`).join('|')}
              onApplyOrder={canReorder ? async order => {
                const card = await api.reorderCard(showId, order);
                setSegments(card.segments);
              } : undefined} />
          )}
          {canDraft && <CelebrityPanel showId={showId} roster={roster} />}
          {canDraft && <CommissionPanel showId={showId} cardKey={segments.map(seg => seg.id).join('|')} />}
          {canDraft && <BenefitPanel showId={showId} />}
          {canDraft && federationId && <RoadAgentsPanel federationId={federationId} showId={showId} cardKey={segments.map(seg => seg.id).join('|')} />}
        </div>

        {/* Match Booking Form */}
        {!isClosed && <div>
          <h2 className="text-lg font-semibold text-white mb-3">
            {editingMatch
              ? `Edit Match #${editingMatch.position}`
              : matchSlotId ? `Fill Match Slot${matchSlot ? ` #${matchSlot.position}` : ''}` : 'Book a Match'}
          </h2>
          <div className="bg-panel rounded-lg border border-gray-800 p-4 space-y-4">
            {editingMatch && <button type="button" onClick={cancelEdit}
              className="text-sm text-gray-400 hover:text-white">Cancel editing match</button>}
            {matchSlotId && <button type="button" onClick={() => chooseMatchSlot(null)}
              className="text-sm text-gray-400 hover:text-white">Cancel filling match slot</button>}
            {/* Match Type */}
            <div>
              <label htmlFor="segment-match-type" className="block text-sm text-gray-400 mb-1">Match Type</label>
              <select id="segment-match-type"
                value={activeMatchType}
                disabled={Boolean(matchSlot?.slot?.match_type)}
                onChange={e => {
                  setMatchType(e.target.value as MatchFormat);
                  setSelectedWrestlers([]);
                  setPlannedWinner('');
                }}
                className="w-full bg-surface border border-gray-700 rounded p-2 text-white text-sm"
              >
                {!standardFormat && <option value={activeMatchType}>{label}</option>}
                {Object.entries(MATCH_FORMATS).map(([value, format]) => (
                  <option key={value} value={value}>{format.label}</option>
                ))}
              </select>
            </div>

            {/* Wrestler Selection */}
            <div role="group" aria-labelledby="participants-label" aria-describedby="participants-hint">
              <div id="participants-label" className="text-sm text-gray-400 mb-1">
                Participants ({selectedWrestlers.length} selected)
                {selectedMatchup && <span className="text-amber-400 ml-2">{selectedMatchup}</span>}
              </div>
              <p id="participants-hint" className="text-sm text-gray-400 mb-2">
                {maxCount > count
                  ? `Select ${count} or ${maxCount} wrestlers for a ${label.toLowerCase()} match.`
                  : `Select ${variableCount ? 'at least' : 'exactly'} ${count} wrestlers for a ${label.toLowerCase()} match.`}
                {standardFormat?.hint && <> {standardFormat.hint}</>}
              </p>
              <div className="mb-2">
                <label htmlFor="participant-search" className="block text-xs text-gray-400 mb-1">
                  Search participants
                </label>
                <div className="flex gap-2">
                  <input
                    id="participant-search"
                    type="search"
                    value={participantSearch}
                    onChange={e => setParticipantSearch(e.target.value)}
                    placeholder="Filter by wrestler name..."
                    className="w-full bg-surface border border-gray-700 rounded px-2.5 py-1.5 text-white text-sm placeholder:text-gray-500 [&::-webkit-search-cancel-button]:hidden"
                  />
                  {participantSearch && (
                    <button
                      type="button"
                      onClick={() => setParticipantSearch('')}
                      className="shrink-0 rounded border border-gray-700 bg-surface px-2.5 py-1.5 text-xs text-gray-300 hover:border-gray-500 hover:text-white"
                    >
                      Clear
                    </button>
                  )}
                </div>
              </div>
              <div className="max-h-48 overflow-y-auto bg-surface border border-gray-700 rounded">
                {visibleRoster.map(w => {
                  const isSelected = selectedWrestlerIds.has(w.id);
                  return (
                    <button
                      key={w.id}
                      onClick={() => toggleWrestler(w.id)}
                      aria-pressed={isSelected}
                      disabled={!variableCount && selectedWrestlers.length >= maxCount && !isSelected}
                      className={`w-full text-left px-3 py-2 text-sm border-b border-gray-800 transition-colors ${
                        isSelected
                          ? 'bg-amber-900/30 text-amber-300'
                          : 'text-gray-300 enabled:hover:bg-panel disabled:opacity-50'
                      }`}
                    >
                      <span className="font-medium">{w.name}</span>
                      <span className="text-gray-500 ml-2">Pop: {w.popularity}</span>
                      <FormStrip entry={form[w.id]} />
                      <span className={`ml-2 text-xs px-1 rounded ${
                        w.alignment === 'face' ? 'bg-blue-900/50 text-blue-300' :
                        w.alignment === 'heel' ? 'bg-red-900/50 text-red-300' :
                        'bg-gray-800 text-gray-300'
                      }`}>{w.alignment}</span>
                    </button>
                  );
                })}
                {normalizedParticipantSearch && matchingAvailableRoster.length === 0 && (
                  <p role="status" className="px-3 py-2 text-sm text-gray-400">
                    No available wrestlers match "{participantSearch.trim()}".
                  </p>
                )}
              </div>
            </div>

            {activeMatchType === 'singles' && firstSelected && secondSelected && (
              <MatchupHistory worldId={show.world_id} first={firstSelected} second={secondSelected} />
            )}
            {selectedWrestlers.length >= 2 && (
              <LengthSweetSpot worldId={show.world_id} wrestlerIds={selectedWrestlers} minutes={matchMinutes}
                onUse={setMatchMinutes} />
            )}

            {/* Planned Winner */}
            {selectedWrestlers.length >= 2 && (
              <div>
                <label htmlFor="segment-planned-winner" className="block text-sm text-gray-400 mb-1">Planned Winner</label>
                <select id="segment-planned-winner"
                  value={plannedWinner}
                  onChange={e => setPlannedWinner(e.target.value)}
                  className="w-full bg-surface border border-gray-700 rounded p-2 text-white text-sm"
                >
                  <option value="">Let it play out</option>
                  {selectedWrestlers.map(id => {
                    const w = roster.find(r => r.id === id);
                    return <option key={id} value={id}>{w?.name || id}</option>;
                  })}
                </select>
              </div>
            )}

            {/* Finish Type */}
            <div>
              <label htmlFor="segment-planned-finish" className="block text-sm text-gray-400 mb-1">Planned Finish</label>
              {isTitleMatch && ['count_out', 'disqualification'].includes(plannedFinish) && (
                <p className="mb-1 text-xs text-amber-300">The champion keeps the belt on a count-out or disqualification, even if they lose.</p>
              )}
              <select id="segment-planned-finish"
                value={allowedFinishes.includes(plannedFinish) ? plannedFinish : allowedFinishes[0]}
                onChange={e => setPlannedFinish(e.target.value)}
                className="w-full bg-surface border border-gray-700 rounded p-2 text-white text-sm"
              >
                {allowedFinishes.map(f => <option key={f} value={f}>{FINISH_LABELS[f] ?? f}</option>)}
              </select>
            </div>

            {/* Stipulation */}
            <div>
              <label htmlFor="segment-stipulation" className="block text-sm text-gray-400 mb-1">Stipulation (optional)</label>
              <input id="segment-stipulation"
                type="text"
                value={stipulation}
                onChange={e => setStipulation(e.target.value)}
                placeholder="No DQ, Steel Cage, etc."
                className="w-full bg-surface border border-gray-700 rounded p-2 text-white text-sm"
              />
              {activeMatchType === 'ladder' && (
                <label className="mt-2 flex items-center gap-2 text-sm text-gray-400 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={stipulation.trim().toLowerCase() === 'briefcase'}
                    onChange={e => setStipulation(e.target.checked ? 'Briefcase' : '')}
                    className="rounded bg-surface border-gray-700"
                  />
                  Briefcase on the line (the winner gets a title shot to cash in within a year)
                </label>
              )}
            </div>

            {/* Stakes */}
            {stakesOpen.length > 0 && !editingMatch && (
              <div>
                <label htmlFor="segment-stakes" className="block text-sm text-gray-400 mb-1">Stakes (optional)</label>
                <select id="segment-stakes" value={chosenStakes}
                  onChange={e => setStakes(e.target.value as MatchStakes | '')}
                  className="w-full bg-surface border border-gray-700 rounded p-2 text-white text-sm">
                  <option value="">Nothing on the line</option>
                  {stakesOpen.map(k => (
                    <option key={k} value={k}>{STAKES_LABELS[k]}</option>
                  ))}
                </select>
              </div>
            )}

            {/* Booked interference */}
            {runInAllowed && (
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label htmlFor="segment-run-in" className="block text-sm text-gray-400 mb-1">Run-in (optional)</label>
                  <select id="segment-run-in" value={runInHelper} onChange={e => setRunInHelper(e.target.value)}
                    className="w-full bg-surface border border-gray-700 rounded p-2 text-white text-sm">
                    <option value="">No run-in</option>
                    {roster.filter(w => !selectedWrestlers.includes(w.id)).map(w => (
                      <option key={w.id} value={w.id}>{w.name}</option>
                    ))}
                  </select>
                </div>
                {runInHelper && (
                  <div>
                    <label htmlFor="segment-run-in-helps" className="block text-sm text-gray-400 mb-1">To help</label>
                    <select id="segment-run-in-helps" value={runInHelps} onChange={e => setRunInHelps(e.target.value)}
                      className="w-full bg-surface border border-gray-700 rounded p-2 text-white text-sm">
                      <option value="">Pick a side</option>
                      {selectedWrestlers.map(id => (
                        <option key={id} value={id}>{roster.find(w => w.id === id)?.name ?? id}</option>
                      ))}
                    </select>
                  </div>
                )}
                {runInHelper && (
                  <p className="col-span-2 text-xs text-gray-500">
                    The referee catches a run-in about one time in four.{' '}
                    {['triple_threat', 'fatal_four_way'].includes(activeMatchType) ? 'With no sides to disqualify, they are only thrown out.'
                      : 'A catch can disqualify the side it helps.'}
                  </p>
                )}
              </div>
            )}

            {/* Title Match */}
            <div className="flex items-center gap-3">
              <label className="flex items-center gap-2 text-sm text-gray-400 cursor-pointer">
                <input
                  type="checkbox"
                  checked={isTitleMatch}
                  onChange={e => setIsTitleMatch(e.target.checked)}
                  className="rounded bg-surface border-gray-700"
                />
                Title Match
              </label>
              {isTitleMatch && championships.length > 0 && (
                <select
                  aria-label="Championship"
                  aria-invalid={missingChampionship}
                  aria-describedby={missingChampionship ? 'championship-error' : undefined}
                  value={selectedChampionship}
                  onChange={e => setSelectedChampionship(e.target.value)}
                  className="bg-surface border border-gray-700 rounded p-1 text-white text-sm flex-1"
                >
                  <option value="">Select championship</option>
                  {championships.map(c => (
                    <option key={c.id} value={c.id}>{c.name}{c.weight_limit ? ` (${c.weight_limit})` : ''}</option>
                  ))}
                </select>
              )}
            </div>
            {planChallenger?.name && (
              <p className="text-sm text-amber-300">Plan says next challenger: {planChallenger.name}</p>
            )}
            {show?.show_type === 'ppv' && (
              <label className="flex items-center gap-2 text-sm text-gray-400 cursor-pointer">
                <input type="checkbox" checked={kickoff} onChange={e => setKickoff(e.target.checked)}
                  className="rounded bg-surface border-gray-700" />
                Kickoff pre-show (free, before the paid card)
              </label>
            )}
            {showId && ['singles', 'tag_team'].includes(activeMatchType) && selectedWrestlers.length === (activeMatchType === 'singles' ? 2 : 4) && (
              <CinematicPicker showId={showId} wrestlerIds={selectedWrestlers} value={film} onChange={setFilm} />
            )}
            {activeReferees.length > 0 && (
              <label className="flex items-center gap-2 text-sm text-gray-400">
                <span>Referee</span>
                <select aria-label="Referee" value={refereeId} onChange={e => setRefereeId(e.target.value)}
                  className="bg-surface border border-gray-700 rounded p-1 text-white text-sm flex-1">
                  <option value="">Whoever is on the rota</option>
                  {activeReferees.map(r => <option key={r.id} value={r.id}>{r.name} ({r.label})</option>)}
                </select>
              </label>
            )}
            {unifyOptions.length > 0 && (
              <label className="flex items-center gap-2 text-sm text-gray-400">
                <span>Unify with</span>
                <select aria-label="Unify with" value={unifyWith} onChange={e => setUnifyWith(e.target.value)}
                  className="bg-surface border border-gray-700 rounded p-1 text-white text-sm flex-1">
                  <option value="">No, just this title</option>
                  {unifyOptions.map(c => <option key={c.id} value={c.id}>{c.name} (retires into this title)</option>)}
                </select>
              </label>
            )}
            {missingChampionship && (
              <p id="championship-error" role="alert" className="text-sm text-red-400">
                {championships.length > 0
                  ? 'Select a championship to book a title match.'
                  : 'No active championships are available for a title match.'}
              </p>
            )}

            {/* Book Button */}
            <button
              onClick={bookMatch}
              disabled={!hasRequiredParticipants || booking || removingId !== null || missingChampionship || Boolean(matchSlotId && !matchSlot)}
              className="w-full py-3 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 disabled:text-gray-500 text-white rounded font-medium text-sm transition-colors"
            >
              {booking ? (editingMatch ? 'Saving...' : 'Booking...')
                : editingMatch ? `Save Match Changes (${selectedWrestlers.length} wrestlers)`
                : `Book Match (${selectedWrestlers.length} wrestlers)`}
            </button>

            {/* Promo Segment Section */}
            <div className="mt-6 pt-4 border-t border-gray-800">
              <button
                onClick={() => {
                  if (editingPromoOrAngle) {
                    cancelEdit();
                    return;
                  }
                  setPromoSlotId(null);
                  setPromoMode(!promoMode);
                }}
                className="text-sm text-purple-400 hover:text-purple-300"
              >
                {editingPromoOrAngle ? 'Cancel Edit' : promoMode ? 'Cancel Promo' : '+ Add Promo Segment'}
              </button>
              {promoMode && (
                <div className="mt-3 space-y-3">
                  {editingPromo && <p className="text-sm text-purple-300">
                    Edit Promo #{editingPromo.position}
                  </p>}
                  {editingAngle && <p className="text-sm text-purple-300">
                    Edit Angle #{editingAngle.position}
                  </p>}
                  {promoSlotId && <p className="text-sm text-purple-300">
                    {promoSlot ? `Fill Promo Slot #${promoSlot.position}` : 'This promo slot is no longer open.'}
                  </p>}
                  {!promoSlotId && !editingPromo && <div>
                    <label htmlFor="segment-kind" className="text-xs text-gray-400 block mb-1">Segment</label>
                    <select id="segment-kind"
                      className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                      value={segmentKind}
                      onChange={e => {
                        setSegmentKind(e.target.value as 'promo' | AngleKind);
                        setPromoTurn('');
                      }}
                    >
                      {!editingAngle && <option value="promo">Promo in the ring</option>}
                      <option value="interview">Backstage interview</option>
                      <option value="backstage">Backstage confrontation</option>
                      <option value="attack">Attack</option>
                      <option value="celebration">Celebration</option>
                      <option value="betrayal">Betrayal (splits a stable)</option>
                      <option value="signing">Contract signing (books a PPV match)</option>
                    </select>
                  </div>}
                  <div>
                    <label htmlFor="segment-speaker" className="text-xs text-gray-400 block mb-1">{isAngle && segmentKind === 'attack' ? 'Attacker' : isAngle && segmentKind === 'betrayal' ? 'Turns on the group' : 'Speaker'}</label>
                    <select id="segment-speaker"
                      className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                      value={promoWrestler}
                      onChange={e => {
                        const speaker = e.target.value;
                        updatePromoCast(speaker, speaker === promoTarget ? '' : promoTarget);
                      }}
                    >
                      <option value="">Select wrestler...</option>
                      {roster.map(w => (
                        <option key={w.id} value={w.id}>{w.name}</option>
                      ))}
                      {isAngle && surprise && legends && legends.length > 0 && (
                        <optgroup label="Retired legends (one night, for a fee)">
                          {legends.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}
                        </optgroup>
                      )}
                    </select>
                  </div>
                  {isAngle && (
                    <label className="flex items-start gap-2 text-sm text-gray-300">
                      <input
                        type="checkbox"
                        className="mt-1"
                        checked={surprise}
                        onChange={e => setSurprise(e.target.checked)}
                        data-testid="surprise-toggle"
                      />
                      <span>
                        Keep it a surprise
                        <span className="block text-xs text-gray-500">
                          A debut, a return after 30+ days off TV, or a retired legend. Only you see the name until the
                          show. If the press finds out first, the pop is half.
                        </span>
                      </span>
                    </label>
                  )}
                  <div>
                    <label htmlFor="segment-target" className="text-xs text-gray-400 block mb-1">{segmentKind === 'betrayal' ? 'Stablemate they turn on' : isAngle && segmentKind === 'celebration' ? 'Who crashes it (optional)' : needsTarget ? 'Target' : 'Target (optional)'}</label>
                    <select id="segment-target"
                      className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                      value={promoTarget}
                      onChange={e => updatePromoCast(promoWrestler, e.target.value)}
                    >
                      <option value="">{needsTarget ? 'Select wrestler...' : 'No target'}</option>
                      {roster.filter(w => w.id !== promoWrestler).map(w => (
                        <option key={w.id} value={w.id}>{w.name}</option>
                      ))}
                    </select>
                  </div>
                  {canGroup && promoWrestler && (
                    <AngleGroup roster={roster} lead={promoWrestler} target={promoTarget} value={cast}
                      full={castSize >= 6} onChange={setGroup} />
                  )}
                  {!isAngle && <div>
                    <label htmlFor="promo-turn" className="text-xs text-gray-400 block mb-1">Booked promo turn (NPCs only)</label>
                    <select
                      id="promo-turn"
                      className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm disabled:opacity-50"
                      value={selectedTurn?.value ?? ''}
                      onChange={e => setPromoTurn(e.target.value)}
                      disabled={promoTurnOptions.length === 0 || booking}
                    >
                      <option value="">No turn</option>
                      {promoTurnOptions.map(option => (
                        <option key={option.value} value={option.value}>{option.label}</option>
                      ))}
                    </select>
                  </div>}
                  {isAngle && segmentKind === 'signing' && <div>
                    <label htmlFor="signing-ends" className="text-xs text-gray-400 block mb-1">How it ends</label>
                    <select id="signing-ends" value={signingEnds} disabled={booking}
                      onChange={e => setSigningEnds(e.target.value === 'brawl' ? 'brawl' : 'clean')}
                      className="w-full bg-surface border border-gray-700 rounded p-2 text-white text-sm">
                      <option value="clean">Both sign</option>
                      <option value="brawl">The table goes over</option>
                    </select>
                  </div>}
                  <button
                    onClick={async () => {
                      if (bookingInFlight.current || !promoWrestler || removing.current || (promoSlotId && !promoSlot)) return;
                      bookingInFlight.current = true;
                      try {
                        setBooking(true);
                        setError('');
                        if (editingPromo) {
                          await api.updateShowSegment(showId, editingPromo.id, {
                            wrestler_id: promoWrestler,
                            target_wrestler_id: promoTarget || null,
                            turn_wrestler_id: selectedTurn?.wrestlerId ?? null,
                            turn_alignment: selectedTurn?.alignment ?? null,
                          });
                          setEditingSegmentId(null);
                        } else if (editingAngle) {
                          await api.updateShowSegment(showId, editingAngle.id, {
                            angle_kind: segmentKind as AngleKind,
                            ...(canGroup ? cast : { partners: [], against: [] }),
                            ...(segmentKind === 'signing' ? { ends: signingEnds } : {}),
                            wrestler_id: promoWrestler,
                            target_wrestler_id: promoTarget || null,
                            surprise,
                          });
                          setEditingSegmentId(null);
                        } else if (isAngle) {
                          if (segmentKind === 'signing') {
                            await api.bookAngle(showId, 'signing', promoWrestler, promoTarget || undefined, surprise, signingEnds);
                          } else if (canGroup && cast.partners.length + cast.against.length > 0) {
                            await api.bookAngle(showId, segmentKind as AngleKind, promoWrestler, promoTarget || undefined, false, undefined, cast);
                          } else {
                            await api.bookAngle(showId, segmentKind as AngleKind, promoWrestler, promoTarget || undefined, surprise);
                          }
                        } else if (selectedTurn) {
                          await api.bookPromo(
                            showId, promoWrestler, promoTarget || undefined, undefined, promoSlotId || undefined, selectedTurn,
                          );
                        } else if (promoSlotId) {
                          await api.bookPromo(showId, promoWrestler, promoTarget || undefined, undefined, promoSlotId);
                        } else {
                          await api.bookPromo(showId, promoWrestler, promoTarget || undefined);
                        }
                        resetPromoForm();
                        await loadData();
                      } catch (err) {
                        setError(getErrorMessage(err));
                      } finally {
                        bookingInFlight.current = false;
                        setBooking(false);
                      }
                    }}
                    disabled={!promoWrestler || (needsTarget && !promoTarget) || booking || removingId !== null
                      || Boolean(promoSlotId && !promoSlot)}
                    className="w-full py-2 bg-purple-600 hover:bg-purple-500 disabled:bg-gray-700 disabled:text-gray-500 text-white rounded text-sm"
                  >
                    {editingPromoOrAngle ? 'Save Changes' : isAngle ? 'Book Segment' : 'Book Promo'}
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>}
      </div>
    </PageShell>
  );
}
