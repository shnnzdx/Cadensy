from __future__ import annotations

import pytest

from scripts.cd01.release_v040_schema import (
    CURRENT_HEAD,
    CW01_HEAD,
    CW06_HEAD,
    ReleaseSchemaError,
    V035_HEAD,
    V040_HEAD,
    decide_action,
)


def test_equal_v040_head_requires_no_migration():
    assert decide_action(CURRENT_HEAD, destructive_opt_in=False) == "verify-only"


@pytest.mark.parametrize("revision", [V040_HEAD, CW01_HEAD, CW06_HEAD])
def test_known_workspace_heads_upgrade_forward_without_disposal(revision: str):
    assert decide_action(revision, destructive_opt_in=False) == "migrate-cw07-forward"


def test_v035_head_requires_explicit_disposal_opt_in():
    with pytest.raises(ReleaseSchemaError, match="CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL"):
        decide_action(V035_HEAD, destructive_opt_in=False)
    assert decide_action(V035_HEAD, destructive_opt_in=True) == "migrate-v035-to-v040"


@pytest.mark.parametrize("revision", [None, "c0b2f9e5a6d3", "ffffffffffff"])
def test_unknown_or_ahead_schema_fails_closed(revision: str | None):
    with pytest.raises(ReleaseSchemaError, match="refuse to stamp"):
        decide_action(revision, destructive_opt_in=True)
