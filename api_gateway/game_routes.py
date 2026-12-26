"""
Game API routes for LLMFed wrestling world.

Aggregator module that includes all game route sub-routers.
Each domain's endpoints are defined in api_gateway/routes/.
"""

from fastapi import APIRouter

from api_gateway.routes.auth_routes import router as auth_router
from api_gateway.routes.world_routes import router as world_router
from api_gateway.routes.federation_routes import router as federation_router
from api_gateway.routes.wrestler_routes import router as wrestler_router
from api_gateway.routes.bake_off_routes import router as bake_off_router
from api_gateway.routes.benefit_routes import router as benefit_router
from api_gateway.routes.campaign_routes import router as campaign_router
from api_gateway.routes.contest_routes import router as contest_router
from api_gateway.routes.chat_channel_routes import router as chat_channel_router
from api_gateway.routes.couples_routes import router as couples_router
from api_gateway.routes.commission_routes import router as commission_router
from api_gateway.routes.festival_routes import router as festival_router
from api_gateway.routes.writers_room_routes import router as writers_room_router
from api_gateway.routes.puzzle_routes import router as puzzle_router
from api_gateway.routes.fantasy_routes import router as fantasy_router
from api_gateway.routes.name_rights_routes import router as name_rights_router
from api_gateway.routes.moveset_routes import router as moveset_router
from api_gateway.routes.motion_routes import router as motion_router
from api_gateway.routes.magazine_routes import router as magazine_router
from api_gateway.routes.cup_routes import router as cup_router
from api_gateway.routes.ring_routes import router as ring_router
from api_gateway.routes.road_agent_routes import router as road_agent_router
from api_gateway.routes.booker_routes import router as booker_router
from api_gateway.routes.touring_title_routes import router as touring_title_router
from api_gateway.routes.crowdfund_routes import router as crowdfund_router
from api_gateway.routes.rookie_draft_routes import router as rookie_draft_router
from api_gateway.routes.second_career_routes import router as second_career_router
from api_gateway.routes.star_rating_routes import router as star_rating_router
from api_gateway.routes.sandbox_routes import router as sandbox_router
from api_gateway.routes.sealed_bid_routes import router as sealed_bid_router
from api_gateway.routes.show_scout_routes import router as show_scout_router
from api_gateway.routes.manager_career_routes import router as manager_career_router
from api_gateway.routes.pact_routes import router as pact_router
from api_gateway.routes.booking_routes import router as booking_router
from api_gateway.routes.storyline_routes import router as storyline_router
from api_gateway.routes.stable_manager_routes import router as stable_manager_router
from api_gateway.routes.skip_routes import router as skip_router
from api_gateway.routes.era_routes import router as era_router
from api_gateway.routes.snapshot_routes import router as snapshot_router
from api_gateway.routes.analytics_routes import router as analytics_router
from api_gateway.routes.tournament_routes import router as tournament_router
from api_gateway.routes.llm_routes import router as llm_router
from api_gateway.routes.intent_routes import router as intent_router
from api_gateway.routes.vision_routes import router as vision_router
from api_gateway.routes.social_routes import router as social_router
from api_gateway.routes.timeline_routes import router as timeline_router
from api_gateway.routes.dream_match_routes import router as dream_match_router
from api_gateway.routes.renewal_routes import router as renewal_router
from api_gateway.routes.business_routes import router as business_router
from api_gateway.routes.assistant_routes import router as assistant_router
from api_gateway.routes.briefcase_routes import router as briefcase_router
from api_gateway.routes.interview_routes import router as interview_router
from api_gateway.routes.custom_roster_routes import router as custom_roster_router
from api_gateway.routes.tag_team_routes import router as tag_team_router
from api_gateway.routes.notification_routes import router as notification_router
from api_gateway.routes.deal_routes import router as deal_router
from api_gateway.routes.talk_routes import router as talk_router
from api_gateway.routes.injury_routes import router as injury_router
from api_gateway.routes.merch_routes import router as merch_router
from api_gateway.routes.card_draft_routes import router as card_draft_router
from api_gateway.routes.advance_routes import router as advance_router
from api_gateway.routes.digest_routes import router as digest_router
from api_gateway.routes.promo_battle_routes import router as promo_battle_router
from api_gateway.routes.pickem_routes import router as pickem_router
from api_gateway.routes.live_show_routes import router as live_show_router
from api_gateway.routes.season_routes import router as season_router
from api_gateway.routes.show_page_routes import router as show_page_router
from api_gateway.routes.career_routes import router as career_router
from api_gateway.routes.history_routes import router as history_router
from api_gateway.routes.school_routes import router as school_router
from api_gateway.routes.brand_routes import router as brand_router
from api_gateway.routes.press_routes import router as press_router
from api_gateway.routes.rival_routes import router as rival_router
from api_gateway.routes.first_month_routes import router as first_month_router
from api_gateway.routes.bot_routes import router as bot_router
from api_gateway.routes.rankings_routes import router as rankings_router
from api_gateway.routes.forecast_routes import router as forecast_router
from api_gateway.routes.franchise_routes import router as franchise_router
from api_gateway.routes.owner_target_routes import router as owner_target_router
from api_gateway.routes.vignette_routes import router as vignette_router
from api_gateway.routes.celebrity_routes import router as celebrity_router
from api_gateway.routes.achievement_routes import router as achievement_router
from api_gateway.routes.search_routes import router as search_router
from api_gateway.routes.export_routes import router as export_router
from api_gateway.routes.follow_routes import router as follow_router
from api_gateway.routes.form_routes import router as form_router
from api_gateway.routes.ratings_history_routes import router as ratings_history_router
from api_gateway.routes.repackage_routes import router as repackage_router
from api_gateway.routes.feud_template_routes import router as feud_template_router
from api_gateway.routes.manager_fit_routes import router as manager_fit_router
from api_gateway.routes.workload_routes import router as workload_router
from api_gateway.routes.referee_routes import router as referee_router
from api_gateway.routes.finance_routes import router as finance_router
from api_gateway.routes.team_name_routes import router as team_name_router
from api_gateway.routes.length_routes import router as length_router
from api_gateway.routes.culture_routes import router as culture_router
from api_gateway.routes.mentorship_routes import router as mentorship_router
from api_gateway.routes.business_cycle_routes import router as business_cycle_router
from api_gateway.routes.unification_routes import router as unification_router

router = APIRouter()

router.include_router(auth_router)
router.include_router(world_router)
router.include_router(federation_router)
router.include_router(wrestler_router)
router.include_router(booking_router)
router.include_router(storyline_router)
router.include_router(stable_manager_router)
router.include_router(snapshot_router)
router.include_router(analytics_router)
router.include_router(tournament_router)
router.include_router(llm_router)
router.include_router(intent_router)
router.include_router(vision_router)
router.include_router(social_router)
router.include_router(timeline_router)
router.include_router(dream_match_router)
router.include_router(renewal_router)
router.include_router(deal_router)
router.include_router(talk_router)
router.include_router(injury_router)
router.include_router(merch_router)
router.include_router(card_draft_router)
router.include_router(advance_router)
router.include_router(digest_router)
router.include_router(promo_battle_router)
router.include_router(pickem_router)
router.include_router(live_show_router)
router.include_router(season_router)
router.include_router(show_page_router)
router.include_router(career_router)
router.include_router(history_router)
router.include_router(school_router)
router.include_router(brand_router)
router.include_router(press_router)
router.include_router(rival_router)
router.include_router(first_month_router)
router.include_router(bot_router)
router.include_router(rankings_router)
router.include_router(forecast_router)
router.include_router(franchise_router)
router.include_router(skip_router)
router.include_router(era_router)
router.include_router(owner_target_router)
router.include_router(vignette_router)
router.include_router(celebrity_router)
router.include_router(achievement_router)
router.include_router(search_router)
router.include_router(export_router)
router.include_router(follow_router)
router.include_router(form_router)
router.include_router(ratings_history_router)
router.include_router(bake_off_router)
router.include_router(pact_router)
router.include_router(cup_router)
router.include_router(benefit_router)
router.include_router(magazine_router)
router.include_router(motion_router)
router.include_router(moveset_router)
router.include_router(name_rights_router)
router.include_router(fantasy_router)
router.include_router(puzzle_router)
router.include_router(writers_room_router)
router.include_router(festival_router)
router.include_router(commission_router)
router.include_router(couples_router)
router.include_router(chat_channel_router)
router.include_router(contest_router)
router.include_router(campaign_router)
router.include_router(sealed_bid_router)
router.include_router(sandbox_router)
router.include_router(star_rating_router)
router.include_router(second_career_router)
router.include_router(road_agent_router)
router.include_router(booker_router)
router.include_router(touring_title_router)
router.include_router(crowdfund_router)
router.include_router(ring_router)
router.include_router(rookie_draft_router)
router.include_router(show_scout_router)
router.include_router(manager_career_router)
router.include_router(repackage_router)
router.include_router(feud_template_router)
router.include_router(manager_fit_router)
router.include_router(workload_router)
router.include_router(referee_router)
router.include_router(finance_router)
router.include_router(team_name_router)
router.include_router(length_router)
router.include_router(culture_router)
router.include_router(mentorship_router)
router.include_router(business_cycle_router)
router.include_router(unification_router)
router.include_router(business_router)
router.include_router(assistant_router)
router.include_router(briefcase_router)
router.include_router(interview_router)
router.include_router(custom_roster_router)
router.include_router(tag_team_router)
router.include_router(notification_router)
