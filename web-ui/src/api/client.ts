import type { MatchOrder } from '../utils/matchOrder';
import type { MatchStory } from '../utils/matchStory';
/**
 * API client for LLMFed game backend.
 */

export interface User {
  id: string;
  username: string;
  email: string;
  display_name?: string;
  role: string;
}

export interface World {
  id: string;
  name: string;
  description?: string | null;
  is_multiplayer: boolean;
  max_players: number;
  current_game_date: string;
  current_tick: number;
  is_active: boolean;
  world_config?: { seed?: number | null; [key: string]: unknown };
}

export type LifeEventResponse = 'time_off' | 'help' | 'money' | 'privacy';

export interface LifeEvents {
  federation_id: string;
  game_date: string;
  waiting: {
    id: string; wrestler_id: string; name: string; event_type: string; summary: string; game_date: string;
    answer_by: string; in_confidence: boolean; good_news: boolean; responses: LifeEventResponse[];
    help_cost: number; money_cost: number;
  }[];
  recent: { id: string; name: string; outcome: string; on: string }[];
}

export interface Crown {
  gender: 'male' | 'female';
  name: string;
  tournament_id: string | null;
  entrants: string[];
}

export interface Crowns {
  open: boolean;
  crowns: Crown[];
}

export type TalentOfferKind = 'expiring' | 'buyout';

export interface TalentOfferTerms {
  wrestler_id: string;
  kind: TalentOfferKind;
  salary_offered: number;
}

export interface TalentOffer {
  id: string;
  wrestler_name: string;
  kind: TalentOfferKind;
  salary_offered: number;
  buyout_fee: number | null;
  status: 'pending' | 'accepted' | 'rejected' | 'expired';
  expires_date: string;
  outcome: string | null;
}

export interface TalentMarket {
  targets: {
    wrestler_id: string;
    wrestler_name: string;
    federation_name: string;
    contract_end_date: string | null;
    salary_weekly: number | null;
    can_make_expiring_offer: boolean;
    buyout_fee: number | null;
    /** What signing them costs on top, when you've agreed not to poach from their promotion. */
    pact_price?: number | null;
  }[];
  offers: TalentOffer[];
}

export type IntentStatus = 'pending' | 'granted' | 'denied' | 'expired' | 'fulfilled';
export type IntentDecision = 'grant' | 'deny' | 'defer';

export interface WrestlerIntent {
  id: string;
  world_id: string;
  federation_id: string | null;
  wrestler_id: string;
  wrestler_name: string | null;
  intent_type: string;
  target_wrestler_id: string | null;
  target_wrestler_name: string | null;
  championship_id: string | null;
  payload: Record<string, unknown>;
  source: 'agent' | 'player';
  status: IntentStatus;
  created_date: string | null;
  resolved_date: string | null;
  resolution_note: string | null;
}

export interface ManagerPromoResult {
  content: string;
  manager_name: string;
  client_name: string;
  target_name: string | null;
  promo_type: string;
  quality_rating: number;
  heat_generated: number;
  archetype: string;
}

export interface StableUpdateData {
  name?: string;
  short_name?: string;
  alignment?: 'face' | 'heel' | 'tweener';
  catchphrase?: string;
  group_finisher_name?: string;
}

export interface FederationIntents {
  federation_id: string;
  pending_count: number;
  intents: WrestlerIntent[];
}

// Booker's assistant
// --- Briefcases ---

export type InterviewCall = 'none' | 'call_out' | 'title_shot' | 'turn_face' | 'turn_heel';

export interface PostMatchInterview {
  id: string;
  show_id: string;
  match_id: string;
  wrestler_id: string;
  wrestler_name: string | null;
  call: InterviewCall;
  target_wrestler_id: string | null;
  target_name: string | null;
  championship_name: string | null;
  content: string;
  content_score: number | null;
  quality: number | null;
  verdict_reason: string | null;
  written_by: 'player' | 'ai' | 'template';
  outcome: string | null;
  game_date: string;
}

export interface InterviewSpeaker {
  id: string;
  name: string;
  alignment: string | null;
  result: string;
}

export interface InterviewMatch {
  match_id: string;
  segment_id: string;
  label: string;
  match_type: string;
  winner_id: string | null;
  speakers: InterviewSpeaker[];
  interview: PostMatchInterview | null;
  can_interview: boolean;
}

export interface InterviewView {
  show_id: string;
  matches: InterviewMatch[];
  call_targets: Record<string, { id: string; name: string }[]>;
  window_days: number;
}

export interface InterviewRequest {
  match_id: string;
  wrestler_id: string;
  call: InterviewCall;
  target_wrestler_id?: string | null;
}

export interface WorkshopRules {
  stats: string[];
  stat_min: number;
  stat_max: number;
  stat_budget: number;
  creates_per_week: number;
  creates_left: number;
  genders: string[];
  alignments: string[];
  weight_classes: string[];
  finisher_types: string[];
  title_divisions: string[];
  title_weight_classes: string[];
  title_limits?: Record<string, string>;
  max_titles: number;
  titles: number;
  imports_allowed: boolean;
  text_limits: Record<string, number>;
}

export interface WorkshopWrestler {
  id: string;
  name: string;
  gender: string;
  alignment: string;
  weight_class: string;
  age: number;
  hometown: string | null;
  gimmick: string | null;
  catchphrase: string | null;
  entrance_music: string | null;
  finisher_name: string | null;
  finisher_type: string | null;
  is_player: boolean;
  created_here: boolean;
  stats: Record<string, number | null>;
}

export interface WorkshopTitle {
  id: string;
  name: string;
  division: string | null;
  weight_class: string | null;
  is_tag_team: boolean;
  prestige: number;
  current_holder_id?: string | null;
  current_holder2_id?: string | null;
  current_holder_team_id?: string | null;
  holder_name: string | null;
  holder2_name?: string | null;
  holder_team_name?: string | null;
}

export interface AwardTitleRequest {
  wrestler_id?: string | null;
  wrestler2_id?: string | null;
  tag_team_id?: string | null;
}

export interface TagTeam {
  id: string;
  world_id: string;
  name: string;
  wrestler1_id: string;
  wrestler1_name: string | null;
  wrestler2_id: string;
  wrestler2_name: string | null;
  team_chemistry: number;
  team_finisher_name: string | null;
  wins: number;
  losses: number;
  formed_date: string | null;
  dissolved_date: string | null;
  is_active: boolean;
}

export interface CreateTagTeamRequest {
  name: string;
  wrestler1_id: string;
  wrestler2_id: string;
  team_finisher_name?: string | null;
}

export interface UpdateTagTeamRequest {
  name?: string;
  team_finisher_name?: string | null;
}

export interface WorkshopView {
  rules: WorkshopRules;
  wrestlers: WorkshopWrestler[];
  titles: WorkshopTitle[];
}

export interface NewWrestlerRequest {
  name: string;
  gender: string;
  alignment: string;
  weight_class: string;
  age: number;
  hometown?: string | null;
  gimmick?: string | null;
  catchphrase?: string | null;
  entrance_music?: string | null;
  finisher_name?: string | null;
  finisher_type: string;
  stats: Record<string, number>;
}

export type WrestlerEditRequest = Partial<Pick<WorkshopWrestler,
  'name' | 'hometown' | 'gimmick' | 'catchphrase' | 'entrance_music' | 'finisher_name' | 'finisher_type'>>;

export interface TitleRequest {
  name?: string;
  division?: string;
  weight_class?: string | null;
  is_tag_team?: boolean;
}

export interface RosterFile {
  format: string;
  version: number;
  promotion?: string;
  exported_on?: string;
  wrestlers: Record<string, unknown>[];
  titles: Record<string, unknown>[];
}

export interface ImportReport {
  added: string[];
  skipped: { name: string; reason: string }[];
  scaled_down: number;
  titles_added: string[];
  titles_skipped: { name: string; reason: string }[];
}

export interface Briefcase {
  division: 'men' | 'women' | 'open';
  id: string;
  status: 'held' | 'pending' | 'cashed' | 'expired' | 'vacated';
  holder_id: string;
  holder_name: string | null;
  championship_id: string | null;
  championship_name: string | null;
  champion_id: string | null;
  champion_name: string | null;
  won_on: string;
  expires_on: string;
  days_left: number;
  cash_in_show_id: string | null;
  outcome: 'won' | 'lost' | null;
  closed_on: string | null;
}

export interface BriefcaseCashInShow {
  show_id: string;
  show_name: string;
  game_date: string;
  is_live: boolean;
}

export interface Achievement {
  key: string;
  name: string;
  how: string;
  earned: boolean;
  earned_on: string | null;
  progress: [number, number] | null;
}

export interface Achievements {
  federation_id: string;
  has_achievements: boolean;
  earned: number;
  total: number;
  achievements: Achievement[];
}

export interface RankedTeam {
  team_id: string;
  name: string;
  wrestler_ids: string[];
  score: number;
  wins: number;
  losses: number;
  draws: number;
  avg_rating: number | null;
  rank: number;
  movement: number | null;
  new: boolean;
}

export interface SpendForecast {
  world_id: string; mode: string; budget_usd: number | null; estimate_usd: number; calls: number; shows: number;
  taped_calls: number; by_feature: Record<string, { calls: number; per_call_usd: number; cost_usd: number; priced_from: string }>;
  spent_today_usd?: number; model?: string; warning: string | null; reason: string | null;
}

export interface SweetSpot { minutes: number; reasons: string[]; }

export interface TeamNames {
  federation_id: string;
  teams: { team_id: string; name: string; partners: string[]; suggestions: string[] }[];
}

export interface StatementLine { key: string; label: string; amount: number; }

export interface QuarterStatement {
  quarter: string; weeks: number; from: string; to: string; income: StatementLine[]; costs: StatementLine[];
  other: StatementLine; total_income: number; total_costs: number; net: number; budget_at_end: number | null;
}

export interface FinancialStatements { federation_id: string; quarters: QuarterStatement[]; }

export interface Referee {
  id: string; name: string; trait: 'strict' | 'lenient' | 'slow_count'; label: string; active: boolean; matches: number;
}

export interface RefereeRoster { federation_id: string; referees: Referee[]; }
export interface RetiredTitle {
  championship_id: string; name: string; retired_on: string; prestige: number; reigns: number;
  last_champion: string | null;
}
export interface LeagueRow {
  federation_id: string; name: string; position: number; points: number; revenue_rank: number;
  average_rating: number | null; trophies: number;
}
export interface LeagueStandings {
  world_id: string; year: number; league: boolean; table: LeagueRow[];
  champion: { federation_id: string; name: string; points: number } | null;
  past_champions?: { year: number; federation_id: string; name: string; points: number }[];
}
export interface LockerCultureOption {
  key: string; label: string; blurb: string; incidents: number; morale: number; show_lift: number;
}
export interface LockerCulture { federation_id: string; culture: string; options: LockerCultureOption[]; }
export interface KayfabePolicy {
  federation_id: string; strictness: string; social: string; worked_shoots: boolean;
  levels: { key: string; label: string; blurb: string }[];
  social_options: { key: string; label: string; blurb: string }[];
}
export interface MentorshipPair {
  id: string; started: string | null; mentor_id: string; mentor: string; protege_id: string; protege: string;
  skill: string; skill_name: string; level: number; cap: number;
}
export interface MentorshipOverview {
  federation_id: string; pairs: MentorshipPair[]; cap: number;
  mentors: { id: string; name: string; teaches: { skill: string; name: string; level: number; cap: number }[] }[];
  rookies: { id: string; name: string; levels: Record<string, number> }[];
}

export interface WorkloadRow {
  wrestler_id: string; name: string; matches: number; minutes: number; matches_this_week: number;
  condition: number | null; injury_risk: number; injured: boolean; warnings: ('overworked' | 'worn')[];
}

export interface Workload {
  federation_id: string; as_of: string; window_days: number; overwork_per_week: number; wrestlers: WorkloadRow[];
}

export interface ManagerFitPair {
  manager_id: string; manager_name: string; manager_busy: boolean;
  wrestler_id: string; wrestler_name: string;
  score: number; gap: number; gap_points: number; alignment_points: number; archetype_points: number;
}

export interface ManagerFit { federation_id: string; top: ManagerFitPair[]; pairs: ManagerFitPair[]; }

export interface TagRankings {
  federation_id: string;
  as_of: string;
  window_days: number;
  ranked: RankedTeam[];
  total_ranked: number;
  titles: { championship_id: string; title: string; champion_team_id: string | null; champion_team: string | null;
    contender_team_id: string | null; contender_team: string | null }[];
}

export interface RepackageResult {
  wrestler_id: string;
  old_name: string;
  name: string;
  alignment: string;
  archetype: string;
  popularity_before: number;
  popularity: number;
}

export interface RatingsPoint {
  show_id: string;
  date: string;
  name: string;
  type: string;
  rating: number | null;
  tv_rating: number;
  viewers: number | null;
}

export interface RatingsHistory {
  federation_id: string;
  points: RatingsPoint[];
  trend: { per_show: number; direction: 'rising' | 'falling' | 'flat' } | null;
}

export interface CardCopyReport {
  show_id: string;
  source_show_id: string;
  source_show: string;
  source_date: string;
  copied: { label: string; note: string | null }[];
  skipped: { label: string; reason: string }[];
}

export type FormResult = 'W' | 'L' | 'D';

export interface FormEntry {
  results: FormResult[];
  average: number | null;
}

export interface FederationForm {
  federation_id: string;
  last: number;
  form: Record<string, FormEntry>;
}

export interface FollowedWrestler {
  wrestler_id: string;
  name: string;
  popularity: number;
  promotion: string | null;
  titles: string[];
  injured: boolean;
  active: boolean;
  contract_ends: string | null;
  last_match: { date: string; show: string; show_id: string; result: 'won' | 'lost' | 'drew'; rating: number | null } | null;
}

export interface CupEntrant { name: string; federation: string }
export interface CupView {
  year: number | null; stage: 'entries' | 'running' | 'over' | null; host: string | null;
  brackets: { key: string; name: string; winner: CupEntrant | null;
    rounds: { round: number; bouts: { a: CupEntrant | null; b: CupEntrant | null; winner: string | null }[] }[] }[];
  nights: { show_id: string; name: string; date: string; done: boolean }[];
  entries: { gender: 'male' | 'female'; key: string; chosen: string[]; roster: { wrestler_id: string; name: string }[] }[] | null;
  past: { year: number; host: string; winners: Record<string, { name: string; federation: string }> }[];
}

export interface PactPerson { wrestler_id: string; name: string; contract_end_date: string | null; max_loan_weeks: number }
export interface PromotionPact {
  id: string; kind: 'bet' | 'no_poach' | 'dare'; price: number | null; target: string | null; measure: string | null;
  goal: number | null; status: 'proposed' | 'active' | 'collecting' | 'settled' | 'broken' | 'void' | 'declined' | 'withdrawn' | 'expired';
  with: string; yours: boolean; stake: 'star' | 'dark' | null; your_star: string | null; their_star: string | null;
  respond_by: string; starts_on: string | null; ends_on: string | null;
  standing: { you: number | null; them: number | null } | null; won: boolean | null; outcome: string | null;
}
export interface PactOffer { pact_kind: 'bet' | 'no_poach' | 'dare'; partner_federation_id: string; price?: number; measure?: string; goal?: number; stake?: 'star' | 'dark'; mine?: string; theirs?: string }
export interface PactsView {
  federation_id: string; bet_weeks: number; loan_weeks: number; price: { min: number; max: number; suggested: number };
  trophies: number; dares: { key: string; title: string; min: number; max: number; suggested: number }[]; average: number | null; roster: PactPerson[];
  partners: { federation_id: string; name: string; is_ai: boolean; average: number | null; roster: PactPerson[] }[];
  pacts: PromotionPact[];
}

export interface PromoterPersona {
  federation_id: string; style: string | null; name: string; since: string | null; can_change_from: string | null;
  like_minded: string[];
  options: { key: string; label: string; blurb: string; rivals: string; wrestlers: string; press: string }[];
}

export interface PlayerTeamView {
  team: { id: string; name: string; partner: string; with_player: boolean; chemistry: number; wins: number;
    losses: number; can_train_from: string | null } | null;
  offers: { id: string; from: string; to: string; yours: boolean }[];
  choices: { wrestler_id: string; name: string; why_not: string | null }[];
}

export interface MeetingItem { text: string; screen: string | null; show_id: string | null; empty?: boolean }
export interface Meeting {
  federation_id: string;
  federation: string;
  week_of: string;
  until: string;
  steps: { key: string; title: string; about: string; items: MeetingItem[]; more: number }[];
}

export interface LooseEnd {
  kind: 'unanswered' | 'feud' | 'promise' | 'briefcase' | 'vacant';
  text: string;
  since: string;
  days: number;
  booked: string | null;
  people: { wrestler_id: string; name: string }[];
}
export interface LooseEnds { federation_id: string; items: LooseEnd[]; more: number }

export interface BakeOffRow {
  booker: string;
  label: string;
  shows: number;
  rating: number;
  fans: number;
  money: number;
  prestige: number;
  popularity: number;
  best_match: { who: string; stars: number; show: string } | null;
  points: number;
  best_at: string[];
}
export interface BakeOff {
  federation_id: string;
  weeks: number;
  bookers: { key: string; label: string; blurb: string }[];
  job: { status: 'running' | 'done' | 'stopped' | 'failed'; bookers: string[]; started_on: string; now: string | null;
    days_done: number; days_total: number } | null;
  result: { started_on: string; weeks: number; rows: BakeOffRow[] } | null;
}

export interface GhostWeek { week: string; crowd: number; rating: number | null; money: number | null }
export type GhostScore = Omit<GhostWeek, 'week'>;
export interface GhostRace {
  federation_id: string;
  /** The run you're racing: one a rewind threw away, or the world this one branched from. */
  ghost: { started_on: string; ended_on: string; world_name: string | null; weeks: number; finished: boolean } | null;
  weeks: { week: string; you: GhostWeek; them: GhostWeek }[];
  raced?: number;
  you: GhostScore | null;
  them: GhostScore | null;
}

export interface Followable { kind: 'promotion' | 'title'; id: string; name: string }

export interface SubjectFollows {
  limit: number;
  following: (Followable & { about: string })[];
  options: Followable[];
}

export interface Follows {
  world_id: string;
  limit: number;
  following: FollowedWrestler[];
  /** Promotions and titles. Older servers leave it out. */
  subjects?: SubjectFollows;
}

export interface FollowState {
  wrestler_id: string;
  following: boolean;
}

export type SearchKind = 'wrestler' | 'promotion' | 'title' | 'show' | 'storyline' | 'stable' | 'press';

export interface SearchResult {
  kind: SearchKind;
  id: string;
  label: string;
  detail: string | null;
  path: string | null;
}

export interface WorldSearch {
  world_id: string;
  query: string;
  results: SearchResult[];
  kinds: SearchKind[];
  hint: string | null;
}

export interface Celebrity {
  key: string;
  name: string;
  known_for: string;
  fame: number;
  fee: number;
  athlete: boolean;
  risk: number;
}

export interface CelebrityBooking {
  id: string;
  show_id: string;
  celebrity: string;
  name: string | null;
  known_for: string | null;
  role: string;
  role_label: string | null;
  fee: number;
  status: 'booked' | 'appeared' | 'canceled';
  outcome: { line: string; botched: boolean; attendance_added: number } | null;
  /** Only for a celebrity who will wrestle. Readiness is 0 to 100, the risk 0 to 1. */
  training?: { partner: string; now: number; by_show: number; match_booked: boolean; risk: number } | null;
}

export interface CelebrityOptions {
  show_id: string;
  booked: CelebrityBooking | null;
  pool: Celebrity[];
  roles: { key: string; label: string }[];
  fatigued: boolean;
  train_days?: number;
  min_train_days?: number;
}

export interface VignetteRun {
  id: string;
  kind?: 'debut' | 'return';
  wrestler_id: string;
  wrestler: string | null;
  started_on: string;
  weeks: number;
  aired: number;
  anticipation: number;
  status: 'running' | 'debuted' | 'returned' | 'canceled';
  ended_on: string | null;
  pop_gain: number | null;
  overdue: boolean;
  debut_pop_now: number;
  log: { show_id: string; show: string; date: string; note: 'aired' | 'overdue'; anticipation: number }[];
}

export interface VignetteListing {
  federation_id: string;
  runs: VignetteRun[];
  eligible: { wrestler_id: string; name: string }[];
  returning?: { wrestler_id: string; name: string; back_on: string | null }[];
  weeks: [number, number];
}

export interface OwnerTarget {
  key: 'rating' | 'fill' | 'money';
  label: string;
  goal: number;
  last_quarter: number | null;
  actual: number | null;
  met: boolean | null;
  pays: number;
  harder: boolean;
  could_be?: number | null;
}

export type FranchiseMode = 'cards' | 'away' | 'on';

export interface FranchiseGuidance {
  priorities: Record<string, number>;
  boldness: number;
  limits: { cash_floor: number; payroll_max: number | null; salary_max: number | null; roster_min: number; roster_max: number };
  protect: string[];
  build_around: string[];
  avoid: string[];
  ask_me: string[];
  if_no_answer: 'decide' | 'leave';
  answer_days: number;
  notes: string;
}

export interface FranchiseOrder {
  id: string;
  move: string;
  what: string;
  when_text: string;
  fallback: 'wait' | 'next_best' | 'skip' | 'ask';
  repeat: 'never' | 'season';
  expires_on: string | null;
  after_order_id: string | null;
  status: string;
  tries: number;
  note: string | null;
  finished_on: string | null;
}

export interface FranchiseOption {
  key: string;
  label: string;
  score?: number;
  for?: string[];
  against?: string[];
  blocked?: string;
}

export interface FranchiseDecision {
  id: string;
  game_date: string;
  kind: string;
  source: string;
  status: 'done' | 'waiting' | 'left' | 'failed';
  headline: string;
  reason: string | null;
  weight: number;
  options: FranchiseOption[];
  outcome: string | null;
  answer_by: string | null;
}

interface FranchisePick { id: string; name: string; popularity: number }
interface FranchiseKey { key: string; label: string }

export interface FranchiseDesk {
  federation_id: string;
  mode: FranchiseMode;
  guidance: FranchiseGuidance;
  people: Record<string, string>;
  kinds: Record<string, string>;
  factors: string[];
  plan: { year: number; key: string } | null;
  today: string;
  queue: FranchiseOrder[];
  queue_done: FranchiseOrder[];
  waiting: FranchiseDecision[];
  decisions: FranchiseDecision[];
  moves: { key: string; label: string; needs: string[] }[];
  whens: { key: string; label: string; needs: string[] }[];
  choices: {
    roster: FranchisePick[];
    free_agents: FranchisePick[];
    titles: { id: string; name: string }[];
    tiers: FranchiseKey[];
    regions: FranchiseKey[];
    cultures: FranchiseKey[];
    plans: (FranchiseKey & { blurb: string })[];
  };
}

export interface FranchiseOrderInput {
  move: string;
  params: Record<string, unknown>;
  when: Record<string, unknown>;
  fallback: string;
  repeat: string;
  after_order_id?: string;
}

export interface SeasonChapter {
  year: number;
  start: string;
  end: string;
  public: {
    awards: string[];
    promotions: { federation_id: string; name: string; prestige: number; shows: number; average_rating: number | null }[];
    champions: { title: string; holder: string | null }[];
  };
  yours: {
    budget: [number, number];
    prestige: [number, number];
    plan: string | null;
    shows: number;
    average_rating: number | null;
    best_show: { name: string; date: string; rating: number | null } | null;
    biggest_feud: string | null;
    titles: string[];
    joined: string[];
    left: string[];
    decisions: { date: string; headline: string; reason: string | null; outcome: string | null; source: string }[];
    decisions_made: number;
  } | null;
}

export interface SeasonSkip {
  id: string;
  status: 'proposed' | 'running' | 'done' | 'stopped' | 'failed' | 'canceled';
  seasons: number;
  from_date: string;
  until_date: string;
  days_total: number;
  days_done: number;
  proposed_by: string;
  yours: boolean;
  paused: boolean;
  you_agreed: boolean;
  waiting_for: string[];
  stop_reason: string | null;
  stop_detail: string | null;
  chapters: SeasonChapter[];
}

export interface SeasonSkips {
  today: string;
  can_propose: boolean;
  shared: boolean;
  max_seasons: number;
  stops: Record<string, string>;
  rhythm: { play: number; skip: number; next: string | null } | null;
  current: SeasonSkip | null;
  last: SeasonSkip | null;
}

export interface EraRunBrief {
  id: string;
  name: string;
  status: 'ready' | 'running' | 'stopped' | 'stuck' | 'failed';
  note: string | null;
  began: number;
  year: number;
  until: number;
  stop_on: string[];
  stopping: boolean;
}

export interface EraLifeEvent { year: number; age: number; what: string }

export interface EraWill {
  by: string;
  year: number;
  heir: string;
  shares: Record<string, number>;
  cut: string[];
  terms: { kind: string; what: string | number | null; say: string }[];
  words: string;
  written: string;
}

export interface EraNoteRead { by: string; to: string; year: number; text: string; treated: string; why: string }

/** Who you are in a world that came out of a long run. */
export interface EraEstate {
  generation: number;
  since: number;
  life: {
    name: string;
    born: number;
    relation?: string;
    events?: EraLifeEvent[];
    memories?: { year: number; about: string; wrong?: string }[];
    people?: { name: string; is: string; why: string; close: string }[];
  };
  note: EraNoteRead | null;
  terms: { say: string }[];
  regent: { name: string; until: number } | null;
}

export interface EraRuns {
  runs: EraRunBrief[];
  host: boolean;
  longest: number;
  stops: Record<string, string>;
  from_year: number;
  came_from: { year: number; era: string; year_offset: number } | null;
  estate: EraEstate | null;
  worlds: { id: string; name: string }[];
}

export interface EraLaw {
  name: string;
  year: number;
  by: string;
  why: string;
  share: number;
  changes: Record<string, number>;
  kind: string | null;
  times: number;
}

export interface EraRunView extends EraRunBrief {
  houses: {
    id: number; name: string; short: string; style: string; founded: number; generation: number; owner: string; since: number;
    prestige: number; fans: number; customs: string[]; event: string | null; fallen: number | null; regent: string | null; hall: number;
    seat: string | null; mine: boolean; titles: { name: string; holder: string | null; lineage: number }[];
  }[];
  mine: {
    id: number;
    name: string;
    cash: number;
    will: EraWill | null;
    note: { text: string; to: string; lean: Record<string, number> } | null;
    read: EraNoteRead | null;
    terms: { say: string }[];
    heirs: { name: string; born: number; age: number; relation: string; life?: { events: EraLifeEvent[] } }[];
    owner: { name: string; age: number; since: number };
    titles: { id: number; name: string }[];
    enemies: { id: number; name: string; feeling: number }[];
  } | null;
  era: { name: string; began: number; laws: EraLaw[]; rules: { key: string; means: string; value: number; low: number; high: number; first: number }[] };
  records: Record<string, { value?: number; rating?: number; what: string; who?: string; house?: string; year: number }>;
  books: { name: string; kind: string; began: number; count: number; last: { year: number; house: string; who: string | null }[] }[];
  totals: Record<string, number>;
  legends: { id: number; name: string; year: number; tale: string; true: { house: string; reigns: number; wins: number; debut: number; retired: number } }[];
  /** What this world needs that its own rules can't give it. Words for a person to read, never code. */
  wishes: { title: string; why: string; could: string; year: number; first: number; times: number; tried: { year: number; did: string }[]; request: string }[];
  moments: { id: string; year: number; label: string; now: boolean }[];
  pages: Record<string, number>;
}

export interface EraHandover {
  year: number;
  house: number;
  house_name: string;
  from: string;
  to: string;
  why: string;
  steps: string[];
  will?: EraWill;
}

export interface EraPage {
  kind: string;
  year: number;
  to?: number;
  from?: number;
  name?: string;
  next?: string;
  era?: string;
  laws?: string[];
  ended_by?: { act: string; name: string; why: string; by: string; share: number };
  news?: { text: string; weight: number; year?: number }[];
  standings?: { id: number; name: string; owner: string; prestige: number; fans: number; rating: number; cash?: number }[];
  champions?: { title: string; who: string }[];
  handovers?: EraHandover[];
  decisions?: { kind: string; pick: string; why: string; year?: number; options: FranchiseOption[] }[];
  decided?: number;
  on_top?: string | null;
  law?: string;
  why?: string;
  what?: string;
}

export interface OwnerTargets {
  federation_id: string;
  has_board: boolean;
  current: {
    quarter: string;
    starts_on: string;
    ends_on: string;
    days_left: number;
    shows: number;
    targets: OwnerTarget[];
    bonus_per_target: number;
    dropped: string | null;
    can_argue: boolean;
  } | null;
  history: { quarter: string; verdict: string | null; reward: number | null; met: number; total: number }[];
}

export type MatchStakes = 'loser_leaves_town' | 'career' | 'hair' | 'team_split' | 'stable_disbands';

export const STAKES_LABELS: Record<MatchStakes, string> = {
  loser_leaves_town: 'Loser leaves town (out for 30 days, titles vacated)',
  career: 'Career vs career (the loser retires)',
  hair: 'Hair vs hair (the loser is shaved, losing popularity and morale)',
  team_split: 'Losing team splits (regular teams, a year apart)',
  stable_disbands: 'Losing stable disbands (a stable on each side)',
};

export interface ForecastRange {
  low: number;
  mid: number;
  high: number;
}

export interface MatchForecast {
  segment_id: string;
  match_id: string;
  position: number;
  match_type: string;
  is_title_match: boolean;
  wrestlers: string[];
  main_event: boolean;
  decider?: boolean;
  rating: ForecastRange | null;
  reason?: string;
  planned_winner?: string | null;
  likely_winner?: string | null;
  likely_winner_share?: number | null;
}

export interface RunningOrderAdvice {
  segment_order: string[];
  matches: string[];
  flow_bonus_now: number;
  flow_bonus_after: number;
  changed: boolean;
}

export interface CardForecast {
  show_id: string;
  running_order?: RunningOrderAdvice | null;
  balance?: { kind: string; message: string }[];
  name: string;
  show_type: string;
  game_date: string;
  house_show: boolean;
  matches: MatchForecast[];
  show_rating: (ForecastRange & { flow_bonus: number }) | null;
  money: {
    card_draw?: number;
    capacity?: number;
    attendance?: ForecastRange;
    ticket_price?: number;
    gate?: ForecastRange;
    venue_cost?: number;
    ppv_buys?: ForecastRange;
    /** An annual event's name from its past editions; only once it has one. */
    event_prestige?: { prestige: number; editions: number; buys_multiplier: number;
      past: { date: string; rating: number }[] };
    revenue?: ForecastRange;
    tv_rating?: ForecastRange;
  };
  runs: number;
  note: string;
}

export interface RankedWrestler {
  wrestler_id: string;
  name: string;
  rank: number;
  score: number;
  wins: number;
  losses: number;
  draws: number;
  avg_rating: number | null;
  injured: boolean;
  movement: number | null;
  new: boolean;
}

export interface RankingDivision {
  division: 'men' | 'women' | 'open';
  label: string;
  champions: { wrestler_id: string; name: string; championship_id: string; title: string }[];
  ranked: RankedWrestler[];
  total_ranked: number;
}

export interface TitleContender {
  championship_id: string;
  title: string;
  division: string;
  champion_id: string | null;
  champion: string | null;
  contender_id: string | null;
  contender: string | null;
  contender_score: number | null;
}

export interface Rankings {
  federation_id: string;
  federation: string;
  as_of: string;
  window_days: number;
  divisions: RankingDivision[];
  contenders: TitleContender[];
}

export interface BriefcaseView {
  briefcases: (Briefcase & { cash_in_shows: BriefcaseCashInShow[] })[];
  divisions: { division: 'men' | 'women'; can_contest: boolean; blocked_by: string | null }[];
  history: Briefcase[];
}

export interface AssistantLookup {
  tool: 'wrestler' | 'matchup' | 'title' | 'rivals' | 'fans' | 'history';
  label: string;
  lines: string[];
}

/** Something the assistant set up. Nothing happens until the promoter confirms it. */
export type AssistantDraft = { label: string; why: string; confirm: string; steps?: string[] } & (
  | { kind: 'offer'; body: { renewal_id: string; salary_weekly: number; length_weeks: number; clauses: ContractClause[] } }
  | { kind: 'talk'; body: { wrestler_id: string; approach: TalkApproach } }
  | { kind: 'feud'; body: { kind: FeudTemplateKind; protagonist_id: string; antagonist_id: string } }
);

export interface AssistantEntry {
  question: string;
  answer: string;
  written_by_ai: boolean;
  topics: string[];
  facts: Record<string, string[]>;
  /** Read-only lookups the assistant ran for this answer: its sources. Older entries have none. */
  lookups?: AssistantLookup[];
  proposal: {
    show_id: string; show_name: string; game_date: string; builds_to?: string | null; segments: CardDraftSegment[];
  } | null;
  drafts?: AssistantDraft[];
  game_date: string;
  asked_at: string;
}

// Business office
export type TicketLevel = 'cheap' | 'standard' | 'premium';
export type ProductionLevel = 'lean' | 'standard' | 'lavish';
export type MedicalLevel = 'none' | 'basic' | 'good' | 'elite';

export interface BusinessSponsor {
  id: string;
  name: string;
  kind: 'family' | 'ratings' | 'local';
  condition: string;
  weekly: number;
  status: 'offered' | 'signed' | 'left';
  note?: string | null;
  misses?: number;
}

export interface BusinessOffice {
  federation_id: string;
  budget: number;
  ticket_level: TicketLevel;
  production_level: ProductionLevel;
  ticket_levels: Record<TicketLevel, { price: number; fill: number }>;
  production_levels: Record<ProductionLevel, { weekly: number; rating: number }>;
  medical_level?: MedicalLevel;
  business_cycle?: { enabled: boolean; multiplier: number; phase: 'boom' | 'slump' | 'steady'; trend: string; percent?: number };
  medical_levels?: Record<MedicalLevel, { weekly: number; days: number }>;
  tv_contract: {
    network: string; weekly_fee: number; min_rating: number; strikes: number; strikes_to_cut: number; days_left: number;
  } | null;
  tv_talks: {
    status: 'open' | 'walked' | 'signed'; network: string; offer: number; round: number; counters_left: number;
    exec_line?: string; exec_network?: string; history: string[]; days_until_new_talks?: number;
    /** Everyone who came to the table, best offer first, those who left last. */
    bidders?: { network: string; offer: number; out: boolean; wants: string; min_rating: number; counters_left: number }[];
    can_play_off?: boolean;
    /** How many more times the network in front puts up with being shopped around. */
    patience?: number;
  } | null;
  market_value: number;
  recent_tv_rating: number | null;
  recent_show_rating: number | null;
  sponsors: BusinessSponsor[];
  max_sponsors: number;
  last_week: {
    date: string;
    income: Record<string, number>;
    costs: Record<string, number>;
    net: number;
    notes: string[];
  } | null;
}

// Contract renewals
export type RenewalStatus = 'open' | 'offered' | 'countered' | 'signed' | 'walked' | 'released' | 'lapsed';

export interface ContractRenewal {
  id: string;
  wrestler_id: string;
  wrestler_name: string;
  federation_id: string;
  federation_name: string;
  status: RenewalStatus;
  current_salary: number;
  ask_salary: number;
  offer_salary: number | null;
  counter_salary: number | null;
  length_weeks: number;
  offers_made: number;
  offers_left: number;
  deadline: string;
  opened_date: string;
  closed_date: string | null;
  outcome: string | null;
  rival_bid?: boolean;
  offer_clauses?: ContractClause[];
  market_value?: { index: number; band: string; parts: { popularity: number; stars: number; age: number; demand: number } } | null;
  /** What drives them, and how much less they take for each clause, in percent. */
  drive?: { label: string; reads: string; clauses: Record<ContractClause, number> } | null;
  /** What the wrestler's agent said when they asked for more. Flavour only: it never changes the deal. */
  agent_line?: string | null;
}

// Talk to your booker
export type BookerAsk = 'match' | 'challenge' | 'title_shot' | 'feud' | 'alliance';

export interface BookerTalk {
  id: string;
  talk_date: string;
  ask: BookerAsk;
  ask_text: string;
  target_name: string | null;
  title_name: string | null;
  words: string | null;
  pitch_score: number | null;
  status: string;
  answered: boolean;
  reply: string | null;
  voiced_by_ai: boolean;
  booker: string | null;
  booker_is_player: boolean;
}

/** A wrestler player's own calls in their next booked match (game_service.play_match_service). */
export interface PlayedBeat {
  beat: string; title: string; call: string; label: string;
  /** null for a safe call, which isn't rolled. */
  success: boolean | null;
  edge: number; crowd: number; line: string;
  /** Not played yet: the other player hasn't picked this beat. */
  sealed?: boolean;
  /** What the other player picked and how the two went together, once both are in. */
  theirs?: string; together?: string | null;
  /** Which partner called it, in a tag match between two players on one side. */
  by?: string;
}

export interface PlayMatchView {
  match: { id: string; show: string; date: string; opponents: string[]; stipulation: string | null } | null;
  beats?: PlayedBeat[];
  next?: {
    key: string; title: string; text: string;
    /** chance is the odds in percent, or null for a safe call. */
    calls: { key: string; label: string; chance: number | null }[];
  } | null;
  done?: boolean;
  edge?: number; crowd?: number;
  /** What the calls are worth when the show runs: starting momentum and stars. */
  momentum?: number; stars?: number;
  beats_total?: number;
  /** The other player in this match, and how many beats they've picked. */
  with?: { wrestler_id: string; name: string; picked: number } | null;
  /** A tag partner who's a player: you take turns. wait_for is their name when the next call is theirs. */
  partner?: string | null; wait_for?: string | null;
}

export interface BookerTalkView {
  asks: BookerAsk[];
  roster: { id: string; name: string; popularity: number; can_face: boolean }[];
  titles: { id: string; name: string }[];
  can_talk: boolean;
  blocked_by: string | null;
  max_chars: number;
  talks: BookerTalk[];
}

export interface BattlePromo {
  id: string;
  content: string;
  quality: number | null;
  crowd_reaction: string | null;
  judge_score: number | null;
  judge_reason: string | null;
  judge_source: 'rules' | 'llm' | null;
  written_by_player: boolean;
}

export interface PromoBattle {
  id: string;
  status: 'open' | 'judged' | 'expired';
  challenger: { id: string; name: string } | null;
  opponent: { id: string; name: string } | null;
  challenger_promo: BattlePromo | null;
  response_promo: BattlePromo | null;
  challenger_score: number | null;
  opponent_score: number | null;
  winner_wrestler_id: string | null;
  verdict: string | null;
  effects: Record<string, unknown> | null;
  started_tick: number;
  expires_tick: number;
  game_date: string | null;
  you_can_answer: boolean;
}

export interface PromoBattleList {
  answer_days: number;
  sways_matches: boolean;
  battles: PromoBattle[];
}

export interface BotSeat {
  id: string;
  name: string;
  federation_id: string | null;
  federation_name: string | null;
  token_hint: string;
  last_used_at: string | null;
  revoked_at: string | null;
  created_at: string | null;
}

export interface BotSeatList {
  max_bots: number;
  uses_world_ai: boolean;
  bots: BotSeat[];
}

export interface BotSeatToken {
  bot: BotSeat;
  token: string;
  connect: { header: string; state_path: string; mcp_command: string; world_id: string };
}

export interface ScenarioInfo {
  id: string;
  title: string;
  pitch: string;
  goal: string;
  weeks: number;
  start_budget: number;
  start_prestige: number;
  /** More than one when it's a campaign. */
  chapters?: number;
}

export interface Campaign {
  chapter: number; chapters: number; status: 'active' | 'won' | 'lost'; complete: boolean;
  past: { chapter: number; title: string; status: string; result: string | null }[];
  brought: { prestige?: number; money?: number; wrestlers?: string[] };
  next: { chapter: number; title: string; pitch: string; goal: string; weeks: number; retry: boolean } | null;
  can_continue: boolean; next_world_id: string | null; pick: number;
  followers: { id: string; name: string; popularity: number | null; morale: number | null }[];
}

export interface LiveTonight {
  show_id: string;
  name: string;
  game_date: string;
  status: 'live' | 'not_started';
  yours: boolean;
}

export type LiveReaction = 'cheer' | 'boo' | 'fire' | 'sleep';

export interface MatchChantData {
  match_id: string;
  crowd_heat: number;
  rating: number | null;
  finish_type: string | null;
  is_title_match: boolean;
  stipulation: string | null;
  winner_name: string | null;
  fan_mix?: Record<string, number> | null;
}

export interface LiveSegment {
  segment_id: string;
  position: number;
  type: string;
  title: string;
  status: 'done' | 'next' | 'waiting';
  rating: number | null;
  crowd: string | null;
  crowd_reaction?: string | null;
  audible: string | null;
  reactions: Partial<Record<LiveReaction, number>>;
  your_reaction: LiveReaction | null;
  entrants?: { wrestler_id: string; name: string }[];
  winner?: string | null;
  finish?: string | null;
  highlights?: string[];
  story?: MatchStory | null;
  order?: MatchOrder | null;
  chant?: MatchChantData | null;
}

/** Something that went wrong between two segments. The show waits for the promoter's answer. */
export interface LiveTrouble {
  kind: 'lights' | 'ring' | 'stuck'; line: string; options: { key: string; label: string; detail: string }[];
  answer: string | null; result: string | null; segment_id: string;
}

export interface LiveShow {
  trouble?: LiveTrouble | null;
  show_id: string;
  name: string;
  game_date: string;
  status: 'not_started' | 'live' | 'finished' | 'canceled';
  crowd: number | null;
  segments: LiveSegment[];
  audibles_left: number;
  next_is_match: boolean;
  /** The next match already has its audible. */
  next_called?: boolean;
  can_swap?: boolean;
  overall_rating: number | null;
  attendance: number | null;
  run_in_fee: number;
  change_finish_morale: number;
  reactions: LiveReaction[];
  you_run_it: boolean;
  bench?: { wrestler_id: string; name: string }[];
  quarter_hours?: QuarterHourPoint[] | null;
  house_report?: HouseShowReport | null;
  hype?: HypePackage[];
}

export interface LiveAudible {
  kind: 'cut_short' | 'run_in' | 'change_finish' | 'go_long' | 'send_doctor' | 'swap_next' | 'cut_to_promo';
  wrestler_id?: string;
  for_wrestler_id?: string;
}

/** Whether this world posts to a group chat. The address itself is never sent back. */
export interface ChatChannel {
  host: boolean; connected: boolean; service: string | null; kinds: string[]; stopped: string | null; sent?: boolean;
}

interface Person { id: string; name: string }
export interface Couples {
  most: number; free: Person[]; couples: { a: Person; b: Person; since: string; weeks: number; word: string; rival: Person | null }[];
}

export interface Commission {
  region: string | null; rules: { key: string; text: string; broken: string | null }[];
  doctor: boolean; doctor_cost: number; wants_doctor: boolean; warned: boolean; strikes: number; strikes_most: number; fine: number;
  banned_until: string | null; buy_back: { cost: number; from: string } | null;
}

export interface Festival {
  region: string; from: string; to: string; soon: boolean; on: boolean;
  town: { promotion: string; yours: boolean; booth: boolean; shows: number; fans: number; best: number | null; share: number }[];
  shows: { id: string; name: string; date: string; there: boolean; can_move: boolean }[];
  booth: { cost: number; seats: number; taken: boolean; open: boolean };
  past: { year: string; region: string; show_id: string; show: string; promotion: string; rating: number; crowd: number }[];
}

interface Writer { id: string; name: string; skill: number; wage: number; taste: string }
export interface WritersRoom {
  most: number; looking: Writer[]; staff: (Writer & { spirits: string; tired: boolean; resting: boolean; straight: number })[];
  pitches: { id: string; writer: string; kind: string; title: string; beats: string[] }[];
}

export interface Crowdfund {
  now: {
    status: 'open' | 'owed' | 'delivered' | 'broken' | 'missed' | 'off'; target: number; raised: number; backers: number;
    until: string; by: string | null; how: string | null; matches: string[]; waiting: boolean;
  } | null;
  most: number; days: number; deliver_days: number; next: string | null; roster?: { id: string; name: string; popularity: number }[];
}

export interface TouringTitle {
  tour: {
    name: string; title_id: string; champion: string | null; since: string | null; defenses: number; home: string | null;
    members: string[]; member: boolean; invited: boolean; next: string;
    stop: { show: string; show_id: string; on: string; host: string; match: string } | null;
    past: { on: string; show: string; host: string; match: string; rating: number | null; champion: string | null; changed: boolean }[];
    roster?: { id: string; name: string }[]; challenger?: string | null; can_choose?: boolean;
  } | null;
  promotions: { id: string; name: string; played: boolean }[];
  said?: { joined: string[]; refused: string[]; invited: string[] };
}

export interface BookerCareer {
  name: number; purse: number; most: number;
  job: { federation_id: string; promotion: string; since: string; wage: number; confidence: number; owner: string } | null;
  offers: { federation_id: string; promotion: string; prestige: number; wage: number; until: string }[];
  openings: { federation_id: string; promotion: string; prestige: number; wage: number; applied: boolean; barred: boolean }[];
  past: { fed: string; name: string; from: string; to: string; why: string }[];
}

interface PuzzleGo {
  score: number; card: string[][]; parts: { matches: number; crowd: number; story: number }; ratings: number[]; flow: number;
}
export interface Puzzle {
  day: string; matches: number; left: number; rules: string[]; streak: number; goes: PuzzleGo[];
  roster: { id: string; name: string; gender: string; best: string; popularity: number; alignment: string; condition: number; weight_kg: number; seed: number }[];
  board: { name: string; you: boolean; score: number; goes: number }[];
  best_found: { score: number; card: string[][] } | null;
}

export interface Fantasy {
  year: string; size: number; cap: number; drafted: boolean; can_pick: boolean; next_swap: string | null;
  board: { name: string; points: number; you: boolean; pundit: boolean; picks: { id: string; name: string; points: number; left: string | null; price: number }[] }[];
  champions: { year: string; name: string; points: number }[];
  choices: { id: string; name: string; price: number; promotion: string; hurt: boolean }[];
  scoring: { win: number; appearance: number; classic: number; title: number };
}

interface NamePrice { wrestler_id: string; name: string; price: number }
export interface NameRights {
  days: number;
  owned: (NamePrice & { for_sale: boolean; until: string | null; works_for: string | null; signed_here: boolean })[];
  buyable: NamePrice[];
  settle: (NamePrice & { owner: string; for_sale: boolean; until: string | null })[];
}

export interface Moveset {
  moves: { name: string; move: string; kind: string }[]; own: boolean; can_change: boolean; choices: Record<string, string[]>;
}

/** Enough to draw a wrestler. The seed settles everything the other facts don't, and doesn't change with the ring name. */
export interface Portrait {
  name: string; seed: number;
  gender?: string | null; height_cm?: number | null; weight_kg?: number | null; alignment?: string | null; age?: number | null;
}

export interface ShowPageSegment {
  segment_id: string;
  position: number;
  type: string;
  title: string;
  championship_id: string | null;
  championship: string | null;
  names: string[];
  faces?: Portrait[];
  rating?: number | null;
  winners?: string[];
  winner_ids?: string[];
  finish?: string | null;
  crowd_reaction?: string | null;
  story?: MatchStory | null;
  order?: MatchOrder | null;
  chant?: MatchChantData | null;
  /** What's on the line: Loser Leaves Town, Career vs Career or Hair vs Hair. */
  stakes?: string | null;
  /** What the stakes did, once the match is over. */
  stakes_result?: string | null;
  controversy?: string | null;
}

export interface PosterData {
  headline: string;
  federation: string | null;
  date: string;
  venue: string | null;
  main_event: string[];
  main_event_faces?: Portrait[];
  main_event_title: string | null;
  undercard: string[];
  result: string | null;
}

/** Something from a show worth keeping as a picture. */
export interface ShowMoment {
  key: string; kind: 'title' | 'classic' | 'debut'; badge: string; headline: string; line: string; stars: number | null;
}

export interface ShowPage {
  moments?: ShowMoment[];
  show_id: string;
  world_id: string;
  name: string;
  federation: string | null;
  federation_short: string | null;
  game_date: string;
  venue: string | null;
  capacity: number | null;
  show_type: string;
  status: 'upcoming' | 'completed' | 'canceled';
  overall_rating: number | null;
  attendance: number | null;
  segments: ShowPageSegment[];
  title_changes: { championship_id: string; championship: string; new_champion: string; new_champion_id?: string }[];
  star_of_the_night: { names: string[]; wrestler_ids?: string[]; match: string; rating: number } | null;
  poster: PosterData;
  quarter_hours?: QuarterHourPoint[] | null;
  house_report?: HouseShowReport | null;
  hype?: HypePackage[];
}

export interface TitlePage {
  championship_id: string;
  world_id: string;
  name: string;
  federation: string | null;
  prestige: number | null;
  is_active: boolean;
  current_holder: string | null;
  reigns: {
    wrestler_id: string; wrestler: string; reign_start: string; reign_end: string | null;
    days: number | null; current: boolean; defenses: number; how_won: string | null;
  }[];
  longest_reign: { wrestler: string; days: number } | null;
  most_reigns: { wrestler: string; count: number } | null;
}

export interface WrestlerPageRecord {
  matches: number; wins: number; losses: number; draws: number; win_rate: number;
  avg_rating: number | null;
  current_streak: { kind: 'win' | 'loss' | 'draw' | null; count: number };
  longest_win_streak: number;
}

export interface MerchSeller {
  rank: number;
  wrestler_id: string;
  wrestler: string;
  revenue: number;
  cut: number;
  shows: number;
  share: number;
}

export interface MerchReport {
  federation_id: string;
  month: string;
  months: string[];
  this_month: { revenue: number; paid_to_talent: number };
  top_sellers: MerchSeller[];
  renewal_bonus: Record<string, number>;
}

export type InjuryPlan = 'rest' | 'rush' | 'written_off' | 'time_off' | 'suspended';

export interface Injury {
  body_part: string | null;
  severity: 'minor' | 'moderate' | 'severe' | null;
  weeks?: number | null;
  since?: string | null;
  cause?: string | null;
  plan: InjuryPlan;
  heals_on?: string;
  rushed_matches?: number;
  blamed_id?: string | null;
}

export interface InjuryPlanResult {
  wrestler_id: string;
  is_injured: boolean;
  injury_return_date: string | null;
  condition: number;
  injury: Injury;
  summary: string | null;
}

export interface WrestlerPage {
  wrestler_id: string;
  portrait?: Portrait;
  world_id: string;
  name: string;
  alignment: string;
  popularity: number;
  /** A market that took them in, and since when. */
  adopted_home?: { region: string; since: string } | null;
  second_career?: { job: string; federation: string; since: string } | null;
  hometown: string | null;
  federation: string | null;
  federation_id?: string | null;
  is_injured: boolean;
  finisher: string | null;
  signatures?: string[];
  height_cm?: number | null;
  weight_kg?: number | null;
  market_value?: { index: number; band: string; parts: { popularity: number; stars: number; age: number; demand: number } } | null;
  promo_craft?: { charisma: number; points: number; needed: number | null; cap: number } | null;
  is_hall_of_famer: boolean;
  record: WrestlerPageRecord;
  titles: {
    championship_id: string; title: string; reign_start: string; reign_end: string | null;
    days: number | null; defenses: number; current: boolean;
  }[];
  best_matches: {
    match_id: string; rating: number; result: 'win' | 'loss' | 'draw'; opponents: string[];
    show: string | null; date: string | null;
  }[];
  rivals: {
    wrestler_id: string; wrestler: string; rivalry_heat: number; matches: number; chemistry: number;
    record: { wins: number; losses: number; draws: number };
  }[];
  allies: { wrestler_id: string; wrestler: string; kind: string; matches: number }[];
  storylines: { storyline_id: string; name: string; status: string; heat: number | null; against: string[] }[];
}

export interface FeudBeat {
  date: string;
  kind: 'start' | 'promo' | 'angle' | 'turn' | 'match' | 'end' | string;
  text: string;
  rating?: number | null;
  match_id?: string | null;
  show_id?: string | null;
}

export interface HypePackage {
  storyline_id: string;
  name: string;
  text: string;
  source: 'llm' | 'template' | string;
}

export interface StorylineParticipant {
  wrestler_id: string;
  wrestler_name?: string;
  role: string;
}

export type StorylineParticipantInput = {
  wrestler_id: string;
  role?: string;
} | string;

export interface StorylineBlowoff {
  match_id?: string;
  winner_id?: string;
  loser_id?: string;
  rating?: number;
  heat?: number;
  date?: string;
  winner_popularity?: number;
  loser_popularity?: number;
  loser_protected?: boolean;
}

export interface Storyline {
  id: string;
  world_id: string;
  federation_id: string | null;
  name: string;
  storyline_type: string;
  status: string;
  description: string | null;
  heat: number;
  start_date: string | null;
  end_date: string | null;
  planned_blowoff?: string | null;
  resolution?: string | null;
  blowoff?: StorylineBlowoff | null;
  handshake?: { date: string; until: string } | null;
  handshake_until?: string | null;
  participants: StorylineParticipant[];
}

export interface StorylineUpdateRequest {
  status?: string;
  heat_boost?: number;
  name?: string;
  description?: string;
  storyline_type?: string;
  planned_blowoff?: string;
  resolution?: string;
  participants?: StorylineParticipantInput[];
}

export type FeudTemplateKind = 'revenge' | 'jealousy' | 'underdog' | 'betrayal';

export interface FeudPlanBeat {
  step: number;
  segment: 'angle' | 'promo' | 'match';
  title: string;
  lead: 'a' | 'b' | 'both';
  date: string | null;
  show_id: string | null;
  show: string | null;
}

export interface FeudPlan {
  kind: FeudTemplateKind;
  label: string;
  name: string;
  protagonist: { wrestler_id: string; name: string };
  antagonist: { wrestler_id: string; name: string };
  beats: FeudPlanBeat[];
  destination: { name: string; date: string } | null;
  storyline_id?: string;
}

export interface FeudStory {
  storyline_id: string;
  world_id?: string | null;
  name: string;
  status: string;
  heat: number;
  storyline_type: string;
  federation_id?: string | null;
  description?: string | null;
  planned_blowoff?: string | null;
  resolution?: string | null;
  start_date: string | null;
  end_date: string | null;
  sides: { wrestler_id: string; name: string }[];
  participants?: StorylineParticipant[];
  record: Record<string, number>;
  beats: FeudBeat[];
  packages: { show_id: string; show_name: string; date: string; text: string; source: string }[];
  can_edit?: boolean;
  plan?: FeudPlan | null;
}

export interface RecordBook {
  world_id: string;
  longest_reigns: {
    wrestler_id: string; wrestler: string; championship_id: string; title: string;
    days: number; defenses: number; current: boolean;
  }[];
  best_matches: {
    match_id: string; rating: number; wrestlers: { id: string; name: string }[];
    show: string | null; date: string | null;
  }[];
  win_streaks: { wrestler_id: string; wrestler: string; streak: number; active: boolean }[];
  most_wins: { wrestler_id: string; wrestler: string; wins: number; matches: number }[];
}

export interface SeasonNominee { id: string; label: string; detail: string | null }

export interface SeasonAward {
  award_id: string;
  category: string;
  name: string;
  status: 'nominated' | 'awarded';
  voting_open: boolean;
  nominees: SeasonNominee[];
  winner_id: string | null;
  winner_label: string | null;
  tally: Record<string, { writers: number; fans: number; people: number; votes: number; total: number }> | null;
  your_vote: string | null;
}

export interface SeasonChallenge {
  challenge_id: string;
  key: string;
  title: string;
  detail: string;
  status: 'active' | 'completed' | 'missed';
  progress: number;
  target: number;
  picked_date: string;
  completed_date: string | null;
}

export interface CareerOption { key: string; title: string; detail?: string }

export interface CareerPitch {
  id: string;
  gimmick_name: string;
  archetype: string;
  alignment: string;
  pitch: string;
}

export interface CareerMove {
  id: string;
  kind: string;
  status: string;
  outcome: string | null;
  move_date: string;
}

export interface SchoolProspect {
  id: string;
  wrestler_id: string;
  name: string;
  age: number;
  status: 'scouted' | 'enrolled' | 'called_up';
  region: string;
  report: [number, number];
  ring: number;
  psychology: number;
  leans: string[];
  weeks: number;
  hurt_weeks: number;
  ready: boolean;
  last_report: string | null;
  scouted_date: string;
  expires: string | null;
}

export interface SchoolView {
  budget: number;
  levels: { level: number; cost: number; weekly: number; gain: number; slots: number; label: string }[];
  regions: { key: string; label: string; leans: string[] }[];
  scouting: { key: string; cost: number; prospects: number; spread: number; label: string }[];
  ready_rule: { weeks: number; ring: number; psychology: number };
  school: {
    level: number; label: string; slots: number; weekly: number; opened: string; graduates: number;
    coach: { id: string; name: string; retired: boolean } | null; next_trip: string;
  } | null;
  scouted: SchoolProspect[];
  enrolled: SchoolProspect[];
  alumni: SchoolProspect[];
  coaches: { id: string; name: string; retired: boolean; psychology: number }[];
}

export interface BrandWrestler {
  id: string;
  name: string;
  popularity: number;
  gender: string;
  is_champion: boolean;
  protected: boolean;
  how: string | null;
}

export interface BrandPlan {
  name: string;
  show_name: string;
  show_day: number;
}

export interface BrandsView {
  split: boolean;
  roster_size: number;
  min_per_brand: number;
  max_brands: number;
  can_split: boolean;
  protect_per_brand: number;
  next_draft_week: string;
  draft_day: string;
  brands: (BrandPlan & { id: string; day_name: string; wrestlers: BrandWrestler[] })[];
  unassigned: BrandWrestler[];
  draft_week: {
    year: number; opened: string; draft_day: string; trades: number;
    preview?: { round: number; pick: number; brand: string; wrestler: string }[];
  } | null;
  last_draft: {
    year: number; total: number;
    picks: { round: number; pick: number; brand: string; wrestler: string }[];
  } | null;
  /** Titles and upcoming PPVs, each one brand's or shared (brand_id null). Empty until a split. */
  titles?: { id: string; name: string; brand_id: string | null; holder: string | null; holder_brand_id: string | null }[];
  ppvs?: { id: string; name: string; date: string; brand_id: string | null }[];
}

export interface PressReporter {
  id: string;
  name: string;
  outlet: string;
  style: 'insider' | 'straight' | 'mark' | 'hater' | string;
  credibility: number;
  attitude: number;
  mood: 'friendly' | 'neutral' | 'cool' | 'hostile' | string;
  source: number;
  takes_leaks: boolean;
}

export interface PressQuestion {
  id: string;
  text: string;
  reporter: string | null;
  outlet: string | null;
  choices: { key: string; label: string }[];
}

export interface PressConference {
  id: string;
  show_id: string;
  show_name: string | null;
  game_date: string;
  expires_date: string;
  status: 'open' | 'answered' | 'expired' | string;
  questions: PressQuestion[];
  answers: Record<string, string>;
  effects: string[];
}

export interface PressScoop {
  id: string;
  reporter: string | null;
  outlet: string | null;
  claim: string;
  game_date: string;
  resolves_by: string;
  status: 'pending' | 'true' | 'false' | string;
  stance: 'denied' | 'confirmed' | 'leaked' | null;
}

export interface PressView {
  reporters: PressReporter[];
  conferences: PressConference[];
  scoops: PressScoop[];
  leak: { available: boolean; next_date: string | null };
}

export interface FirstMonthGoal { key: string; label: string; screen: string; done: boolean }
export interface RivalPromoter {
  name: string;
  style: 'shark' | 'old_school' | 'showman' | 'upstart';
  style_label: string;
  catchphrase: string;
  respects: string;
  despises: string;
}

export interface RivalGrudge { date: string; reason: string; weight: number }

export interface Rival {
  federation_id: string;
  federation_name: string;
  short_name: string;
  promoter: RivalPromoter;
  /** How their AI books cards: purist, sports entertainment or chaos. Older servers leave it out. */
  booker_style?: { key: string; label: string; description: string };
  regard: number;
  mood: string;
  grudges: RivalGrudge[];
  truce_until: string | null;
  next_talk_date: string | null;
  shows: { id: string; name: string; game_date: string }[];
}

export interface RivalTalk {
  id: string;
  rival_federation_id: string;
  game_date: string;
  approach: string;
  words: string | null;
  outcome: string;
  outcome_label: string;
  regard_change: number;
  reply: string;
  voiced_by_ai: boolean;
}

export interface RivalCall {
  id: string;
  rival_federation_id: string;
  kind: 'complaint' | 'offer' | 'dare';
  line: string;
  status: 'ringing' | 'running' | 'answered' | 'missed';
  game_date: string;
  answer_by: string;
  outcome: string | null;
  regard_change: number;
  choices: { key: string; label: string }[];
}

export interface Invasion {
  id: string;
  direction: 'in' | 'out';
  invader: { id: string; name: string };
  target: { id: string; name: string };
  show: { id: string; name: string; game_date: string };
  wrestlers: { id: string; name: string }[];
  reason: 'planned' | 'grudge' | 'challenge';
  response: string | null;
  status: 'planned' | 'done' | 'called_off';
  succeeded: boolean | null;
  effects: Record<string, unknown> | null;
  planned_date: string;
}

export interface RivalsView {
  game_date: string;
  approaches: string[];
  responses: string[];
  max_invaders: number;
  rivals: Rival[];
  talks: RivalTalk[];
  /** Rivals who rang you. Older servers leave it out. */
  calls?: RivalCall[];
  invasions: Invasion[];
  roster: { id: string; name: string; popularity: number }[];
}

export interface FirstMonthNudge { key: string; text: string; screen: string; urgent: boolean }

export interface FirstMonthView {
  status: 'not_started' | 'active' | 'done' | 'dismissed' | 'skipped' | string;
  started?: string;
  ends?: string;
  day?: number;
  days?: number;
  goals?: FirstMonthGoal[];
  nudges?: FirstMonthNudge[];
  coach?: { text: string; screen: string } | null;
  scenario?: { title: string; goal: string; deadline: string } | null;
}

export interface HistoryReign {
  wrestler_id: string;
  name: string;
  start: string;
  end: string | null;
  days: number | null;
  how_won: string | null;
}

export interface HistoryLineage {
  championship_id: string;
  name: string;
  reigns: number;
  recent: HistoryReign[];
}

export interface WorldHistory {
  summary: { years: number; from: number; legends: number; reigns: number; feuds: number; hall_of_fame: number } | null;
  lineages: HistoryLineage[];
  legends: { id: string; name: string; retired: string; years: number; reigns: number; legacy_score: number;
    hall_of_famer: boolean }[];
  hall_of_fame: { name: string; date: string; legacy_score: number }[];
  feuds: { date: string; text: string }[];
  veterans: { id: string; name: string; reigns: number }[];
}

export interface CareerView {
  wrestler: {
    id: string; name: string; alignment: string; popularity: number; morale: number; condition: number;
    is_active: boolean; is_injured: boolean; injury_return_date: string | null; gimmick_changes: number;
  };
  today: string;
  booker: 'player' | 'ai' | 'none';
  character: { name: string; archetype: string; description: string | null; staleness: number; effectiveness: number } | null;
  character_history: { name: string; archetype: string; start_date: string | null; end_date: string | null }[];
  pending_pitch: CareerPitch | null;
  can_pitch_from: string | null;
  agent: string;
  side_earnings: number;
  can_gig_from: string | null;
  posted_today: boolean;
  hurt_until: string | null;
  farewell_shows_left: number | null;
  legacy: { score: number; title_reigns: number; years: number; hall_of_famer: boolean; hall_of_fame_bar: number };
  moves: CareerMove[];
  options: {
    archetypes: string[];
    alignments: string[];
    agents: CareerOption[];
    gigs: CareerOption[];
    tones: CareerOption[];
    callout_targets: { id: string; name: string }[];
    farewell_max: number;
  };
}

export interface PitchInboxItem extends CareerPitch {
  wrestler_id: string;
  wrestler_name: string;
  move_date: string;
}

export interface SeasonView {
  year: number;
  current_year: number;
  today: string;
  calendar: { date: string; label: string; kind: 'season' | 'ppv'; past: boolean; yours?: boolean }[];
  awards: SeasonAward[];
  challenges: {
    year: number;
    picks_left: number;
    mine: SeasonChallenge[];
    catalogue: { key: string; title: string; detail: string; taken: boolean }[];
  } | null;
  trophies: { year: number; title: string; date: string | null }[];
  hall_of_fame: { name: string; date: string; legacy_score: number | null }[];
  past_years: {
    year: number; shows: number; average_rating: number | null; fans: number;
    title_changes: number; hall_of_fame: string[]; winners: string[];
  }[];
}

export interface PickemShow {
  show_id: string;
  name: string;
  game_date: string;
  matches: number;
  picked: number;
  you_book_it: boolean;
}

export interface PickemLeader {
  rank: number;
  name: string;
  is_you: boolean;
  points: number;
  right: number;
  wrong: number;
  upsets: number;
  accuracy: number | null;
}

export interface PickemHome {
  upcoming: PickemShow[];
  leaders: PickemLeader[];
  you: PickemLeader | null;
  players: number;
}

export interface PickemEntrant {
  wrestler_id: string;
  name: string;
  won: boolean | null;
  picks: number | null;
}

export interface PickemMatch {
  match_id: string;
  match_type: string;
  is_title_match: boolean;
  stipulation: string | null;
  open: boolean;
  sides: PickemEntrant[][];
  your_pick: { wrestler_id: string; underdog: boolean; result: 'right' | 'wrong' | 'void' | null; points: number } | null;
}

export interface PickemCard {
  show_id: string;
  name: string;
  game_date: string;
  status: 'open' | 'live' | 'completed' | 'canceled';
  you_book_it: boolean;
  points_right: number;
  points_underdog: number;
  matches: PickemMatch[];
}

export type ScenarioGoal = 'budget' | 'prestige' | 'prestige_rank' | 'fans_multiple' | 'star';

/** A scenario the host wrote or loaded from a file (game_service.scenario_service.CustomScenario). */
export interface CustomScenario {
  title: string;
  pitch: string;
  premise: string;
  weeks: number;
  kind: ScenarioGoal;
  target: number;
  start_budget: number;
  start_prestige: number;
  bankrupt_loses: boolean;
}

export interface ScenarioProgress {
  id: string;
  title: string;
  goal: string;
  pitch: string | null;
  kind: string;
  target: number;
  start_date: string;
  deadline: string;
  status: 'active' | 'won' | 'lost';
  result: string | null;
  finished_on: string | null;
  federation_name: string | null;
  current: number | null;
  fraction: number;
  days_left: number;
}

export type TalkApproach = 'praise' | 'listen' | 'promise_match' | 'promise_title_shot' | 'discuss_contract';

export interface BackstageTalk {
  id: string;
  wrestler_id: string;
  wrestler_name: string | null;
  talk_date: string;
  approach: TalkApproach;
  words: string | null;
  reply: string;
  voiced_by_ai: boolean;
  outcome: string;
  outcome_label: string;
  grievance: string | null;
  morale_change: number;
  promise_kind: 'match' | 'title_shot' | null;
  championship_id: string | null;
  championship_name: string | null;
  promise_deadline: string | null;
  promise_status: 'open' | 'kept' | 'broken' | 'void' | null;
  promise_closed_date: string | null;
}

export type IncidentKind = 'fight' | 'no_show' | 'prank' | 'refusal';
export type IncidentResponseKind = 'fine' | 'suspend' | 'talk' | 'storyline';

export interface BackstageIncident {
  id: string;
  kind: IncidentKind;
  label: string;
  wrestler: { id: string; name: string } | null;
  other: { id: string; name: string } | null;
  occurred_on: string;
  summary: string;
  status: 'open' | 'handled' | 'ignored' | 'void';
  response: IncidentResponseKind | null;
  handled_on: string | null;
  outcome: string | null;
  fine_amount: number | null;
  suspended_until: string | null;
  storyline_id: string | null;
  responses?: IncidentResponseKind[];
  fine_preview?: number;
  ignored_on?: string;
}

export interface FederationIncidents {
  federation_id: string;
  game_date: string;
  enabled: boolean;
  open: BackstageIncident[];
  recent: BackstageIncident[];
  suspend_weeks: [number, number];
}

export interface FederationTalks {
  federation_id: string;
  game_date: string;
  cooldown_days: number;
  roster: {
    wrestler_id: string;
    name: string;
    morale: number | null;
    contract_end: string | null;
    contract_talks: boolean;
    next_talk_date: string | null;
    open_promise: BackstageTalk | null;
  }[];
  titles: { id: string; name: string; holder_id: string | null }[];
  talks: BackstageTalk[];
}

export interface FederationRenewals {
  federation_id: string;
  open_count: number;
  renewals: ContractRenewal[];
}

// Deals between player promoters: loans and trades
export type DealStatus =
  | 'proposed' | 'awaiting_host' | 'active' | 'completed' | 'declined' | 'withdrawn' | 'expired' | 'void' | 'vetoed';

export interface DealWrestler {
  wrestler_id: string;
  name: string;
  salary_weekly?: number | null;
}

export interface PromoterDeal {
  id: string;
  kind: 'loan' | 'trade' | 'supershow';
  status: DealStatus;
  proposer: { federation_id: string; name: string };
  partner: { federation_id: string; name: string };
  you_proposed: boolean;
  can_answer: boolean;
  can_withdraw: boolean;
  waiting_on_host?: boolean;
  proposed_on: string;
  respond_by: string;
  decided_on: string | null;
  starts_on: string | null;
  ends_on: string | null;
  outcome: string | null;
  /** What an AI promoter said with an offer still waiting on you. */
  said?: string | null;
  with_ai?: boolean;
  loan?: {
    wrestler: DealWrestler;
    lender_federation_id: string;
    borrower_federation_id: string;
    weeks: number;
    fee: number;
    salary_weekly: number;
  };
  trade?: { give: DealWrestler[]; get: DealWrestler[]; cash: number };
  supershow?: {
    show_id: string;
    show_name: string;
    show_date: string;
    host_federation_id: string;
    guest_federation_id: string;
    guest_share: number;
    segments_each: number;
    gate: number | null;
    guest_cut: number | null;
    you_host: boolean;
  };
}

export interface DealableShow {
  show_id: string;
  name: string;
  game_date: string;
  segments_booked: number;
}

// A show two promoters book together: each books their own half of the card.
export interface JointShowInfo {
  deal_id: string;
  host: { federation_id: string; name: string };
  guest: { federation_id: string; name: string };
  guest_share: number;
  segments_each: number;
}

export interface DealableWrestler {
  wrestler_id: string;
  name: string;
  contract_end_date: string | null;
  max_loan_weeks: number;
}

export interface FederationDeals {
  federation_id: string;
  game_date: string;
  limits: {
    min_loan_weeks: number;
    max_loan_weeks: number;
    max_trade_each: number;
    respond_days: number;
    min_segments_each?: number;
    max_segments_each?: number;
    min_guest_share?: number;
    max_guest_share?: number;
  };
  roster: DealableWrestler[];
  shows?: DealableShow[];
  partners: { federation_id: string; name: string; is_ai?: boolean; roster: DealableWrestler[] }[];
  deals: PromoterDeal[];
  waiting_on_you: number;
}

export type DealProposal =
  | { kind: 'loan'; partner_federation_id: string; loan: { wrestler_id: string; weeks: number; fee: number } }
  | {
    kind: 'trade';
    partner_federation_id: string;
    trade: { give_wrestler_ids: string[]; get_wrestler_ids: string[]; cash: number };
  }
  | {
    kind: 'supershow';
    partner_federation_id: string;
    supershow: { show_id: string; guest_share: number; segments_each: number };
  };

// Career so far: a wrestler's compacted memories
export interface CareerMemory {
  id: string;
  tier: number;
  label: string;
  period_start: string;
  period_end: string;
  summary: string;
  salient: Record<string, unknown>;
  source: 'template' | 'llm' | 'player';
}

export interface WrestlerVoiceStyle {
  vocabulary: string;
  cadence: string;
  promo_tempo: string;
  speech_patterns: string[];
  catchphrases: string[];
}

export interface WrestlerBackstory {
  wrestling_motivation: string;
  pre_wrestling_career: string;
  origin_story: string;
  family_situation: string;
}

export interface WrestlerPersona {
  wrestler_id: string;
  name: string;
  voice_style: WrestlerVoiceStyle;
  backstory: WrestlerBackstory;
  options: {
    vocabularies: string[];
    cadences: string[];
    promo_tempos: string[];
    speech_patterns: string[];
  };
}

export interface WrestlerPersonaUpdate {
  voice_style?: Partial<WrestlerVoiceStyle>;
  backstory?: Partial<WrestlerBackstory>;
}

export interface CommentaryTeam {
  pbp: { name: string; style: 'measured' | 'excitable' | 'old-school' };
  color: { name: string; style: 'analytical' | 'bombastic' | 'dry'; lean: 'heel' | 'face' };
}

export interface CommentaryTeamResponse {
  federation_id: string;
  team: CommentaryTeam;
  pbp_styles: string[];
  color_styles: string[];
  leans: string[];
}

export interface CareerSoFar {
  wrestler_id: string;
  name: string;
  record: { wins: number; losses: number; draws: number; matches: number };
  years: CareerMemory[];
  months: CareerMemory[];
}

// Creative plan (booking vision) for the promoter's own federation
export type PushTier = 'main_event' | 'upper_midcard' | 'midcard' | 'lower_card' | 'jobber';
export type PlanStatus = 'penciled' | 'ink';
/** Injury or departure adaptation can also mark a planned storyline delayed or cancelled. */
export type CommentarySpeaker = 'pbp' | 'color';

export interface CommentaryLine {
  spot_index: number;
  speaker: CommentarySpeaker;
  name: string;
  line: string;
}

export interface MatchCommentary {
  source: 'llm' | 'template';
  team: {
    pbp: { name: string; style: string };
    color: { name: string; style: string; lean: 'heel' | 'face' };
  };
  intro: Omit<CommentaryLine, 'spot_index'>[];
  lines: CommentaryLine[];
  recap: string;
  /** A short written report, when the AI called the match. */
  report?: string | null;
  generated_date: string | null;
  /** Calls players wrote themselves, newest first. */
  guests?: GuestCall[];
}

export interface GuestCall {
  name: string;
  score: number;
  verdict: string;
  judge: 'rules' | 'llm';
  lines: { spot_index: number; line: string; score: number; note: string }[];
}

export interface BoothMoment { spot_index: number; is_finish: boolean; what: string }

export interface RevoiceView {
  matches: { match_id: string; title: string; state: 'written' | 'ready' | 'gone' }[];
  ready: number;
  blocked: string | null;
  price_usd: number;
}

export interface PlayByPlayResponse {
  spots?: Record<string, unknown>[];
  commentary?: MatchCommentary | null;
  story?: MatchStory | null;
  order?: MatchOrder | null;
  highlights_kept?: boolean;
}

export type StorylineStatus = PlanStatus | 'delayed' | 'cancelled';
export type PlannedStorylineType = 'feud' | 'championship_chase' | 'betrayal' | 'alliance';

export interface VisionTierWrestler {
  id: string;
  name: string;
  popularity: number;
  is_injured: boolean;
  direction: string | null;
  protected: boolean;
  weeks_at_tier: number;
  drift: 'hot' | 'cold' | null;
}

export interface VisionTier {
  tier: PushTier;
  label: string;
  expected_popularity: number;
  wrestlers: VisionTierWrestler[];
}

export interface VisionDriftWarning {
  wrestler_id: string;
  name: string;
  tier: PushTier;
  kind: 'hot' | 'cold';
  popularity: number;
  expected: number;
  message: string;
}

export interface VisionPerson { id: string; name: string | null }

export interface VisionTitlePipeline {
  championship_id: string;
  name: string;
  is_tag_team: boolean;
  division?: 'men' | 'women' | 'open';
  holder_id: string | null;
  holder_name: string | null;
  planned_reign_weeks: number | null;
  next_challengers: VisionPerson[];
}

export interface VisionPlannedStoryline {
  index: number;
  type: PlannedStorylineType | null;
  status: StorylineStatus | null;
  notes: string | null;
  wrestlers: VisionPerson[];
  target_ppv_id: string | null;
  target_ppv_name: string | null;
  target_ppv_date: string | null;
}

export interface VisionUpcomingPPV { id: string; name: string; scheduled_date: string; is_crown_jewel: boolean }

export interface VisionLogEntry { date: string | null; change: string; reason: string }

export interface FederationVision {
  federation_id: string;
  identity: string | null;
  long_term_goal: string | null;
  roster_size: number;
  min_roster: number;
  unplaced: VisionPerson[];
  tiers: VisionTier[];
  drift_warnings: VisionDriftWarning[];
  trajectories: { wrestler_id: string; name: string | null; direction: string | null; target_tier: string | null; notes: string | null; status: string | null }[];
  title_pipelines: VisionTitlePipeline[];
  planned_storylines: VisionPlannedStoryline[];
  upcoming_ppvs: VisionUpcomingPPV[];
  adaptation_log: VisionLogEntry[];
}

export interface PlannedStorylineInput {
  wrestler_ids: string[];
  type?: PlannedStorylineType;
  status?: StorylineStatus;
  notes?: string;
  target_ppv_id?: string | null;
}

export interface VisionUpdateInput {
  identity?: string;
  long_term_goal?: string;
  tiers?: Record<string, PushTier>;
  title_pipelines?: Record<string, { next_challengers?: string[]; planned_reign_weeks?: number | null }>;
  planned_storylines?: PlannedStorylineInput[];
}

export interface FederationIdentity {
  federation_id: string;
  name: string;
  identity: string | null;
  long_term_goal: string | null;
}

export interface WorldNewsArticle {
  id: string;
  headline: string;
  body: string;
  category: string;
  game_date: string;
  is_kayfabe: boolean;
  source: string;
  related_entities?: string[] | null;
}

export interface NewsQuery {
  limit?: number;
  category?: string;
  entityId?: string;
}

export type SocialPostType = 'kayfabe' | 'shoot' | 'worked_shoot' | 'personal';

export interface SocialPost {
  id: string;
  wrestler_id: string;
  wrestler_name: string | null;
  target_wrestler_id: string | null;
  target_wrestler_name: string | null;
  game_date: string;
  platform: string | null;
  post_type: SocialPostType;
  content: string;
  is_viral: boolean;
  fan_reaction: string | null;
  is_own: boolean;
  engagement: { engagement_score: number; controversy_level: number; popularity_impact: number } | null;
}

export interface SocialFeedPage {
  world_id: string;
  page: number;
  page_size: number;
  total: number;
  posts: SocialPost[];
}

export interface SocialFeedQuery {
  federationId?: string;
  wrestlerId?: string;
  postType?: SocialPostType;
  page?: number;
  pageSize?: number;
}

export interface FederationAudience {
  current: {
    total_population: number;
    total_merch_revenue: number;
    segments: Record<string, { population: number; satisfaction: number }>;
  } | null;
  shows: {
    id: string;
    name: string;
    game_date: string;
    audience_impact: {
      merch_revenue: number;
      segments: Record<string, { population_delta: number; satisfaction_delta: number }>;
      noticed?: string[];
    } | null;
  }[];
  next_cursor: string | null;
}

export type PlayerType = 'promoter' | 'wrestler' | 'manager';
export type ManagerStyle = 'scheming_manager' | 'corporate_suit' | 'flamboyant_mouthpiece' | 'enforcer_type' | 'old_school';

export interface Player {
  id: string;
  player_type: PlayerType;
  federation_id?: string;
  wrestler_id?: string;
}

export type ManagerSkill = 'mic_skill' | 'charisma' | 'cunning' | 'interference_skill';

export interface ManagerClient {
  id: string; name: string; popularity: number; morale: number | null; alignment: string; promotion: string | null;
  titles: string[]; contract_ends: string | null; cut: number; weekly: number; played: boolean; bond: number;
  talk_in: number; pitch_in: number;
}

export interface MyManager {
  manager: { id: string; name: string; alignment: string; archetype: string; catchphrase: string | null } & Record<ManagerSkill, number>;
  money: number; earned: number; standing: number; room: number;
  clients: ManagerClient[];
  waiting: { id: string; name: string; cut: number; date: string }[];
  lesson: { cost: number; wait: number; skills: ManagerSkill[] };
  cut: { min: number; max: number; fair: number };
  log: { date: string; text: string }[];
}

export interface ManagerProspect {
  id: string; name: string; popularity: number; alignment: string; mic_skill: number; promotion: string | null;
  played: boolean; odds: string; ask_in: number;
}

export interface ManagerOffer {
  manager_id: string; name: string; cut: number; date: string; mic_skill: number; charisma: number; standing: number;
}

export interface ScoutTrip {
  status: 'out' | 'back' | 'spotted' | 'nothing'; show_id: string; show: string; date: string; rival: string; who: string;
  lines?: string[]; names?: { id: string; name: string; why: string }[];
}

export interface ShowScouts {
  cost: number; out: ScoutTrip | null; reports: ScoutTrip[];
  shows: { show_id: string; name: string; promotion: string; date: string }[];
  people: { wrestler_id: string; name: string; hears: number; spotted: number }[];
}

export type ManagerMove = { text: string; reason?: string; me: MyManager };

export interface WrestlerGoal {
  id: number;
  goal_type: string;
  progress: number;
}

export interface CareerHubFederation {
  id: string;
  name: string;
  short_name?: string | null;
  prestige: number;
}

export interface CareerHubContract {
  id: string;
  status: string;
  salary_weekly: number;
  start_date: string;
  end_date?: string | null;
  is_exclusive: boolean;
}

export interface CareerHubChampionship {
  id: string;
  name: string;
  prestige: number;
  defenses: number;
}

export interface CareerHubRival {
  id: string;
  name: string;
}

export interface CareerHubStoryline {
  id: string;
  name: string;
  storyline_type: string;
  status: string;
  heat: number;
  rivals: CareerHubRival[];
}

export interface CareerHubShow {
  id: string;
  name: string;
  show_type: string;
  game_date: string;
  venue?: string | null;
  is_booked: boolean;
  match_id?: string | null;
  opponents: string[];
}

export interface CareerHubPromoEvent {
  id: number;
  game_date: string;
  description: string;
}

export interface CareerHubResponse {
  wrestler_id: string;
  federation: CareerHubFederation | null;
  contract: CareerHubContract | null;
  championships: CareerHubChampionship[];
  win_loss: { wins: number; losses: number; draws: number };
  active_storylines: CareerHubStoryline[];
  upcoming_shows: CareerHubShow[];
  recent_promos: CareerHubPromoEvent[];
}

export interface PlayerOptions {
  player_type: PlayerType;
  /** A promoter who works for somebody else's promotion. */
  hired?: boolean;
  manager_name?: string;
  manager_gender?: 'male' | 'female' | 'non_binary';
  manager_alignment?: string;
  manager_archetype?: ManagerStyle;
  manager_catchphrase?: string;
  federation_name?: string;
  federation_description?: string;
  wrestler_name?: string;
  wrestler_gimmick?: string;
  wrestler_alignment?: string;
  wrestler_style?: string;
  wrestler_gender?: 'male' | 'female' | 'non_binary';
}

export interface PlayerCreateData extends PlayerOptions {
  world_id: string;
  invite_code?: string;
}

export interface ShowSummary {
  id: string;
  name: string;
  show_type: string;
  venue: string | null;
  region?: string | null;
  venue_cost?: number | null;
  capacity: number;
  attendance: number | null;
  game_date: string;
  is_completed: boolean;
  is_canceled: boolean;
  overall_rating: number | null;
  tv_rating: number | null;
  gate_revenue: number | null;
  ppv_buys: number | null;
  federation_id: string;
  federation_name: string;
  /** Booked segments, not counting empty preset slots. 0 means the card is empty. */
  booked_segments?: number;
  /** Viewers segment by segment on a TV show that has run. */
  quarter_hours?: QuarterHourPoint[] | null;
}

/** A pairing tried at a house show, and whether it is ready for TV. */
export interface HousePairing {
  match_id: string;
  wrestler_ids: string[];
  wrestlers: string[];
  rating: number | null;
  verdict: string;
}

/** What a house show told you. Money stays out of it. */
export interface HouseShowReport {
  region: string | null;
  rust_shaken_off: string[];
  pairings: HousePairing[];
}

export interface QuarterHourPoint {
  segment_id: string;
  position: number;
  label: string;
  segment_type: string;
  minute: number;
  viewers: number;
  delta: number;
  change: number;
  mark?: 'gained_most' | 'lost_most' | null;
}

type FederationShow = Omit<ShowSummary, 'ppv_buys' | 'federation_name'>;

export interface SlotFormat {
  match_type: string | null;
}

export interface ShowPreset extends Pick<ShowSummary, 'id' | 'name' | 'show_type' | 'venue' | 'region' | 'capacity'> {
  slots: (SlotFormat & { segment_type: string; position: number; planned_duration_minutes: number })[];
}

export interface VenueMarket {
  region: string;
  regional_strength: number;
  is_home_region: boolean;
  crowd_memory?: { show: string; rating: number; date: string; days_ago: number; fill_change: number } | null;
  /** Shows in this region in the 30 days before; past the free ones, each thins the crowd. */
  saturation?: { region: string; shows: number; free: number; fill_change: number } | null;
  /** Your wrestlers this crowd has adopted. */
  favorites?: string[];
  tiers: {
    tier: string;
    min_capacity: number;
    suggested_capacity: number;
    venue_cost: number;
    venues: string[];
  }[];
}

export type TournamentFormat = 'single_elimination' | 'double_elimination' | 'round_robin';

export interface TournamentSummary {
  tournament_id: string;
  name: string;
  format: TournamentFormat;
  is_complete: boolean;
  participant_count: number;
}

export interface TournamentBout {
  match_id: string;
  stage: string;
  round_number: number;
  match_number: number;
  active: boolean;
  status: 'waiting' | 'ready' | 'booked' | 'completed' | 'bye' | 'skipped';
  participant_a_id: string | null;
  participant_b_id: string | null;
  entrant_ids?: string[];
  winner_id: string | null;
  show_id?: string;
  show_name?: string;
  show_date?: string;
  last_outcome?: 'decisive' | 'draw' | 'forfeit' | 'double_forfeit' | 'did_not_run' | null;
}

export interface Tournament extends TournamentSummary {
  winner_id: string | null;
  participants: { wrestler_id: string; name: string; seed: number }[];
  bouts: TournamentBout[];
  standings?: { wrestler_id: string; name: string; wins: number; draws: number; losses: number; points: number }[];
}

export interface Championship {
  id: string;
  name: string;
  division?: string;
  is_tag_team?: boolean;
  weight_class?: string | null;
  current_holder_id: string | null;
  current_holder2_id?: string | null;
  current_holder_team_id?: string | null;
  current_holder_team_name?: string | null;
  holder_name?: string | null;
  holder2_name?: string | null;
  prestige: number;
  prestige_label?: string;
  defenses: number;
  /** Who may wrestle for it, like "up to 205 lbs"; null when anyone can. */
  weight_limit?: string | null;
}

export interface ChampionshipReign {
  id: number;
  wrestler_id: string;
  wrestler_name: string | null;
  wrestler2_id?: string | null;
  wrestler2_name?: string | null;
  tag_team_id?: string | null;
  tag_team_name?: string | null;
  reign_start: string;
  reign_end: string | null;
  defenses: number;
  how_won?: string | null;
  how_lost?: string | null;
}

export interface StatRange { low: number; high: number }
export interface ScoutingReport {
  level: number; max_level: number; exact: boolean; next_cost: number | null;
  stats: Record<string, StatRange>; ring: StatRange;
}
export interface ScoutingProspect {
  wrestler_id: string;
  wrestler_name: string;
  status: 'free_agent' | 'signed' | 'inactive';
  signed_federation_name: string | null;
  scout_level?: number;
  report?: ScoutingReport | null;
}

export type ShowStatus = 'all' | 'completed' | 'upcoming';

export interface PPVCalendarEntry {
  id: string;
  name: string;
  federation_id: string;
  federation_name: string;
  scheduled_date: string;
  theme: string | null;
  announced_matches: { wrestler_names: string[]; match_type: string; is_main_event: boolean }[];
}

export interface PPVCalendar {
  current_game_date: string;
  events: PPVCalendarEntry[];
}

interface PPVCalendarEdit {
  name: string;
  scheduled_date: string;
}

interface PPVCalendarCreate extends PPVCalendarEdit {
  theme: string;
}

interface MatchupHistory {
  total_matches: number;
  a_wins: number;
  b_wins: number;
  draws: number;
  other_wins: number;
  avg_match_rating: number;
  best_match_rating: number;
}

export interface WorldAnalyticsSummary {
  world_id: string;
  name: string;
  game_date: string;
  tick: number;
  federations: number;
  wrestlers: number;
  active_contracts: number;
  shows_completed: number;
  total_matches: number;
  active_storylines: number;
  error?: string;
}

export interface FederationHealthAnalytics {
  federation_id: string;
  name: string;
  roster_count: number;
  balance: number;
  shows_completed: number;
  avg_show_rating: number;
  avg_tv_rating: number;
  avg_gate_revenue: number;
  total_gate_revenue: number;
}

export interface MatchQualityDistribution {
  total_matches: number;
  avg_rating?: number;
  min_rating?: number;
  max_rating?: number;
  distribution: Record<string, number>;
}

export type LeaderboardMetric = 'win_rate' | 'avg_match_rating' | 'total_matches' | 'wins';

export interface LeaderboardEntry {
  wrestler_id: string;
  name: string;
  total_matches: number;
  wins: number;
  win_rate: number;
  avg_match_rating: number;
}

export interface WrestlerRecentMatch {
  match_id: string;
  match_type: string;
  result: 'win' | 'loss' | 'draw';
  rating: number | null;
  crowd_heat: number | null;
}

export interface WrestlerPerformanceAnalytics {
  wrestler_id: string;
  name: string;
  total_matches: number;
  wins: number;
  losses: number;
  draws: number;
  win_rate: number;
  avg_match_rating: number;
  best_match_rating: number;
  recent_matches: WrestlerRecentMatch[];
}

export interface ServerLLMUsageSummary {
  request_count?: number;
  total_prompt_tokens?: number;
  total_completion_tokens?: number;
  total_tokens?: number;
  total_cost_usd?: number;
  lifetime_request_count?: number;
  lifetime_cost_usd?: number;
  soft_limit_usd?: number;
  hard_limit_usd?: number;
  is_over_soft_limit?: boolean;
  total_calls?: number;
  total_cost?: number;
  error?: string;
}

interface WorldShowsPage {
  shows: ShowSummary[];
  counts: Record<ShowStatus, number>;
}

export interface SchedulerStatus {
  running: boolean;
  interval_seconds: number;
  ticks_completed: number;
  last_tick_at: string | null;
  paused_worlds: string[];
  recent_errors: string[];
}

export interface SnapshotMeta {
  snapshot_id: string;
  world_id: string;
  world_name: string;
  name: string;
  game_date: string;
  tick: number;
  description: string;
  snapshot_type: string;
  created_at: string;
  size_bytes: number;
  table_counts: Record<string, number>;
}

export interface TapeSize {
  replies: number;
  days: number;
  text_bytes: number;
}

export interface SnapshotRestoreResult {
  world_id: string;
  world_name: string;
  original_world_id: string;
  game_date: string;
  tables_restored: string[];
  is_branch: boolean;
  player: (Player & { user_id?: string; world_id: string }) | null;
  seed?: number | null;
  seed_mode?: BranchSeedMode;
}

export type DreamFormat = 'singles' | 'triple_threat' | 'fatal_four_way' | 'tag_team' | 'i_quit'
  | 'last_man_standing' | 'cage';

export interface DreamSource {
  world_id: string;
  name: string;
  game_date: string;
  this_world: boolean;
  source: string;
  checkpoints: { source: string; snapshot_id: string; name: string; game_date: string }[];
}

export interface DreamEntrant {
  key: string;
  name: string;
  label: string;
  source: string;
  world_id: string;
  snapshot_id: string | null;
  wrestler_id: string;
  as_of: string | null;
  team: number | null;
}

export interface DreamMatch {
  id: string;
  world_id: string;
  game_date: string | null;
  match_type: DreamFormat;
  label: string;
  entrants: DreamEntrant[];
  winner_keys: string[];
  finish_type: string | null;
  finish_description: string | null;
  match_rating: number | null;
  duration_minutes: number | null;
  result: string;
  order: Record<string, unknown> | null;
  created_at: string | null;
  spots?: { tick: number; attacker: string; defender: string; move: string; description: string;
    is_finish: boolean; is_near_fall: boolean; is_finisher: boolean }[];
}

export interface DreamPick { match_type: DreamFormat; entrants: { source: string; wrestler_id: string }[] }

export interface Supercard { rating: number; flow: number; crowd: number; stadium: number; matches: DreamMatch[] }

export interface DreamMatchesView {
  formats: { key: DreamFormat; label: string; size: number }[];
  sources: DreamSource[];
  history: DreamMatch[];
}

export interface DreamRoster {
  source: string;
  label: string;
  as_of: string | null;
  wrestlers: { id: string; name: string; gender: string | null; is_active: boolean }[];
}

/** One of the user's other worlds, for the timeline compare picker. */
export interface RelatedTimeline {
  world_id: string;
  name: string;
  game_date: string;
  /** True when it shares this world's first world (lined up by id, not name). */
  related: boolean;
  branched_at_date: string | null;
  split_date: string | null;
}

export interface TimelineRecord {
  wins: number;
  losses: number;
  draws: number;
}

export interface FederationFinances {
  budget: number;
  momentum: number;
  market_share: number;
}

export interface TimelineComparison {
  world_a: { id: string; name: string; game_date: string };
  world_b: { id: string; name: string; game_date: string };
  origin_world_id: string | null;
  matched_by: 'lineage' | 'name';
  split_date: string | null;
  warnings: string[];
  first_divergence: {
    date: string;
    show: string;
    kind: 'winner' | 'card';
    a: string | null;
    b: string | null;
  } | null;
  champions: {
    title: string;
    a: string | null;
    b: string | null;
    in_a: boolean;
    in_b: boolean;
    same: boolean;
  }[];
  title_changes: Record<'a' | 'b', { date: string; title: string; champion: string }[]>;
  most_popular: Record<'a' | 'b', { name: string; popularity: number }[]>;
  feuds: Record<'a' | 'b', { name: string; heat: number; wrestlers: string[] }[]>;
  federations: { name: string; a: FederationFinances | null; b: FederationFinances | null }[];
  records: { name: string; a: TimelineRecord; b: TimelineRecord }[];
  big_moments: Record<'only_in_a' | 'only_in_b', { date: string; description: string }[]>;
  recap: string;
}

/** replay: the branch keeps the world's seed. alternate: a new seed (given or random). */
export type BranchSeedMode = 'replay' | 'alternate';

export interface BranchSeedChoice {
  mode: BranchSeedMode;
  seed?: number;
}

export type LLMMode = 'off' | 'key_moments' | 'full';

export interface LLMSettings {
  mode: LLMMode;
  daily_budget_usd: number | null;
  overrides: Record<string, boolean>;
  /** Which pay-per-views part of the daily budget is saved for. */
  big_nights?: BigNights;
  big_night_share?: number;
}

export type BigNights = 'yours' | 'all' | 'none';

export interface LLMSettingsUpdate {
  mode?: LLMMode;
  daily_budget_usd?: number;
  clear_daily_budget?: boolean;
  overrides?: Record<string, boolean>;
  big_nights?: BigNights;
}

export interface LLMSettingsResponse {
  world_id: string;
  settings: LLMSettings;
  modes: LLMMode[];
  features: string[];
  key_moment_features: string[];
  server_enabled: boolean;
}

export interface LLMProviderProbe {
  provider: string;
  model: string;
  configured: boolean;
  reachable: boolean;
  latency_ms: number | null;
  detail: string | null;
}

export interface LLMTestResult {
  world_id: string;
  server_enabled: boolean;
  configured_provider: string;
  active_provider: string | null;
  ok: boolean;
  providers: LLMProviderProbe[];
}

export interface LLMUsageDay {
  date: string;
  calls: number;
  cost_usd: number;
  refused_calls?: number;
  by_feature: Record<string, { calls: number; cost_usd: number }>;
  /** Calls to a model the price table doesn't know, charged at its top rate. */
  unpriced_calls?: number;
  unpriced_models?: string[];
}

export interface LLMUsageReport {
  world_id: string;
  settings: LLMSettings;
  server_enabled: boolean;
  provider: { available: boolean; provider?: string; reason?: string; detail?: string };
  using_templates: boolean;
  /** The most one world may spend a day on this server; null when that's up to its host. */
  world_budget_max_usd?: number | null;
  /** The whole server has spent its AI budget for today. */
  server_budget_reached?: boolean;
  today: LLMUsageDay & {
    budget_usd: number | null;
    remaining_usd: number | null;
    budget_reached: boolean;
    /** Kept back for a big show within the next week of the game. */
    held_usd?: number;
    big_night?: { name: string; date: string } | null;
  };
  history: LLMUsageDay[];
  /** Date the server's LLM price table was last checked (YYYY-MM-DD). */
  prices_checked?: string | null;
}

export interface PlayerAction {
  id: string;
  action_type: string;
  action_data: Record<string, unknown>;
  status: string;
  result: Record<string, unknown> | null;
  submitted_at: string;
  processed_at: string | null;
}

export type InviteRole = 'player' | 'watch';

export interface WorldInvite {
  id: string;
  world_id: string;
  code: string;
  expires_at: string;
  max_uses: number;
  uses: number;
  revoked_at: string | null;
  created_at: string | null;
  state: 'open' | 'used' | 'expired' | 'revoked';
  role: InviteRole;
}

/** What an invite link opens, before anyone uses it. */
export interface InvitePreview {
  code: string;
  world_id: string;
  world_name: string;
  current_game_date: string | null;
  role: InviteRole;
  state: WorldInvite['state'];
  expires_at: string;
  /** Set when you're already in this world. */
  you: 'host' | 'player' | 'watching' | null;
}

export interface TurnPlayer {
  name: string;
  player_type: string;
  is_host: boolean;
  ready: boolean;
  days: number | null;
  is_you: boolean;
}

export type TickMode = 'host' | 'ready';

export interface TurnStatus {
  world_id: string;
  shared: boolean;
  tick_mode: TickMode;
  current_tick: number;
  current_game_date: string;
  is_host: boolean;
  can_advance: boolean;
  you_are_ready: boolean;
  players: TurnPlayer[];
  /** Shared worlds only: the world moves on by itself at this deadline. */
  league_clock?: LeagueClock | null;
}

export interface LeagueRules {
  on: boolean;
  salary_cap: number | null;
  roster_min: number;
  roster_max: number;
  deadline: string | null;
  host_veto: boolean;
  /** A star whose deal runs out goes to a sealed-bid night. */
  sealed_bids?: boolean;
  /** Newcomers are picked in turn each January, worst record first. */
  rookie_draft?: boolean;
}

export interface MagazineIssue {
  month: string; title: string; number: number;
  cover: { kind: string; headline: string; line: string; stars: number | null; wrestler_id: string | null };
  top: { rank: number; wrestler_id: string; name: string; federation: string | null; wins: number; losses: number; draws: number; last: number | null }[];
  interview: { wrestler_id: string; name: string; asked: { q: string; a: string }[] } | null;
  letters: { from: string; text: string }[];
  month_in_numbers: { shows: number; title_changes: number; signings: number };
}

/** A filmed match: the stories with how well each suits these people, and the places. */
export interface CinematicOptions {
  stories: { id: string; label: string; wants: string; fit: string }[];
  places: { id: string; label: string; cost: number; suits: string[] }[];
  shown_lately: number;
}

export interface RoadAgent {
  id: string; name: string; speciality: string; label: string; suits: string; reads: number; worth: number; retired: boolean;
}
export interface RoadAgents {
  agents: RoadAgent[]; candidates: RoadAgent[]; most: number; wage: number; a_night: number;
  matches: { match_id: string; names: string[]; agent_id: string | null; suited: string[] }[];
}

export interface SecondCareers {
  asking: { id: string; name: string; answer_by: string; jobs: { id: string; label: string }[] }[];
  working: { id: string; name: string; job: string; since: string }[];
}

export interface MyStars { match_id: string; yours: number | null; game: number | null; average: number | null; raters: number }
export interface MyStarRow {
  match_id: string; show_id: string; show: string; date: string; names: string[]; yours: number; game: number | null; apart: number | null;
}
export interface MyStarList { count: number; lean: number | null; favorites: MyStarRow[]; arguments: MyStarRow[] }

/** How a promo was said, timed in the browser. No sound is kept or sent to the game. */
export interface SpokenDelivery { seconds: number; pauses: number }

export interface Rings {
  ring: string; cost: number; roster: number; again: string | null;
  rings: { id: string; label: string; about: string; helps: string[]; hurts: string[]; better_for: number; worse_for: number }[];
}

export interface BenefitView {
  benefit: { for: string; given: number | null } | null; possible: boolean; wait_until: string | null;
  hurt: { id: string; name: string }[]; causes: { id: string; label: string }[];
}

export interface Sandbox {
  since: string | null; why_not: string | null; stats: string[];
  promotions: { id: string; name: string; budget: number; prestige: number | null }[];
  wrestlers: { id: string; name: string; popularity: number | null; morale: number | null; condition: number | null; injured: boolean;
    contract_ends: string | null; stats: Record<string, number | null> }[];
}

/** A year's race: each week's most popular wrestlers and most prestigious promotions, as [id, value], best first. */
export interface Motion {
  years: string[]; year: string | null; names: Record<string, string>;
  weeks: { date: string; people: [string, number][]; promotions: [string, number][] }[];
}

export interface Contest {
  federation_id: string; federation: string; title: string; status: 'on' | 'over'; week: number; closes: string | null;
  started: string; again: string; challenge: { name: string; tests: string } | null; bottom: string[];
  your_vote: string | null; saved: boolean; save: string | null; winner: string | null; story: string[];
  hopefuls: { id: string; name: string; age: number; style: string; out: number | null; score: number | null }[];
}

export interface ContestPage { contests: Contest[]; weekly_cost: number; hopefuls: number; salary: number }

export interface RookieDraft {
  on: boolean; rounds: number; salary: number; years: number; night: string | null; ranked: boolean; in_it: boolean;
  class: { id: string; name: string; age: number; gender: string; style: string; low: number; high: number; talks: string }[];
  order: string[];
  last: { year: number; picks: { pick: number; federation: string; name: string | null; wrestler_id: string | null }[]; undrafted: string[] } | null;
}

export interface SealedBids {
  on: boolean; star: number; days: number;
  weeks: { min: number; max: number; usual: number };
  open: { wrestler_id: string; name: string; night: string; popularity: number | null; worth: number;
    yours: { salary: number; weeks: number } | null }[];
  past: { wrestler_id: string; name: string; date: string; bids: number; winner: string | null }[];
}

export interface LeagueTeam {
  federation_id: string;
  name: string;
  roster: number;
  yours: boolean;
  payroll: number | null;
  cap_room: number | null;
}

export interface LeagueLogEntry {
  date: string;
  kind: string;
  text: string;
  federation_ids: string[];
}

export interface LeagueHostDeal {
  id: string;
  kind: 'loan' | 'trade';
  agreed_on: string | null;
  proposer: string;
  partner: string;
  loan?: { wrestler: string; weeks: number; fee: number; to: string | null };
  trade?: { give: string[]; get: string[]; cash: number };
}

export interface LeagueView {
  shared: boolean;
  rules: LeagueRules;
  is_host: boolean;
  deadline_passed: boolean;
  teams: LeagueTeam[];
  log: LeagueLogEntry[];
  awaiting_host: LeagueHostDeal[];
}

export interface LeagueClock {
  on: boolean;
  every_hours: number;
  days: number;
  next_at: string | null;
  seconds_left: number | null;
}

export interface LeagueClockSettings {
  on: boolean;
  every_hours?: number;
  days?: number;
}

export interface ReadyResult {
  advanced: boolean;
  tick: unknown;
  turn: TurnStatus;
}

export interface Spectator {
  user_id: string;
  username: string | null;
  since: string | null;
  is_you: boolean;
}

export interface WatchedWorld {
  world_id: string;
  name: string;
  current_game_date: string;
  since: string | null;
}

export interface WarPromotion {
  federation_id: string;
  name: string;
  short_name: string | null;
  player_run: boolean;
  is_yours: boolean;
  market_share: number;
  momentum: number;
  prestige: number;
  shows: number;
  average_rating: number | null;
  average_tv_rating: number | null;
  weeks_won: number;
  best_show: { show_id: string; name: string; game_date: string; rating: number } | null;
}

export interface WarHeadToHead {
  federation_id: string;
  name: string;
  wins: number;
  opponent_id: string;
  opponent_name: string;
  losses: number;
  ties: number;
}

export interface WarWeek {
  week_of: string;
  winner_federation_id: string | null;
  ratings: { federation_id: string; name: string; average_rating: number }[];
}

export interface PromotionWar {
  world_id: string;
  game_date: string;
  since: string;
  weeks: number;
  promotions: WarPromotion[];
  head_to_head: WarHeadToHead[];
  recent_weeks: WarWeek[];
}

const API_BASE = '/game';

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const AUTH_NO_REFRESH_PATHS = new Set([
  `${API_BASE}/auth/login`,
  `${API_BASE}/auth/register`,
  `${API_BASE}/auth/refresh`,
]);

/** Fired when a new access token replaces an expired one, so the live feed can reconnect with it. */
export const SESSION_REFRESHED = 'llmfed:session-refreshed';

/** Fired when a signed-in session cannot be renewed after a 401 and must sign out. */
export const SESSION_EXPIRED = 'llmfed:session-expired';

function getToken(): string | null {
  return localStorage.getItem('token');
}

export function saveSession(session: { access_token: string; refresh_token?: string }): void {
  if (typeof localStorage.setItem === 'function') {
    localStorage.setItem('token', session.access_token);
    if (session.refresh_token) localStorage.setItem('refreshToken', session.refresh_token);
    else if (typeof localStorage.removeItem === 'function') localStorage.removeItem('refreshToken');
  }
}

export function clearSession(): void {
  if (typeof localStorage.removeItem === 'function') {
    localStorage.removeItem('token');
    localStorage.removeItem('refreshToken');
  }
}

let refreshing: Promise<boolean> | null = null;

/** Swap the refresh token for a new pair. Calls that expire together share one swap. */
function refreshSession(): Promise<boolean> {
  refreshing ??= (async () => {
    const refreshToken = localStorage.getItem('refreshToken');
    if (!refreshToken) return false;
    const res = await fetch(`${API_BASE}/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (!res.ok) {
      if (res.status === 401) {
        clearSession();
        globalThis.dispatchEvent?.(new Event(SESSION_EXPIRED));
      }
      return false;
    }
    const renewed = await res.json();
    // Somebody else may have been signed in on this device meanwhile (a hot seat passed on).
    if (localStorage.getItem('refreshToken') !== refreshToken) return false;
    saveSession(renewed);
    globalThis.dispatchEvent?.(new Event(SESSION_REFRESHED));
    return true;
  })().catch(() => false).finally(() => { refreshing = null; });
  return refreshing;
}

/** A signed-in call. An access token lasts 30 minutes; an expired one is renewed and the call made once more. */
async function signedFetch(path: string, options: RequestInit = {}): Promise<Response> {
  // A call made as somebody else, like seating the next player on this device, isn't this session's to renew.
  if ((options.headers as Record<string, string> | undefined)?.Authorization) return fetch(path, options);
  let sent: string | null = null;
  const send = () => {
    const token = sent = getToken();
    const headers = { ...(options.headers as Record<string, string> || {}) };
    if (token) headers['Authorization'] = `Bearer ${token}`;
    return fetch(path, { ...options, headers });
  };
  const res = await send();
  if (res.status !== 401 || !sent || AUTH_NO_REFRESH_PATHS.has(path.split('?')[0])) return res;
  // Another call may have renewed the sign-in while this one was on its way.
  if (getToken() !== sent) return send();
  if (!localStorage.getItem('refreshToken')) {
    clearSession();
    globalThis.dispatchEvent?.(new Event(SESSION_EXPIRED));
    return res;
  }
  return await refreshSession() ? send() : res;
}

async function requestJson<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options.headers as Record<string, string> || {}),
  };

  const res = await signedFetch(path, { ...options, headers });

  if (!res.ok) {
    const body: { detail?: unknown; message?: unknown } | null = await res.json().catch(() => null);
    const message = [body?.detail, body?.message, res.statusText]
      .find((value): value is string => typeof value === 'string' && value.length > 0);
    throw new ApiError(res.status, message || `HTTP ${res.status}`);
  }

  if (res.status === 204) return undefined as T;
  return res.json();
}

function request<T>(path: string, options?: RequestInit): Promise<T> {
  return requestJson<T>(`${API_BASE}${path}`, options);
}

async function requestText(path: string, signal?: AbortSignal): Promise<string> {
  const res = await signedFetch(`${API_BASE}${path}`, { signal });
  if (!res.ok) {
    const body: { detail?: unknown; message?: unknown } | null = await res.json().catch(() => null);
    const message = [body?.detail, body?.message, res.statusText]
      .find((value): value is string => typeof value === 'string' && value.length > 0);
    throw new ApiError(res.status, message || `HTTP ${res.status}`);
  }
  return res.text();
}

export type ExportKind = 'roster' | 'results' | 'shows';

const tournamentPath = (worldId: string, fedId: string) =>
  `/worlds/${worldId}/federations/${fedId}/tournaments`;

// Auth
export type ContractClause = 'creative_control' | 'title_guarantee' | 'no_trade';
export type AngleKind = 'backstage' | 'interview' | 'attack' | 'betrayal' | 'signing' | 'celebration';

export const api = {
  getSignupRules: (signal?: AbortSignal) => request<{ code_required: boolean }>('/auth/signup', { signal }),

  register: (data: { email: string; username: string; password: string; display_name?: string; signup_code?: string }) =>
    request<{ access_token: string; refresh_token?: string; user: User }>('/auth/register', {
      method: 'POST', body: JSON.stringify(data),
    }),

  login: (data: { username: string; password: string }) =>
    request<{ access_token: string; refresh_token?: string; user: User }>('/auth/login', {
      method: 'POST', body: JSON.stringify(data),
    }),

  refreshToken: (refreshToken: string) =>
    request<{ access_token: string; refresh_token: string; token_type: string }>('/auth/refresh', {
      method: 'POST', body: JSON.stringify({ refresh_token: refreshToken }),
    }),

  changePassword: (data: { current_password: string; new_password: string }) =>
    request<{ access_token: string; refresh_token?: string; user: User }>('/auth/password', {
      method: 'POST', body: JSON.stringify(data),
    }),

  resetPassword: (data: { code: string; new_password: string }) =>
    request<{ access_token: string; refresh_token?: string; user: User }>('/auth/password/reset', {
      method: 'POST', body: JSON.stringify(data),
    }),

  getMe: (signal?: AbortSignal) => request<User>('/auth/me', { signal }),

  generateApiKey: () =>
    request<{ api_key: string; message: string }>('/auth/api-key', { method: 'POST' }),

  revokeApiKey: () =>
    request<{ message: string }>('/auth/api-key', { method: 'DELETE' }),

  // Worlds
  createNewGame: (data: {
    world: {
      name: string; is_multiplayer?: boolean; max_players?: number; premise?: string; scenario?: string;
      custom_scenario?: CustomScenario; history_years?: number; world_config?: Record<string, unknown>;
    };
    player: PlayerOptions;
  }) =>
    request<Player & { world_id: string }>('/new-game', { method: 'POST', body: JSON.stringify(data) }),

  listScenarios: (signal?: AbortSignal) =>
    request<ScenarioInfo[]>('/scenarios', { signal }),

  getCampaign: (worldId: string, signal?: AbortSignal) =>
    request<{ campaign: Campaign | null }>(`/worlds/${encodeURIComponent(worldId)}/campaign`, { signal }),

  continueCampaign: (worldId: string, wrestlerIds: string[]) =>
    request<Player & { world_id: string }>(`/worlds/${encodeURIComponent(worldId)}/campaign/next`,
      { method: 'POST', body: JSON.stringify({ wrestler_ids: wrestlerIds }) }),

  getWorldScenario: (worldId: string, signal?: AbortSignal) =>
    request<{ scenario: ScenarioProgress | null }>(`/worlds/${encodeURIComponent(worldId)}/scenario`, { signal }),

  createWorld: (data: { name: string; description?: string; is_multiplayer?: boolean }) =>
    request<World>('/worlds', { method: 'POST', body: JSON.stringify(data) }),

  getWorld: (worldId: string, signal?: AbortSignal) =>
    request<World>(`/worlds/${worldId}`, { signal }),

  getMyPlayer: (worldId: string, asToken?: string) =>
    request<Player>(`/worlds/${worldId}/my-player`, asToken ? { headers: { Authorization: `Bearer ${asToken}` } } : undefined),

  // Players
  createPlayer: (data: PlayerCreateData) =>
    request<Player>('/players', { method: 'POST', body: JSON.stringify(data) }),

  // Federations
  listFederations: (worldId: string) =>
    request<{ id: string; name: string }[]>(`/worlds/${worldId}/federations`),

  getFederation: (fedId: string) =>
    request<any>(`/federations/${fedId}`),

  getFederationAudience: (worldId: string, federationId: string, cursor?: string) =>
    request<FederationAudience>(`/worlds/${worldId}/federations/${federationId}/audience${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ''}`),

  getFederationAudienceCurrent: (worldId: string, federationId: string) =>
    request<FederationAudience['current']>(`/worlds/${worldId}/federations/${federationId}/audience/current`),

  getRoster: (fedId: string) =>
    request<any[]>(`/federations/${fedId}/roster`),

  getMerch: (fedId: string, signal?: AbortSignal) =>
    request<MerchReport>(`/federations/${encodeURIComponent(fedId)}/merch`, { signal }),

  setInjuryPlan: (fedId: string, wrestlerId: string, plan: 'rest' | 'rush' | 'write_off', blamedId?: string) =>
    request<InjuryPlanResult>(`/federations/${fedId}/injuries/${encodeURIComponent(wrestlerId)}`, {
      method: 'POST', body: JSON.stringify({ plan, blamed_id: blamedId || null }),
    }),

  getScoutingShortlist: (fedId: string) =>
    request<ScoutingProspect[]>(`/federations/${fedId}/scouting-shortlist`),

  starProspect: (fedId: string, wrestlerId: string) =>
    request<void>(`/federations/${fedId}/scouting-shortlist`, {
      method: 'POST', body: JSON.stringify({ wrestler_id: wrestlerId }),
    }),

  scoutProspect: (fedId: string, wrestlerId: string) =>
    request<ScoutingReport>(`/federations/${fedId}/scouting-shortlist/${encodeURIComponent(wrestlerId)}/scout`, {
      method: 'POST',
    }),

  unstarProspect: (fedId: string, wrestlerId: string) =>
    request<void>(`/federations/${fedId}/scouting-shortlist/${wrestlerId}`, { method: 'DELETE' }),

  getTalentMarket: (worldId: string, fedId: string) =>
    request<TalentMarket>(`/worlds/${worldId}/federations/${fedId}/talent-offers`),

  makeTalentOffer: (worldId: string, fedId: string, terms: TalentOfferTerms) =>
    request<TalentOffer>(`/worlds/${worldId}/federations/${fedId}/talent-offers`, {
      method: 'POST', body: JSON.stringify(terms),
    }),

  getChampionships: (fedId: string) =>
    request<Championship[]>(`/federations/${fedId}/championships`),

  getChampionshipHistory: (championshipId: string, signal?: AbortSignal) =>
    request<ChampionshipReign[]>(`/championships/${championshipId}/history`, { signal }),

  getShows: (fedId: string, limit = 20, order?: 'booking') =>
    request<FederationShow[]>(`/federations/${fedId}/shows?limit=${limit}${order ? `&order=${order}` : ''}`),

  listTournaments: (worldId: string, fedId: string, offset: number) =>
    request<TournamentSummary[]>(`${tournamentPath(worldId, fedId)}?offset=${offset}`),

  getTournament: (worldId: string, fedId: string, id: string, signal?: AbortSignal) =>
    request<Tournament>(`${tournamentPath(worldId, fedId)}/${id}`, { signal }),

  createTournament: (worldId: string, fedId: string, data: {
    name: string; format: TournamentFormat; wrestler_ids: string[];
  }) => request<Tournament>(tournamentPath(worldId, fedId), {
    method: 'POST', body: JSON.stringify(data),
  }),

  /** King and Queen of the Ring for this promotion. Each can be started once a year, in June or July. */
  getCrowns: (worldId: string, fedId: string, signal?: AbortSignal) =>
    request<Crowns>(`${tournamentPath(worldId, fedId)}/crowns`, { signal }),

  startCrown: (worldId: string, fedId: string, gender: Crown['gender']) =>
    request<Tournament>(`${tournamentPath(worldId, fedId)}/crowns`, {
      method: 'POST', body: JSON.stringify({ gender }),
    }),

  bookTournamentBout: (worldId: string, fedId: string, id: string, boutId: string, showId: string) =>
    request<Tournament>(`${tournamentPath(worldId, fedId)}/${id}/bouts/${boutId}/book`, {
      method: 'POST', body: JSON.stringify({ show_id: showId }),
    }),

  getWorldShows: (worldId: string, limit: number) =>
    requestJson<ShowSummary[]>(`/worlds/${worldId}/shows?limit=${limit}`),

  getWorldShowsPage: (worldId: string, status: ShowStatus, limit: number, offset: number, federationId?: string, signal?: AbortSignal, bookedOnly = false) => {
    const params = new URLSearchParams({ status, limit: String(limit), offset: String(offset), include_counts: 'true' });
    if (federationId !== undefined) params.set('federation_id', federationId);
    if (bookedOnly) params.set('booked_only', 'true');
    return requestJson<WorldShowsPage>(`/worlds/${worldId}/shows?${params}`, { signal });
  },

  getPPVCalendar: (worldId: string, signal?: AbortSignal) =>
    requestJson<PPVCalendar>(`/worlds/${worldId}/ppv-calendar`, { signal }),

  schedulePPV: (worldId: string, federationId: string, data: PPVCalendarCreate) =>
    requestJson<{ id: string }>(`/worlds/${worldId}/federations/${federationId}/ppv-calendar`, {
      method: 'POST', body: JSON.stringify(data),
    }),

  editPPV: (worldId: string, federationId: string, ppvId: string, data: PPVCalendarEdit) =>
    requestJson<{ id: string }>(`/worlds/${worldId}/federations/${federationId}/ppv-calendar/${ppvId}`, {
      method: 'PATCH', body: JSON.stringify(data),
    }),

  withdrawPPV: (worldId: string, federationId: string, ppvId: string) =>
    requestJson<void>(`/worlds/${worldId}/federations/${federationId}/ppv-calendar/${ppvId}`, { method: 'DELETE' }),

  openPPVShow: (worldId: string, federationId: string, ppvId: string) =>
    requestJson<{ id: string }>(`/worlds/${worldId}/federations/${federationId}/ppv-calendar/${ppvId}/show`, {
      method: 'POST',
    }),

  // Auto-ticker
  getSchedulerStatus: (signal?: AbortSignal) =>
    requestJson<SchedulerStatus>('/scheduler/status', { signal }),

  startScheduler: (interval: number) =>
    requestJson<SchedulerStatus>('/scheduler/start', {
      method: 'POST', body: JSON.stringify({ interval_seconds: interval }),
    }),

  stopScheduler: () =>
    requestJson<SchedulerStatus>('/scheduler/stop', { method: 'POST' }),

  // Wrestlers
  listWrestlers: (worldId: string, limit = 100) =>
    request<any[]>(`/worlds/${worldId}/wrestlers?limit=${limit}`),

  listFreeAgents: (worldId: string) =>
    request<any[]>(`/worlds/${worldId}/free-agents`),

  getWrestler: (wrestlerId: string) =>
    request<any>(`/wrestlers/${wrestlerId}`),

  getWrestlerGoals: (wrestlerId: string) =>
    request<WrestlerGoal[]>(`/wrestlers/${wrestlerId}/goals`),

  getWrestlerHub: (worldId: string, wrestlerId: string, signal?: AbortSignal) =>
    request<CareerHubResponse>(`/worlds/${worldId}/wrestlers/${wrestlerId}/hub`, { signal }),

  // Actions
  submitAction: (worldId: string, actionType: string, actionData: Record<string, unknown>) =>
    request<PlayerAction>(`/worlds/${worldId}/actions`, {
      method: 'POST',
      body: JSON.stringify({ action_type: actionType, action_data: actionData }),
    }),

  getAction: (worldId: string, actionId: string) =>
    request<PlayerAction>(`/worlds/${worldId}/actions/${encodeURIComponent(actionId)}`),

  // World tick
  advanceWorld: (worldId: string, days = 1) =>
    request<any>(`/worlds/${worldId}/tick?days=${days}`, { method: 'POST' }),
  startAdvance: (worldId: string, body: { days?: number; until?: 'next_ppv' }) =>
    request<AdvanceJob>(`/worlds/${worldId}/advance`, { method: 'POST', body: JSON.stringify(body) }),
  getAdvance: (worldId: string) =>
    request<AdvanceJob | null>(`/worlds/${worldId}/advance`),
  stopAdvance: (worldId: string) =>
    request<AdvanceJob>(`/worlds/${worldId}/advance/stop`, { method: 'POST' }),
  getAwayDigest: (worldId: string) =>
    request<AwayDigest>(`/worlds/${worldId}/digest`),
  markDigestSeen: (worldId: string) =>
    request<void>(`/worlds/${worldId}/digest/seen`, { method: 'POST' }),
  getNeedsYou: (worldId: string, signal?: AbortSignal) =>
    request<NeedsYou>(`/worlds/${encodeURIComponent(worldId)}/needs-you`, { signal }),

  // Alerts
  getNotifications: () => request<NotificationInbox>('/notifications'),
  markNotificationsRead: (ids?: string[]) =>
    request<{ marked: number }>('/notifications/read', { method: 'POST', body: JSON.stringify(ids ? { ids } : {}) }),
  getNotificationPrefs: () => request<NotificationPrefs>('/notifications/prefs'),
  setNotificationPrefs: (kinds: Record<string, boolean>) =>
    request<NotificationPrefs>('/notifications/prefs', { method: 'PUT', body: JSON.stringify({ kinds }) }),
  getPushKey: () => request<PushStatus>('/notifications/push-key'),
  addPushSubscription: (sub: { endpoint: string; p256dh: string; auth: string }) =>
    request<PushStatus>('/notifications/push-subscriptions', { method: 'POST', body: JSON.stringify(sub) }),
  removePushSubscription: (endpoint: string) =>
    request<PushStatus>('/notifications/push-subscriptions', { method: 'DELETE', body: JSON.stringify({ endpoint }) }),

  // Narrative
  getNarrative: (worldId: string, limit = 50) =>
    request<any[]>(`/worlds/${worldId}/narrative?limit=${limit}`),

  getNews: (worldId: string, query: number | NewsQuery = {}, signal?: AbortSignal) => {
    const { limit = 20, category, entityId } = typeof query === 'number' ? { limit: query } : query;
    const params = new URLSearchParams({ limit: String(limit) });
    if (category) params.set('category', category);
    if (entityId) params.set('entity_id', entityId);
    return request<WorldNewsArticle[]>(`/worlds/${worldId}/news?${params}`, { signal });
  },

  getSocialFeed: (worldId: string, query: SocialFeedQuery = {}, signal?: AbortSignal) => {
    const params = new URLSearchParams({ page: String(query.page ?? 1), page_size: String(query.pageSize ?? 20) });
    if (query.federationId) params.set('federation_id', query.federationId);
    if (query.wrestlerId) params.set('wrestler_id', query.wrestlerId);
    if (query.postType) params.set('post_type', query.postType);
    return request<SocialFeedPage>(`/worlds/${worldId}/social?${params}`, { signal });
  },

  // Storylines
  listStorylines: (worldId: string, status?: string, federationId?: string) => {
    const params = new URLSearchParams();
    if (status) params.set('status', status);
    if (federationId) params.set('federation_id', federationId);
    const query = params.toString();
    return request<Storyline[]>(`/worlds/${worldId}/storylines${query ? `?${query}` : ''}`);
  },

  respectHandshake: (federationId: string, storylineId: string) =>
    request<{ storyline_id: string; date: string; until: string;
      wrestlers: { id: string; name: string; popularity: number }[] }>(
      `/federations/${encodeURIComponent(federationId)}/storylines/${encodeURIComponent(storylineId)}/handshake`,
      { method: 'POST' }),

  createStoryline: (worldId: string, data: {
    wrestler_ids: string[]; storyline_type?: string;
    name?: string; description?: string; federation_id?: string;
  }) =>
    request<Storyline>(`/worlds/${worldId}/storylines`, {
      method: 'POST', body: JSON.stringify(data),
    }),

  advanceStoryline: (storylineId: string, data: StorylineUpdateRequest) =>
    request<Storyline>(`/storylines/${storylineId}`, {
      method: 'PATCH', body: JSON.stringify(data),
    }),

  // Shows - booking
  createShow: (fedId: string, data: {
    name: string; show_type?: string; venue?: string; region?: string | null;
    capacity?: number; game_date: string; preset_id?: string;
    brand_id?: string;
  }) =>
    request<FederationShow & { clash_warning?: string | null }>(`/federations/${fedId}/shows`, { method: 'POST', body: JSON.stringify(data) }),

  listVenueMarkets: (fedId: string, signal?: AbortSignal) =>
    request<VenueMarket[]>(`/federations/${fedId}/venues`, { signal }),

  listShowPresets: (fedId: string, signal?: AbortSignal) =>
    request<ShowPreset[]>(`/federations/${fedId}/show-presets`, { signal }),

  saveShowPreset: (showId: string) =>
    request<ShowPreset>(`/shows/${showId}/preset`, { method: 'POST' }),

  deleteShowPreset: (fedId: string, presetId: string) =>
    request<void>(`/federations/${fedId}/show-presets/${presetId}`, { method: 'DELETE' }),

  getShowCard: (showId: string, signal?: AbortSignal) =>
    request<any>(`/shows/${showId}/card`, { signal }),

  draftCard: (showId: string, orders?: DraftOrders) =>
    request<CardDraft>(`/shows/${showId}/card-draft`, {
      method: 'POST', ...(orders ? { body: JSON.stringify(orders) } : {}),
    }),

  bookCardDraft: (showId: string, segments: CardDraftBooking[]) =>
    request<any>(`/shows/${showId}/card-draft/book`, { method: 'POST', body: JSON.stringify({ segments }) }),

  getMatchupHistory: (worldId: string, a: string, b: string, signal?: AbortSignal) =>
    request<MatchupHistory>(`/analytics/world/${worldId}/head-to-head?${new URLSearchParams({ a, b })}`, { signal }),

  getWorldAnalyticsSummary: (worldId: string, signal?: AbortSignal) =>
    request<WorldAnalyticsSummary>(`/analytics/world/${encodeURIComponent(worldId)}/summary`, { signal }),

  getWrestlerPerformance: (worldId: string, wrestlerId: string, limit?: number, signal?: AbortSignal) => {
    const query = limit != null ? `?${new URLSearchParams({ limit: String(limit) })}` : '';
    return request<WrestlerPerformanceAnalytics>(
      `/analytics/world/${encodeURIComponent(worldId)}/wrestler/${encodeURIComponent(wrestlerId)}${query}`,
      { signal },
    );
  },

  getFederationHealth: (worldId: string, federationId: string, signal?: AbortSignal) =>
    request<FederationHealthAnalytics>(
      `/analytics/world/${encodeURIComponent(worldId)}/federation/${encodeURIComponent(federationId)}`,
      { signal },
    ),

  getMatchQuality: (worldId: string, federationId?: string | null, signal?: AbortSignal) => {
    const query = federationId ? `?${new URLSearchParams({ federation_id: federationId })}` : '';
    return request<MatchQualityDistribution>(
      `/analytics/world/${encodeURIComponent(worldId)}/match-quality${query}`,
      { signal },
    );
  },

  getServerLLMUsage: (signal?: AbortSignal) =>
    request<ServerLLMUsageSummary>('/analytics/llm-usage', { signal }),

  getAnalyticsLeaderboard: (
    worldId: string,
    metric: LeaderboardMetric = 'win_rate',
    limit = 10,
    signal?: AbortSignal,
  ) => {
    const params = new URLSearchParams({ metric, limit: String(limit) });
    return request<LeaderboardEntry[]>(
      `/analytics/world/${encodeURIComponent(worldId)}/leaderboard?${params}`,
      { signal },
    );
  },

  reorderCard: (showId: string, segmentOrder: string[]) =>
    request<any>(`/shows/${encodeURIComponent(showId)}/card/order`, {
      method: 'PATCH',
      body: JSON.stringify({ segment_order: segmentOrder }),
    }),

  updateShowSegment: (showId: string, segmentId: string, data: SegmentUpdate) =>
    request<any>(`/shows/${encodeURIComponent(showId)}/segments/${encodeURIComponent(segmentId)}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  removeShowSegment: (showId: string, segmentId: string) =>
    request<void>(`/shows/${showId}/segments/${segmentId}`, { method: 'DELETE' }),

  getCinematicOptions: (showId: string, wrestlerIds: string[], signal?: AbortSignal) =>
    request<CinematicOptions>(`/shows/${encodeURIComponent(showId)}/cinematic?wrestler_ids=${encodeURIComponent(wrestlerIds.join(','))}`, { signal }),

  bookMatch: (showId: string, data: {
    participant_ids: string[]; match_type?: string; stipulation?: string;
    is_title_match?: boolean; championship_id?: string; unify_championship_id?: string; kickoff?: boolean; referee_id?: string;
    cinematic?: { story: string; place: string };
    planned_winner_id?: string; planned_finish?: string;
    segment_position?: number; slot_id?: string; stakes?: MatchStakes;
    interference?: { helper_id: string; helps_id: string };
    planned_duration_minutes?: number;
  }) =>
    request<any>(`/shows/${showId}/matches`, { method: 'POST', body: JSON.stringify(data) }),

  bookPromo: (showId: string, wrestlerId: string, targetId?: string, promoType?: string, slotId?: string,
    turn?: { wrestlerId: string; alignment: 'face' | 'heel' }) => {
    const params = new URLSearchParams({ wrestler_id: wrestlerId });
    if (targetId) params.set('target_wrestler_id', targetId);
    if (promoType) params.set('promo_type', promoType);
    if (slotId) params.set('slot_id', slotId);
    if (turn) {
      params.set('turn_wrestler_id', turn.wrestlerId);
      params.set('turn_alignment', turn.alignment);
    }
    return request<any>(`/shows/${showId}/promos?${params}`, { method: 'POST' });
  },

  bookAngle: (showId: string, kind: AngleKind, wrestlerId: string, targetId?: string, surprise = false,
    ends?: 'clean' | 'brawl', group?: { partners: string[]; against: string[] }) =>
    request<any>(`/shows/${showId}/angles`, {
      method: 'POST',
      body: JSON.stringify({
        kind, wrestler_id: wrestlerId, target_wrestler_id: targetId || null, surprise,
        ...(kind === 'signing' && ends ? { ends } : {}), ...(group ?? {}),
      }),
    }),

  /** Every match on a show, as getMatch gives them, each with your own stars. */
  getShowResults: (showId: string) =>
    request<any[]>(`/shows/${showId}/results`),

  getMatch: (matchId: string, signal?: AbortSignal) =>
    request<any>(`/matches/${matchId}`, { signal }),

  getPlayByPlay: (matchId: string, highlightsOnly = false) =>
    request<PlayByPlayResponse>(`/matches/${matchId}/play-by-play?highlights_only=${highlightsOnly}`),

  // Promos
  generatePromo: (worldId: string, data: {
    wrestler_id: string; target_wrestler_id?: string;
    promo_type?: string; player_direction?: string; player_content?: string;
  }) =>
    request<any>(`/worlds/${worldId}/promos`, { method: 'POST', body: JSON.stringify(data) }),

  // Managers & Valets
  listManagers: (worldId: string, federationId?: string) =>
    request<any[]>(`/worlds/${worldId}/managers${federationId ? `?federation_id=${federationId}` : ''}`),

  createManager: (worldId: string, data: {
    name: string; alignment?: string; archetype?: string;
    real_name?: string; gender?: string; catchphrase?: string;
    personality_traits?: string[];
  }, federationId?: string) =>
    request<any>(`/worlds/${worldId}/managers${federationId ? `?federation_id=${federationId}` : ''}`, {
      method: 'POST', body: JSON.stringify(data),
    }),

  listManagerBonds: (worldId: string, federationId?: string) =>
    request<any[]>(`/worlds/${worldId}/manager-bonds${federationId ? `?federation_id=${encodeURIComponent(federationId)}` : ''}`),

  assignManager: (worldId: string, data: {
    manager_id: string; client_wrestler_id: string;
    role?: string; specialization?: string;
  }) =>
    request<any>(`/worlds/${worldId}/manager-bonds`, {
      method: 'POST', body: JSON.stringify(data),
    }),

  removeManagerBond: (bondId: string) =>
    request<void>(`/manager-bonds/${bondId}`, { method: 'DELETE' }),

  getWrestlerManager: (wrestlerId: string) =>
    request<any>(`/wrestlers/${wrestlerId}/manager`),

  generateManagerPromo: (managerId: string, clientId: string, targetId?: string, promoType?: string) => {
    const params = new URLSearchParams({ client_wrestler_id: clientId });
    if (targetId) params.set('target_wrestler_id', targetId);
    if (promoType) params.set('promo_type', promoType);
    return request<ManagerPromoResult>(
      `/managers/${encodeURIComponent(managerId)}/promo?${params}`,
      { method: 'POST' },
    );
  },

  // Stables / Factions
  listStables: (worldId: string, federationId?: string) =>
    request<any[]>(`/worlds/${worldId}/stables${federationId ? `?federation_id=${federationId}` : ''}`),

  createStable: (worldId: string, data: {
    name: string; leader_id: string; founding_member_ids: string[];
    alignment?: string; short_name?: string; catchphrase?: string;
    group_finisher_name?: string; manager_id?: string;
  }) =>
    request<any>(`/worlds/${worldId}/stables`, {
      method: 'POST', body: JSON.stringify(data),
    }),

  getStable: (stableId: string) =>
    request<any>(`/stables/${stableId}`),

  addStableMember: (stableId: string, data: { wrestler_id: string; role?: string }) =>
    request<any>(`/stables/${stableId}/members`, {
      method: 'POST', body: JSON.stringify(data),
    }),

  removeStableMember: (stableId: string, wrestlerId: string) =>
    request<void>(
      `/stables/${encodeURIComponent(stableId)}/members/${encodeURIComponent(wrestlerId)}`,
      { method: 'DELETE' },
    ),

  updateStableMemberRole: (stableId: string, wrestlerId: string, newRole: string) =>
    request<{ wrestler_id: string; role: string }>(
      `/stables/${encodeURIComponent(stableId)}/members/${encodeURIComponent(wrestlerId)}/role`,
      { method: 'PATCH', body: JSON.stringify({ new_role: newRole }) },
    ),

  updateStable: (stableId: string, data: StableUpdateData) =>
    request<any>(`/stables/${encodeURIComponent(stableId)}`, {
      method: 'PATCH', body: JSON.stringify(data),
    }),

  getWrestlerStable: (wrestlerId: string) =>
    request<any>(`/wrestlers/${wrestlerId}/stable`),

  // Checkpoints / Snapshots
  createSnapshot: (worldId: string, name: string, description = '') =>
    request<SnapshotMeta>('/snapshots', {
      method: 'POST',
      body: JSON.stringify({ world_id: worldId, name, description }),
    }),

  listSnapshots: (worldId?: string, signal?: AbortSignal) =>
    request<SnapshotMeta[]>(
      `/snapshots${worldId ? `?world_id=${encodeURIComponent(worldId)}` : ''}`,
      { signal },
    ),

  getTapeSize: (worldId: string, signal?: AbortSignal) =>
    request<TapeSize>(`/snapshots/tape?world_id=${encodeURIComponent(worldId)}`, { signal }),

  branchFromSnapshot: (snapshotId: string, branchName?: string, seedChoice?: BranchSeedChoice) =>
    request<SnapshotRestoreResult>('/snapshots/restore', {
      method: 'POST',
      body: JSON.stringify({
        snapshot_id: snapshotId,
        create_new_world: true,
        ...(branchName ? { branch_name: branchName } : {}),
        ...(seedChoice?.mode === 'alternate'
          ? { seed_mode: 'alternate', ...(seedChoice.seed !== undefined ? { seed: seedChoice.seed } : {}) }
          : {}),
      }),
    }),

  deleteSnapshot: (snapshotId: string) =>
    request<void>(`/snapshots/${encodeURIComponent(snapshotId)}`, { method: 'DELETE' }),

  // Dream matches
  getDreamMatches: (worldId: string, signal?: AbortSignal) =>
    request<DreamMatchesView>(`/worlds/${encodeURIComponent(worldId)}/dream-matches`, { signal }),

  getDreamRoster: (worldId: string, source: string, signal?: AbortSignal) =>
    request<DreamRoster>(
      `/worlds/${encodeURIComponent(worldId)}/dream-matches/roster?source=${encodeURIComponent(source)}`, { signal }),

  runDreamMatch: (worldId: string, matchType: DreamFormat, entrants: { source: string; wrestler_id: string }[]) =>
    request<DreamMatch>(`/worlds/${encodeURIComponent(worldId)}/dream-matches`, {
      method: 'POST',
      body: JSON.stringify({ match_type: matchType, entrants }),
    }),

  runSupercard: (worldId: string, matches: DreamPick[]) =>
    request<Supercard>(`/worlds/${encodeURIComponent(worldId)}/dream-supercards`, { method: 'POST', body: JSON.stringify({ matches }) }),

  getDreamMatch: (worldId: string, dreamId: string, signal?: AbortSignal) =>
    request<DreamMatch>(`/worlds/${encodeURIComponent(worldId)}/dream-matches/${encodeURIComponent(dreamId)}`,
      { signal }),

  // Timeline compare
  listTimelines: (worldId: string, signal?: AbortSignal) =>
    request<RelatedTimeline[]>(`/worlds/${encodeURIComponent(worldId)}/timelines`, { signal }),

  compareTimelines: (worldId: string, otherWorldId: string, signal?: AbortSignal) =>
    request<TimelineComparison>(
      `/worlds/${encodeURIComponent(worldId)}/compare/${encodeURIComponent(otherWorldId)}`,
      { signal },
    ),

  // Per-world LLM settings and spend
  getLLMSettings: (worldId: string, signal?: AbortSignal) =>
    request<LLMSettingsResponse>(`/worlds/${encodeURIComponent(worldId)}/llm-settings`, { signal }),

  getLLMUsage: (worldId: string, signal?: AbortSignal, days?: number) =>
    request<LLMUsageReport>(
      `/worlds/${encodeURIComponent(worldId)}/llm-usage${days ? `?days=${encodeURIComponent(String(days))}` : ''}`,
      { signal },
    ),

  getSpendForecast: (worldId: string, signal?: AbortSignal) =>
    request<SpendForecast>(`/worlds/${encodeURIComponent(worldId)}/llm-spend-forecast`, { signal }),

  updateLLMSettings: (worldId: string, update: LLMSettingsUpdate) =>
    request<{ world_id: string; settings: LLMSettings; server_enabled: boolean }>(
      `/worlds/${encodeURIComponent(worldId)}/llm-settings`,
      { method: 'PUT', body: JSON.stringify(update) },
    ),

  testLLMConnection: (worldId: string) =>
    request<LLMTestResult>(
      `/worlds/${encodeURIComponent(worldId)}/llm-test`,
      { method: 'POST' },
    ),

  // Wrestler requests to the booker (Locker Room)
  getFederationIntents: (fedId: string, status?: string, signal?: AbortSignal) =>
    request<FederationIntents>(
      `/federations/${encodeURIComponent(fedId)}/intents${status ? `?status=${encodeURIComponent(status)}` : ''}`,
      { signal },
    ),

  getWrestlerIntents: (wrestlerId: string, signal?: AbortSignal) =>
    request<{ wrestler_id: string; intents: WrestlerIntent[] }>(
      `/wrestlers/${encodeURIComponent(wrestlerId)}/intents`, { signal },
    ),

  getWrestlerCareer: (wrestlerId: string, signal?: AbortSignal) =>
    request<CareerSoFar>(`/wrestlers/${encodeURIComponent(wrestlerId)}/career`, { signal }),

  updateWrestlerMemory: (wrestlerId: string, memoryId: string, summary: string) =>
    request<CareerMemory>(
      `/wrestlers/${encodeURIComponent(wrestlerId)}/career/memories/${encodeURIComponent(memoryId)}`,
      { method: 'PATCH', body: JSON.stringify({ summary }) },
    ),

  getWrestlerPersona: (wrestlerId: string, signal?: AbortSignal) =>
    request<WrestlerPersona>(`/wrestlers/${encodeURIComponent(wrestlerId)}/persona`, { signal }),

  updateWrestlerPersona: (wrestlerId: string, update: WrestlerPersonaUpdate) =>
    request<WrestlerPersona>(`/wrestlers/${encodeURIComponent(wrestlerId)}/persona`, {
      method: 'PUT',
      body: JSON.stringify(update),
    }),

  getCommentaryTeam: (federationId: string, signal?: AbortSignal) =>
    request<CommentaryTeamResponse>(
      `/federations/${encodeURIComponent(federationId)}/commentary-team`,
      { signal },
    ),

  updateCommentaryTeam: (federationId: string, team: CommentaryTeam) =>
    request<CommentaryTeamResponse>(
      `/federations/${encodeURIComponent(federationId)}/commentary-team`,
      { method: 'PUT', body: JSON.stringify(team) },
    ),

  resolveIntent: (intentId: string, decision: IntentDecision, note?: string) =>
    request<WrestlerIntent>(`/intents/${encodeURIComponent(intentId)}/resolve`, {
      method: 'POST', body: JSON.stringify({ decision, ...(note ? { note } : {}) }),
    }),
  // Promo battles
  // Bot seats: outside AI promoters the host lets into a world
  listBots: (worldId: string, signal?: AbortSignal) =>
    request<BotSeatList>(`/worlds/${encodeURIComponent(worldId)}/bots`, { signal }),

  addBot: (worldId: string, name: string) =>
    request<BotSeatToken>(`/worlds/${encodeURIComponent(worldId)}/bots`, { method: 'POST', body: JSON.stringify({ name }) }),

  rotateBotToken: (worldId: string, botId: string) =>
    request<BotSeatToken>(`/worlds/${encodeURIComponent(worldId)}/bots/${encodeURIComponent(botId)}/token`, { method: 'POST' }),

  removeBot: (worldId: string, botId: string) =>
    request<BotSeat>(`/worlds/${encodeURIComponent(worldId)}/bots/${encodeURIComponent(botId)}`, { method: 'DELETE' }),

  setBotsUseWorldAI: (worldId: string, usesWorldAI: boolean) =>
    request<{ uses_world_ai: boolean }>(`/worlds/${encodeURIComponent(worldId)}/bot-settings`, { method: 'PUT', body: JSON.stringify({ uses_world_ai: usesWorldAI }) }),

  getShowPage: (showId: string, signal?: AbortSignal) =>
    request<ShowPage>(`/shows/${encodeURIComponent(showId)}/page`, { signal }),

  getFeudStory: (storylineId: string, signal?: AbortSignal) =>
    request<FeudStory>(`/storylines/${encodeURIComponent(storylineId)}/story`, { signal }),

  getTitlePage: (championshipId: string, signal?: AbortSignal) =>
    request<TitlePage>(`/championships/${encodeURIComponent(championshipId)}/page`, { signal }),

  getWrestlerPage: (wrestlerId: string, signal?: AbortSignal) =>
    request<WrestlerPage>(`/wrestlers/${encodeURIComponent(wrestlerId)}/page`, { signal }),

  getAchievements: (federationId: string, signal?: AbortSignal) =>
    request<Achievements>(`/federations/${encodeURIComponent(federationId)}/achievements`, { signal }),

  exportCsv: (federationId: string, kind: ExportKind, range: { since?: string; until?: string } = {}) => {
    const params = new URLSearchParams();
    if (range.since) params.set('since', range.since);
    if (range.until) params.set('until', range.until);
    const qs = params.toString();
    return requestText(`/federations/${encodeURIComponent(federationId)}/export/${kind}.csv${qs ? `?${qs}` : ''}`);
  },

  getResultsSheet: (showId: string, signal?: AbortSignal) =>
    requestText(`/shows/${encodeURIComponent(showId)}/results-sheet`, signal),

  getSweetSpot: (worldId: string, wrestlerIds: string[], signal?: AbortSignal) => {
    const params = new URLSearchParams();
    wrestlerIds.forEach(id => params.append('wrestler_ids', id));
    return request<SweetSpot>(`/worlds/${encodeURIComponent(worldId)}/length-sweet-spot?${params}`, { signal });
  },

  getTeamNames: (federationId: string, signal?: AbortSignal) =>
    request<TeamNames>(`/federations/${encodeURIComponent(federationId)}/tag-teams`, { signal }),

  renameTeam: (federationId: string, teamId: string, name: string) =>
    request<{ team_id: string; name: string }>(
      `/federations/${encodeURIComponent(federationId)}/tag-teams/${encodeURIComponent(teamId)}/name`,
      { method: 'POST', body: JSON.stringify({ name }) }),

  getStatements: (federationId: string, signal?: AbortSignal) =>
    request<FinancialStatements>(`/federations/${encodeURIComponent(federationId)}/statements`, { signal }),

  getRetiredTitles: (federationId: string, signal?: AbortSignal) =>
    request<{ federation_id: string; titles: RetiredTitle[] }>(
      `/federations/${encodeURIComponent(federationId)}/championships/retired`, { signal }),

  reviveTitle: (federationId: string, championshipId: string) =>
    request<{ championship_id: string; name: string; revived_on: string; retired_on: string }>(
      `/federations/${encodeURIComponent(federationId)}/championships/${encodeURIComponent(championshipId)}/revive`,
      { method: 'POST' }),

  getLeagueStandings: (worldId: string, signal?: AbortSignal) =>
    request<LeagueStandings>(`/worlds/${encodeURIComponent(worldId)}/league-standings`, { signal }),

  getLockerCulture: (federationId: string, signal?: AbortSignal) =>
    request<LockerCulture>(`/federations/${encodeURIComponent(federationId)}/locker-culture`, { signal }),

  setLockerCulture: (federationId: string, culture: string) =>
    request<LockerCulture>(`/federations/${encodeURIComponent(federationId)}/locker-culture`, {
      method: 'PUT', body: JSON.stringify({ culture }),
    }),

  getKayfabe: (federationId: string, signal?: AbortSignal) =>
    request<KayfabePolicy>(`/federations/${encodeURIComponent(federationId)}/kayfabe`, { signal }),

  setKayfabe: (federationId: string, change: { strictness?: string; social?: string; worked_shoots?: boolean }) =>
    request<KayfabePolicy>(`/federations/${encodeURIComponent(federationId)}/kayfabe`, {
      method: 'PUT', body: JSON.stringify(change),
    }),

  getMentorships: (federationId: string, signal?: AbortSignal) =>
    request<MentorshipOverview>(`/federations/${encodeURIComponent(federationId)}/mentorships`, { signal }),

  startMentorship: (federationId: string, mentorId: string, protegeId: string) =>
    request<MentorshipOverview>(`/federations/${encodeURIComponent(federationId)}/mentorships`, {
      method: 'POST', body: JSON.stringify({ mentor_id: mentorId, protege_id: protegeId }),
    }),

  endMentorship: (federationId: string, mentorshipId: string) =>
    request<MentorshipOverview>(
      `/federations/${encodeURIComponent(federationId)}/mentorships/${encodeURIComponent(mentorshipId)}/end`,
      { method: 'POST' }),

  getReferees: (federationId: string, signal?: AbortSignal) =>
    request<RefereeRoster>(`/federations/${encodeURIComponent(federationId)}/referees`, { signal }),

  getWorkload: (federationId: string, signal?: AbortSignal) =>
    request<Workload>(`/federations/${encodeURIComponent(federationId)}/workload`, { signal }),

  getManagerFit: (federationId: string, signal?: AbortSignal) =>
    request<ManagerFit>(`/federations/${encodeURIComponent(federationId)}/manager-fit`, { signal }),

  getTagRankings: (federationId: string, signal?: AbortSignal) =>
    request<TagRankings>(`/federations/${encodeURIComponent(federationId)}/tag-rankings`, { signal }),

  previewFeudTemplate: (federationId: string, kind: FeudTemplateKind, protagonistId: string, antagonistId: string) =>
    request<FeudPlan>(`/federations/${encodeURIComponent(federationId)}/feud-templates/plan?kind=${kind}`
      + `&protagonist_id=${encodeURIComponent(protagonistId)}&antagonist_id=${encodeURIComponent(antagonistId)}`),

  startFeudTemplate: (federationId: string, kind: FeudTemplateKind, protagonistId: string, antagonistId: string) =>
    request<FeudPlan>(`/federations/${encodeURIComponent(federationId)}/feud-templates`, {
      method: 'POST', body: JSON.stringify({ kind, protagonist_id: protagonistId, antagonist_id: antagonistId }),
    }),

  repackageWrestler: (federationId: string, wrestlerId: string, body: { name?: string; alignment: string; archetype?: string }) =>
    request<RepackageResult>(`/federations/${encodeURIComponent(federationId)}/wrestlers/${encodeURIComponent(wrestlerId)}/repackage`,
      { method: 'POST', body: JSON.stringify(body) }),

  getRatingsHistory: (federationId: string, signal?: AbortSignal) =>
    request<RatingsHistory>(`/federations/${encodeURIComponent(federationId)}/ratings-history`, { signal }),

  copyLastCard: (showId: string) =>
    request<CardCopyReport>(`/shows/${encodeURIComponent(showId)}/copy-last-card`, { method: 'POST' }),

  getForm: (federationId: string, signal?: AbortSignal) =>
    request<FederationForm>(`/federations/${encodeURIComponent(federationId)}/form`, { signal }),

  getFollows: (worldId: string, signal?: AbortSignal) =>
    request<Follows>(`/worlds/${encodeURIComponent(worldId)}/follows`, { signal }),

  getFollowState: (wrestlerId: string, signal?: AbortSignal) =>
    request<FollowState>(`/wrestlers/${encodeURIComponent(wrestlerId)}/follow`, { signal }),

  setFollow: (wrestlerId: string, following: boolean) =>
    request<FollowState>(`/wrestlers/${encodeURIComponent(wrestlerId)}/follow`, { method: following ? 'PUT' : 'DELETE' }),

  setSubjectFollow: (worldId: string, subject: Followable, following: boolean) =>
    request<SubjectFollows>(
      `/worlds/${encodeURIComponent(worldId)}/follows/${subject.kind}/${encodeURIComponent(subject.id)}`,
      { method: following ? 'PUT' : 'DELETE' }),

  getBoothMoments: (matchId: string, signal?: AbortSignal) =>
    request<{ moments: BoothMoment[] }>(`/matches/${encodeURIComponent(matchId)}/booth`, { signal }),

  takeTheBooth: (matchId: string, lines: { spot_index: number; line: string }[]) =>
    request<GuestCall>(`/matches/${encodeURIComponent(matchId)}/booth`, { method: 'POST', body: JSON.stringify({ lines }) }),

  getRevoice: (showId: string, signal?: AbortSignal) =>
    request<RevoiceView>(`/shows/${encodeURIComponent(showId)}/revoice`, { signal }),

  revoiceMatch: (showId: string, matchId: string) =>
    request<RevoiceView>(`/shows/${encodeURIComponent(showId)}/revoice/${encodeURIComponent(matchId)}`, { method: 'POST' }),

  getMagazine: (worldId: string, month?: string, signal?: AbortSignal) =>
    request<{ months: string[]; issue: MagazineIssue | null }>(
      `/worlds/${encodeURIComponent(worldId)}/magazine${month ? `?month=${encodeURIComponent(month)}` : ''}`, { signal }),

  getRoadAgents: (federationId: string, showId: string, signal?: AbortSignal) =>
    request<RoadAgents>(`/federations/${encodeURIComponent(federationId)}/road-agents?show_id=${encodeURIComponent(showId)}`, { signal }),

  hireRoadAgent: (federationId: string, showId: string, wrestlerId: string) =>
    request<RoadAgents>(`/federations/${encodeURIComponent(federationId)}/road-agents?show_id=${encodeURIComponent(showId)}`,
      { method: 'POST', body: JSON.stringify({ wrestler_id: wrestlerId }) }),

  letRoadAgentGo: (federationId: string, showId: string, wrestlerId: string) =>
    request<RoadAgents>(`/federations/${encodeURIComponent(federationId)}/road-agents/${encodeURIComponent(wrestlerId)}?show_id=${encodeURIComponent(showId)}`,
      { method: 'DELETE' }),

  assignRoadAgent: (showId: string, matchId: string, wrestlerId: string | null) =>
    request<RoadAgents>(`/shows/${encodeURIComponent(showId)}/matches/${encodeURIComponent(matchId)}/road-agent`,
      { method: 'PUT', body: JSON.stringify({ wrestler_id: wrestlerId }) }),

  getSecondCareers: (federationId: string, signal?: AbortSignal) =>
    request<SecondCareers>(`/federations/${encodeURIComponent(federationId)}/second-careers`, { signal }),

  answerSecondCareer: (federationId: string, wrestlerId: string, job: string | null) =>
    request<SecondCareers>(`/federations/${encodeURIComponent(federationId)}/second-careers/${encodeURIComponent(wrestlerId)}`,
      { method: 'POST', body: JSON.stringify({ job }) }),

  getMyStars: (matchId: string, signal?: AbortSignal) =>
    request<MyStars>(`/matches/${encodeURIComponent(matchId)}/my-stars`, { signal }),

  rateMatch: (matchId: string, stars: number | null) =>
    request<MyStars>(`/matches/${encodeURIComponent(matchId)}/my-stars`, { method: 'PUT', body: JSON.stringify({ stars }) }),

  getMyStarList: (worldId: string, signal?: AbortSignal) =>
    request<MyStarList>(`/worlds/${encodeURIComponent(worldId)}/my-stars`, { signal }),

  getRings: (federationId: string, signal?: AbortSignal) =>
    request<Rings>(`/federations/${encodeURIComponent(federationId)}/ring`, { signal }),

  chooseRing: (federationId: string, ring: string) =>
    request<Rings>(`/federations/${encodeURIComponent(federationId)}/ring`, { method: 'PUT', body: JSON.stringify({ ring }) }),

  getBenefit: (showId: string, signal?: AbortSignal) =>
    request<BenefitView>(`/shows/${encodeURIComponent(showId)}/benefit`, { signal }),

  planBenefit: (showId: string, who: { wrestler_id: string } | { cause: string }) =>
    request<BenefitView>(`/shows/${encodeURIComponent(showId)}/benefit`, { method: 'PUT', body: JSON.stringify(who) }),

  dropBenefit: (showId: string) =>
    request<BenefitView>(`/shows/${encodeURIComponent(showId)}/benefit`, { method: 'DELETE' }),

  getSandbox: (worldId: string, signal?: AbortSignal) =>
    request<Sandbox>(`/worlds/${encodeURIComponent(worldId)}/sandbox`, { signal }),

  sandboxOn: (worldId: string) => request<Sandbox>(`/worlds/${encodeURIComponent(worldId)}/sandbox`, { method: 'POST' }),

  sandboxPromotion: (worldId: string, federationId: string, change: { budget: number; prestige: number }) =>
    request<Sandbox>(`/worlds/${encodeURIComponent(worldId)}/sandbox/promotions/${encodeURIComponent(federationId)}`,
      { method: 'PATCH', body: JSON.stringify(change) }),

  sandboxWrestler: (worldId: string, wrestlerId: string, change: {
    popularity?: number; morale?: number; condition?: number; stats?: Record<string, number>; injured_weeks?: number; contract_ends?: string;
  }) =>
    request<Sandbox>(`/worlds/${encodeURIComponent(worldId)}/sandbox/wrestlers/${encodeURIComponent(wrestlerId)}`,
      { method: 'PATCH', body: JSON.stringify(change) }),

  getMotion: (worldId: string, year?: string, signal?: AbortSignal) =>
    request<Motion>(`/worlds/${encodeURIComponent(worldId)}/motion${year ? `?year=${year}` : ''}`, { signal }),

  getChatChannel: (worldId: string, signal?: AbortSignal) =>
    request<ChatChannel>(`/worlds/${encodeURIComponent(worldId)}/chat-channel`, { signal }),

  connectChatChannel: (worldId: string, url: string | null, kinds: string[]) =>
    request<ChatChannel>(`/worlds/${encodeURIComponent(worldId)}/chat-channel`, { method: 'PUT', body: JSON.stringify({ url, kinds }) }),

  disconnectChatChannel: (worldId: string) =>
    request<ChatChannel>(`/worlds/${encodeURIComponent(worldId)}/chat-channel`, { method: 'DELETE' }),

  testChatChannel: (worldId: string) =>
    request<ChatChannel>(`/worlds/${encodeURIComponent(worldId)}/chat-channel/test`, { method: 'POST' }),

  getCouples: (fedId: string, signal?: AbortSignal) =>
    request<Couples>(`/federations/${encodeURIComponent(fedId)}/couples`, { signal }),

  pairCouple: (fedId: string, a: string, b: string) =>
    request<Couples>(`/federations/${encodeURIComponent(fedId)}/couples`, { method: 'POST', body: JSON.stringify({ a, b }) }),

  answerRival: (fedId: string, wrestlerId: string, writeIn: boolean) =>
    request<Couples>(`/federations/${encodeURIComponent(fedId)}/couples/${encodeURIComponent(wrestlerId)}/rival`,
      { method: 'POST', body: JSON.stringify({ write_in: writeIn }) }),

  splitCouple: (fedId: string, wrestlerId: string, turns: boolean) =>
    request<Couples>(`/federations/${encodeURIComponent(fedId)}/couples/${encodeURIComponent(wrestlerId)}/split`,
      { method: 'POST', body: JSON.stringify({ turns }) }),

  getCommission: (showId: string, signal?: AbortSignal) =>
    request<Commission>(`/shows/${encodeURIComponent(showId)}/commission`, { signal }),

  setShowDoctor: (showId: string, doctor: boolean) =>
    request<Commission>(`/shows/${encodeURIComponent(showId)}/commission`, { method: 'PUT', body: JSON.stringify({ doctor }) }),

  buyBackLicence: (showId: string) =>
    request<Commission>(`/shows/${encodeURIComponent(showId)}/commission/licence`, { method: 'POST' }),

  getFestival: (fedId: string, signal?: AbortSignal) =>
    request<Festival>(`/federations/${encodeURIComponent(fedId)}/festival`, { signal }),

  moveToFestival: (fedId: string, showId: string) =>
    request<Festival>(`/federations/${encodeURIComponent(fedId)}/festival/shows/${encodeURIComponent(showId)}`, { method: 'POST' }),

  takeBooth: (fedId: string, wrestlerIds: string[]) =>
    request<Festival>(`/federations/${encodeURIComponent(fedId)}/festival/booth`, { method: 'POST', body: JSON.stringify({ wrestler_ids: wrestlerIds }) }),

  getWriters: (fedId: string, signal?: AbortSignal) =>
    request<WritersRoom>(`/federations/${encodeURIComponent(fedId)}/writers`, { signal }),

  hireWriter: (fedId: string, writerId: string) =>
    request<WritersRoom>(`/federations/${encodeURIComponent(fedId)}/writers/${encodeURIComponent(writerId)}`, { method: 'POST' }),

  letWriterGo: (fedId: string, writerId: string) =>
    request<WritersRoom>(`/federations/${encodeURIComponent(fedId)}/writers/${encodeURIComponent(writerId)}`, { method: 'DELETE' }),

  restWriter: (fedId: string, writerId: string, resting: boolean) =>
    request<WritersRoom>(`/federations/${encodeURIComponent(fedId)}/writers/${encodeURIComponent(writerId)}/rest`,
      { method: 'PUT', body: JSON.stringify({ resting }) }),

  answerWriterPitch: (fedId: string, pitchId: string, take: boolean) =>
    request<WritersRoom>(`/federations/${encodeURIComponent(fedId)}/writers/pitches/${encodeURIComponent(pitchId)}`,
      { method: 'POST', body: JSON.stringify({ take }) }),

  getCrowdfund: (fedId: string, signal?: AbortSignal) =>
    request<Crowdfund>(`/federations/${encodeURIComponent(fedId)}/crowdfund`, { signal }),

  quoteCrowdfund: (fedId: string, matches: string[][]) =>
    request<Record<string, number>>(`/federations/${encodeURIComponent(fedId)}/crowdfund/quote`,
      { method: 'POST', body: JSON.stringify({ matches }) }),

  startCrowdfund: (fedId: string, matches: string[][], aim: string) =>
    request<Crowdfund>(`/federations/${encodeURIComponent(fedId)}/crowdfund`,
      { method: 'POST', body: JSON.stringify({ matches, aim }) }),

  getTouringTitle: (fedId: string, signal?: AbortSignal) =>
    request<TouringTitle>(`/federations/${encodeURIComponent(fedId)}/touring-title`, { signal }),

  startTouringTitle: (fedId: string, name: string, division: string, invite: string[]) =>
    request<TouringTitle>(`/federations/${encodeURIComponent(fedId)}/touring-title`,
      { method: 'POST', body: JSON.stringify({ name, division, invite }) }),

  joinTouringTitle: (fedId: string) =>
    request<TouringTitle>(`/federations/${encodeURIComponent(fedId)}/touring-title/join`, { method: 'POST' }),

  leaveTouringTitle: (fedId: string) =>
    request<TouringTitle>(`/federations/${encodeURIComponent(fedId)}/touring-title/leave`, { method: 'POST' }),

  chooseChallenger: (fedId: string, wrestlerId: string | null) =>
    request<TouringTitle>(`/federations/${encodeURIComponent(fedId)}/touring-title/challenger`,
      { method: 'PUT', body: JSON.stringify({ wrestler_id: wrestlerId }) }),

  getBooker: (worldId: string, signal?: AbortSignal) =>
    request<{ career: BookerCareer | null }>(`/worlds/${encodeURIComponent(worldId)}/booker`, { signal }),

  applyBookerJob: (worldId: string, federationId: string) =>
    request<{ career: BookerCareer | null }>(`/worlds/${encodeURIComponent(worldId)}/booker/apply`,
      { method: 'POST', body: JSON.stringify({ federation_id: federationId }) }),

  acceptBookerJob: (worldId: string, federationId: string) =>
    request<{ career: BookerCareer | null }>(`/worlds/${encodeURIComponent(worldId)}/booker/accept`,
      { method: 'POST', body: JSON.stringify({ federation_id: federationId }) }),

  resignBookerJob: (worldId: string) =>
    request<{ career: BookerCareer | null }>(`/worlds/${encodeURIComponent(worldId)}/booker/resign`, { method: 'POST' }),

  getPuzzle: (signal?: AbortSignal) => request<Puzzle>('/puzzle', { signal }),

  playPuzzle: (card: string[][]) => request<Puzzle>('/puzzle', { method: 'POST', body: JSON.stringify({ card }) }),

  getFantasy: (worldId: string, signal?: AbortSignal) =>
    request<Fantasy>(`/worlds/${encodeURIComponent(worldId)}/fantasy`, { signal }),

  draftFantasy: (worldId: string, wrestlerIds: string[], name: string) =>
    request<Fantasy>(`/worlds/${encodeURIComponent(worldId)}/fantasy`, { method: 'PUT', body: JSON.stringify({ wrestler_ids: wrestlerIds, name }) }),

  swapFantasy: (worldId: string, out: string, into: string) =>
    request<Fantasy>(`/worlds/${encodeURIComponent(worldId)}/fantasy/swap`, { method: 'POST', body: JSON.stringify({ out, into }) }),

  getNameRights: (fedId: string, signal?: AbortSignal) =>
    request<NameRights>(`/federations/${encodeURIComponent(fedId)}/name-rights`, { signal }),

  buyName: (fedId: string, wrestlerId: string) =>
    request<NameRights>(`/federations/${encodeURIComponent(fedId)}/name-rights/${encodeURIComponent(wrestlerId)}/buy`, { method: 'POST' }),

  setNameForSale: (fedId: string, wrestlerId: string, forSale: boolean) =>
    request<NameRights>(`/federations/${encodeURIComponent(fedId)}/name-rights/${encodeURIComponent(wrestlerId)}`,
      { method: 'PUT', body: JSON.stringify({ for_sale: forSale }) }),

  newRingName: (fedId: string, wrestlerId: string, name: string | null) =>
    request<NameRights>(`/federations/${encodeURIComponent(fedId)}/name-rights/${encodeURIComponent(wrestlerId)}/new-name`,
      { method: 'POST', body: JSON.stringify({ name }) }),

  getMoveset: (wrestlerId: string, signal?: AbortSignal) =>
    request<Moveset>(`/wrestlers/${encodeURIComponent(wrestlerId)}/moves`, { signal }),

  setMoveset: (wrestlerId: string, moves: { move: string; name: string }[] | null) =>
    request<Moveset>(`/wrestlers/${encodeURIComponent(wrestlerId)}/moves`, { method: 'PUT', body: JSON.stringify({ moves }) }),

  getContests: (worldId: string, signal?: AbortSignal) =>
    request<ContestPage>(`/worlds/${encodeURIComponent(worldId)}/contests`, { signal }),

  startContest: (federationId: string, title: string) =>
    request<ContestPage>(`/federations/${encodeURIComponent(federationId)}/contest`,
      { method: 'POST', body: JSON.stringify({ title }) }),

  overruleContest: (federationId: string, wrestlerId: string) =>
    request<ContestPage>(`/federations/${encodeURIComponent(federationId)}/contest/save`,
      { method: 'POST', body: JSON.stringify({ wrestler_id: wrestlerId }) }),

  voteInContest: (worldId: string, federationId: string, wrestlerId: string) =>
    request<ContestPage>(`/worlds/${encodeURIComponent(worldId)}/contests/${encodeURIComponent(federationId)}/vote`,
      { method: 'POST', body: JSON.stringify({ wrestler_id: wrestlerId }) }),

  getRookieDraft: (federationId: string, signal?: AbortSignal) =>
    request<RookieDraft>(`/federations/${encodeURIComponent(federationId)}/rookie-draft`, { signal }),

  rankRookies: (federationId: string, wrestlerIds: string[]) =>
    request<RookieDraft>(`/federations/${encodeURIComponent(federationId)}/rookie-draft`,
      { method: 'PUT', body: JSON.stringify({ wrestler_ids: wrestlerIds }) }),

  getSealedBids: (federationId: string, signal?: AbortSignal) =>
    request<SealedBids>(`/federations/${encodeURIComponent(federationId)}/sealed-bids`, { signal }),

  handInBid: (federationId: string, wrestlerId: string, salary: number, weeks: number) =>
    request<SealedBids>(`/federations/${encodeURIComponent(federationId)}/sealed-bids/${encodeURIComponent(wrestlerId)}`,
      { method: 'PUT', body: JSON.stringify({ salary, weeks }) }),

  takeBidBack: (federationId: string, wrestlerId: string) =>
    request<SealedBids>(`/federations/${encodeURIComponent(federationId)}/sealed-bids/${encodeURIComponent(wrestlerId)}`,
      { method: 'DELETE' }),

  getShowScouts: (federationId: string, signal?: AbortSignal) =>
    request<ShowScouts>(`/federations/${encodeURIComponent(federationId)}/show-scouts`, { signal }),

  sendShowScout: (federationId: string, showId: string, wrestlerId: string) =>
    request<ShowScouts>(`/federations/${encodeURIComponent(federationId)}/show-scouts`,
      { method: 'POST', body: JSON.stringify({ show_id: showId, wrestler_id: wrestlerId }) }),

  getMyManager: (worldId: string, signal?: AbortSignal) =>
    request<MyManager>(`/worlds/${encodeURIComponent(worldId)}/my-manager`, { signal }),

  getProspects: (worldId: string, search: string, signal?: AbortSignal) =>
    request<ManagerProspect[]>(`/worlds/${encodeURIComponent(worldId)}/my-manager/prospects?search=${encodeURIComponent(search)}`, { signal }),

  approachClient: (worldId: string, wrestlerId: string, cut: number) =>
    request<ManagerMove>(`/worlds/${encodeURIComponent(worldId)}/my-manager/approach`,
      { method: 'POST', body: JSON.stringify({ wrestler_id: wrestlerId, cut }) }),

  talkForClient: (worldId: string, wrestlerId: string, words: string) =>
    request<ManagerMove>(`/worlds/${encodeURIComponent(worldId)}/my-manager/talk`,
      { method: 'POST', body: JSON.stringify({ wrestler_id: wrestlerId, words }) }),

  pitchClient: (worldId: string, wrestlerId: string) =>
    request<ManagerMove>(`/worlds/${encodeURIComponent(worldId)}/my-manager/pitch`,
      { method: 'POST', body: JSON.stringify({ wrestler_id: wrestlerId }) }),

  managerLesson: (worldId: string, skill: ManagerSkill) =>
    request<ManagerMove>(`/worlds/${encodeURIComponent(worldId)}/my-manager/lesson`,
      { method: 'POST', body: JSON.stringify({ skill }) }),

  dropClient: (worldId: string, wrestlerId: string) =>
    request<ManagerMove>(`/worlds/${encodeURIComponent(worldId)}/my-manager/clients/${encodeURIComponent(wrestlerId)}`,
      { method: 'DELETE' }),

  getManagerOffers: (worldId: string, wrestlerId: string, signal?: AbortSignal) =>
    request<ManagerOffer[]>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/manager-offers`, { signal }),

  answerManager: (worldId: string, wrestlerId: string, managerId: string, yes: boolean) =>
    request<{ text: string }>(
      `/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/manager-offers/${encodeURIComponent(managerId)}`,
      { method: 'PUT', body: JSON.stringify({ yes }) }),

  getCup: (federationId: string, signal?: AbortSignal) =>
    request<CupView>(`/federations/${encodeURIComponent(federationId)}/cup`, { signal }),

  enterCup: (federationId: string, gender: 'male' | 'female', wrestlerIds: string[]) =>
    request<CupView>(`/federations/${encodeURIComponent(federationId)}/cup`,
      { method: 'PUT', body: JSON.stringify({ gender, wrestler_ids: wrestlerIds }) }),

  getPacts: (federationId: string, signal?: AbortSignal) =>
    request<PactsView>(`/federations/${encodeURIComponent(federationId)}/pacts`, { signal }),

  offerPact: (federationId: string, offer: PactOffer) =>
    request<PactsView>(`/federations/${encodeURIComponent(federationId)}/pacts`, { method: 'POST', body: JSON.stringify(offer) }),

  answerPact: (federationId: string, pactId: string, yes: boolean) =>
    request<PactsView>(`/federations/${encodeURIComponent(federationId)}/pacts/${encodeURIComponent(pactId)}`,
      { method: 'PUT', body: JSON.stringify({ yes }) }),

  withdrawPact: (federationId: string, pactId: string) =>
    request<PactsView>(`/federations/${encodeURIComponent(federationId)}/pacts/${encodeURIComponent(pactId)}`, { method: 'DELETE' }),

  getPersona: (federationId: string, signal?: AbortSignal) =>
    request<PromoterPersona>(`/federations/${encodeURIComponent(federationId)}/persona`, { signal }),

  setPersona: (federationId: string, style: string, name: string) =>
    request<PromoterPersona>(`/federations/${encodeURIComponent(federationId)}/persona`,
      { method: 'PUT', body: JSON.stringify({ style, name }) }),

  getPlayerTeam: (worldId: string, wrestlerId: string, signal?: AbortSignal) =>
    request<PlayerTeamView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/team`, { signal }),

  askPartner: (worldId: string, wrestlerId: string, partnerId: string) =>
    request<PlayerTeamView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/team`,
      { method: 'POST', body: JSON.stringify({ partner_id: partnerId }) }),

  answerPartner: (worldId: string, wrestlerId: string, offerId: string, yes: boolean) =>
    request<PlayerTeamView>(
      `/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/team/offers/${encodeURIComponent(offerId)}`,
      { method: 'PUT', body: JSON.stringify({ yes }) }),

  trainTeam: (worldId: string, wrestlerId: string) =>
    request<PlayerTeamView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/team/train`,
      { method: 'POST' }),

  leaveTeam: (worldId: string, wrestlerId: string) =>
    request<PlayerTeamView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/team`,
      { method: 'DELETE' }),

  getMeeting: (worldId: string, signal?: AbortSignal) =>
    request<Meeting>(`/worlds/${encodeURIComponent(worldId)}/meeting`, { signal }),

  getLooseEnds: (federationId: string, signal?: AbortSignal) =>
    request<LooseEnds>(`/federations/${encodeURIComponent(federationId)}/loose-ends`, { signal }),

  getBakeOff: (federationId: string, signal?: AbortSignal) =>
    request<BakeOff>(`/federations/${encodeURIComponent(federationId)}/bake-off`, { signal }),

  startBakeOff: (federationId: string, bookers: string[]) =>
    request<BakeOff>(`/federations/${encodeURIComponent(federationId)}/bake-off`,
      { method: 'POST', body: JSON.stringify({ bookers }) }),

  stopBakeOff: (federationId: string) =>
    request<BakeOff>(`/federations/${encodeURIComponent(federationId)}/bake-off/stop`, { method: 'POST' }),

  getGhost: (federationId: string, signal?: AbortSignal) =>
    request<GhostRace>(`/federations/${encodeURIComponent(federationId)}/ghost`, { signal }),

  searchWorld: (worldId: string, q: string, signal?: AbortSignal) =>
    request<WorldSearch>(`/worlds/${encodeURIComponent(worldId)}/search?q=${encodeURIComponent(q)}`, { signal }),

  getCelebrityOptions: (showId: string, signal?: AbortSignal) =>
    request<CelebrityOptions>(`/shows/${encodeURIComponent(showId)}/celebrity`, { signal }),

  bookCelebrity: (showId: string, celebrity: string, role: string, wrestling?: { partner_id: string; trainer_id?: string }) =>
    request<CelebrityBooking>(`/shows/${encodeURIComponent(showId)}/celebrity`,
      { method: 'POST', body: JSON.stringify({ celebrity, role, ...(wrestling ?? {}) }) }),

  cancelCelebrity: (showId: string) =>
    request<CelebrityBooking>(`/shows/${encodeURIComponent(showId)}/celebrity`, { method: 'DELETE' }),

  getVignettes: (federationId: string, signal?: AbortSignal) =>
    request<VignetteListing>(`/federations/${encodeURIComponent(federationId)}/vignettes`, { signal }),

  startVignettes: (federationId: string, wrestlerId: string, weeks: number, kind: 'debut' | 'return' = 'debut') =>
    request<VignetteRun>(`/federations/${encodeURIComponent(federationId)}/vignettes`,
      { method: 'POST', body: JSON.stringify({ wrestler_id: wrestlerId, weeks, kind }) }),

  cancelVignettes: (vignetteId: string) =>
    request<VignetteRun>(`/vignettes/${encodeURIComponent(vignetteId)}`, { method: 'DELETE' }),

  getEraRuns: (worldId: string, signal?: AbortSignal) =>
    request<EraRuns>(`/worlds/${encodeURIComponent(worldId)}/eras`, { signal }),

  createEraRun: (worldId: string, body: { years: number; name?: string; stop_on: string[] }) =>
    request<EraRunView>(`/worlds/${encodeURIComponent(worldId)}/eras`, { method: 'POST', body: JSON.stringify(body) }),

  getEraRun: (worldId: string, runId: string, signal?: AbortSignal) =>
    request<EraRunView>(`/worlds/${encodeURIComponent(worldId)}/eras/${encodeURIComponent(runId)}`, { signal }),

  getEraPages: (worldId: string, runId: string, kind: string, before?: number, signal?: AbortSignal) =>
    request<{ pages: EraPage[]; before: number | null }>(
      `/worlds/${encodeURIComponent(worldId)}/eras/${encodeURIComponent(runId)}/pages?kind=${kind}&limit=20${before == null ? '' : `&before=${before}`}`,
      { signal }),

  goEraRun: (worldId: string, runId: string, body: { years?: number; stop_on?: string[] } = {}) =>
    request<EraRunBrief>(`/worlds/${encodeURIComponent(worldId)}/eras/${encodeURIComponent(runId)}/go`, { method: 'POST', body: JSON.stringify(body) }),

  stopEraRun: (worldId: string, runId: string) =>
    request<EraRunBrief>(`/worlds/${encodeURIComponent(worldId)}/eras/${encodeURIComponent(runId)}/stop`, { method: 'POST' }),

  removeEraRun: (worldId: string, runId: string) =>
    request<void>(`/worlds/${encodeURIComponent(worldId)}/eras/${encodeURIComponent(runId)}`, { method: 'DELETE' }),

  saveEraEstate: (worldId: string, runId: string, body: { will: Partial<EraWill> | null; note: { text: string; about: string[] } | null }) =>
    request<EraRunView>(`/worlds/${encodeURIComponent(worldId)}/eras/${encodeURIComponent(runId)}/estate`, { method: 'PUT', body: JSON.stringify(body) }),

  saveEraHeir: (worldId: string, runId: string, heir: string, sheet: unknown) =>
    request<EraRunView>(`/worlds/${encodeURIComponent(worldId)}/eras/${encodeURIComponent(runId)}/heir`,
      { method: 'PUT', body: JSON.stringify({ heir, sheet }) }),

  returnFromEra: (worldId: string, runId: string, momentId: string, name: string) =>
    request<{ world_id: string; name: string; agents: { name: string; federation: string; token: string }[] }>(
      `/worlds/${encodeURIComponent(worldId)}/eras/${encodeURIComponent(runId)}/return`,
      { method: 'POST', body: JSON.stringify({ moment_id: momentId, name }) }),

  getSeasonSkips: (worldId: string, signal?: AbortSignal) =>
    request<SeasonSkips>(`/worlds/${encodeURIComponent(worldId)}/skips`, { signal }),

  proposeSeasonSkip: (worldId: string, body: { seasons: number; stop_on: string[]; play_between: number }) =>
    request<SeasonSkips>(`/worlds/${encodeURIComponent(worldId)}/skips`, { method: 'POST', body: JSON.stringify(body) }),

  answerSeasonSkip: (worldId: string, skipId: string, answer: 'agree' | 'decline' | 'resume', stopOn: string[] = []) =>
    request<SeasonSkips>(`/worlds/${encodeURIComponent(worldId)}/skips/${encodeURIComponent(skipId)}/${answer}`, {
      method: 'POST', ...(answer === 'agree' ? { body: JSON.stringify({ stop_on: stopOn }) } : {}),
    }),

  getFranchise: (federationId: string, signal?: AbortSignal) =>
    request<FranchiseDesk>(`/federations/${encodeURIComponent(federationId)}/franchise`, { signal }),

  setFranchiseGuidance: (federationId: string, change: { mode?: FranchiseMode; guidance?: Record<string, unknown> }) =>
    request<FranchiseDesk>(`/federations/${encodeURIComponent(federationId)}/franchise/guidance`, {
      method: 'PUT', body: JSON.stringify(change),
    }),

  addFranchiseOrder: (federationId: string, order: FranchiseOrderInput) =>
    request<FranchiseDesk>(`/federations/${encodeURIComponent(federationId)}/franchise/orders`, {
      method: 'POST', body: JSON.stringify(order),
    }),

  reorderFranchise: (federationId: string, orderIds: string[]) =>
    request<FranchiseDesk>(`/federations/${encodeURIComponent(federationId)}/franchise/orders`, {
      method: 'PUT', body: JSON.stringify({ order_ids: orderIds }),
    }),

  cancelFranchiseOrder: (federationId: string, orderId: string) =>
    request<FranchiseDesk>(
      `/federations/${encodeURIComponent(federationId)}/franchise/orders/${encodeURIComponent(orderId)}`, { method: 'DELETE' }),

  answerFranchise: (federationId: string, decisionId: string, key: string | null) =>
    request<FranchiseDesk>(
      `/federations/${encodeURIComponent(federationId)}/franchise/decisions/${encodeURIComponent(decisionId)}/answer`,
      { method: 'POST', body: JSON.stringify({ key }) }),

  getOwnerTargets: (federationId: string, signal?: AbortSignal) =>
    request<OwnerTargets>(`/federations/${encodeURIComponent(federationId)}/owner-targets`, { signal }),

  argueOwnerTarget: (federationId: string, harder: OwnerTarget['key'], tradeAway?: OwnerTarget['key']) =>
    request<OwnerTargets>(`/federations/${encodeURIComponent(federationId)}/owner-targets/argue`,
      { method: 'POST', body: JSON.stringify({ harder, trade_away: tradeAway }) }),

  getShowForecast: (showId: string, signal?: AbortSignal) =>
    request<CardForecast>(`/shows/${encodeURIComponent(showId)}/forecast`, { signal }),

  getRankings: (federationId: string, signal?: AbortSignal) =>
    request<Rankings>(`/federations/${encodeURIComponent(federationId)}/rankings`, { signal }),

  getRecordBook: (worldId: string, signal?: AbortSignal) =>
    request<RecordBook>(`/worlds/${encodeURIComponent(worldId)}/records`, { signal }),

  getCareer: (worldId: string, wrestlerId: string, signal?: AbortSignal) =>
    request<CareerView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}`, { signal }),

  pitchCharacter: (worldId: string, wrestlerId: string,
    body: { gimmick_name: string; archetype: string; alignment: string; pitch: string }) =>
    request<CareerView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/pitch`,
      { method: 'POST', body: JSON.stringify(body) }),

  setCareerAgent: (worldId: string, wrestlerId: string, agent: string) =>
    request<CareerView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/agent`,
      { method: 'PUT', body: JSON.stringify({ agent }) }),

  workHurt: (worldId: string, wrestlerId: string, working: boolean) =>
    request<CareerView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/work-hurt`,
      { method: working ? 'POST' : 'DELETE' }),

  takeSideGig: (worldId: string, wrestlerId: string, gig: string) =>
    request<CareerView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/gigs`,
      { method: 'POST', body: JSON.stringify({ gig }) }),

  postSocial: (worldId: string, wrestlerId: string, body: { text: string; tone: string; target_wrestler_id?: string }) =>
    request<CareerView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/posts`,
      { method: 'POST', body: JSON.stringify(body) }),

  announceFarewell: (worldId: string, wrestlerId: string, shows: number) =>
    request<CareerView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/farewell`,
      { method: 'POST', body: JSON.stringify({ shows }) }),

  getBookerTalks: (worldId: string, wrestlerId: string, signal?: AbortSignal) =>
    request<BookerTalkView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/booker`,
      { signal }),

  getPlayMatch: (worldId: string, wrestlerId: string, signal?: AbortSignal) =>
    request<PlayMatchView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/match`,
      { signal }),

  callMatchBeat: (worldId: string, wrestlerId: string, matchId: string, call: string) =>
    request<PlayMatchView>(`/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/match`,
      { method: 'POST', body: JSON.stringify({ match_id: matchId, call }) }),

  talkToBooker: (worldId: string, wrestlerId: string,
    body: { ask: BookerAsk; words?: string; target_wrestler_id?: string; championship_id?: string }) =>
    request<BookerTalkView & { talk: BookerTalk }>(
      `/worlds/${encodeURIComponent(worldId)}/career/${encodeURIComponent(wrestlerId)}/booker`,
      { method: 'POST', body: JSON.stringify(body) }),

  getPitchInbox: (worldId: string, signal?: AbortSignal) =>
    request<{ pitches: PitchInboxItem[] }>(`/worlds/${encodeURIComponent(worldId)}/career/pitches`, { signal }),

  decidePitch: (worldId: string, moveId: string, approve: boolean, note?: string) =>
    request<{ pitches: PitchInboxItem[] }>(`/worlds/${encodeURIComponent(worldId)}/career/pitches/${encodeURIComponent(moveId)}`,
      { method: 'PUT', body: JSON.stringify({ approve, note: note || undefined }) }),

  getSchool: (worldId: string, signal?: AbortSignal) =>
    request<SchoolView>(`/worlds/${encodeURIComponent(worldId)}/school`, { signal }),

  openSchool: (worldId: string) =>
    request<SchoolView>(`/worlds/${encodeURIComponent(worldId)}/school`, { method: 'POST' }),

  upgradeSchool: (worldId: string) =>
    request<SchoolView>(`/worlds/${encodeURIComponent(worldId)}/school/level`, { method: 'PUT' }),

  setSchoolCoach: (worldId: string, wrestlerId: string | null) =>
    request<SchoolView>(`/worlds/${encodeURIComponent(worldId)}/school/coach`,
      { method: 'PUT', body: JSON.stringify({ wrestler_id: wrestlerId }) }),

  scoutProspects: (worldId: string, region: string, depth: string) =>
    request<SchoolView>(`/worlds/${encodeURIComponent(worldId)}/school/scouting`,
      { method: 'POST', body: JSON.stringify({ region, depth }) }),

  enrollTrainee: (worldId: string, traineeId: string) =>
    request<SchoolView>(`/worlds/${encodeURIComponent(worldId)}/school/trainees/${encodeURIComponent(traineeId)}/enroll`,
      { method: 'POST' }),

  callUpTrainee: (worldId: string, traineeId: string) =>
    request<SchoolView>(`/worlds/${encodeURIComponent(worldId)}/school/trainees/${encodeURIComponent(traineeId)}/call-up`,
      { method: 'POST' }),

  releaseTrainee: (worldId: string, traineeId: string) =>
    request<SchoolView>(`/worlds/${encodeURIComponent(worldId)}/school/trainees/${encodeURIComponent(traineeId)}`,
      { method: 'DELETE' }),

  getBrands: (worldId: string, signal?: AbortSignal) =>
    request<BrandsView>(`/worlds/${encodeURIComponent(worldId)}/brands`, { signal }),

  splitBrands: (worldId: string, brands: BrandPlan[]) =>
    request<BrandsView>(`/worlds/${encodeURIComponent(worldId)}/brands`,
      { method: 'POST', body: JSON.stringify({ brands }) }),

  unifyBrands: (worldId: string) =>
    request<BrandsView>(`/worlds/${encodeURIComponent(worldId)}/brands`, { method: 'DELETE' }),

  updateBrand: (worldId: string, brandId: string, data: Partial<BrandPlan>) =>
    request<BrandsView>(`/worlds/${encodeURIComponent(worldId)}/brands/${encodeURIComponent(brandId)}`,
      { method: 'PUT', body: JSON.stringify(data) }),

  assignBrand: (worldId: string, wrestlerId: string, brandId: string) =>
    request<BrandsView>(`/worlds/${encodeURIComponent(worldId)}/brand-roster/${encodeURIComponent(wrestlerId)}`,
      { method: 'PUT', body: JSON.stringify({ brand_id: brandId }) }),

  protectBrandWrestler: (worldId: string, wrestlerId: string, isProtected: boolean) =>
    request<BrandsView>(
      `/worlds/${encodeURIComponent(worldId)}/brand-roster/${encodeURIComponent(wrestlerId)}/protect`,
      { method: 'PUT', body: JSON.stringify({ protected: isProtected }) }),

  tradeBrandWrestlers: (worldId: string, wrestlerId: string, otherWrestlerId: string) =>
    request<BrandsView>(`/worlds/${encodeURIComponent(worldId)}/brand-trades`,
      { method: 'POST', body: JSON.stringify({ wrestler_id: wrestlerId, other_wrestler_id: otherWrestlerId }) }),

  setTitleBrand: (worldId: string, championshipId: string, brandId: string | null) =>
    request<BrandsView>(`/worlds/${encodeURIComponent(worldId)}/brand-titles/${encodeURIComponent(championshipId)}`,
      { method: 'PUT', body: JSON.stringify({ brand_id: brandId }) }),

  setPpvBrand: (worldId: string, ppvId: string, brandId: string | null) =>
    request<BrandsView>(`/worlds/${encodeURIComponent(worldId)}/brand-ppvs/${encodeURIComponent(ppvId)}`,
      { method: 'PUT', body: JSON.stringify({ brand_id: brandId }) }),

  getPress: (worldId: string, signal?: AbortSignal) =>
    request<PressView>(`/worlds/${encodeURIComponent(worldId)}/press`, { signal }),

  answerPress: (worldId: string, conferenceId: string, answers: Record<string, string>) =>
    request<PressView>(
      `/worlds/${encodeURIComponent(worldId)}/press/conferences/${encodeURIComponent(conferenceId)}/answers`,
      { method: 'POST', body: JSON.stringify({ answers }) }),

  leakToPress: (worldId: string, reporterId: string) =>
    request<PressView>(`/worlds/${encodeURIComponent(worldId)}/press/leaks`,
      { method: 'POST', body: JSON.stringify({ reporter_id: reporterId }) }),

  getRivals: (worldId: string, signal?: AbortSignal) =>
    request<RivalsView>(`/worlds/${encodeURIComponent(worldId)}/rivals`, { signal }),

  talkToRival: (worldId: string, rivalId: string, approach: string, words?: string) =>
    request<RivalsView>(`/worlds/${encodeURIComponent(worldId)}/rivals/${encodeURIComponent(rivalId)}/talks`,
      { method: 'POST', body: JSON.stringify({ approach, words: words || null }) }),

  answerRivalCall: (worldId: string, callId: string, answer: string) =>
    request<RivalsView>(`/worlds/${encodeURIComponent(worldId)}/rivals/calls/${encodeURIComponent(callId)}/answer`,
      { method: 'POST', body: JSON.stringify({ answer }) }),

  planInvasion: (worldId: string, showId: string, wrestlerIds: string[]) =>
    request<RivalsView>(`/worlds/${encodeURIComponent(worldId)}/rivals/invasions`,
      { method: 'POST', body: JSON.stringify({ show_id: showId, wrestler_ids: wrestlerIds }) }),

  callOffInvasion: (worldId: string, invasionId: string) =>
    request<RivalsView>(
      `/worlds/${encodeURIComponent(worldId)}/rivals/invasions/${encodeURIComponent(invasionId)}/call-off`,
      { method: 'POST' }),

  answerInvasion: (worldId: string, invasionId: string, response: string) =>
    request<RivalsView>(
      `/worlds/${encodeURIComponent(worldId)}/rivals/invasions/${encodeURIComponent(invasionId)}/response`,
      { method: 'POST', body: JSON.stringify({ response }) }),

  getFirstMonth: (worldId: string, signal?: AbortSignal) =>
    request<FirstMonthView>(`/worlds/${encodeURIComponent(worldId)}/first-month`, { signal }),

  dismissFirstMonth: (worldId: string) =>
    request<FirstMonthView>(`/worlds/${encodeURIComponent(worldId)}/first-month/dismiss`, { method: 'POST' }),

  getWorldHistory: (worldId: string, signal?: AbortSignal) =>
    request<WorldHistory>(`/worlds/${encodeURIComponent(worldId)}/history`, { signal }),

  getSeason: (worldId: string, signal?: AbortSignal) =>
    request<SeasonView>(`/worlds/${encodeURIComponent(worldId)}/season`, { signal }),

  voteForAward: (worldId: string, awardId: string, nomineeId: string) =>
    request<SeasonView>(`/worlds/${encodeURIComponent(worldId)}/season/awards/${encodeURIComponent(awardId)}/vote`,
      { method: 'PUT', body: JSON.stringify({ nominee_id: nomineeId }) }),

  pickChallenge: (worldId: string, key: string) =>
    request<SeasonView>(`/worlds/${encodeURIComponent(worldId)}/season/challenges`,
      { method: 'POST', body: JSON.stringify({ key }) }),

  dropChallenge: (worldId: string, challengeId: string) =>
    request<void>(`/worlds/${encodeURIComponent(worldId)}/season/challenges/${encodeURIComponent(challengeId)}`,
      { method: 'DELETE' }),

  getLiveTonight: (worldId: string, signal?: AbortSignal) =>
    request<{ shows: LiveTonight[] }>(`/worlds/${encodeURIComponent(worldId)}/live`, { signal }),

  getLiveShow: (worldId: string, showId: string, signal?: AbortSignal) =>
    request<LiveShow>(`/worlds/${encodeURIComponent(worldId)}/live/${encodeURIComponent(showId)}`, { signal }),

  goLive: (worldId: string, showId: string) =>
    request<LiveShow>(`/worlds/${encodeURIComponent(worldId)}/live/${encodeURIComponent(showId)}/start`, { method: 'POST' }),

  runNextSegment: (worldId: string, showId: string) =>
    request<LiveShow>(`/worlds/${encodeURIComponent(worldId)}/live/${encodeURIComponent(showId)}/next`, { method: 'POST' }),

  answerTrouble: (worldId: string, showId: string, choice: string) =>
    request<LiveShow>(`/worlds/${encodeURIComponent(worldId)}/live/${encodeURIComponent(showId)}/trouble`, { method: 'POST', body: JSON.stringify({ choice }) }),

  callAudible: (worldId: string, showId: string, audible: LiveAudible) =>
    request<LiveShow>(`/worlds/${encodeURIComponent(worldId)}/live/${encodeURIComponent(showId)}/audible`,
      { method: 'POST', body: JSON.stringify(audible) }),

  reactToSegment: (worldId: string, showId: string, segmentId: string, reaction: LiveReaction) =>
    request<LiveShow>(`/worlds/${encodeURIComponent(worldId)}/live/${encodeURIComponent(showId)}/react`,
      { method: 'POST', body: JSON.stringify({ segment_id: segmentId, reaction }) }),

  getPickem: (worldId: string, signal?: AbortSignal) =>
    request<PickemHome>(`/worlds/${encodeURIComponent(worldId)}/pickem`, { signal }),

  getPickemCard: (worldId: string, showId: string, signal?: AbortSignal) =>
    request<PickemCard>(`/worlds/${encodeURIComponent(worldId)}/pickem/shows/${encodeURIComponent(showId)}`, { signal }),

  makePick: (worldId: string, showId: string, matchId: string, wrestlerId: string) =>
    request<PickemCard>(`/worlds/${encodeURIComponent(worldId)}/pickem/shows/${encodeURIComponent(showId)}/matches/${encodeURIComponent(matchId)}`,
      { method: 'PUT', body: JSON.stringify({ wrestler_id: wrestlerId }) }),

  clearPick: (worldId: string, showId: string, matchId: string) =>
    request<void>(`/worlds/${encodeURIComponent(worldId)}/pickem/shows/${encodeURIComponent(showId)}/matches/${encodeURIComponent(matchId)}`,
      { method: 'DELETE' }),

  listPromoBattles: (worldId: string, wrestlerId?: string, signal?: AbortSignal) =>
    request<PromoBattleList>(`/worlds/${encodeURIComponent(worldId)}/promo-battles${wrestlerId ? `?wrestler_id=${encodeURIComponent(wrestlerId)}` : ''}`, { signal }),

  startPromoBattle: (worldId: string, body: { challenger_wrestler_id: string; opponent_wrestler_id: string; content: string; promo_type?: string; spoken?: SpokenDelivery }) =>
    request<PromoBattle>(`/worlds/${encodeURIComponent(worldId)}/promo-battles`, { method: 'POST', body: JSON.stringify(body) }),

  answerPromoBattle: (worldId: string, battleId: string, content: string, spoken?: SpokenDelivery) =>
    request<PromoBattle>(`/worlds/${encodeURIComponent(worldId)}/promo-battles/${encodeURIComponent(battleId)}/answer`, {
      method: 'POST', body: JSON.stringify({ content, spoken }),
    }),

  // Booker's assistant
  getWorkshop: (federationId: string, signal?: AbortSignal) =>
    request<WorkshopView>(`/federations/${encodeURIComponent(federationId)}/workshop`, { signal }),

  createWrestler: (federationId: string, data: NewWrestlerRequest) =>
    request<WorkshopView & { wrestler: WorkshopWrestler }>(
      `/federations/${encodeURIComponent(federationId)}/wrestlers`,
      { method: 'POST', body: JSON.stringify(data) }),

  editWrestler: (federationId: string, wrestlerId: string, data: WrestlerEditRequest) =>
    request<{ wrestler: WorkshopWrestler }>(
      `/federations/${encodeURIComponent(federationId)}/wrestlers/${encodeURIComponent(wrestlerId)}`,
      { method: 'PATCH', body: JSON.stringify(data) }),

  createTitle: (federationId: string, data: TitleRequest) =>
    request<{ title: WorkshopTitle }>(`/federations/${encodeURIComponent(federationId)}/championships`,
      { method: 'POST', body: JSON.stringify(data) }),

  editTitle: (federationId: string, titleId: string, data: TitleRequest) =>
    request<{ title: WorkshopTitle }>(
      `/federations/${encodeURIComponent(federationId)}/championships/${encodeURIComponent(titleId)}`,
      { method: 'PATCH', body: JSON.stringify(data) }),

  retireTitle: (federationId: string, titleId: string) =>
    request<WorkshopView>(
      `/federations/${encodeURIComponent(federationId)}/championships/${encodeURIComponent(titleId)}/retire`,
      { method: 'POST' }),

  vacateTitle: (federationId: string, titleId: string) =>
    request<WorkshopView & { title: WorkshopTitle }>(
      `/federations/${encodeURIComponent(federationId)}/championships/${encodeURIComponent(titleId)}/vacate`,
      { method: 'POST' }),

  awardTitle: (federationId: string, titleId: string, data: AwardTitleRequest) =>
    request<WorkshopView & { title: WorkshopTitle }>(
      `/federations/${encodeURIComponent(federationId)}/championships/${encodeURIComponent(titleId)}/award`,
      { method: 'POST', body: JSON.stringify(data) }),

  getTagTeams: (federationId: string, signal?: AbortSignal) =>
    request<TagTeam[] | { teams?: TagTeam[] }>(
      `/federations/${encodeURIComponent(federationId)}/tag-teams`,
      { signal }).then(res => (Array.isArray(res) ? res : (res.teams ?? []))),

  createTagTeam: (federationId: string, data: CreateTagTeamRequest) =>
    request<{ tag_team: TagTeam }>(
      `/federations/${encodeURIComponent(federationId)}/tag-teams`,
      { method: 'POST', body: JSON.stringify(data) }),

  updateTagTeam: (federationId: string, teamId: string, data: UpdateTagTeamRequest) =>
    request<{ tag_team: TagTeam }>(
      `/federations/${encodeURIComponent(federationId)}/tag-teams/${encodeURIComponent(teamId)}`,
      { method: 'PATCH', body: JSON.stringify(data) }),

  disbandTagTeam: (federationId: string, teamId: string) =>
    request<{ tag_team: TagTeam }>(
      `/federations/${encodeURIComponent(federationId)}/tag-teams/${encodeURIComponent(teamId)}/disband`,
      { method: 'POST' }),

  exportRoster: (federationId: string) =>
    request<RosterFile>(`/federations/${encodeURIComponent(federationId)}/roster/export`),

  importRoster: (federationId: string, file: RosterFile) =>
    request<WorkshopView & { report: ImportReport }>(
      `/federations/${encodeURIComponent(federationId)}/roster/import`,
      { method: 'POST', body: JSON.stringify(file) }),

  getBriefcase: (federationId: string, signal?: AbortSignal) =>
    request<BriefcaseView>(`/federations/${encodeURIComponent(federationId)}/briefcase`, { signal }),

  cashInBriefcase: (federationId: string, showId: string, briefcaseId: string) =>
    request<BriefcaseView>(`/federations/${encodeURIComponent(federationId)}/briefcase/cash-in`,
      { method: 'POST', body: JSON.stringify({ show_id: showId, briefcase_id: briefcaseId }) }),

  getInterviews: (showId: string, signal?: AbortSignal) =>
    request<InterviewView>(`/shows/${encodeURIComponent(showId)}/interviews`, { signal }),

  draftInterview: (showId: string, body: InterviewRequest) =>
    request<{ content: string; written_by: 'ai' | 'template' }>(
      `/shows/${encodeURIComponent(showId)}/interviews/draft`,
      { method: 'POST', body: JSON.stringify(body) }),

  cutInterview: (showId: string, body: InterviewRequest & { content: string }) =>
    request<InterviewView & { interview: PostMatchInterview }>(
      `/shows/${encodeURIComponent(showId)}/interviews`,
      { method: 'POST', body: JSON.stringify(body) }),

  getAssistant: (fedId: string, signal?: AbortSignal) =>
    request<{ federation_id: string; entries: AssistantEntry[] }>(`/federations/${encodeURIComponent(fedId)}/assistant`, { signal }),

  askAssistant: (fedId: string, question: string) =>
    request<AssistantEntry>(`/federations/${encodeURIComponent(fedId)}/assistant`, {
      method: 'POST', body: JSON.stringify({ question }),
    }),

  clearAssistant: (fedId: string) =>
    request<{ federation_id: string; entries: AssistantEntry[] }>(`/federations/${encodeURIComponent(fedId)}/assistant`, {
      method: 'DELETE',
    }),

  // Business office
  getBusinessOffice: (fedId: string, signal?: AbortSignal) =>
    request<BusinessOffice>(`/federations/${encodeURIComponent(fedId)}/business`, { signal }),

  setBusinessLevers: (fedId: string, levers: {
    ticket_level?: TicketLevel; production_level?: ProductionLevel; medical_level?: MedicalLevel;
  }) =>
    request<BusinessOffice>(`/federations/${encodeURIComponent(fedId)}/business/levers`, {
      method: 'PUT', body: JSON.stringify(levers),
    }),

  tvMove: (fedId: string, move: 'open' | 'counter' | 'play' | 'accept' | 'walk', ask?: number, network?: string) =>
    request<BusinessOffice>(`/federations/${encodeURIComponent(fedId)}/business/tv`, {
      method: 'POST', body: JSON.stringify({ move, ...(ask === undefined ? {} : { ask }), ...(network ? { network } : {}) }),
    }),

  sponsorMove: (fedId: string, sponsorId: string, action: 'accept' | 'decline' | 'end') =>
    request<BusinessOffice>(`/federations/${encodeURIComponent(fedId)}/business/sponsors`, {
      method: 'POST', body: JSON.stringify({ sponsor_id: sponsorId, action }),
    }),

  // Contract renewals
  getFederationTalks: (fedId: string, signal?: AbortSignal) =>
    request<FederationTalks>(`/federations/${encodeURIComponent(fedId)}/talks`, { signal }),

  holdTalk: (fedId: string, body: { wrestler_id: string; approach: TalkApproach; words?: string; championship_id?: string }) =>
    request<BackstageTalk>(`/federations/${encodeURIComponent(fedId)}/talks`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  getFederationIncidents: (fedId: string, signal?: AbortSignal) =>
    request<FederationIncidents>(`/federations/${encodeURIComponent(fedId)}/incidents`, { signal }),

  /** What's happening in your wrestlers' own lives, waiting on a word from you. */
  getLifeEvents: (fedId: string, signal?: AbortSignal) =>
    request<LifeEvents>(`/federations/${encodeURIComponent(fedId)}/life-events`, { signal }),

  answerLifeEvent: (eventId: string, response: LifeEventResponse) =>
    request<LifeEvents>(`/life-events/${encodeURIComponent(eventId)}/respond`, {
      method: 'POST', body: JSON.stringify({ response }),
    }),

  respondToIncident: (incidentId: string, response: IncidentResponseKind, weeks?: number) =>
    request<BackstageIncident>(`/incidents/${encodeURIComponent(incidentId)}/respond`, {
      method: 'POST',
      body: JSON.stringify(weeks != null ? { response, weeks } : { response }),
    }),

  getFederationRenewals: (fedId: string, signal?: AbortSignal) =>
    request<FederationRenewals>(`/federations/${encodeURIComponent(fedId)}/renewals`, { signal }),

  getWrestlerRenewal: (wrestlerId: string, signal?: AbortSignal) =>
    request<{ wrestler_id: string; renewal: ContractRenewal | null }>(
      `/wrestlers/${encodeURIComponent(wrestlerId)}/renewal`, { signal },
    ),

  offerRenewal: (renewalId: string, salaryWeekly: number, lengthWeeks?: number, clauses?: ContractClause[]) =>
    request<ContractRenewal>(`/renewals/${encodeURIComponent(renewalId)}/offer`, {
      method: 'POST',
      body: JSON.stringify({
        salary_weekly: salaryWeekly, ...(lengthWeeks ? { length_weeks: lengthWeeks } : {}),
        ...(clauses && clauses.length ? { clauses } : {}),
      }),
    }),

  counterRenewal: (renewalId: string, salaryWeekly: number) =>
    request<ContractRenewal>(`/renewals/${encodeURIComponent(renewalId)}/counter`, {
      method: 'POST', body: JSON.stringify({ salary_weekly: salaryWeekly }),
    }),

  answerRenewal: (renewalId: string, move: 'accept' | 'accept-counter' | 'release' | 'walk') =>
    request<ContractRenewal>(`/renewals/${encodeURIComponent(renewalId)}/${move}`, { method: 'POST' }),

  // Deals between player promoters
  getFederationDeals: (fedId: string, signal?: AbortSignal) =>
    request<FederationDeals>(`/federations/${encodeURIComponent(fedId)}/deals`, { signal }),

  proposeDeal: (fedId: string, proposal: DealProposal) =>
    request<PromoterDeal>(`/federations/${encodeURIComponent(fedId)}/deals`, {
      method: 'POST', body: JSON.stringify(proposal),
    }),

  answerDeal: (dealId: string, move: 'accept' | 'decline' | 'withdraw') =>
    request<PromoterDeal>(`/deals/${encodeURIComponent(dealId)}/${move}`, { method: 'POST' }),

  // Creative plan
  getFederationVision: (fedId: string, signal?: AbortSignal) =>
    request<FederationVision>(`/federations/${encodeURIComponent(fedId)}/vision`, { signal }),

  updateFederationVision: (fedId: string, changes: VisionUpdateInput) =>
    request<FederationVision>(`/federations/${encodeURIComponent(fedId)}/vision`, {
      method: 'PUT', body: JSON.stringify(changes),
    }),

  regenerateFederationVision: (fedId: string) =>
    request<FederationVision>(`/federations/${encodeURIComponent(fedId)}/vision/regenerate`, { method: 'POST' }),

  getFederationIdentity: (fedId: string, signal?: AbortSignal) =>
    request<FederationIdentity>(`/federations/${encodeURIComponent(fedId)}/identity`, { signal }),
  // Shared worlds: invites, turns, watchers and the promotion war
  createInvite: (worldId: string, data: { role?: InviteRole; max_uses?: number; expires_in_days?: number } = {}) =>
    request<WorldInvite>(`/worlds/${worldId}/invites`, { method: 'POST', body: JSON.stringify(data) }),

  previewInvite: (code: string, signal?: AbortSignal) =>
    request<InvitePreview>(`/invites/${encodeURIComponent(code)}`, { signal }),

  listInvites: (worldId: string, signal?: AbortSignal) =>
    request<WorldInvite[]>(`/worlds/${worldId}/invites`, { signal }),

  revokeInvite: (worldId: string, inviteId: string) =>
    request<WorldInvite>(`/worlds/${worldId}/invites/${inviteId}`, { method: 'DELETE' }),

  getTurn: (worldId: string, signal?: AbortSignal) =>
    request<TurnStatus>(`/worlds/${worldId}/turn`, { signal }),

  setTickMode: (worldId: string, tickMode: TickMode) =>
    request<TurnStatus>(`/worlds/${worldId}/turn`, { method: 'PUT', body: JSON.stringify({ tick_mode: tickMode }) }),
  setLeagueClock: (worldId: string, settings: LeagueClockSettings) =>
    request<TurnStatus>(`/worlds/${worldId}/league-clock`, { method: 'PUT', body: JSON.stringify(settings) }),

  getLeague: (worldId: string, signal?: AbortSignal) =>
    request<LeagueView>(`/worlds/${worldId}/league`, { signal }),
  setLeagueRules: (worldId: string, rules: Partial<LeagueRules>) =>
    request<LeagueView>(`/worlds/${worldId}/league`, { method: 'PUT', body: JSON.stringify(rules) }),
  hostDecideDeal: (dealId: string, approve: boolean) =>
    request<{ id: string; status: DealStatus; outcome: string | null }>(
      `/deals/${encodeURIComponent(dealId)}/host`, { method: 'POST', body: JSON.stringify({ approve }) }),

  markReady: (worldId: string, days = 1) =>
    request<ReadyResult>(`/worlds/${worldId}/ready`, { method: 'POST', body: JSON.stringify({ days }) }),

  unmarkReady: (worldId: string) =>
    request<TurnStatus>(`/worlds/${worldId}/ready`, { method: 'DELETE' }),

  getPromotionWar: (worldId: string, signal?: AbortSignal) =>
    request<PromotionWar>(`/worlds/${worldId}/promotion-war`, { signal }),

  watchWorld: (worldId: string, inviteCode: string) =>
    request<Spectator>(`/worlds/${worldId}/spectators`, {
      method: 'POST', body: JSON.stringify({ invite_code: inviteCode }),
    }),

  stopWatching: (worldId: string, userId: string) =>
    request<void>(`/worlds/${worldId}/spectators/${userId}`, { method: 'DELETE' }),

  listWatching: (signal?: AbortSignal) =>
    request<WatchedWorld[]>('/watching', { signal }),
};

export interface SegmentUpdate {
  participant_ids?: string[];
  match_type?: string;
  stipulation?: string | null;
  is_title_match?: boolean;
  championship_id?: string | null;
  planned_winner_id?: string | null;
  planned_finish?: string | null;
  wrestler_id?: string;
  target_wrestler_id?: string | null;
  promo_type?: string;
  turn_wrestler_id?: string | null;
  turn_alignment?: 'face' | 'heel' | null;
  angle_kind?: AngleKind;
  partners?: string[] | null;
  against?: string[] | null;
  ends?: 'clean' | 'brawl' | null;
  surprise?: boolean;
  description?: string | null;
  planned_duration_minutes?: number;
}

export interface CardDraftSegment {
  kind: 'match' | 'promo' | 'angle';
  reason: string;
  participants?: { id: string; name: string }[];
  match_type?: string;
  stipulation?: string | null;
  is_title_match?: boolean;
  championship_id?: string | null;
  championship_name?: string | null;
  planned_winner_id?: string | null;
  planned_winner_name?: string | null;
  planned_finish?: string | null;
  request_id?: string | null;
  wrestler_id?: string;
  wrestler_name?: string;
  angle_kind?: AngleKind | null;
  target_wrestler_id?: string | null;
  target_wrestler_name?: string | null;
  surprise?: boolean;
  surprise_type?: string | null;
}

export interface CardDraft {
  show_id: string;
  segments: CardDraftSegment[];
  left_out: { id: string; name: string; why: string }[];
  builds_to: string | null;
  /** Orders that couldn't be followed, in words. */
  missed_orders?: string[];
  /** What was changed, or will be paid, to keep the region's commission happy. */
  notes?: string[];
}

export interface DraftOrders {
  must_use?: string[];
  keep_off?: string[];
  keep_apart?: [string, string][];
  winners?: string[];
  matches?: number | null;
}

export interface CardDraftBooking {
  kind: 'match' | 'promo' | 'angle';
  participant_ids?: string[];
  match_type?: string;
  stipulation?: string | null;
  is_title_match?: boolean;
  championship_id?: string | null;
  planned_winner_id?: string | null;
  planned_finish?: string | null;
  request_id?: string | null;
  wrestler_id?: string;
  angle_kind?: AngleKind | null;
  target_wrestler_id?: string | null;
  surprise?: boolean;
}

export interface AdvanceJob {
  id: string;
  world_id: string;
  started_by: string;
  status: 'running' | 'done' | 'stopped' | 'failed';
  days_total: number;
  days_done: number;
  until: string | null;
  ppv_name: string | null;
  /** Set when the days belong to a stretch of skipped seasons. */
  skip_id?: string | null;
  /** Why it stopped, for everyone. */
  note?: string | null;
  start_date: string;
  target_date: string;
  game_date: string;
  stop_requested: boolean;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface AwayDigestSection {
  lines: string[];
  more: number;
}

export interface AwayDigest {
  world_id: string;
  days_away: number;
  since_date: string;
  until_date: string;
  since_tick: number;
  until_tick: number;
  opener: string;
  written_by_ai: boolean;
  sections: Record<'results' | 'lost' | 'waiting' | 'rivals', AwayDigestSection> & { done_for_you?: AwayDigestSection };
}

export interface NeedsYouItem {
  kind: string;
  text: string;
  /** The promoter screen where you act on it. */
  screen: string;
  due: string | null;
}

export interface NeedsYou {
  items: NeedsYouItem[];
  more: number;
}

export interface NotificationItem {
  id: string;
  kind: string;
  title: string;
  body: string;
  link: string | null;
  world_id: string | null;
  created_at: string | null;
  read: boolean;
}

export interface NotificationInbox {
  unread: number;
  items: NotificationItem[];
}

export interface NotificationPrefs {
  kinds: Record<string, boolean>;
  descriptions: Record<string, string>;
}

export interface PushStatus {
  enabled: boolean;
  public_key: string | null;
  subscriptions: number;
}
