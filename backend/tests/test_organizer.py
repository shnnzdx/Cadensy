"""Organizer preference-collection reminder rules."""

from __future__ import annotations

import pytest

from app.domain.preferences import reminders as org


def test_a_participant_cannot_send_preference_reminders(db, full_trip):
    participant = full_trip["members"][1]
    with pytest.raises(org.OrganizerOnly):
        org.remind(db, participant, full_trip["members"][2].id)


def test_a_reminder_reaches_only_the_person_it_is_for(db, full_trip):
    """Naming someone in front of the group turns silence into pressure."""
    target = full_trip["members"][2]
    notice = org.remind(db, full_trip["me"], target.id)

    assert notice.recipient_membership_id == target.id
    # and never carries who sent it
    assert not hasattr(notice, "actor_membership_id")


def test_you_cannot_nag(db, full_trip):
    target = full_trip["members"][2]
    org.remind(db, full_trip["me"], target.id)

    with pytest.raises(org.TooSoonToRemind):
        org.remind(db, full_trip["me"], target.id)


def test_nobody_reminds_someone_who_already_answered(db, full_trip):
    target = full_trip["members"][2]
    target.status = "preferences_submitted"
    db.flush()

    with pytest.raises(org.NothingToDo):
        org.remind(db, full_trip["me"], target.id)
