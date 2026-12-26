/**
 * Compares the hand-written types in client.ts with the server's own.
 *
 * There is nothing to run: `tsc` fails here when a field the web app names is
 * gone from the server, was renamed, or now holds another kind of value.
 */
import type * as Client from './client';
import type * as Server from './serverTypes';

/** Fields the server doesn't have, or whose values could never match. */
type Wrong<C, S> = {
  [K in keyof C]-?: K extends keyof S
    ? [NonNullable<C[K]> & NonNullable<S[K]>] extends [never] ? K : never
    : K;
}[keyof C];

/** Fails to compile when any field is wrong, and names it in the error. */
type Fits<Fields extends never> = Fields;

export type Checked = [
  Fits<Wrong<Client.AdvanceJob, Server.AdvanceJobResponse>>,
  Fits<Wrong<Client.AwayDigest, Server.AwayDigestResponse>>,
  Fits<Wrong<Client.BrandPlan, Server.BrandPlan>>,
  Fits<Wrong<Client.CardDraftBooking, Server.DraftSegment>>,
  Fits<Wrong<Client.ChampionshipReign, Server.ChampionshipReignResponse>>,
  Fits<Wrong<Client.DealProposal, Server.DealProposal>>,
  Fits<Wrong<Client.FederationAudience, Server.FederationAudienceResponse>>,
  Fits<Wrong<Client.FeudBeat, Server.FeudBeat>>,
  Fits<Wrong<Client.HousePairing, Server.HousePairing>>,
  Fits<Wrong<Client.HouseShowReport, Server.HouseShowReport>>,
  Fits<Wrong<Client.HypePackage, Server.HypePackage>>,
  Fits<Wrong<Client.InterviewRequest, Server.InterviewBase>>,
  Fits<Wrong<Client.InvitePreview, Server.InvitePreview>>,
  Fits<Wrong<Client.JointShowInfo, Server.JointShowInfo>>,
  Fits<Wrong<Client.LLMSettingsUpdate, Server.LLMSettingsUpdate>>,
  Fits<Wrong<Client.LeagueClock, Server.LeagueClockStatus>>,
  Fits<Wrong<Client.LeagueClockSettings, Server.LeagueClockSettings>>,
  Fits<Wrong<Client.LeagueLogEntry, Server.LeagueLogEntry>>,
  Fits<Wrong<Client.LeagueRules, Server.LeagueRules>>,
  Fits<Wrong<Client.LeagueTeam, Server.LeagueTeam>>,
  Fits<Wrong<Client.LeagueView, Server.LeagueView>>,
  Fits<Wrong<Client.LiveAudible, Server.AudibleRequest>>,
  Fits<Wrong<Client.NeedsYouItem, Server.NeedsYouItem>>,
  Fits<Wrong<Client.NewWrestlerRequest, Server.NewWrestler>>,
  Fits<Wrong<Client.NotificationItem, Server.NotificationItem>>,
  Fits<Wrong<Client.PlayerAction, Server.PlayerActionResponse>>,
  Fits<Wrong<Client.PlayerOptions, Server.PlayerOptions>>,
  Fits<Wrong<Client.PromotionWar, Server.PromotionWarResponse>>,
  Fits<Wrong<Client.PushStatus, Server.PushKeyResponse>>,
  Fits<Wrong<Client.QuarterHourPoint, Server.QuarterHourPoint>>,
  Fits<Wrong<Client.ReadyResult, Server.ReadyResult>>,
  Fits<Wrong<Client.RosterFile, Server.RosterFile>>,
  Fits<Wrong<Client.ScoutingProspect, Server.ScoutingShortlistResponse>>,
  Fits<Wrong<Client.SlotFormat, Server.SlotFormat>>,
  Fits<Wrong<Client.SnapshotMeta, Server.SnapshotMeta>>,
  Fits<Wrong<Client.Spectator, Server.SpectatorResponse>>,
  Fits<Wrong<Client.TalentOffer, Server.TalentOfferResponse>>,
  Fits<Wrong<Client.TalentOfferTerms, Server.TalentOfferCreate>>,
  Fits<Wrong<Client.TapeSize, Server.TapeSize>>,
  Fits<Wrong<Client.TitleRequest, Server.NewTitle>>,
  Fits<Wrong<Client.TurnPlayer, Server.TurnPlayer>>,
  Fits<Wrong<Client.TurnStatus, Server.TurnStatus>>,
  Fits<Wrong<Client.User, Server.UserResponse>>,
  Fits<Wrong<Client.VenueMarket, Server.VenueMarketResponse>>,
  Fits<Wrong<Client.VisionUpdateInput, Server.VisionUpdate>>,
  Fits<Wrong<Client.WarHeadToHead, Server.WarHeadToHead>>,
  Fits<Wrong<Client.WarPromotion, Server.WarPromotion>>,
  Fits<Wrong<Client.WarWeek, Server.WarWeek>>,
  Fits<Wrong<Client.WatchedWorld, Server.WatchedWorld>>,
  Fits<Wrong<Client.World, Server.WorldResponse>>,
  Fits<Wrong<Client.WorldInvite, Server.WorldInviteResponse>>,
  Fits<Wrong<Client.WorldNewsArticle, Server.WorldNewsResponse>>,
  Fits<Wrong<Client.WrestlerGoal, Server.WrestlerGoalResponse>>,
];
