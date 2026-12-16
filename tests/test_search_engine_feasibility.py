"""Comprehensive test suite for the Intelligent Property Search Engine & Feasibility System.

Covers the 13 benchmark scenarios from Section 14 of the specification,
plus WhatsApp AI pending state tracking, error handling, and privacy constraints:
1. Lower price dead-end (immediate boundary elimination).
2. Upper price dead-end (immediate boundary elimination).
3. Area dead-end (size_min / size_max boundary checks).
4. Missing property type / missing geographical location.
5. Combined impossible conditions via indexed EXISTS verification.
6. Exact match with many candidates (lightweight retrieval & tier ranking).
7. Progressive price relaxation (Phase 1 tight -> Phase 2 expansion).
8. Arabic text search and Egyptian dialect handling.
9. Repeated identical searches (caching verification).
10. Empty inventory handling.
11. Database failure/timeout (returns ERROR, never zero results).
12. Strict private field protection (zero internal notes / commission details).
13. Reference listing / link analysis ("similar apartment" search).
14. WhatsApp AI pending state tracking and remaining time estimation.
15. Permanent error handling (HTTP 403 non-retry).
16. Circuit breaker tripping and cooldown behavior.
"""
from datetime import timedelta
import json
import pytest
from unittest.mock import MagicMock, patch

from sqlalchemy.exc import SQLAlchemyError

from app.arabic_utils import normalize_arabic, extract_keywords, contains_egyptian_real_estate_terms
from app.ai_parser import (
    ExtractedCriteria,
    FieldRequirement,
    Fields,
    Parsed,
    RequirementStatus,
    build_search_criteria_from_parsed,
)
from app.ai_pending import (
    AICircuitBreaker,
    calculate_estimated_remaining,
    classify_error,
    compute_retry_backoff,
    update_run_stage,
)
from app.ai_presenter import (
    generate_presentation_reply,
    prepare_ai_properties_payload,
)
from app.extensions import db
from app.integrations.gemini import GeminiError
from app.models import AIProcessingRun, CentralProperty, Conversation, Message, UserAccount, utcnow
from app.search_engine import (
    CandidateMatch,
    PropertySearchEngine,
    SearchPlanner,
    serialize_client_visible_property,
)
from app.search_feasibility import (
    FeasibilityReport,
    FeasibilityState,
    InventoryStatsService,
    SearchFeasibilityEngine,
)


@pytest.fixture
def search_env(app, owner, make_agent, make_property):
    """Sets up an agent with a realistic property inventory spanning different cities, prices, and types."""
    agent_code, _ = make_agent("karim", "karim-pass-1", ["property.view_published", "whatsapp.view_assigned"])
    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=agent_code).one()
        agent_id = agent.id

    # Populate inventory
    # Mansoura properties (2.5M and 3M)
    p_mansoura_1 = make_property(
        "Mansoura Luxury Flat",
        publish_to=[agent_code],
        city="Dakahlia",
        address="Mansoura, Geish Street",
        property_type="apartment",
        price=2500000,
        bedrooms=3,
        bathrooms=2,
        area=180,
        transaction="sale",
        internal_notes="Commission 2.5%, owner contact: 01000000000",
    )
    p_mansoura_2 = make_property(
        "Mansoura Commercial Space",
        publish_to=[agent_code],
        city="Dakahlia",
        address="Mansoura, University District",
        property_type="commercial",
        price=3000000,
        bedrooms=0,
        bathrooms=1,
        area=120,
        transaction="sale",
        internal_notes="Private floor plan filed in cabinet",
    )

    # Cairo properties (950k, 1.25M, 3.5M, 4M)
    p_cairo_cheap = make_property(
        "Cairo Budget Apartment",
        publish_to=[agent_code],
        city="Cairo",
        address="Nasr City, Zone 8",
        property_type="apartment",
        price=950000,
        bedrooms=2,
        bathrooms=1,
        area=90,
        transaction="sale",
        internal_notes="Owner wants quick cash",
    )
    p_cairo_mid = make_property(
        "Cairo Modern Flat",
        publish_to=[agent_code],
        city="Cairo",
        address="New Cairo, Fifth Settlement",
        property_type="apartment",
        price=1250000,
        bedrooms=3,
        bathrooms=2,
        area=140,
        transaction="sale",
        internal_notes="Commission 2.0%",
    )
    p_cairo_similar = make_property(
        "Cairo Similar Apartment",
        publish_to=[agent_code],
        city="Cairo",
        address="New Cairo, First Settlement",
        property_type="apartment",
        price=1300000,
        bedrooms=3,
        bathrooms=2,
        area=135,
        transaction="sale",
    )
    p_cairo_prime = make_property(
        "Cairo Nile View Penthouse",
        publish_to=[agent_code],
        city="Cairo",
        address="Zamalek, Nile Corniche",
        property_type="apartment",
        price=3500000,
        bedrooms=4,
        bathrooms=3,
        area=220,
        transaction="sale",
        internal_notes="VIP seller - no direct calls",
    )
    p_cairo_top = make_property(
        "Cairo High-end Villa",
        publish_to=[agent_code],
        city="Cairo",
        address="New Cairo, Choueifat",
        property_type="villa",
        price=4000000,
        bedrooms=5,
        bathrooms=4,
        area=350,
        transaction="sale",
        internal_notes="Internal guidance: minimal discount",
    )

    # Alexandria rental (25,000 EGP)
    p_alex_rent = make_property(
        "Alexandria Sea View Summer Flat",
        publish_to=[agent_code],
        city="Alexandria",
        address="Gleem, Corniche",
        property_type="apartment",
        price=25000,
        bedrooms=2,
        bathrooms=1,
        area=100,
        transaction="rent",
        internal_notes="Rent payable 6 months upfront",
    )

    class Env:
        pass

    e = Env()
    e.agent_id = agent_id
    e.agent_code = agent_code
    e.codes = {
        "mansoura_1": p_mansoura_1,
        "mansoura_2": p_mansoura_2,
        "cairo_cheap": p_cairo_cheap,
        "cairo_mid": p_cairo_mid,
        "cairo_similar": p_cairo_similar,
        "cairo_prime": p_cairo_prime,
        "cairo_top": p_cairo_top,
        "alex_rent": p_alex_rent,
    }
    return e


# ==============================================================================
# Scenario 1: Lower Price Dead-End (Section 5.1 & Section 14.1)
# ==============================================================================
def test_scenario_1_lower_price_dead_end(app, search_env):
    """When client asks for price below inventory minimum, detect IMPOSSIBLE immediately."""
    with app.app_context():
        agent = db.session.get(UserAccount, search_env.agent_id)
        # Sales inventory minimum in search_env is 950,000 EGP
        # Request under 500,000 EGP for sale
        criteria = ExtractedCriteria(
            transaction=FieldRequirement(value="sale", status=RequirementStatus.MANDATORY),
            price_max=FieldRequirement(value=500000, status=RequirementStatus.MANDATORY),
        )
        report = SearchFeasibilityEngine.check_feasibility(agent, criteria)
        assert report.state == FeasibilityState.IMPOSSIBLE
        assert report.impossible_filter == "price_max"
        assert "500,000" in report.reason or "500000" in report.reason


# ==============================================================================
# Scenario 2: Upper Price Dead-End (Section 5.1 & Section 14.2)
# ==============================================================================
def test_scenario_2_upper_price_dead_end(app, search_env):
    """When client asks for price above inventory maximum, detect IMPOSSIBLE immediately."""
    with app.app_context():
        agent = db.session.get(UserAccount, search_env.agent_id)
        # Sales inventory maximum is 4,000,000 EGP
        # Client requests over 5,000,000 EGP
        criteria = ExtractedCriteria(
            transaction=FieldRequirement(value="sale", status=RequirementStatus.MANDATORY),
            price_min=FieldRequirement(value=5000000, status=RequirementStatus.MANDATORY),
        )
        report = SearchFeasibilityEngine.check_feasibility(agent, criteria)
        assert report.state == FeasibilityState.IMPOSSIBLE
        assert report.impossible_filter == "price_min"
        assert "5,000,000" in report.reason or "5000000" in report.reason


# ==============================================================================
# Scenario 3: Area Dead-End (Section 5.2 & Section 14.3)
# ==============================================================================
def test_scenario_3_area_dead_end(app, search_env):
    """When requested area is below min or above max available area, detect IMPOSSIBLE."""
    with app.app_context():
        agent = db.session.get(UserAccount, search_env.agent_id)
        # Available areas are 90 sqm to 350 sqm
        # Client asks for area < 50 sqm
        criteria_small = ExtractedCriteria(
            size_max=FieldRequirement(value=50, status=RequirementStatus.MANDATORY)
        )
        report = SearchFeasibilityEngine.check_feasibility(agent, criteria_small)
        assert report.state == FeasibilityState.IMPOSSIBLE
        assert report.impossible_filter == "size_max"

        # Client asks for area > 500 sqm
        criteria_huge = ExtractedCriteria(
            size_min=FieldRequirement(value=500, status=RequirementStatus.MANDATORY)
        )
        report_huge = SearchFeasibilityEngine.check_feasibility(agent, criteria_huge)
        assert report_huge.state == FeasibilityState.IMPOSSIBLE
        assert report_huge.impossible_filter == "size_min"


# ==============================================================================
# Scenario 4: Missing Property Type / Missing Location (Section 14.4)
# ==============================================================================
def test_scenario_4_missing_property_type_or_location(app, search_env):
    """When client does not specify property type or location, search across all available."""
    with app.app_context():
        agent = db.session.get(UserAccount, search_env.agent_id)
        # Client only specifies budget: up to 1,500,000 EGP
        criteria = ExtractedCriteria(
            price_max=FieldRequirement(value=1500000, status=RequirementStatus.FLEXIBLE),
            transaction=FieldRequirement(value="sale", status=RequirementStatus.FLEXIBLE),
        )
        report = SearchFeasibilityEngine.check_feasibility(agent, criteria)
        assert report.state == FeasibilityState.POSSIBLE

        engine = PropertySearchEngine(agent)
        candidates = engine.search(criteria, limit=10)
        # Should return both Cairo cheap (950k) and Cairo mid (1.25M)
        found_codes = {c.code for c in candidates}
        assert search_env.codes["cairo_cheap"] in found_codes
        assert search_env.codes["cairo_mid"] in found_codes


# ==============================================================================
# Scenario 5: Combined Impossible Conditions via Targeted EXISTS (Section 5.3 & 14.5)
# ==============================================================================
def test_scenario_5_combined_impossible_conditions(app, search_env):
    """Even if Mansoura exists and < 1M exists, Mansoura < 1M does not exist."""
    with app.app_context():
        agent = db.session.get(UserAccount, search_env.agent_id)
        # Mansoura properties exist (at 2.5M and 3M)
        # Properties < 1M exist (Cairo cheap at 950k)
        # But in Mansoura there are NO properties < 1M
        criteria = ExtractedCriteria(
            city=FieldRequirement(value="Mansoura", status=RequirementStatus.MANDATORY),
            property_type=FieldRequirement(value="apartment", status=RequirementStatus.MANDATORY),
            price_max=FieldRequirement(value=1000000, status=RequirementStatus.FLEXIBLE),
        )
        report = SearchFeasibilityEngine.check_feasibility(agent, criteria)
        assert report.state == FeasibilityState.IMPOSSIBLE
        # Combined check should detect impossibility and identify flexible price_max for relaxation
        assert report.relaxed_filter == "price_max" or "combined" in report.reason.lower()


# ==============================================================================
# Scenario 6: Exact Match with Multiple Candidates (Section 14.6)
# ==============================================================================
def test_scenario_6_exact_match_many_candidates(app, search_env):
    """Retrieve top matches using lightweight ID retrieval and tier-ranked selection."""
    with app.app_context():
        agent = db.session.get(UserAccount, search_env.agent_id)
        criteria = ExtractedCriteria(
            city=FieldRequirement(value="Cairo", status=RequirementStatus.MANDATORY),
            property_type=FieldRequirement(value="apartment", status=RequirementStatus.MANDATORY),
            bedrooms_min=FieldRequirement(value=3, status=RequirementStatus.FLEXIBLE),
        )
        engine = PropertySearchEngine(agent)
        # Two-step retrieval
        lightweight_matches = engine.fetch_candidate_matches(criteria, limit=30)
        assert len(lightweight_matches) >= 2

        # Verify candidate matches contain ID, code, and tier score
        top_match = lightweight_matches[0]
        assert isinstance(top_match, CandidateMatch)
        assert top_match.property_id > 0
        assert top_match.code.startswith("A")

        # Hydrate to client-visible properties
        full_details = engine.hydrate_candidates(lightweight_matches[:5])
        assert len(full_details) >= 2
        for prop in full_details:
            assert "code" in prop
            assert "title" in prop
            assert "price" in prop
            # Never expose internal notes
            assert "internal_notes" not in prop


# ==============================================================================
# Scenario 7: Progressive Price Relaxation (Section 6 & Section 14.7)
# ==============================================================================
def test_scenario_7_progressive_price_relaxation(app, search_env):
    """Phase 1 tight search expands to Phase 2 relaxation until candidates are found."""
    with app.app_context():
        agent = db.session.get(UserAccount, search_env.agent_id)
        # In New Cairo / Fifth Settlement, cairo_mid is priced at 1,250,000 EGP
        # Client requests: around 1,000,000 EGP in New Cairo with ±100k tight range
        # Phase 1: 900k - 1.1M -> 0 results
        # Phase 2 Expansion 1: ±200k -> 800k - 1.2M -> 0 results
        # Phase 2 Expansion 2: ±300k -> 700k - 1.3M -> matches 1,250,000 EGP!
        criteria = ExtractedCriteria(
            city=FieldRequirement(value="Cairo", status=RequirementStatus.MANDATORY),
            district=FieldRequirement(value="Fifth Settlement", status=RequirementStatus.FLEXIBLE),
            property_type=FieldRequirement(value="apartment", status=RequirementStatus.MANDATORY),
            budget=FieldRequirement(value=1000000, status=RequirementStatus.FLEXIBLE),
            price_min=FieldRequirement(value=900000, status=RequirementStatus.FLEXIBLE),
            price_max=FieldRequirement(value=1100000, status=RequirementStatus.FLEXIBLE),
        )

        planner = SearchPlanner(agent)
        results, stage, relaxed_notes = planner.execute_progressive_search(criteria)

        assert len(results) > 0
        found_codes = [r["code"] for r in results]
        assert search_env.codes["cairo_mid"] in found_codes
        # Verify that relaxation was recorded transparently
        assert stage in ("phase_2_expanded_1", "phase_2_expanded_2", "phase_2_expanded_3")
        assert len(relaxed_notes) > 0


# ==============================================================================
# Scenario 8: Arabic Text Search & Egyptian Dialect Matching (Section 14.8)
# ==============================================================================
def test_scenario_8_arabic_text_search_and_dialect(app, search_env):
    """Normalize Egyptian Arabic dialect terms and match corresponding properties."""
    # Test normalization utility
    raw_ar = "شِقّة فِي المَنْصُورَةِ ١٤٠ مِتْر"
    normalized = normalize_arabic(raw_ar)
    assert "شقه" in normalized
    assert "المنصوره" in normalized
    assert "140" in normalized  # Eastern Arabic numerals converted

    # Test Egyptian real estate keywords detection
    text_sample = "عايز شقة تمليك ٣ اوض تشطيب سوبر لوكس في المنصورة"
    assert contains_egyptian_real_estate_terms(text_sample)
    keywords = extract_keywords(text_sample)
    assert "شقة" in keywords or "شقه" in keywords
    assert "اوض" in keywords or "غرف" in keywords
    assert "لوكس" in keywords or "تشطيب" in keywords

    # Search with Arabic query criteria
    with app.app_context():
        agent = db.session.get(UserAccount, search_env.agent_id)
        criteria = ExtractedCriteria(
            city=FieldRequirement(value="المنصورة", status=RequirementStatus.MANDATORY),
            property_type=FieldRequirement(value="شقة", status=RequirementStatus.MANDATORY),
        )
        engine = PropertySearchEngine(agent)
        candidates = engine.search(criteria, limit=5)
        assert len(candidates) >= 1
        assert candidates[0].code == search_env.codes["mansoura_1"]


# ==============================================================================
# Scenario 9: Repeated Identical Searches & Cache Verification (Section 14.9)
# ==============================================================================
def test_scenario_9_repeated_searches_and_caching(app, search_env):
    """Inventory stats are cached and reused on repeated checks, invalidated on update."""
    with app.app_context():
        agent = db.session.get(UserAccount, search_env.agent_id)
        InventoryStatsService.clear()

        # First call loads stats into cache
        stats_1 = InventoryStatsService.get_stats(agent)
        assert stats_1["count"] >= 7
        assert stats_1["min_price"] == 25000
        assert stats_1["max_price"] == 4000000

        # Spy on get_stats DB query
        with patch.object(InventoryStatsService, "_compute_stats", wraps=InventoryStatsService._compute_stats) as spy:
            stats_2 = InventoryStatsService.get_stats(agent)
            assert stats_2 == stats_1
            # _compute_stats should not be called again because of cache
            spy.assert_not_called()

        # Invalidate cache
        InventoryStatsService.invalidate(agent.id)

        # After invalidation, stats are recomputed
        with patch.object(InventoryStatsService, "_compute_stats", wraps=InventoryStatsService._compute_stats) as spy:
            stats_3 = InventoryStatsService.get_stats(agent)
            assert stats_3["count"] == stats_1["count"]
            spy.assert_called_once()


# ==============================================================================
# Scenario 10: Empty Inventory Handling (Section 14.10)
# ==============================================================================
def test_scenario_10_empty_inventory_handling(app, make_agent):
    """Agent with 0 properties is handled gracefully without errors."""
    agent_code, _ = make_agent("empty_agent", "pass-123", ["property.view_published"])
    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=agent_code).one()
        InventoryStatsService.clear()

        criteria = ExtractedCriteria(
            price_max=FieldRequirement(value=2000000, status=RequirementStatus.MANDATORY)
        )
        report = SearchFeasibilityEngine.check_feasibility(agent, criteria)
        assert report.state == FeasibilityState.IMPOSSIBLE
        assert "no available properties" in report.reason.lower()

        engine = PropertySearchEngine(agent)
        candidates = engine.search(criteria, limit=10)
        assert candidates == []


# ==============================================================================
# Scenario 11: Database Failure / Timeout Handling (Section 14.11)
# ==============================================================================
def test_scenario_11_database_failure_handling(app, search_env):
    """Database query failure returns ERROR state, never treated as zero results."""
    with app.app_context():
        agent = db.session.get(UserAccount, search_env.agent_id)
        criteria = ExtractedCriteria(
            city=FieldRequirement(value="Cairo", status=RequirementStatus.MANDATORY)
        )

        with patch.object(db.session, "query", side_effect=SQLAlchemyError("Connection timed out")):
            report = SearchFeasibilityEngine.check_feasibility(agent, criteria)
            assert report.state == FeasibilityState.ERROR
            assert "database error" in report.reason.lower()
            # Must NOT report as IMPOSSIBLE
            assert report.state != FeasibilityState.IMPOSSIBLE


# ==============================================================================
# Scenario 12: Strict Private Field Protection (Section 11 & Section 14.12)
# ==============================================================================
def test_scenario_12_strict_private_field_protection(app, search_env):
    """Zero internal notes, commissions, or private owner fields reach client or AI payload."""
    with app.app_context():
        prop = CentralProperty.query.filter_by(code=search_env.codes["mansoura_1"]).one()
        assert prop.internal_notes is not None
        assert "Commission" in prop.internal_notes

        # 1. Test client-visible serialization
        serialized = serialize_client_visible_property(prop)
        assert "internal_notes" not in serialized
        assert "commission" not in serialized
        assert "private_custom_fields" not in serialized
        for k, v in serialized.items():
            assert "Commission" not in str(v)
            assert "01000000000" not in str(v)

        # 2. Test AI presentation payload preparation
        ai_payload = prepare_ai_properties_payload([serialized])
        assert len(ai_payload) == 1
        p_data = ai_payload[0]
        assert "internal_notes" not in p_data
        assert "commission" not in p_data
        payload_json = json.dumps(ai_payload)
        assert "01000000000" not in payload_json
        assert "Commission" not in payload_json


# ==============================================================================
# Scenario 13: Reference Listing / Link Analysis Search (Section 10 & 14.13)
# ==============================================================================
def test_scenario_13_reference_listing_search(app, search_env):
    """Search for properties similar to a reference listing code."""
    with app.app_context():
        agent = db.session.get(UserAccount, search_env.agent_id)
        ref_code = search_env.codes["cairo_mid"]  # Cairo 3-bed 1.25M apartment

        # Search for similar properties using reference code
        planner = SearchPlanner(agent)
        criteria = ExtractedCriteria(intent="similar_search")
        similar = planner.search_similar(ref_code, criteria, limit=5)

        assert len(similar) > 0
        found_codes = [p["code"] for p in similar]
        # Reference listing itself should not be presented as a 'similar' alternative
        assert ref_code not in found_codes
        assert search_env.codes["cairo_similar"] in found_codes


# ==============================================================================
# WhatsApp AI Pending State Tracking & Timing (Section 2)
# ==============================================================================
def test_whatsapp_ai_pending_state_tracking(app, search_env):
    """AIProcessingRun updates stages and computes remaining time progressively."""
    with app.app_context():
        from app.models import ClientContact, WhatsAppPhoneNumber
        wn = WhatsAppPhoneNumber(phone_number_id="1001", display_number="+201000000001")
        db.session.add(wn)
        db.session.flush()

        contact = ClientContact(phone="201000000002", name="Client")
        db.session.add(contact)
        db.session.flush()

        conv = Conversation(contact_id=contact.id, number_id=wn.id, assigned_account_id=search_env.agent_id)
        db.session.add(conv)
        db.session.flush()

        msg = Message(conversation_id=conv.id, direction="in", body="عايز شقة في القاهرة", msg_type="text")
        db.session.add(msg)
        db.session.flush()

        run = AIProcessingRun(message_id=msg.id, status="running", attempts=1)
        db.session.add(run)
        db.session.commit()

        # Stage 1: interpretation
        update_run_stage(run, "interpretation")
        assert run.current_stage == "interpretation"
        assert run.estimated_remaining_seconds >= 6
        assert "interpretation_at" in run.stage_metadata

        # Verify serialized conversation surfaces pending state and visible banner text
        from app.messaging import serialize_conversation
        conv_state = serialize_conversation(conv)
        assert conv_state["ai_pending_state"]["active"] is True
        assert conv_state["ai_pending_state"]["stage"] == "interpretation"
        assert "Pending... Please wait" in conv_state["ai_pending_state"]["display_text"]

        # Stage 2: sql_search
        update_run_stage(run, "sql_search")
        assert run.current_stage == "sql_search"
        assert run.estimated_remaining_seconds >= 3
        assert "sql_search_at" in run.stage_metadata

        # Stage 3: property_retrieval
        update_run_stage(run, "property_retrieval")
        assert run.current_stage == "property_retrieval"
        assert run.estimated_remaining_seconds >= 2

        # Stage 4: response_generation
        update_run_stage(run, "response_generation")
        assert run.current_stage == "response_generation"
        assert run.estimated_remaining_seconds >= 1

        # Stage 5: done
        run.status = "done"
        update_run_stage(run, "done")
        assert run.current_stage == "done"
        assert run.estimated_remaining_seconds == 0
        conv_done_state = serialize_conversation(conv)
        assert conv_done_state["ai_pending_state"]["active"] is False


# ==============================================================================
# Error Classification & Non-retryable HTTP 403 (Section 2)
# ==============================================================================
def test_error_classification_and_permanent_auth_error():
    """Permanent HTTP 403 error is non-retryable; 429 quota and 503 temporary are retryable."""
    # 403 Forbidden
    err_403 = GeminiError("auth", "API key not valid (HTTP 403)")
    kind, retryable, msg = classify_error(err_403)
    assert kind == "auth"
    assert retryable is False

    # 429 Rate Limit
    err_429 = GeminiError("quota", "Resource exhausted (HTTP 429)")
    kind, retryable, msg = classify_error(err_429)
    assert kind == "quota"
    assert retryable is True

    # 503 Temporary
    err_503 = GeminiError("temporary", "Backend unavailable (HTTP 503)")
    kind, retryable, msg = classify_error(err_503)
    assert kind == "temporary"
    assert retryable is True

    # Database error
    err_db = SQLAlchemyError("OperationalError: connection dropped")
    kind, retryable, msg = classify_error(err_db)
    assert kind == "db_error"
    assert retryable is False


# ==============================================================================
# Circuit Breaker Tripping & Cooldown (Section 2)
# ==============================================================================
def test_circuit_breaker_tripping_and_cooldown(app):
    """Circuit breaker trips after threshold failures and enters cooldown."""
    with app.app_context():
        AICircuitBreaker.reset()
        assert AICircuitBreaker._state == "CLOSED"

        # Record consecutive failures
        for _ in range(AICircuitBreaker.FAILURE_THRESHOLD):
            AICircuitBreaker.record_failure(is_permanent=False)

        assert AICircuitBreaker._state == "OPEN"
        assert AICircuitBreaker.is_open() is True

        # While open, can_execute returns False when testing flag is enabled
        app.config["TEST_CIRCUIT_BREAKER"] = True
        try:
            assert AICircuitBreaker.can_execute() is False
        finally:
            app.config.pop("TEST_CIRCUIT_BREAKER", None)

        # Reset recovers state
        AICircuitBreaker.reset()
        assert AICircuitBreaker.is_open() is False
        assert AICircuitBreaker._state == "CLOSED"
