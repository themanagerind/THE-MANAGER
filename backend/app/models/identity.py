"""
Identity & Structure — Schema Spec v1.3, Section 2.1.

Tables: societies, users, user_roles, society_locations, properties,
property_residents, sub_admin_scopes, role_requests.

Every constraint here is traced to a spec line in a comment. Do not add,
remove, or loosen a constraint without updating the FINAL PROMPT spec first.
"""
import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.enums import (
    HouseType,
    LocationType,
    RelationshipType,
    Role,
    RoleRequestStatus,
    RoleRequestType,
    SocietyStatus,
    UserStatus,
)
from app.models.mixins import TimestampMixin, UUIDPKMixin
from app.models.pg_enum import pg_enum


class Society(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "societies"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    code: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    status: Mapped[SocietyStatus] = mapped_column(
        pg_enum(SocietyStatus, "society_status_enum"),
        nullable=False,
        default=SocietyStatus.PENDING,
    )
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    state: Mapped[str | None] = mapped_column(String(100), nullable=True)
    pincode: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # v1.4 addition — GPS pin for the society, entered as plain lat/long
    # (Platform Owner copies it from Google Maps etc.), the one field
    # that stays optional on both create and edit — see SocietyCreateIn/
    # SocietyUpdateIn docstrings. Always both-or-neither: enforced by the
    # CHECK below since a lone coordinate is meaningless.
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    # NO LONGER USED (2026-12-11, user-requested): Admins can never add or
    # remove Wings/Rows/Flats now — property mapping is Platform Owner only,
    # so the Platform Owner's Allow/Block toggle and the Admin endpoints it
    # gated were removed. The column (and the two audit columns below) are
    # left in place rather than dropped, so no data is destroyed; drop them
    # in a later migration if this decision sticks.
    admin_can_manage_properties: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # When a Manager's login needs the Admin/Sub-admin to Allow it
    # (user-requested): NEW_DEVICE (default) = only on a phone not yet
    # approved; EVERY_LOGIN = every OTP login.
    manager_login_approval: Mapped[str] = mapped_column(
        String(16), nullable=False, default="NEW_DEVICE", server_default="NEW_DEVICE"
    )
    # Audit fix: who/when last changed admin_can_manage_properties — a
    # security-relevant toggle previously had no record of either.
    # Latest-change only (not a full history), same shape as
    # Payment.approved_by/approved_at.
    admin_mapping_updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        # use_alter: societies <-> users would otherwise be a circular FK
        # dependency (users.society_id -> societies.id already exists) —
        # this defers the constraint to a post-create ALTER TABLE so
        # SQLAlchemy's metadata.create_all/drop_all (used by the test
        # suite) can still topologically sort both tables.
        ForeignKey("users.id", use_alter=True, name="fk_societies_admin_mapping_updated_by"),
        nullable=True,
    )
    admin_mapping_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # User-requested: a society is Flats-structured (Wings/Flats) or
    # Bungalow-structured (Rows/Houses), never both — chosen once at
    # creation (SocietyCreateIn.structure_type, required there) and fixed
    # afterward (SocietyUpdateIn deliberately doesn't expose it, same
    # immutability stance as `code`). property_service.create_location/
    # update_location and society_service.generate_flats_structure/
    # generate_bungalow_structure all enforce it against this field.
    # Reuses HouseType/house_type_enum (already on Property.house_type)
    # instead of a new enum — same two values, same meaning, one level up.
    # default=HouseType.FLAT is a Python-side (not DB-side) default: it
    # only applies when a test builds a Society(...) row directly without
    # going through the API, so the whole existing test suite's fixtures
    # keep working unmodified; a real create_society call always passes
    # this explicitly from the now-required SocietyCreateIn.structure_type.
    structure_type: Mapped[HouseType] = mapped_column(
        pg_enum(HouseType, "house_type_enum"), nullable=False, default=HouseType.FLAT,
    )

    __table_args__ = (
        CheckConstraint(
            "(latitude IS NULL) = (longitude IS NULL)",
            name="ck_societies_gps_both_or_neither",
        ),
        CheckConstraint(
            "latitude IS NULL OR (latitude >= -90 AND latitude <= 90)",
            name="ck_societies_latitude_range",
        ),
        CheckConstraint(
            "longitude IS NULL OR (longitude >= -180 AND longitude <= 180)",
            name="ck_societies_longitude_range",
        ),
    )

    # foreign_keys explicit: admin_mapping_updated_by above is a SECOND FK
    # between societies and users, so SQLAlchemy can no longer infer which
    # one this relationship means without being told.
    users: Mapped[list["User"]] = relationship(
        back_populates="society", foreign_keys="User.society_id"
    )


class User(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "users"

    # NOT NULL except Platform Owner rows (Section 2.1 / Step1 Section 2.1).
    # society_id is immutable post-creation (v1.3 — no cross-society move workflow).
    society_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("societies.id"), nullable=True
    )
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    mobile: Mapped[str] = mapped_column(String(15), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # password_hash intentionally does NOT exist — Mobile+OTP only, v1.1 fix.
    status: Mapped[UserStatus] = mapped_column(
        pg_enum(UserStatus, "user_status_enum"),
        nullable=False,
        default=UserStatus.PENDING,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Local-disk storage key (same pattern as PaymentProof.file_url) for a
    # self-uploaded profile photo shown in the sidebar in place of the
    # default logo — Resident/Admin/Sub-admin only (app/api/v1/users.py).
    # NULL means "no custom photo".
    avatar_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # DPDP Act, 2023 Right to Erasure (user_service.delete_own_account) —
    # set the moment a user requests self-deletion. status flips to
    # INACTIVE (locking the account out) immediately, but the real PII
    # (full_name/mobile/email/avatar_key) is kept as-is for a retention
    # window after this timestamp, matching the society's own
    # record-keeping period under its governing Co-operative Societies
    # Act/bye-laws — see scripts/purge_deleted_accounts.py, which actually
    # anonymizes it once that window has passed.
    deletion_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Set once scripts/purge_deleted_accounts.py has anonymized this row —
    # distinguishes "deletion requested, still in the retention window"
    # from "already purged" without string-matching the placeholder name.
    data_purged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    society: Mapped["Society | None"] = relationship(
        back_populates="users", foreign_keys=[society_id]
    )
    roles: Mapped[list["UserRole"]] = relationship(
        back_populates="user", foreign_keys="UserRole.user_id"
    )

    __table_args__ = (
        # mobile unique per society (not globally) — identity model, Step1 Sec 2.1
        Index(
            "ux_users_society_mobile",
            "society_id",
            "mobile",
            unique=True,
            postgresql_where="society_id IS NOT NULL",
        ),
        # Platform Owner rows: mobile globally unique among themselves —
        # genuine partial unique index, confirmed correct (Schema Spec audit item C)
        Index(
            "ux_users_platform_owner_mobile",
            "mobile",
            unique=True,
            postgresql_where="society_id IS NULL",
        ),
        # UNIQUE(society_id, id) — v1.3 addition, required by every composite FK
        # elsewhere in the schema that references users(society_id, id)
        UniqueConstraint("society_id", "id", name="ux_users_society_id_id"),
    )


class UserRole(Base, UUIDPKMixin):
    """Dual-role model — Section 3/4: ADMIN+RESIDENT, SUB_ADMIN+RESIDENT etc."""

    __tablename__ = "user_roles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    role: Mapped[Role] = mapped_column(pg_enum(Role, "role_enum"), nullable=False)
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped["User"] = relationship(
        back_populates="roles", foreign_keys=[user_id]
    )

    __table_args__ = (
        # a user can't hold the same role twice concurrently, but CAN hold
        # ADMIN + RESIDENT simultaneously (different role values) — dual-role core
        Index(
            "ux_user_roles_active",
            "user_id",
            "role",
            unique=True,
            postgresql_where="revoked_at IS NULL",
        ),
    )
    # role='PLATFORM_OWNER' only assignable where users.society_id IS NULL;
    # every other role requires users.society_id IS NOT NULL.
    # RESOLVED (audit round-8 item 7): enforced by a real DB trigger —
    # alembic/versions/0002_role_society_trigger.py — not just service code.


class SocietyLocation(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "society_locations"

    society_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("societies.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    location_type: Mapped[LocationType] = mapped_column(
        pg_enum(LocationType, "location_type_enum"), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "society_id", "location_type", "name", name="ux_location_society_type_name"
        ),
        # v1.3 addition — supports composite FKs from properties, sub_admin_scopes, etc.
        UniqueConstraint("society_id", "id", name="ux_society_locations_society_id_id"),
    )


class Property(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "properties"

    society_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("societies.id"), nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    house_number: Mapped[str] = mapped_column(String(50), nullable=False)
    house_type: Mapped[HouseType] = mapped_column(
        pg_enum(HouseType, "house_type_enum"), nullable=False
    )
    # mandatory if FLAT, optional if BUNGALOW — enforced by CHECK below
    floor_number: Mapped[int | None] = mapped_column(nullable=True)
    # v1.4 addition — BUNGALOW-only: a house's ground floor is always
    # implied (0 here just means "ground floor only"); this counts any
    # additional storeys built above it. Always 0 for FLAT (a flat's own
    # storey is floor_number above) — enforced by CHECK below. Set via
    # society_service.update_property_floors_above_ground, normally after
    # a bulk generate_bungalow_structure() call that starts every house
    # at 0 (Section: Platform Owner bulk structure generation).
    floors_above_ground: Mapped[int] = mapped_column(nullable=False, default=0)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="ACTIVE"
    )
    # Set on the house that was merged into another one: drawn inside the
    # main house's outline, and no monthly bill of its own (the main house
    # carries it) — see property_service.merge_property.
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)

    __table_args__ = (
        CheckConstraint(
            "house_type != 'FLAT' OR floor_number IS NOT NULL",
            name="ck_properties_flat_requires_floor",
        ),
        CheckConstraint(
            "house_type = 'BUNGALOW' OR floors_above_ground = 0",
            name="ck_properties_floors_above_ground_bungalow_only",
        ),
        UniqueConstraint("society_id", "house_number", name="ux_properties_society_house"),
        UniqueConstraint("society_id", "id", name="ux_properties_society_id_id"),
        # Composite FK for tenant isolation (Schema Spec Sec 3):
        # rejects a property pointing at a location belonging to a different society.
        ForeignKeyConstraint(
            ["society_id", "location_id"],
            ["society_locations.society_id", "society_locations.id"],
            name="fk_properties_society_location",
        ),
        ForeignKeyConstraint(
            ["society_id", "merged_into_id"],
            ["properties.society_id", "properties.id"],
            name="fk_properties_merged_into",
        ),
        CheckConstraint("merged_into_id <> id", name="ck_properties_not_merged_into_self"),
        # NOTE: location_type-vs-house_type match (FLAT->WING, BUNGALOW->ROW) is a
        # cross-table rule — enforced via BEFORE INSERT/UPDATE trigger (Step 3),
        # not expressible as a single-table CHECK. See Schema Spec Sec 2.1 `properties`.
    )


class PropertyResident(Base, UUIDPKMixin):
    __tablename__ = "property_residents"

    # denormalized society_id — v1.1 fix, required for composite-FK tenant isolation
    society_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("societies.id"), nullable=False
    )
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    resident_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    relationship_type: Mapped[RelationshipType] = mapped_column(
        pg_enum(RelationshipType, "relationship_type_enum"), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Free-text reference only, not a real account/login — a Tenant can now
    # sign up with no Owner account in the system at all (Section 12
    # invariant not enforced on self-service paths), so there's otherwise
    # nowhere to see who the Owner is. Self-filled by the Tenant from their
    # own Profile page (resident_service.update_owner_contact).
    owner_contact_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    owner_contact_mobile: Mapped[str | None] = mapped_column(String(15), nullable=True)
    # User-requested: a Resident's own opt-in, self-set from their Profile
    # page — "only let in visitors I've pre-approved". Doesn't change the
    # existing Guard walk-in flow (every active resident still gets an
    # Allow/Deny push either way) — it only surfaces a warning to the
    # Guard at flat-lookup time (visitor_service.lookup_flat_for_guard),
    # so they know to double-check with the Resident before proceeding.
    requires_pre_approved_visitors_only: Mapped[bool] = mapped_column(nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    __table_args__ = (
        Index(
            "ux_property_residents_active",
            "property_id",
            "resident_id",
            "relationship_type",
            unique=True,
            postgresql_where="is_active = true",
        ),
        ForeignKeyConstraint(
            ["society_id", "property_id"],
            ["properties.society_id", "properties.id"],
            name="fk_property_residents_society_property",
        ),
        ForeignKeyConstraint(
            ["society_id", "resident_id"],
            ["users.society_id", "users.id"],
            name="fk_property_residents_society_resident",
        ),
        # NOTE (trigger, cross-row — not a plain CHECK): a TENANT row can only be
        # is_active=TRUE if at least one OWNER row for the same property_id is
        # also is_active=TRUE. See Step 3 service/trigger implementation.
        # Never hard-delete — use end_date + is_active=FALSE instead.
    )


class PropertyLinkRequest(Base, UUIDPKMixin):
    """v1.5 addition — an already-ACTIVE Resident requesting to link
    themselves to an (additional) property from their own Profile page.
    Unlike the signup-time link (created immediately, inert until account
    approval) and the Admin-driven property-links endpoint (immediate,
    no approval needed — the Admin already runs the society), THIS path
    is Resident-initiated after the fact, so it stays PENDING until the
    Admin reviews it; approving it is what actually creates the real
    PropertyResident row (resident_service.decide_property_link_request),
    same "approval materializes the record" pattern as Resident/Admin
    signup approval."""

    __tablename__ = "property_link_requests"

    society_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("societies.id"), nullable=False
    )
    resident_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    relationship_type: Mapped[RelationshipType] = mapped_column(
        pg_enum(RelationshipType, "relationship_type_enum"), nullable=False
    )
    status: Mapped[RoleRequestStatus] = mapped_column(
        pg_enum(RoleRequestStatus, "role_request_status_enum"),
        nullable=False,
        default=RoleRequestStatus.PENDING,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    __table_args__ = (
        # A resident can't spam multiple pending requests for the same
        # property — service layer also checks this (clean error before
        # hitting this constraint), same pattern as submit_resignation's
        # existing-pending check.
        Index(
            "ux_property_link_requests_pending",
            "resident_id",
            "property_id",
            unique=True,
            postgresql_where="status = 'PENDING'",
        ),
        ForeignKeyConstraint(
            ["society_id", "resident_id"],
            ["users.society_id", "users.id"],
            name="fk_property_link_requests_society_resident",
        ),
        ForeignKeyConstraint(
            ["society_id", "property_id"],
            ["properties.society_id", "properties.id"],
            name="fk_property_link_requests_society_property",
        ),
    )


class SubAdminScope(Base, UUIDPKMixin):
    __tablename__ = "sub_admin_scopes"

    society_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("societies.id"), nullable=False
    )
    sub_admin_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    assigned_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index(
            "ux_sub_admin_scopes_active",
            "sub_admin_id",
            "location_id",
            unique=True,
            postgresql_where="revoked_at IS NULL",
        ),
        # v1.5 addition — Section 7: at most one active Sub-admin per Wing/
        # Row. The index above alone only stops the SAME person being
        # scoped to the SAME location twice; this stops two DIFFERENT
        # residents both holding active scope over the same location.
        # DB-level backstop for the service-layer check in subadmin_service
        # .promote_to_subadmin/assign_additional_scope.
        Index(
            "ux_sub_admin_scopes_location_active",
            "location_id",
            unique=True,
            postgresql_where="revoked_at IS NULL",
        ),
        ForeignKeyConstraint(
            ["society_id", "sub_admin_id"],
            ["users.society_id", "users.id"],
            name="fk_sub_admin_scopes_society_subadmin",
        ),
        ForeignKeyConstraint(
            ["society_id", "location_id"],
            ["society_locations.society_id", "society_locations.id"],
            name="fk_sub_admin_scopes_society_location",
        ),
    )
    # Sub-admin API scope check (Section 27/Section 7): every request re-derives
    # JWT.user -> role=SUB_ADMIN (not revoked) -> sub_admin_scopes (not revoked)
    # -> location_id -> properties.location_id match, else 403. See app/services/
    # scope_service.py (Step 3).


class RoleRequest(Base, UUIDPKMixin):
    __tablename__ = "role_requests"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    society_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("societies.id"), nullable=False
    )
    request_type: Mapped[RoleRequestType] = mapped_column(
        pg_enum(RoleRequestType, "role_request_type_enum"),
        nullable=False,
        default=RoleRequestType.SUB_ADMIN_RESIGNATION,
    )
    status: Mapped[RoleRequestStatus] = mapped_column(
        pg_enum(RoleRequestStatus, "role_request_status_enum"),
        nullable=False,
        default=RoleRequestStatus.PENDING,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["society_id", "user_id"],
            ["users.society_id", "users.id"],
            name="fk_role_requests_society_user",
        ),
    )


class AdminChangeRequest(Base, UUIDPKMixin):
    """Replacement of a society's Admin — either Platform Owner-initiated
    (a brand-new outside person, name/mobile/email only) or Admin-
    initiated self-resignation (an EXISTING Resident/Sub-admin in the
    same society, picked via new_admin_user_id). Unlike every other
    approval flow in this app (one decision-maker), this one needs
    UNANIMOUS sign-off from every Sub-admin the society has at the
    moment the request is created — snapshotted as AdminChangeApproval
    rows below, not re-computed later, so a Sub-admin promoted afterward
    doesn't retroactively need to weigh in. A single reject cancels the
    whole request (admin_change_service.decide_admin_change_approval). A
    society with no Sub-admin at all has no one to approve, so the
    request finalizes immediately at creation. Finalizing fully replaces
    the Admin: the old Admin's ADMIN role is revoked (their account and
    any other role they hold, e.g. RESIDENT, is untouched); the new
    Admin either has the ADMIN role granted on their existing account
    (new_admin_user_id set — resignation path, their other roles like
    RESIDENT/SUB_ADMIN are untouched too) or is created as a brand-new
    ACTIVE account (new_admin_user_id NULL — Platform Owner's path) —
    either way no separate signup/approval step, since initiator +
    unanimous Sub-admin consent already IS the approval."""

    __tablename__ = "admin_change_requests"

    society_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("societies.id"), nullable=False
    )
    old_admin_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    new_admin_full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    new_admin_mobile: Mapped[str] = mapped_column(String(15), nullable=False)
    new_admin_email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Set only on the Admin self-resignation path — an existing Resident/
    # Sub-admin's user_id, snapshotted into new_admin_full_name/mobile/
    # email above at request creation for display consistency with the
    # Platform Owner path (which has no such row to read from). NULL on
    # the Platform Owner path.
    new_admin_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    status: Mapped[RoleRequestStatus] = mapped_column(
        pg_enum(RoleRequestStatus, "role_request_status_enum"),
        nullable=False,
        default=RoleRequestStatus.PENDING,
    )
    initiated_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    # Filled in only once finalized (status -> APPROVED) — whoever ended
    # up becoming the new Admin, whether that account was just created
    # (Platform Owner path) or already existed (new_admin_user_id, same
    # value, resignation path).
    new_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["society_id", "old_admin_id"],
            ["users.society_id", "users.id"],
            name="fk_admin_change_requests_society_old_admin",
        ),
        ForeignKeyConstraint(
            ["society_id", "new_admin_id"],
            ["users.society_id", "users.id"],
            name="fk_admin_change_requests_society_new_admin",
        ),
        ForeignKeyConstraint(
            ["society_id", "new_admin_user_id"],
            ["users.society_id", "users.id"],
            name="fk_admin_change_requests_society_new_admin_user",
        ),
    )


class AdminChangeApproval(Base, UUIDPKMixin):
    """One row per Sub-admin whose sign-off an AdminChangeRequest needs —
    see that model's docstring. `approved` is NULL until that Sub-admin
    actually decides (True/False); NOT a status enum since there's no
    third state beyond pending/approved/rejected an individual Sub-admin
    can be in here."""

    __tablename__ = "admin_change_approvals"

    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("admin_change_requests.id"), nullable=False
    )
    sub_admin_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    approved: Mapped[bool | None] = mapped_column(nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "request_id", "sub_admin_id", name="ux_admin_change_approvals_request_subadmin"
        ),
    )


class PropertyDeleteRequest(Base, UUIDPKMixin):
    """Platform Owner deleting a Bungalow house/floor-property from the
    Society Mapping page's "Add a floor to an existing house" tool needs
    sign-off first — unlike every other Platform Owner property write,
    which is immediate (they already run the whole platform). Needs
    approval from the society's Admin, AND — only if one is actually
    assigned — the Sub-admin scoped to this property's Row
    (SubAdminScope.location_id); sub_admin_approval_required and
    sub_admin_id snapshot whether one existed and who, at request time,
    so a scope assigned/revoked afterward doesn't retroactively change
    what this request needs or who it's addressed to. A single reject
    (either approver) cancels the whole request; the actual delete
    (property_service.delete_property) only runs once every required
    approval is in (property_delete_service.decide_property_deletion).
    house_number/location_id are snapshotted since the Property itself
    may no longer exist once this finalizes. property_id/location_id are
    deliberately not ForeignKeys — same reasoning as PropertyLinkRequest's
    property_id — this row outlives the Property once deletion finalizes."""

    __tablename__ = "property_delete_requests"

    society_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("societies.id"), nullable=False
    )
    property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    house_number: Mapped[str] = mapped_column(String(50), nullable=False)
    requested_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[RoleRequestStatus] = mapped_column(
        pg_enum(RoleRequestStatus, "role_request_status_enum"),
        nullable=False,
        default=RoleRequestStatus.PENDING,
    )

    admin_approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    admin_approved: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    admin_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    admin_decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Snapshotted at creation — whether a Sub-admin was scoped to this
    # property's Row at all, and if so, which one. NULL/False means this
    # request only ever needed Admin approval.
    sub_admin_approval_required: Mapped[bool] = mapped_column(Boolean, nullable=False)
    sub_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    sub_admin_approved: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    sub_admin_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sub_admin_decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
