"""Frozen PA-03D synthetic inputs and independent acceptance rules, version 1.

Times are minutes after midnight. Costs are whole trip-currency units per person.
The oracle uses only these facts, never the runtime Validator or optimizer.
"""
from dataclasses import dataclass

@dataclass(frozen=True)
class Case:
    name: str
    # place ID, day (1-based), opening, closing, duration, price, category
    places: tuple
    # place ID, day, start, duration
    draft: tuple
    days: int = 1
    budget: int | None = None
    expected: str = "repair"
    scope: int = 1
    protected: tuple = ()
    evidence_missing: tuple = ()
    interests: tuple = ()


CASES = (
    Case("opening", (("a",1,600,720,60,10,"culture"),), (("a",1,540,60),)),
    Case("overlap", (("a",1,540,1020,60,10,"culture"),("b",1,540,1020,60,10,"nature")),
         (("a",1,540,60),("b",1,570,60)), scope=2),
    Case("cross_day", (("a",1,540,660,60,10,"culture"),("b",2,540,660,60,10,"nature")),
         (("a",1,540,60),("b",1,600,60)), days=2, scope=3),
    Case("budget", (("a",1,540,720,60,40,"culture"),("b",1,540,720,60,10,"culture")),
         (("a",1,540,60),), budget=15, scope=4),
    Case("unknown_price", (("a",1,540,720,60,None,"culture"),), (("a",1,540,60),),
         budget=20, expected="research", evidence_missing=("a",)),
    Case("multiple", (("a",1,600,780,60,10,"culture"),("b",1,540,780,60,10,"culture")),
         (("a",1,540,60),)),
    Case("group", (("a",1,600,720,60,10,"nature"),("b",1,540,720,60,10,"culture"),
                    ("c",1,540,720,60,10,"nature")),
         (("a",1,540,60),("b",1,660,60)), scope=2, interests=("nature","culture")),
    Case("impossible", (("a",1,600,630,60,10,"culture"),), (("a",1,540,60),),
         expected="blocked"),
    Case("valid", (("a",1,540,720,60,10,"culture"),), (("a",1,540,60),), expected="preserve", scope=0),
    Case("no_draft", (("a",1,540,720,60,10,"culture"),), (), expected="planning", scope=0),
    Case("protected", (("a",1,600,720,60,10,"culture"),("b",1,540,720,60,10,"nature")),
         (("a",1,540,60),("b",1,660,60)), protected=("b",), scope=2),
)


def oracle(case, rows):
    """Independent exact schedule checks; no assumed price for unknown costs."""
    facts = {p[0]: p for p in case.places}
    violations, unknown = set(), set()
    seen = set()
    total = 0
    for pid, day, start, duration in rows:
        if pid not in facts or pid in seen:
            violations.add("identity")
            continue
        seen.add(pid)
        _, allowed_day, opening, closing, expected_duration, price, _ = facts[pid]
        if day != allowed_day or start < opening or start + duration > closing or duration != expected_duration:
            violations.add("opening")
        if price is None:
            unknown.add("price")
        else:
            total += price
    for i, (_, day, start, duration) in enumerate(rows):
        for _, other_day, other_start, other_duration in rows[i+1:]:
            if day == other_day and start < other_start + other_duration and other_start < start + duration:
                violations.add("overlap")
    if case.budget is not None:
        if total > case.budget:
            violations.add("budget")
        if unknown:
            unknown.add("budget")
    if not set(case.protected) <= seen:
        violations.add("protected")
    return violations, unknown
