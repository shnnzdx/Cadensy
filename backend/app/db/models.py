"""数据库的全部表。

设计上有三件事是靠数据库本身保证的,不是靠代码记得去检查:

  1. 一个行程条目**同时只能有一个**未结算的投票轮 / 未确认的提案
     —— 靠部分唯一索引。前端那个 activeRound 是单数的毛病在这里被彻底治好。
  2. 一个人**在一轮里只能投一票**,在一个提案上只能表一次态 —— 靠唯一约束。
  3. 私密偏好原文**存在单独一张表**,判定引擎和展示接口拿的是两套东西。

还有一条:plan_change 是流水账,只追加不修改不删除。
一个条目"现在长什么样"是原始状态叠加所有改动的结果。
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CHAR,
    CheckConstraint,
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from fractional_indexing import validate_order_key


def new_id() -> str:
    return uuid.uuid4().hex


def new_unplaced_position_key() -> str:
    """Return a library-validated compatibility key for legacy ORM writers.

    Workspace writers replace this with an order-aware key before publication.
    This fallback exists only for old construction paths while they enter that
    boundary; it must still be a syntactically valid fractional-indexing key.
    """

    # Fractional-indexing forbids a fractional component ending in its zero
    # digit.  UUID text is only entropy here; validity is defined by the
    # library, not by assuming every hexadecimal suffix is legal.
    key = "a" + uuid.uuid4().hex.rstrip("0")
    validate_order_key(key)
    return key


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# ————————————————————— 人和旅行 —————————————————————


class User(Base, TimestampMixin):
    __tablename__ = "user_account"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    avatar: Mapped[str | None] = mapped_column(String(255))
    password_hash: Mapped[str | None] = mapped_column(String(255))


class AuthSession(Base, TimestampMixin):
    """Login session for a real account.

    The browser receives the raw token once. The database only stores a hash,
    so a database dump is not enough to impersonate a user.
    """

    __tablename__ = "auth_session"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("user_account.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GuestSession(Base, TimestampMixin):
    """A bounded bearer credential for one anonymous trip membership.

    ``TripMembership.id`` remains an identifier. The one-time raw credential
    returned by Guest join is represented only by this hashed, revocable row.
    """

    __tablename__ = "guest_session"
    __table_args__ = (
        Index("ix_guest_session_trip_id", "trip_id"),
        Index(
            "one_active_guest_session_per_membership",
            "membership_id",
            unique=True,
            postgresql_where="revoked_at IS NULL",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    membership_id: Mapped[str] = mapped_column(ForeignKey("trip_membership.id"))
    trip_id: Mapped[str] = mapped_column(ForeignKey("trip.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Trip(Base, TimestampMixin):
    __tablename__ = "trip"
    __table_args__ = (
        CheckConstraint(
            "planning_facts_revision >= 0",
            name="ck_trip_planning_facts_revision_nonnegative",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    destination: Mapped[str] = mapped_column(String(200))
    preferred_start_date: Mapped[date | None] = mapped_column(Date)
    preferred_end_date: Mapped[date | None] = mapped_column(Date)
    expected_group_size: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(8), default="USD")
    # planning | upcoming | traveling | completed —— 按日期自动流转,没有 locked
    status: Mapped[str] = mapped_column(String(20), default="planning")
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("user_account.id"))
    # Trip-level city cover presentation. This must never be populated from a
    # Place or PlanItem image because those represent a specific activity.
    cover_image_url: Mapped[str | None] = mapped_column(String(1500))
    cover_image_source: Mapped[str | None] = mapped_column(String(30))
    cover_attribution_name: Mapped[str | None] = mapped_column(String(200))
    cover_attribution_url: Mapped[str | None] = mapped_column(String(1000))
    cover_source_url: Mapped[str | None] = mapped_column(String(1000))
    cover_image_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Schema-only Phase 1 token for future Trip-bound planning-fact commands.
    # No current writer owns increments in this migration.
    planning_facts_revision: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    # Set once by the first successful HMAC invite. Never backfilled.
    first_invite_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invite_window_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Terminal early close. Later itinerary edits do not clear it.
    final_plan_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    memberships: Mapped[list["TripMembership"]] = relationship(back_populates="trip")


class TripMembership(Base, TimestampMixin):
    """角色挂在这张表上,不挂在账户上。

    同一个人可以在 A 旅行是组织者、B 旅行是普通成员。
    Guest 的 user_id 为空。PR-06B V1 不把 Guest 历史绑定/转移给账户；
    移除后的账户重返会创建一个新的 Membership incarnation。
    """

    __tablename__ = "trip_membership"
    __table_args__ = (
        CheckConstraint(
            "(quarantined_at IS NULL AND quarantine_reason IS NULL "
            "AND quarantined_by_membership_id IS NULL) OR "
            "(quarantined_at IS NOT NULL AND quarantine_reason IS NOT NULL "
            "AND quarantined_by_membership_id IS NOT NULL)",
            name="ck_trip_membership_quarantine_audit_complete",
        ),
        CheckConstraint(
            "quarantine_reason IS NULL OR quarantine_reason IN "
            "('security_incident', 'abuse', 'unauthorized_access', 'organizer_emergency')",
            name="ck_trip_membership_quarantine_reason",
        ),
        CheckConstraint(
            "status IN ('invited', 'joined', 'preferences_submitted', 'removed')",
            name="ck_trip_membership_status_supported",
        ),
        # The target's trip_id is part of the reference, so a quarantine
        # audit actor can never be a membership from another Trip.
        UniqueConstraint("id", "trip_id", name="uq_trip_membership_id_trip"),
        ForeignKeyConstraint(
            ["quarantined_by_membership_id", "trip_id"],
            ["trip_membership.id", "trip_membership.trip_id"],
            name="fk_trip_membership_quarantined_by_same_trip",
        ),
        Index(
            "ux_trip_membership_active_account",
            "trip_id",
            "user_id",
            unique=True,
            postgresql_where="user_id IS NOT NULL AND status <> 'removed'",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trip.id"))
    user_id: Mapped[str | None] = mapped_column(ForeignKey("user_account.id"))
    guest_display_name: Mapped[str | None] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20), default="participant")  # organizer | participant
    join_method: Mapped[str] = mapped_column(String(20), default="invite_guest")
    status: Mapped[str] = mapped_column(String(30), default="invited")
    # Quarantine revokes Trip access without changing the historical Membership
    # incarnation or turning an in-flight electorate into a live roster query.
    quarantined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    quarantine_reason: Mapped[str | None] = mapped_column(String(40))
    quarantined_by_membership_id: Mapped[str | None] = mapped_column(String(32))

    trip: Mapped[Trip] = relationship(back_populates="memberships")


class InviteLink(Base, TimestampMixin):
    """邀请链接。token 只存哈希 —— 数据库被看到也没法拿去冒充别人加入。"""

    __tablename__ = "invite_link"
    __table_args__ = (
        UniqueConstraint("id", "trip_id", name="uq_invite_link_id_trip"),
        CheckConstraint(
            "token_scheme IS NULL OR token_scheme IN ('hmac_v1', 'legacy_random')",
            name="ck_invite_link_token_scheme",
        ),
        CheckConstraint(
            "key_id IS NULL OR (key_id >= 1 AND key_id <= 4294967295)",
            name="ck_invite_link_key_id_range",
        ),
        CheckConstraint(
            "token_scheme IS DISTINCT FROM 'hmac_v1' OR key_id IS NOT NULL",
            name="ck_invite_link_hmac_key_id",
        ),
        Index(
            "ux_invite_link_one_unrevoked_per_trip",
            "trip_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index(
            "ux_invite_link_replace_idempotency",
            "trip_id",
            "creation_idempotency_key",
            unique=True,
            postgresql_where=text("creation_idempotency_key IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trip.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # hmac_v1 rows are the only joinable invites. NULL is a pre-cutover row.
    token_scheme: Mapped[str | None] = mapped_column(String(20))
    key_id: Mapped[int | None] = mapped_column(BigInteger)
    # Binds one explicit replace to its Idempotency-Key. Not a secret.
    creation_idempotency_key: Mapped[str | None] = mapped_column(String(128))


class FinalPlanApproval(Base):
    """One live final-plan approval per membership incarnation.

    Staleness is derived: the row counts only when
    ``bound_itinerary_revision`` equals ``plan.itinerary_revision``.
    """

    __tablename__ = "final_plan_approval"
    __table_args__ = (
        UniqueConstraint(
            "trip_id", "membership_id", name="uq_final_plan_approval_trip_membership"
        ),
        ForeignKeyConstraint(
            ["trip_id"],
            ["trip.id"],
            name="fk_final_plan_approval_trip",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["membership_id", "trip_id"],
            ["trip_membership.id", "trip_membership.trip_id"],
            name="fk_final_plan_approval_membership_same_trip",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["bound_plan_id", "trip_id"],
            ["plan.id", "plan.trip_id"],
            name="fk_final_plan_approval_bound_plan_trip",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_id: Mapped[str] = mapped_column(String(32), nullable=False)
    membership_id: Mapped[str] = mapped_column(String(32), nullable=False)
    # NULL is retained for historical approvals whose Plan identity was never
    # recorded; those rows require an explicit new approval and are never guessed.
    bound_plan_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    bound_itinerary_revision: Mapped[int] = mapped_column(BigInteger, nullable=False)


class ActivationEvent(Base):
    """Privacy-minimised product activation fact.

    Rows are written in the same transaction as the business action.
    ``dedup_key`` is unique so a retry cannot double-count. Payloads are an
    allowlisted enum object: no tokens, names, emails, preferences, or URLs.
    """

    __tablename__ = "activation_event"
    __table_args__ = (
        CheckConstraint(
            "event_name IN ("
            "'trip_created', 'invite_created', 'invite_link_copied', "
            "'invite_shared_wechat_template', 'invite_sent', 'invite_opened', "
            "'member_joined', 'preferences_submitted', 'preferences_updated', "
            "'first_plan_created', 'first_decision_completed', 'notice_auto_applied'"
            ")",
            name="ck_activation_event_name",
        ),
        CheckConstraint(
            "actor_kind IN ('account', 'guest', 'system')",
            name="ck_activation_event_actor_kind",
        ),
        CheckConstraint(
            "char_length(dedup_key) BETWEEN 1 AND 200",
            name="ck_activation_event_dedup_key_length",
        ),
        CheckConstraint(
            "jsonb_typeof(metadata) = 'object'",
            name="ck_activation_event_metadata_object",
        ),
        CheckConstraint(
            "NOT jsonb_exists_any(metadata, ARRAY["
            "'token', 'token_hash', 'invite_token', 'email', 'name', "
            "'display_name', 'ip', 'user_agent', 'original_text', 'url', "
            "'ideal_budget', 'maximum_budget', 'budget', 'password', "
            "'authorization', 'preference', 'params', 'constraint'"
            "]::text[])",
            name="ck_activation_event_metadata_privacy",
        ),
        ForeignKeyConstraint(
            ["trip_id"],
            ["trip.id"],
            name="fk_activation_event_trip",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["invite_id", "trip_id"],
            ["invite_link.id", "invite_link.trip_id"],
            name="fk_activation_event_invite_same_trip",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["membership_id", "trip_id"],
            ["trip_membership.id", "trip_membership.trip_id"],
            name="fk_activation_event_membership_same_trip",
            ondelete="CASCADE",
        ),
        UniqueConstraint("dedup_key", name="uq_activation_event_dedup_key"),
        Index("ix_activation_event_trip_name", "trip_id", "event_name"),
        Index("ix_activation_event_invite", "invite_id"),
        Index("ix_activation_event_membership", "membership_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    event_name: Mapped[str] = mapped_column(String(40))
    trip_id: Mapped[str] = mapped_column(String(32))
    invite_id: Mapped[str | None] = mapped_column(String(32))
    membership_id: Mapped[str | None] = mapped_column(String(32))
    actor_kind: Mapped[str] = mapped_column(String(20))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    dedup_key: Mapped[str] = mapped_column(String(200))
    event_metadata: Mapped[dict] = mapped_column(
        "metadata",
        JSONB,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )


# ————————————————————— 偏好和约束 —————————————————————


class Preference(Base):
    """三层偏好。Preferred/Available、Ideal/Maximum 必须分开存,不能合并。"""

    __tablename__ = "preference"
    __table_args__ = (
        CheckConstraint(
            "hard_constraints_confirmation IS NULL OR "
            "hard_constraints_confirmation IN ('none', 'specific')",
            name="ck_preference_hard_constraints_confirmation",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_membership_id: Mapped[str] = mapped_column(
        ForeignKey("trip_membership.id"), unique=True
    )
    preferred_start_date: Mapped[date | None] = mapped_column(Date)
    preferred_end_date: Mapped[date | None] = mapped_column(Date)
    available_start_date: Mapped[date | None] = mapped_column(Date)
    available_end_date: Mapped[date | None] = mapped_column(Date)
    ideal_budget: Mapped[float | None] = mapped_column(Float)
    maximum_budget: Mapped[float | None] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(8), default="USD")
    budget_visibility: Mapped[str] = mapped_column(String(20), default="planning_only")
    travel_style: Mapped[str | None] = mapped_column(String(40))
    top_interests: Mapped[list] = mapped_column(JSON, default=list)  # 最多 3 个
    # Authoritative structured interest selections (PE V2 Slice 2) and tagged
    # PA-05H.3.2 place requests. API projections keep the two intents separate;
    # historical rows stay NULL and project only interests from top_interests.
    interest_selections: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Auditable server-side FX conversion snapshot for cross-currency budgets.
    budget_conversion_snapshot: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )
    # Explicit additional hard-constraint confirmation: 'none' | 'specific'.
    # Historical rows remain NULL (unconfirmed/unknown; never backfilled as 'none').
    hard_constraints_confirmation: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )
    hard_constraints_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set on the first successful save and never overwritten. submitted_at
    # remains the latest save time.
    first_submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MemberConstraint(Base, TimestampMixin):
    """一条能被机器判定的约束 —— 判定引擎读的就是这张表。

    kind 只能是那六种之一,params 是对应的数字/日期/标签。
    这里**没有原文**:用户写的那句话在 MemberConstraintPrivate 里。
    """

    __tablename__ = "member_constraint"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_membership_id: Mapped[str] = mapped_column(ForeignKey("trip_membership.id"))
    kind: Mapped[str] = mapped_column(String(30))
    importance: Mapped[str] = mapped_column(String(20), default="required")
    params: Mapped[dict] = mapped_column(JSON, default=dict)


class MemberConstraintPrivate(Base):
    """用户原话 + 可见性。单独一张表,是为了让"读得到原文"变成一件要专门做的事。

    判定引擎不查这张表;任何面向全组的接口也不查。
    只有两个地方读它:用户看自己填的东西,以及 AI 帮忙翻译的那一步。
    """

    __tablename__ = "member_constraint_private"

    constraint_id: Mapped[str] = mapped_column(
        ForeignKey("member_constraint.id"), primary_key=True
    )
    original_text: Mapped[str] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(String(20), default="planning_only")


class DestinationKnowledge(Base, TimestampMixin):
    """Public, trip-independent destination experience catalog and budget guide.

    Never stores trip-scoped or member-private data.
    """

    __tablename__ = "destination_knowledge"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    destination_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    canonical_name: Mapped[str] = mapped_column(String(120), nullable=False)
    country_code: Mapped[str] = mapped_column(String(8), nullable=False)
    catalog_version: Mapped[str] = mapped_column(String(40), nullable=False)
    experience_catalog: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    budget_guide: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    as_of_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class FxRate(Base, TimestampMixin):
    """Public reference FX rates used for auditable budget guidance and conversion."""

    __tablename__ = "fx_rate"
    __table_args__ = (
        UniqueConstraint("base_currency", "quote_currency", name="uq_fx_rate_pair"),
        CheckConstraint("rate > 0", name="ck_fx_rate_positive"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    base_currency: Mapped[str] = mapped_column(String(8), nullable=False)
    quote_currency: Mapped[str] = mapped_column(String(8), nullable=False)
    rate: Mapped[object] = mapped_column(Numeric(18, 8), nullable=False)
    source_name: Mapped[str] = mapped_column(String(120), nullable=False)
    source_url: Mapped[str] = mapped_column(String(500), nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# ————————————————————— 行程 —————————————————————


class Plan(Base, TimestampMixin):
    __tablename__ = "plan"
    __table_args__ = (
        UniqueConstraint("id", "trip_id", name="uq_plan_id_trip"),
        CheckConstraint("revision >= 0", name="ck_plan_revision_nonnegative"),
        CheckConstraint(
            "itinerary_revision >= 0",
            name="ck_plan_itinerary_revision_nonnegative",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trip.id"))
    # This is deliberately dormant in B.1. Later write paths own the rule for
    # when it advances; the schema only guarantees a non-negative starting value.
    revision: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    # Approval epoch. Bumped only by the plan_item content trigger, never by
    # application code assigning this column.
    itinerary_revision: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | blocked
    blocked_reason: Mapped[str | None] = mapped_column(Text)
    # Null means one or more itinerary prices are unknown. It must not be
    # presented as a free itinerary.
    estimated_total_per_person: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="USD")
    planning_publication: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Planning inputs can change after an itinerary exists. Keep the current
    # plan intact, but make that mismatch explicit to clients.
    needs_refresh: Mapped[bool] = mapped_column(Boolean, default=False)
    # Explicitly separates an empty independent lane from a legacy plan that
    # still needs its one-time conversion.  An empty lane is valid state.
    workspace_cards_initialized: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    items: Mapped[list["PlanItem"]] = relationship(back_populates="plan")
    time_cards: Mapped[list["TimeCard"]] = relationship(
        back_populates="plan", passive_deletes=True
    )


class MutationIdempotency(Base, TimestampMixin):
    """Completed safe mutation outcomes, with no runtime behavior in B.1.

    Later write commands must create and complete rows atomically with their
    domain effect. This model intentionally does not provide replay, locking,
    expiry cleanup, or public HTTP behavior.
    """

    __tablename__ = "mutation_idempotency"
    __table_args__ = (
        UniqueConstraint(
            "trip_id",
            "actor_membership_id",
            "idempotency_key",
            name="uq_mutation_idempotency_trip_actor_key",
        ),
        Index("ix_mutation_idempotency_expires_at", "expires_at"),
        CheckConstraint(
            "aggregate_scope IN ('plan', 'trip_planning_facts')",
            name="ck_mutation_idempotency_aggregate_scope",
        ),
        CheckConstraint(
            "resulting_plan_revision IS NULL OR resulting_plan_revision >= 0",
            name="ck_mutation_idempotency_plan_result_nonnegative",
        ),
        CheckConstraint(
            "resulting_trip_planning_facts_revision IS NULL "
            "OR resulting_trip_planning_facts_revision >= 0",
            name="ck_mutation_idempotency_trip_result_nonnegative",
        ),
        CheckConstraint(
            "(aggregate_scope = 'plan' "
            "AND resulting_plan_revision IS NOT NULL "
            "AND resulting_trip_planning_facts_revision IS NULL) "
            "OR (aggregate_scope = 'trip_planning_facts' "
            "AND resulting_plan_revision IS NULL "
            "AND resulting_trip_planning_facts_revision IS NOT NULL)",
            name="ck_mutation_idempotency_result_scope",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trip.id"), nullable=False)
    actor_membership_id: Mapped[str] = mapped_column(
        ForeignKey("trip_membership.id"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_code: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_kind: Mapped[str] = mapped_column(String(40), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(64), nullable=False)
    fingerprint_version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    request_hmac: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    hmac_key_version: Mapped[str] = mapped_column(String(32), nullable=False)
    outcome_contract_version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    response_status: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    outcome_json: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    aggregate_scope: Mapped[str] = mapped_column(
        String(32), nullable=False, default="plan", server_default=text("'plan'")
    )
    resulting_plan_revision: Mapped[int | None] = mapped_column(BigInteger)
    resulting_trip_planning_facts_revision: Mapped[int | None] = mapped_column(BigInteger)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# ————————————————————— 私密对话（PR-06B.1B：仅持久化契约） —————————————————————


class Conversation(Base, TimestampMixin):
    """A private conversation owned by one immutable Membership incarnation.

    This model deliberately contains no access method or provider behavior.
    The composite Membership/Trip FK is the durable ownership boundary; a
    later Membership incarnation never inherits this row.
    """

    __tablename__ = "conversation"
    __table_args__ = (
        CheckConstraint(
            "scope IN ('personal', 'plan_assistant')",
            name="ck_conversation_scope",
        ),
        CheckConstraint(
            "status IN ('active', 'deleted', 'expired')",
            name="ck_conversation_status",
        ),
        CheckConstraint(
            "(scope = 'personal' AND context_key = 'personal') OR "
            "(scope = 'plan_assistant' AND "
            "(context_key = 'global' OR context_key ~ '^item:[0-9a-f]{32}$'))",
            name="ck_conversation_context_key",
        ),
        CheckConstraint(
            "(last_qualifying_activity_at IS NULL AND retention_expires_at IS NULL) OR "
            "(last_qualifying_activity_at IS NOT NULL AND retention_expires_at IS NOT NULL "
            "AND retention_expires_at >= last_qualifying_activity_at)",
            name="ck_conversation_retention_window",
        ),
        CheckConstraint(
            "(status = 'active' AND deleted_at IS NULL AND purge_due_at IS NULL) OR "
            "(status = 'expired' AND deleted_at IS NULL AND purge_due_at IS NOT NULL) OR "
            "(status = 'deleted' AND deleted_at IS NOT NULL AND purge_due_at IS NOT NULL "
            "AND purge_due_at <= deleted_at + INTERVAL '30 days')",
            name="ck_conversation_deletion_lifecycle",
        ),
        ForeignKeyConstraint(
            ["owner_membership_id", "trip_id"],
            ["trip_membership.id", "trip_membership.trip_id"],
            name="fk_conversation_owner_membership_same_trip",
        ),
        # This redundant unique key enables Submission to bind its denormalized
        # owner tuple to the one Conversation row with an ordinary FK.
        UniqueConstraint("id", "trip_id", "owner_membership_id", name="uq_conversation_id_trip_owner"),
        Index(
            "ux_conversation_active_natural_identity",
            "trip_id",
            "owner_membership_id",
            "scope",
            "context_key",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_conversation_owner_created_at", "trip_id", "owner_membership_id", "created_at"),
        Index(
            "ix_conversation_retention_expiry_active",
            "retention_expires_at",
            postgresql_where=text("status = 'active' AND retention_expires_at IS NOT NULL"),
        ),
        Index(
            "ix_conversation_purge_due",
            "purge_due_at",
            postgresql_where=text("purge_due_at IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trip.id"), nullable=False)
    owner_membership_id: Mapped[str] = mapped_column(String(32), nullable=False)
    scope: Mapped[str] = mapped_column(String(30), nullable=False)
    context_key: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default=text("'active'")
    )
    last_qualifying_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retention_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purge_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ConversationMessage(Base, TimestampMixin):
    """One ordered private message; ordering is server-assigned in PR-06B.2."""

    __tablename__ = "conversation_message"
    __table_args__ = (
        UniqueConstraint("conversation_id", "sequence", name="uq_conversation_message_sequence"),
        # Enables composite Submission FKs that prohibit cross-Conversation
        # user/assistant message references.
        UniqueConstraint("conversation_id", "id", name="uq_conversation_message_id_conversation"),
        CheckConstraint("sequence >= 0", name="ck_conversation_message_sequence_nonnegative"),
        CheckConstraint("role IN ('user', 'assistant')", name="ck_conversation_message_role"),
        CheckConstraint(
            "state IN ('pending', 'completed', 'failed')",
            name="ck_conversation_message_state",
        ),
        CheckConstraint(
            "plan_revision IS NULL OR plan_revision >= 0",
            name="ck_conversation_message_plan_revision_nonnegative",
        ),
        CheckConstraint(
            "planning_facts_revision IS NULL OR planning_facts_revision >= 0",
            name="ck_conversation_message_facts_revision_nonnegative",
        ),
        Index("ix_conversation_message_conversation_sequence", "conversation_id", "sequence"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversation.id"), nullable=False)
    sequence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    selected_plan_item_id: Mapped[str | None] = mapped_column(ForeignKey("plan_item.id"))
    plan_revision: Mapped[int | None] = mapped_column(BigInteger)
    planning_facts_revision: Mapped[int | None] = mapped_column(BigInteger)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ConversationMessageOption(Base, TimestampMixin):
    """A safe historical projection of one assistant candidate option."""

    __tablename__ = "conversation_message_option"
    __table_args__ = (
        UniqueConstraint(
            "assistant_message_id", "ordinal", name="uq_conversation_message_option_ordinal"
        ),
        CheckConstraint(
            "ordinal >= 0", name="ck_conversation_message_option_ordinal_nonnegative"
        ),
        CheckConstraint(
            "jsonb_typeof(safe_patch) = 'object'",
            name="ck_conversation_message_option_patch_object",
        ),
        CheckConstraint(
            "plan_revision IS NULL OR plan_revision >= 0",
            name="ck_conversation_message_option_plan_revision_nonnegative",
        ),
        CheckConstraint(
            "planning_facts_revision IS NULL OR planning_facts_revision >= 0",
            name="ck_conversation_message_option_facts_revision_nonnegative",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    assistant_message_id: Mapped[str] = mapped_column(
        ForeignKey("conversation_message.id"), nullable=False
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    target_plan_item_id: Mapped[str | None] = mapped_column(ForeignKey("plan_item.id"))
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    safe_patch: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    plan_revision: Mapped[int | None] = mapped_column(BigInteger)
    planning_facts_revision: Mapped[int | None] = mapped_column(BigInteger)


class ConversationSubmission(Base, TimestampMixin):
    """Durable state for one original user submission, separate from mutations."""

    __tablename__ = "conversation_submission"
    __table_args__ = (
        UniqueConstraint(
            "conversation_id", "idempotency_key", name="uq_conversation_submission_idempotency"
        ),
        UniqueConstraint("user_message_id", name="uq_conversation_submission_user_message"),
        UniqueConstraint("assistant_message_id", name="uq_conversation_submission_assistant_message"),
        ForeignKeyConstraint(
            ["conversation_id", "trip_id", "owner_membership_id"],
            ["conversation.id", "conversation.trip_id", "conversation.owner_membership_id"],
            name="fk_conversation_submission_conversation_owner",
        ),
        ForeignKeyConstraint(
            ["conversation_id", "user_message_id"],
            ["conversation_message.conversation_id", "conversation_message.id"],
            name="fk_conversation_submission_user_message_same_conversation",
        ),
        ForeignKeyConstraint(
            ["conversation_id", "assistant_message_id"],
            ["conversation_message.conversation_id", "conversation_message.id"],
            name="fk_conversation_submission_assistant_message_same_conversation",
        ),
        CheckConstraint(
            "state IN ('running', 'completed', 'failed')",
            name="ck_conversation_submission_state",
        ),
        CheckConstraint(
            "attempt_number >= 1", name="ck_conversation_submission_attempt_positive"
        ),
        CheckConstraint("fence >= 1", name="ck_conversation_submission_fence_positive"),
        CheckConstraint(
            "(state = 'running' AND lease_expires_at IS NOT NULL) OR "
            "(state IN ('completed', 'failed') AND lease_expires_at IS NULL)",
            name="ck_conversation_submission_lease_lifecycle",
        ),
        Index(
            "ux_conversation_submission_one_running",
            "conversation_id",
            unique=True,
            postgresql_where=text("state = 'running'"),
        ),
        Index("ix_conversation_submission_owner_created_at", "trip_id", "owner_membership_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(String(32), nullable=False)
    trip_id: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_membership_id: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    canonical_request_hmac: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    fingerprint_version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    hmac_key_version: Mapped[str] = mapped_column(String(32), nullable=False)
    user_message_id: Mapped[str] = mapped_column(String(32), nullable=False)
    assistant_message_id: Mapped[str | None] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(
        String(20), nullable=False, default="running", server_default=text("'running'")
    )
    attempt_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fence: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=1, server_default=text("1")
    )
    failure_category: Mapped[str | None] = mapped_column(String(64))
    response_metadata: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ConversationSubmissionRecovery(Base, TimestampMixin):
    """A recovery idempotency record; it never carries replacement user text."""

    __tablename__ = "conversation_submission_recovery"
    __table_args__ = (
        UniqueConstraint(
            "submission_id", "recovery_key", name="uq_conversation_submission_recovery_key"
        ),
        CheckConstraint(
            "state IN ('running', 'completed', 'failed')",
            name="ck_conversation_submission_recovery_state",
        ),
        CheckConstraint(
            "operation_version >= 1",
            name="ck_conversation_submission_recovery_operation_version_positive",
        ),
        CheckConstraint(
            "accepted_attempt_number >= 1",
            name="ck_conversation_submission_recovery_attempt_positive",
        ),
        CheckConstraint(
            "accepted_fence >= 1",
            name="ck_conversation_submission_recovery_fence_positive",
        ),
        Index("ix_conversation_submission_recovery_created_at", "submission_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("conversation_submission.id"), nullable=False
    )
    recovery_key: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    accepted_attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    accepted_fence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class PlanItem(Base, TimestampMixin):
    """行程里的一个条目。settledness 就是那四档结实程度。"""

    __tablename__ = "plan_item"
    __table_args__ = (
        Index("ux_plan_item_activity_position", "plan_id", "day_date", "position_key", unique=True),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plan.id"))
    day_index: Mapped[int] = mapped_column(Integer)
    day_date: Mapped[date] = mapped_column(Date)
    # ActivityCard ordering is independent from TimeCard ordering.  The
    # legacy start_hour remains a compatibility/projection field during the
    # CW-01 cutover; card ordering must never be inferred from it.
    position_key: Mapped[str] = mapped_column(
        String(255).with_variant(String(255, collation="C"), "postgresql"),
        nullable=False,
        default=new_unplaced_position_key,
    )
    card_version: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=1, server_default=text("1")
    )
    start_hour: Mapped[float] = mapped_column(Float)  # 14.5 == 2:30 PM
    duration_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    local_title: Mapped[str | None] = mapped_column(String(300))
    place: Mapped[str] = mapped_column(String(500))
    price_per_person: Mapped[float | None] = mapped_column(Float, nullable=True)
    planning_evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    incoming_route: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    dietary_tags: Mapped[list] = mapped_column(JSON, default=list)
    is_meal: Mapped[bool] = mapped_column(Boolean, default=False)
    # 地图坐标。换地点时跟着换,前端地图自动重画。
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)
    # 条目配图。AI 从景点库生成时,直接抄景点自带的那张;
    # 手动加的条目可以是空的,前端有占位框兜着。
    photo_url: Mapped[str | None] = mapped_column(String(1000))
    # 数据可信度:verified | ai_estimate | mock | not_verified —— 由代码打,不由 AI 自称
    source: Mapped[str] = mapped_column(String(20), default="mock")

    # loose | booked | removed
    settledness: Mapped[str] = mapped_column(String(20), default="loose")
    # A2 approvals belong to one concrete activity representation.  It is
    # advanced only by writers that materially change the item, not by reads,
    # comments, bookings, or approval requests.
    content_version: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=1, server_default=text("1")
    )
    # Once a strict majority has formed, later roster changes cannot silently
    # dissolve that agreement.  This is distinct from actual booking state.
    consensus_protected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    plan: Mapped[Plan] = relationship(back_populates="items")


class TimeCard(Base, TimestampMixin):
    """One independently ordered time value in a collaborative workspace.

    A TimeCard intentionally has no activity foreign key.  The itinerary
    projection pairs same-day time and activity lanes by their display rank.
    """

    __tablename__ = "time_card"
    __table_args__ = (
        UniqueConstraint(
            "plan_id", "day_date", "position_key", name="uq_time_card_plan_day_position"
        ),
        Index("ix_time_card_plan_day_position", "plan_id", "day_date", "position_key"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("plan.id", ondelete="CASCADE"), nullable=False
    )
    day_index: Mapped[int] = mapped_column(Integer, nullable=False)
    day_date: Mapped[date] = mapped_column(Date, nullable=False)
    time_value: Mapped[float] = mapped_column(Float, nullable=False)
    position_key: Mapped[str] = mapped_column(
        String(255).with_variant(String(255, collation="C"), "postgresql"), nullable=False
    )
    card_version: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=1, server_default=text("1")
    )

    plan: Mapped[Plan] = relationship(back_populates="time_cards")


class WorkspacePresence(Base):
    """Short-lived advisory activity for one authorized browser session."""

    __tablename__ = "workspace_presence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["plan_id", "trip_id"],
            ["plan.id", "plan.trip_id"],
            name="fk_workspace_presence_plan_trip",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["membership_id", "trip_id"],
            ["trip_membership.id", "trip_membership.trip_id"],
            name="fk_workspace_presence_membership_trip",
            ondelete="CASCADE",
        ),
        CheckConstraint("card_type IN ('time', 'activity')", name="ck_workspace_presence_card_type"),
        CheckConstraint("activity_kind IN ('editing', 'moving')", name="ck_workspace_presence_activity_kind"),
        UniqueConstraint(
            "trip_id", "membership_id", "session_id", name="uq_workspace_presence_session"
        ),
        Index("ix_workspace_presence_trip_expiry", "trip_id", "expires_at"),
        Index(
            "ix_workspace_presence_card_expiry",
            "trip_id",
            "plan_id",
            "card_type",
            "card_id",
            "expires_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trip.id", ondelete="CASCADE"), nullable=False)
    membership_id: Mapped[str] = mapped_column(String(32), nullable=False)
    plan_id: Mapped[str] = mapped_column(String(32), nullable=False)
    # A random per-tab identifier; it is never used for authentication.
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    card_type: Mapped[str] = mapped_column(String(16), nullable=False)
    card_id: Mapped[str] = mapped_column(String(32), nullable=False)
    activity_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ItemApproval(Base, TimestampMixin):
    """One member's approval of the current content version of one item."""

    __tablename__ = "item_approval"
    __table_args__ = (
        UniqueConstraint("plan_item_id", "trip_membership_id", name="uq_item_approval_item_member"),
        Index("ix_item_approval_item_version", "plan_item_id", "item_content_version"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    plan_item_id: Mapped[str] = mapped_column(ForeignKey("plan_item.id", ondelete="CASCADE"), nullable=False)
    trip_membership_id: Mapped[str] = mapped_column(ForeignKey("trip_membership.id"), nullable=False)
    item_content_version: Mapped[int] = mapped_column(BigInteger, nullable=False)


class PlanItemChangeRequest(Base, TimestampMixin):
    """A lightweight member-to-organizer request; it never mutates an item."""

    __tablename__ = "plan_item_change_request"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    plan_item_id: Mapped[str] = mapped_column(ForeignKey("plan_item.id", ondelete="CASCADE"), nullable=False)
    requested_by_membership_id: Mapped[str] = mapped_column(ForeignKey("trip_membership.id"), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", server_default=text("'open'"))
    handled_by_membership_id: Mapped[str | None] = mapped_column(ForeignKey("trip_membership.id"))
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TripPlanChangeSeen(Base, TimestampMixin):
    """Per-member read boundary for the lightweight offline plan summary."""

    __tablename__ = "trip_plan_change_seen"
    __table_args__ = (UniqueConstraint("trip_id", "trip_membership_id", name="uq_trip_plan_change_seen_member"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trip.id", ondelete="CASCADE"), nullable=False)
    trip_membership_id: Mapped[str] = mapped_column(ForeignKey("trip_membership.id"), nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Place(Base, TimestampMixin):
    """Provider-backed place library shared by planner runs.

    Planner-specific facts such as duration, price, and walking effort do not
    belong here unless a reliable source provides them. Chicago keeps those
    curated facts in ``data/poi_chicago.py``.
    """

    __tablename__ = "place"
    __table_args__ = (
        UniqueConstraint("provider", "provider_place_id", name="uq_place_provider_id"),
        Index("ix_place_city_country", "city", "country"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    provider: Mapped[str] = mapped_column(String(40))
    provider_place_id: Mapped[str] = mapped_column(String(255))
    # Keep the provider's raw name, plus optional language-specific display facts.
    name: Mapped[str] = mapped_column(String(300))
    english_name: Mapped[str | None] = mapped_column(String(300))
    local_name: Mapped[str | None] = mapped_column(String(300))
    city: Mapped[str | None] = mapped_column(String(200))
    country: Mapped[str | None] = mapped_column(String(200))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    category: Mapped[str | None] = mapped_column(String(255))
    address: Mapped[str | None] = mapped_column(String(500))
    image_url: Mapped[str | None] = mapped_column(String(1000))
    opening_hours: Mapped[str | None] = mapped_column(String(500))


class PlanItemComment(Base, TimestampMixin):
    """A public group note attached to one itinerary item."""

    __tablename__ = "plan_item_comment"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    plan_item_id: Mapped[str] = mapped_column(ForeignKey("plan_item.id"))
    trip_membership_id: Mapped[str] = mapped_column(ForeignKey("trip_membership.id"))
    body: Mapped[str] = mapped_column(Text)

    item: Mapped[PlanItem] = relationship()
    membership: Mapped[TripMembership] = relationship()


class PlanChange(Base):
    """流水账。三条路径最后都只做一件事:往这里追加一行。

    只追加,不修改,不删除。一个条目"现在长什么样"是原始状态叠加所有改动。
    origin 记着这次改动是怎么来的 —— 答辩时把这张表摊开就是决策全过程。
    """

    __tablename__ = "plan_change"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plan.id"))
    plan_item_id: Mapped[str] = mapped_column(ForeignKey("plan_item.id"))
    # notice | round | reopen_round | confirm | ai_generate | rule_generate | preference_update
    origin: Mapped[str] = mapped_column(String(30))
    patch: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str | None] = mapped_column(Text)
    actor_membership_id: Mapped[str | None] = mapped_column(String(32))
    applied_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# ————————————————————— 通知 —————————————————————


class UpdateNotice(Base, TimestampMixin):
    """Updates 页面里的一条动态。

    **故意不存"是谁干的"。** 存了就总有一天会被某个接口带出去。
    需要署名的只有行程条目下的公开评论,那是另一张表的事。
    """

    __tablename__ = "update_notice"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trip.id"))
    plan_item_id: Mapped[str | None] = mapped_column(ForeignKey("plan_item.id"))
    # plan | preference | reminder
    kind: Mapped[str] = mapped_column(String(30))
    # A notice addressed to one person (a reminder). NULL = the whole group.
    # Note this is "who it is for", not "who sent it" -- the latter is
    # deliberately not stored, because stored means eventually leaked.
    recipient_membership_id: Mapped[str | None] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)


from .itinerary_revision_trigger import register_itinerary_revision_ddl

register_itinerary_revision_ddl(PlanItem.__table__, TimeCard.__table__, PlanChange.__table__)


# Manual edits invalidate the evidence bound to the previous place or price.
from sqlalchemy import event as _sa_event, inspect as _sa_inspect


@_sa_event.listens_for(PlanItem, "before_update")
def _clear_changed_planning_evidence(mapper, connection, item):
    state = _sa_inspect(item)
    if any(state.attrs[name].history.has_changes() for name in
           ("title", "place", "lat", "lng", "price_per_person")):
        evidence = item.planning_evidence if isinstance(item.planning_evidence, dict) else {}
        hours = evidence.get("opening_hours")
        hours_required = (hours.get("required") if isinstance(hours, dict)
                          else bool(item.planning_evidence))
        item.planning_evidence = ({"opening_hours": {"required": True}} if hours_required else None)
        item.incoming_route = None


class PlanningGenerationRun(Base):
    """Durable product generation state. No prompts or private planning facts."""
    __tablename__ = "planning_generation_run"
    __table_args__ = (
        CheckConstraint("state IN ('queued','running','publishing','succeeded','blocked','cancelled','failed','interrupted','timed_out')", name="ck_generation_state"),
        Index("uq_generation_active_trip", "trip_id", unique=True,
              postgresql_where=text("state IN ('queued','running','publishing')")),
        Index("ix_generation_claim", "state", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trip.id", ondelete="CASCADE"))
    actor_id: Mapped[str] = mapped_column(ForeignKey("trip_membership.id"))
    retry_of_id: Mapped[str | None] = mapped_column(String(32))
    attempt_number: Mapped[int] = mapped_column(Integer, default=1)
    runtime: Mapped[str] = mapped_column(String(16), default="next")
    fingerprint: Mapped[str] = mapped_column(String(64))
    plan_id: Mapped[str | None] = mapped_column(String(32))
    facts_revision: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(String(16), default="queued")
    phase: Mapped[str] = mapped_column(String(24), default="preparing")
    version: Mapped[int] = mapped_column(BigInteger, default=1)
    fence: Mapped[int] = mapped_column(BigInteger, default=0)
    owner: Mapped[str | None] = mapped_column(String(32))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    queue_deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    execution_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(40))
    published_plan_id: Mapped[str | None] = mapped_column(ForeignKey("plan.id"))
    disclosures: Mapped[list | None] = mapped_column(JSON)
    metrics: Mapped[dict | None] = mapped_column(JSON)


class PlanningGenerationKey(Base):
    __tablename__ = "planning_generation_key"
    __table_args__ = (UniqueConstraint("trip_id", "actor_id", "key", name="uq_generation_request_key"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trip.id", ondelete="CASCADE"))
    actor_id: Mapped[str] = mapped_column(ForeignKey("trip_membership.id"))
    key: Mapped[str] = mapped_column(String(128))
    operation: Mapped[str] = mapped_column(String(40))
    run_id: Mapped[str] = mapped_column(ForeignKey("planning_generation_run.id", ondelete="CASCADE"))
