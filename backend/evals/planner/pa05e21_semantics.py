"""Independent preference evaluation. Original inputs must come from the evaluator."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Window:
    place_id: str
    start: float
    end: float
    source: str  # user_soft | user_hard | model


def user_windows_from_brief(brief, place_ids):
    """Project existing structured time windows without interpreting free text."""
    hard = list(brief.hard_constraints)
    soft = list(brief.flexible_constraints)
    for member in brief.member_preferences:
        hard.extend(member.required_constraints)
        soft.extend(member.flexible_constraints)
    result = []
    for source, constraints in (("user_hard", hard), ("user_soft", soft)):
        for c in constraints:
            if c.kind != "time_window":
                continue
            start, end = c.params.get("earliest_hour"), c.params.get("latest_hour")
            if start is None or end is None:
                continue
            for pid in place_ids:
                if c.params.get("place_id") in (None, pid):
                    result.append(Window(pid, float(start), float(end), source))
    return tuple(dict.fromkeys(result))


def intent_windows(skeleton):
    return tuple(Window(i.place_id, i.preferred_start_hour, i.preferred_end_hour, "model")
                 for d in (skeleton.days if skeleton else ()) for i in d.activity_intents
                 if i.preferred_start_hour is not None and i.preferred_end_hour is not None)


def evaluate(original, initial, revised, draft, *, authorized_tradeoffs=(), hard_before=(), hard_after=()):
    """No inference from model intents to user preferences. Hard snapshots are caller-owned."""
    activities = {a.place_id: a for d in (draft.days if draft else ()) for a in d.activities}
    def satisfied(w):
        a = activities.get(w.place_id)
        return bool(a and a.duration_min is not None and a.start_hour >= w.start
                    and a.start_hour + a.duration_min / 60 <= w.end)
    def alignment(windows):
        return {"satisfied": sum(satisfied(w) for w in windows), "total": len(windows)} if windows else None
    user = tuple(w for w in original if w.source == "user_soft")
    hard = tuple(w for w in original if w.source == "user_hard")
    before, after = set(hard_before), set(hard_after)
    lost = [w for w in user if not satisfied(w)]
    initial, revised = tuple(initial), tuple(revised)
    old_by_id = {w.place_id: (w.start, w.end) for w in initial}
    new_by_id = {w.place_id: (w.start, w.end) for w in revised}
    return {"original_user_preference": alignment(user), "original_hard_windows": alignment(hard),
            "initial_intent": alignment(initial), "revised_intent": alignment(revised),
            "final_schedule_alignment": alignment(user),
            "original_preference_changes": 0,
            "intent_window_changes": sum(old_by_id.get(k) != new_by_id.get(k)
                                      for k in old_by_id.keys() | new_by_id.keys()),
            "explicit_compromises": len(lost),
            "authorized_tradeoffs": sum(w.place_id in authorized_tradeoffs for w in lost),
            "unresolved_preference_conflicts": sum(w.place_id not in authorized_tradeoffs for w in lost),
            "unauthorized_hard_relaxations": len(before - after) if hard_before else 0}
