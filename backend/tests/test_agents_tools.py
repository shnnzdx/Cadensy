from __future__ import annotations

import json
from datetime import date

from app.agents.base import AgentProviderReply, AgentToolCall, call_agent
from app.agents.tools import build_read_only_trip_tools
from app.domain.places import geoapify
from app.db.models import (
    Plan,
    PlanChange,
    PlanItem,
    Place,
    TimeCard,
    UpdateNotice,
)
from app.domain.plans.workspace_cards import initialize_workspace_cards


def _tools_by_name(db, full_trip):
    tools = build_read_only_trip_tools(
        db,
        trip_id=full_trip["trip"].id,
        actor_membership_id=full_trip["me"].id,
    )
    return {tool.name: tool for tool in tools}


def _json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _write_counts(db) -> dict[str, int]:
    return {
        "plan": db.query(Plan).count(),
        "plan_item": db.query(PlanItem).count(),
        "plan_change": db.query(PlanChange).count(),
        "update_notice": db.query(UpdateNotice).count(),
    }


def _seed_chicago_replacement_places(db, *, include_starbucks: bool = True) -> None:
    rows = [
        Place(
            provider="geoapify",
            provider_place_id="wildberry",
            name="Wildberry Pancakes and Cafe",
            english_name="Wildberry Pancakes and Cafe",
            local_name=None,
            city="Chicago",
            country="United States",
            latitude=41.8828,
            longitude=-87.6233,
            category="catering.cafe",
            address="130 E Randolph St, Chicago, Illinois, United States",
            image_url=None,
            opening_hours="Mo-Su 07:00-12:00",
        )
    ]
    if include_starbucks:
        rows.append(
            Place(
                provider="geoapify",
                provider_place_id="starbucks-reserve",
                name="Starbucks Reserve Chicago Roastery",
                english_name="Starbucks Reserve Chicago Roastery",
                local_name=None,
                city="Chicago",
                country="United States",
                latitude=41.8942,
                longitude=-87.6243,
                category="catering.cafe",
                address="646 N Michigan Ave, Chicago, Illinois, United States",
                image_url=None,
                opening_hours="Mo-Su 07:00-22:00",
            )
        )
    db.add_all(rows)
    db.flush()


def test_read_only_trip_tools_return_normal_results(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    plan = tools["get_current_plan"].handler(day="all")
    facts = tools["get_trip_facts"].handler()
    classification = tools["classify_change"].handler(
        item_title="Art Institute of Chicago",
        new_start_hour=8.0,
        day="all",
    )

    assert plan["days"][0]["items"][0]["title"] == "Art Institute of Chicago"
    assert facts["destination"] == "Chicago"
    assert facts["member_count"] == 6
    assert classification["classification"]["path"] == "confirm"
    finding = classification["classification"]["findings"][0]
    assert "affected_count" not in finding
    assert finding["category"] == "time_window"
    assert finding["suggested_alternative"]


def test_tool_outputs_do_not_expose_member_identity_or_private_preference_text(db, full_trip):
    """Privacy red line: model-visible tool output must stay anonymized."""
    tools = _tools_by_name(db, full_trip)
    outputs = [
        tools["get_current_plan"].handler(day="all"),
        tools["get_trip_facts"].handler(),
        tools["classify_change"].handler(
            item_title="Art Institute of Chicago",
            new_start_hour=8.0,
            day="all",
        ),
        tools["find_replacement_place"].handler(
            item_id=full_trip["art"].id,
            keywords=["cafe"],
        ),
        tools["propose_options"].handler(
            conflict_description="Wednesday feels too crowded.",
            day="all",
        ),
    ]
    combined = _json_text(outputs)

    forbidden = {
        full_trip["me"].id,
        full_trip["members"][0].id,
        "M0",
        "Mia",
        "No activities before 9:00 AM",
        "membership_id",
        "trip_membership_id",
        "original_text",
        "private",
    }
    leaked = [value for value in forbidden if value in combined]
    assert leaked == []


def test_classify_change_guard_rejects_until_current_plan_was_checked(db, full_trip):
    tools = tuple(_tools_by_name(db, full_trip).values())
    result = call_agent(
        system="Use tools.",
        user="Can we move the museum to 8?",
        tools=tools,
        mock_rounds=(
            AgentProviderReply(
                content="",
                tool_calls=(
                    AgentToolCall(
                        id="call-1",
                        name="classify_change",
                        arguments={
                            "item_title": "Art Institute of Chicago",
                            "new_start_hour": 8.0,
                        },
                    ),
                ),
            ),
        ),
        max_rounds=1,
    )

    assert result.tool_results[0]["guard_rejected"] is True
    assert "get_current_plan" in result.tool_results[0]["output"]


def test_propose_options_guard_rejects_until_current_plan_was_checked(db, full_trip):
    tools = tuple(_tools_by_name(db, full_trip).values())
    result = call_agent(
        system="Use tools.",
        user="Suggest options.",
        tools=tools,
        mock_rounds=(
            AgentProviderReply(
                content="",
                tool_calls=(
                    AgentToolCall(
                        id="call-1",
                        name="propose_options",
                        arguments={"conflict_description": "Wednesday is too crowded."},
                    ),
                ),
            ),
        ),
        max_rounds=1,
    )

    assert result.tool_results[0]["guard_rejected"] is True
    assert "get_current_plan" in result.tool_results[0]["output"]


def test_find_replacement_place_guard_rejects_until_current_plan_was_checked(db, full_trip):
    tools = tuple(_tools_by_name(db, full_trip).values())
    result = call_agent(
        system="Use tools.",
        user="Find another cafe.",
        tools=tools,
        mock_rounds=(
            AgentProviderReply(
                content="",
                tool_calls=(
                    AgentToolCall(
                        id="call-1",
                        name="find_replacement_place",
                        arguments={
                            "item_id": full_trip["art"].id,
                            "keywords": ["cafe"],
                        },
                    ),
                ),
            ),
        ),
        max_rounds=1,
    )

    assert result.tool_results[0]["guard_rejected"] is True
    assert "get_current_plan" in result.tool_results[0]["output"]


def test_cross_day_classify_guard_requires_target_day_inspection(db, full_trip):
    tools = tuple(_tools_by_name(db, full_trip).values())
    result = call_agent(
        system="Use tools.",
        user="Move the museum to tomorrow.",
        tools=tools,
        mock_rounds=(
            AgentProviderReply(
                content="",
                tool_calls=(
                    AgentToolCall(
                        id="call-1",
                        name="get_current_plan",
                        arguments={"day": "2026-08-15"},
                    ),
                ),
            ),
            AgentProviderReply(
                content="",
                tool_calls=(
                    AgentToolCall(
                        id="call-2",
                        name="classify_change",
                        arguments={
                            "item_title": "Art Institute of Chicago",
                            "day": "2026-08-15",
                            "new_day_date": "2026-08-16",
                        },
                    ),
                ),
            ),
        ),
        max_rounds=2,
    )

    assert result.tool_results[1]["guard_rejected"] is True
    assert "target day 2026-08-16" in result.tool_results[1]["output"]



def test_cross_day_classify_guard_allows_target_day_after_it_was_checked(db, full_trip):
    tools = tuple(_tools_by_name(db, full_trip).values())
    result = call_agent(
        system="Use tools.",
        user="Move the museum to tomorrow.",
        tools=tools,
        mock_rounds=(
            AgentProviderReply(
                content="",
                tool_calls=(
                    AgentToolCall(
                        id="call-1",
                        name="get_current_plan",
                        arguments={"day": "2026-08-15"},
                    ),
                ),
            ),
            AgentProviderReply(
                content="",
                tool_calls=(
                    AgentToolCall(
                        id="call-2",
                        name="get_current_plan",
                        arguments={"day": "2026-08-16"},
                    ),
                ),
            ),
            AgentProviderReply(
                content="",
                tool_calls=(
                    AgentToolCall(
                        id="call-3",
                        name="classify_change",
                        arguments={
                            "item_title": "Art Institute of Chicago",
                            "day": "2026-08-15",
                            "new_day_date": "2026-08-16",
                        },
                    ),
                ),
            ),
        ),
        max_rounds=3,
    )

    assert result.tool_results[2]["guard_rejected"] is False
    assert result.tool_results[2]["output"]["proposed_patch"]["day_date"] == "2026-08-16"

def test_tools_do_not_write_decision_or_plan_tables(db, full_trip):
    tools = _tools_by_name(db, full_trip)
    before = _write_counts(db)

    tools["get_current_plan"].handler(day="all")
    tools["get_trip_facts"].handler()
    tools["find_replacement_place"].handler(
        item_id=full_trip["art"].id,
        keywords=["cafe"],
    )
    tools["classify_change"].handler(
        item_title="Art Institute of Chicago",
        new_start_hour=19.0,
        day="all",
    )
    tools["propose_options"].handler(
        conflict_description="Wednesday feels too crowded.",
        day="all",
    )

    assert _write_counts(db) == before


def test_get_current_plan_can_query_any_day_or_entire_trip(db, full_trip):
    trip = full_trip["trip"]
    trip.preferred_start_date = date(2026, 8, 18)
    trip.preferred_end_date = date(2026, 8, 20)
    plan = full_trip["plan"]
    db.add(
        PlanItem(
            plan_id=plan.id,
            day_index=3,
            day_date=date(2026, 8, 20),
            start_hour=11.0,
            duration_min=90,
            title="Thursday architecture walk",
            place="Riverwalk",
        )
    )
    db.flush()
    tools = _tools_by_name(db, full_trip)

    all_days = tools["get_current_plan"].handler(day="all")
    wednesday = tools["get_current_plan"].handler(day="Wednesday")
    thursday = tools["get_current_plan"].handler(day="Thursday")

    assert len(all_days["days"]) == 2
    assert wednesday["days"][0]["day_date"] == "2026-08-19"
    assert {item["title"] for item in wednesday["days"][0]["items"]} == {
        "Art Institute of Chicago",
        "Birthday dinner",
    }
    assert thursday["days"][0]["items"][0]["title"] == "Thursday architecture walk"


def test_tool_descriptions_explain_return_values_and_decision_paths(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    assert "check_constraints" not in tools
    assert "Returns each item's id, title, place, start time, end time, and duration" in tools["get_current_plan"].description
    classify_description = tools["classify_change"].description
    assert "Returns one of" in classify_description
    assert "notice" in classify_description
    assert "round" in classify_description
    assert "confirm" in classify_description
    assert "set day to the item's CURRENT day" in classify_description
    assert "target date in new_day_date" in classify_description
    assert "find_replacement_place" in classify_description
    replacement_description = tools["find_replacement_place"].description
    assert "swap an itinerary item for a different place" in replacement_description
    assert "Returns candidates" in replacement_description
    assert "classify_change using new_title" in replacement_description
    propose_description = tools["propose_options"].description
    assert "Returns an options array" in propose_description
    assert "id, kind, label, title, body, tradeoff, item_id, and patch" in propose_description


def test_cross_day_classify_finds_unique_source_item_across_entire_plan(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    result = tools["classify_change"].handler(
        item_title="Art Institute of Chicago",
        new_day_date="2026-08-16",
        day="2026-08-16",
    )

    assert result["item"]["title"] == "Art Institute of Chicago"
    assert result["item"]["day_date"] == "2026-08-15"
    assert result["proposed_patch"]["day_date"] == "2026-08-16"
    assert result["classification"]["path"] in {"notice", "round", "confirm", "reopen_round"}


def test_duplicate_item_title_requires_disambiguation(db, full_trip):
    plan = full_trip["plan"]
    db.add(
        PlanItem(
            plan_id=plan.id,
            day_index=3,
            day_date=date(2026, 8, 16),
            start_hour=10.0,
            duration_min=60,
            title="Art Institute of Chicago",
            place="Michigan Avenue",
        )
    )
    db.flush()
    tools = _tools_by_name(db, full_trip)

    ambiguous = tools["classify_change"].handler(
        item_title="Art Institute of Chicago",
        new_start_hour=11.0,
    )
    narrowed = tools["classify_change"].handler(
        item_title="Art Institute of Chicago",
        new_start_hour=11.0,
        day="2026-08-16",
    )

    assert ambiguous["error"] == "ambiguous_item"
    assert len(ambiguous["matches"]) == 2
    assert narrowed["item"]["day_date"] == "2026-08-16"


def test_get_current_plan_returns_deterministic_end_times(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    plan = tools["get_current_plan"].handler(day="all")
    art = next(
        item
        for day in plan["days"]
        for item in day["items"]
        if item["title"] == "Art Institute of Chicago"
    )

    assert art["id"] == full_trip["art"].id
    assert art["start_time_label"] == "2:00 PM"
    assert art["end_hour"] == 16.5
    assert art["end_time_label"] == "4:30 PM"
    assert art["time_range_label"] == "2:00 PM-4:30 PM"


def test_chat_plan_read_uses_authoritative_time_cards_and_never_returns_stale_start_hour(db, full_trip):
    cards = initialize_workspace_cards(db, plan=full_trip["plan"])
    cards[0].time_value = 9.5
    db.delete(cards[1])
    db.flush()

    plan = _tools_by_name(db, full_trip)["get_current_plan"].handler(day="all")
    items = {item["title"]: item for day in plan["days"] for item in day["items"]}

    assert items["Art Institute of Chicago"]["start_hour"] == 9.5
    assert items["Birthday dinner"]["start_hour"] is None
    assert items["Birthday dinner"]["start_time_label"] is None
    assert any(issue["code"] == "activity_without_time" for issue in plan["issues"])


def test_item_without_duration_reports_the_scheduled_block_as_an_estimate(db, full_trip):
    """A generated itinerary carries no duration, and scheduling treats that as 90
    minutes. The model has to see the same block or it proposes a slot the overlap
    check then rejects."""
    db.add(
        PlanItem(
            plan_id=full_trip["plan"].id,
            day_index=3,
            day_date=date(2026, 8, 16),
            start_hour=15.0,
            duration_min=None,
            title="Generated stop without duration",
            place="Somewhere",
        )
    )
    db.flush()
    tools = _tools_by_name(db, full_trip)

    plan = tools["get_current_plan"].handler(day="all")
    items = {
        item["title"]: item for day in plan["days"] for item in day["items"]
    }

    generated = items["Generated stop without duration"]
    assert generated["duration_min"] is None
    assert generated["duration_assumed"] is True
    assert generated["end_hour"] == 16.5
    assert generated["end_time_label"] == "4:30 PM"
    assert generated["time_range_label"] == "3:00 PM-4:30 PM"

    recorded = items["Art Institute of Chicago"]
    assert recorded["duration_min"] == 150
    assert recorded["duration_assumed"] is False
    assert recorded["end_hour"] == 16.5


def test_propose_options_returns_real_item_ids_and_structured_patches(db, full_trip):
    db.add(
        PlanItem(
            plan_id=full_trip["plan"].id,
            day_index=3,
            day_date=date(2026, 8, 16),
            start_hour=10.0,
            duration_min=90,
            title="Thursday architecture walk",
            place="Riverwalk",
        )
    )
    db.flush()
    tools = _tools_by_name(db, full_trip)
    plan = tools["get_current_plan"].handler(day="all")
    real_item_ids = {
        item["id"]
        for day in plan["days"]
        for item in day["items"]
    }

    result = tools["propose_options"].handler(
        conflict_description="Wednesday feels too crowded.",
        day="all",
    )

    assert [option["id"] for option in result["options"]][0] == "keep"
    assert "split" not in {option["id"] for option in result["options"]}
    # These options are built by deterministic backend rules, not by a model, so
    # they are labelled "computed". Nothing here is AI-generated.
    generated = [option for option in result["options"] if option["kind"] == "computed"]
    assert generated
    for option in result["options"]:
        assert option["item_id"] in real_item_ids
        assert isinstance(option["patch"], dict)
    assert any("day_date" in option["patch"] for option in generated)
    assert any("duration_min" in option["patch"] for option in generated)


def test_find_replacement_place_excludes_places_already_in_current_plan(db, full_trip):
    _seed_chicago_replacement_places(db)
    db.add(
        PlanItem(
            plan_id=full_trip["plan"].id,
            day_index=2,
            day_date=date(2026, 8, 15),
            start_hour=11.0,
            duration_min=60,
            title="Starbucks Reserve Chicago Roastery",
            place="Michigan Avenue",
        )
    )
    db.flush()
    tools = _tools_by_name(db, full_trip)

    result = tools["find_replacement_place"].handler(
        item_id=full_trip["art"].id,
        keywords=["cafe"],
    )

    titles = {candidate["title"] for candidate in result["candidates"]}
    assert "Starbucks Reserve Chicago Roastery" not in titles


def test_find_replacement_place_excludes_places_not_open_for_item_time(db, full_trip):
    _seed_chicago_replacement_places(db)
    tools = _tools_by_name(db, full_trip)

    result = tools["find_replacement_place"].handler(
        item_id=full_trip["art"].id,
        keywords=["cafe"],
    )

    titles = {candidate["title"] for candidate in result["candidates"]}
    assert "Wildberry Pancakes and Cafe" not in titles
    assert "Starbucks Reserve Chicago Roastery" in titles


def test_classify_change_replacement_parameters_become_patch_fields(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    result = tools["classify_change"].handler(
        item_title="Art Institute of Chicago",
        item_id=full_trip["art"].id,
        new_title="Starbucks Reserve Chicago Roastery",
        new_place="Michigan Avenue",
        new_price_per_person=15.0,
        new_lat=41.8942,
        new_lng=-87.6243,
    )

    assert result["proposed_patch"]["title"] == "Starbucks Reserve Chicago Roastery"
    assert result["proposed_patch"]["place"] == "Michigan Avenue"
    assert result["proposed_patch"]["price_per_person"] == 15.0
    assert result["proposed_patch"]["lat"] == 41.8942
    assert result["proposed_patch"]["lng"] == -87.6243


def test_propose_options_targets_the_named_conflict_items_not_the_longest(db, full_trip):
    """A specific overlap must produce options about the items that overlap.

    Without conflict_item_ids the tool can only guess the day's longest item,
    which answers "this day is too full" and answers nothing else.
    """
    walk = PlanItem(
        plan_id=full_trip["plan"].id,
        day_index=2,
        day_date=date(2026, 8, 15),
        start_hour=11.0,
        duration_min=60,
        title="Millennium Park walk",
        place="Millennium Park",
        settledness="loose",
    )
    db.add(walk)
    db.flush()
    tools = _tools_by_name(db, full_trip)

    result = tools["propose_options"].handler(
        conflict_description="Moving the walk to 11:00 would overlap lunch.",
        day="2026-08-15",
        conflict_item_ids=[walk.id],
    )

    assert result["focus_item_id"] == walk.id
    assert {option["item_id"] for option in result["options"]} == {walk.id}
    # The Art Institute is the longest item that day and must not be hijacked.
    assert all(option["item_id"] != full_trip["art"].id for option in result["options"])


def test_propose_options_without_ids_still_loosens_the_heaviest_item(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    result = tools["propose_options"].handler(
        conflict_description="Saturday feels too full.",
        day="2026-08-15",
    )

    assert result["focus_item_id"] == full_trip["art"].id


def test_propose_options_prefers_a_movable_item_over_a_booked_one(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    result = tools["propose_options"].handler(
        conflict_description="The museum runs close to the booked dinner.",
        day="2026-08-15",
        conflict_item_ids=[full_trip["dinner"].id, full_trip["art"].id],
    )

    assert result["focus_item_id"] == full_trip["art"].id


def test_propose_options_offers_a_free_time_on_the_same_day(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    result = tools["propose_options"].handler(
        conflict_description="The museum clashes with the rest of the day.",
        day="2026-08-15",
        conflict_item_ids=[full_trip["art"].id],
    )

    within_day = [o for o in result["options"] if o["id"] == "move-within-day"]
    assert within_day, "an overlap should offer a same-day slot before moving to another day"
    new_hour = within_day[0]["patch"]["start_hour"]
    assert new_hour != full_trip["art"].start_hour
    # The proposed slot must not collide with the booked dinner at 19:00-21:30.
    assert new_hour + (full_trip["art"].duration_min / 60) <= 19.0


def test_propose_options_accepts_assistant_written_options_after_validating_them(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    result = tools["propose_options"].handler(
        conflict_description="The museum runs long.",
        day="2026-08-15",
        conflict_item_ids=[full_trip["art"].id],
        suggestions=[
            {
                "item_id": full_trip["art"].id,
                "start_hour": 10.0,
                "label": "Go early",
                "title": "Start the Art Institute at 10:00 AM",
                "body": "Take the museum first thing so the afternoon opens up.",
                "tradeoff": "It means an earlier start for everyone.",
            }
        ],
    )

    suggested = [o for o in result["options"] if o["kind"] == "assistant"]
    assert len(suggested) == 1
    assert suggested[0]["patch"] == {"start_hour": 10.0}
    assert suggested[0]["title"] == "Start the Art Institute at 10:00 AM"
    # Assistant options come before the generic computed ones, after "keep".
    assert result["options"][1]["kind"] == "assistant"
    assert result["rejected_suggestions"] == []


def test_propose_options_drops_a_suggestion_naming_an_item_that_is_not_there(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    result = tools["propose_options"].handler(
        conflict_description="The museum runs long.",
        day="2026-08-15",
        conflict_item_ids=[full_trip["art"].id],
        suggestions=[
            {
                "item_id": "does-not-exist",
                "start_hour": 10.0,
                "title": "Move the imaginary stop",
            }
        ],
    )

    assert [o for o in result["options"] if o["kind"] == "assistant"] == []
    assert result["rejected_suggestions"][0]["reason"] == "item_id is not an item on this day"


def test_propose_options_drops_a_suggestion_with_no_executable_change(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    result = tools["propose_options"].handler(
        conflict_description="The museum runs long.",
        day="2026-08-15",
        suggestions=[
            {
                "item_id": full_trip["art"].id,
                "title": "Everyone should relax more",
                "body": "No concrete change.",
            }
        ],
    )

    assert [o for o in result["options"] if o["kind"] == "assistant"] == []
    assert "no executable change" in result["rejected_suggestions"][0]["reason"]


def test_propose_options_drops_a_suggestion_outside_the_allowed_day_window(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    result = tools["propose_options"].handler(
        conflict_description="The museum runs long.",
        day="2026-08-15",
        suggestions=[
            {
                "item_id": full_trip["art"].id,
                "start_hour": 3.0,
                "title": "Visit the museum at 3 in the morning",
            }
        ],
    )

    assert [o for o in result["options"] if o["kind"] == "assistant"] == []
    assert "start_hour must be between" in result["rejected_suggestions"][0]["reason"]


def test_assistant_suggestions_never_write_to_the_plan(db, full_trip):
    tools = _tools_by_name(db, full_trip)
    before = _write_counts(db)

    tools["propose_options"].handler(
        conflict_description="The museum runs long.",
        day="2026-08-15",
        suggestions=[
            {
                "item_id": full_trip["art"].id,
                "start_hour": 10.0,
                "title": "Start earlier",
            }
        ],
    )

    assert _write_counts(db) == before


def test_a_cross_day_suggestion_survives_validation(db, full_trip):
    """day_date crosses the JSON/date boundary; a string here used to abort the
    transaction and take every later tool call in the same run down with it."""
    tools = _tools_by_name(db, full_trip)

    result = tools["propose_options"].handler(
        conflict_description="Saturday is crowded.",
        day="2026-08-15",
        suggestions=[
            {
                "item_id": full_trip["art"].id,
                "day_date": "2026-08-16",
                "title": "Move the Art Institute to Sunday",
            }
        ],
    )

    suggested = [o for o in result["options"] if o["kind"] == "assistant"]
    assert suggested, result["rejected_suggestions"]
    assert suggested[0]["patch"] == {"day_date": "2026-08-16"}


def test_a_failed_suggestion_leaves_the_session_usable(db, full_trip):
    tools = _tools_by_name(db, full_trip)

    tools["propose_options"].handler(
        conflict_description="Saturday is crowded.",
        day="2026-08-15",
        suggestions=[{"item_id": full_trip["art"].id, "day_date": "not-a-date"}],
    )

    # The next tool call must still work against the same session.
    assert tools["get_current_plan"].handler(day="all")["days"]


def test_computed_options_are_a_fallback_not_a_supplement(db, full_trip):
    """写了自己的方案时就不再补通用选项，六个选项的选票没人会读完。"""
    tools = _tools_by_name(db, full_trip)

    with_suggestion = tools["propose_options"].handler(
        conflict_description="The museum runs long.",
        day="2026-08-15",
        conflict_item_ids=[full_trip["art"].id],
        suggestions=[
            {
                "item_id": full_trip["art"].id,
                "start_hour": 10.0,
                "title": "Start the Art Institute at 10:00 AM",
            }
        ],
    )
    without = tools["propose_options"].handler(
        conflict_description="The museum runs long.",
        day="2026-08-15",
        conflict_item_ids=[full_trip["art"].id],
    )

    assert [o["id"] for o in with_suggestion["options"]] == ["keep", "suggested-1"]
    assert all(o["kind"] != "computed" for o in with_suggestion["options"])
    # 没有自己的方案时，通用选项照常兜底，否则这张票没得投。
    assert any(o["kind"] == "computed" for o in without["options"])


def test_find_replacement_place_uses_place_service_for_non_chicago_destinations(
    monkeypatch, db, full_trip
):
    full_trip["trip"].destination = "Los Angeles, USA"
    full_trip["art"].title = "Los Angeles Times Globe Lobby"
    full_trip["art"].place = "Downtown Los Angeles"
    full_trip["art"].lat = 34.0519
    full_trip["art"].lng = -118.2445
    full_trip["art"].start_hour = 14.0
    full_trip["art"].duration_min = 120
    db.add(
        PlanItem(
            plan_id=full_trip["plan"].id,
            day_index=3,
            day_date=date(2026, 8, 16),
            start_hour=11.0,
            duration_min=90,
            title="Grand Central Market",
            place="317 S Broadway",
            lat=34.0508,
            lng=-118.2487,
        )
    )
    db.flush()

    calls: list[str] = []

    def fake_fetch_places(destination: str, *, limit: int = 72):
        calls.append(destination)
        assert limit == 72
        return (
            geoapify.GeoapifyPlace(
                provider_place_id="la-times-globe-lobby",
                name="Los Angeles Times Globe Lobby",
                city="Los Angeles",
                country="United States",
                latitude=34.0519,
                longitude=-118.2445,
                category="tourism.attraction",
                address="202 W 1st St, Los Angeles, California, United States",
                image_url=None,
                opening_hours="Mo-Su 09:00-18:00",
                english_name="Los Angeles Times Globe Lobby",
                local_name=None,
            ),
            geoapify.GeoapifyPlace(
                provider_place_id="grand-central-market",
                name="Grand Central Market",
                city="Los Angeles",
                country="United States",
                latitude=34.0508,
                longitude=-118.2487,
                category="catering.restaurant",
                address="317 S Broadway, Los Angeles, California, United States",
                image_url=None,
                opening_hours="Mo-Su 08:00-22:00",
                english_name="Grand Central Market",
                local_name=None,
            ),
            geoapify.GeoapifyPlace(
                provider_place_id="echo-park-lake",
                name="Echo Park Lake",
                city="Los Angeles",
                country="United States",
                latitude=34.0782,
                longitude=-118.2606,
                category="leisure.park",
                address="751 Echo Park Ave, Los Angeles, California, United States",
                image_url=None,
                opening_hours="Mo-Su 05:00-22:30",
                english_name="Echo Park Lake",
                local_name=None,
            ),
            geoapify.GeoapifyPlace(
                provider_place_id="the-broad",
                name="The Broad",
                city="Los Angeles",
                country="United States",
                latitude=34.0544,
                longitude=-118.2507,
                category="entertainment.museum",
                address="221 S Grand Ave, Los Angeles, California, United States",
                image_url=None,
                opening_hours="Mo-Su 10:00-18:00",
                english_name="The Broad",
                local_name=None,
            ),
            geoapify.GeoapifyPlace(
                provider_place_id="early-bird-cafe",
                name="Early Bird Cafe",
                city="Los Angeles",
                country="United States",
                latitude=34.0527,
                longitude=-118.243,
                category="catering.cafe",
                address="200 S Spring St, Los Angeles, California, United States",
                image_url=None,
                opening_hours="Mo-Su 06:00-12:00",
                english_name="Early Bird Cafe",
                local_name=None,
            ),
        )

    monkeypatch.setattr(geoapify, "fetch_places", fake_fetch_places)
    tools = _tools_by_name(db, full_trip)

    result = tools["find_replacement_place"].handler(
        item_id=full_trip["art"].id,
        keywords=["relaxing"],
    )

    assert calls == ["Los Angeles, USA"]
    assert result["item"]["title"] == "Los Angeles Times Globe Lobby"
    assert result["candidates"][0]["title"] == "Echo Park Lake"
    assert result["candidates"][0]["candidate_id"] == "geoapify:echo-park-lake"
    assert result["candidates"][0]["price_per_person"] is None

    titles = {candidate["title"] for candidate in result["candidates"]}
    assert "Los Angeles Times Globe Lobby" not in titles
    assert "Grand Central Market" not in titles
    assert "Early Bird Cafe" not in titles
    assert titles == {"Echo Park Lake"}
