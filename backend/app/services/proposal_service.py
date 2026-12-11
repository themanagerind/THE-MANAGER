"""
Proposal service — Section 21 (thresholds, zero-eligible block), Section 22
(voting, dual-role counting), Section 49.1 (live, never-cached denominator).

Threshold values (90% Resident, 80% Sub-admin) are HARDCODED here per the
v1.1 schema fix — never read from a per-row column (Master Rule: not
configurable, this is a locked business rule).
"""
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ProposalScope, ProposalStatus, Role, UserStatus, Vote, VoterRole
from app.models.governance import Proposal, ProposalVote, ProposalVoteHistory
from app.models.identity import Property, PropertyResident, SocietyLocation, User, UserRole
from app.schemas.proposal import ProposalCreateIn
from app.services.scope_service import active_subadmin_ids as _active_subadmin_ids

RESIDENT_THRESHOLD_PERCENT = 90.0
SUBADMIN_THRESHOLD_PERCENT = 80.0


async def _eligible_resident_ids(
    db: AsyncSession, society_id: uuid.UUID, scope_type: ProposalScope, scope_location_id: uuid.UUID | None
) -> set[uuid.UUID]:
    """Currently-active Residents in the proposal's scope — recomputed live,
    never snapshotted (Section 49.1)."""
    base = (
        select(User.id)
        .join(UserRole, UserRole.user_id == User.id)
        .where(
            User.society_id == society_id,
            User.status == UserStatus.ACTIVE,
            UserRole.role == Role.RESIDENT,
            UserRole.revoked_at.is_(None),
        )
    )
    if scope_type == ProposalScope.SOCIETY:
        rows = (await db.execute(base)).scalars().all()
        return set(rows)

    scoped = (
        select(PropertyResident.resident_id)
        .join(Property, Property.id == PropertyResident.property_id)
        .where(
            PropertyResident.society_id == society_id,
            PropertyResident.is_active.is_(True),
            Property.location_id == scope_location_id,
        )
    )
    scoped_ids = set((await db.execute(scoped)).scalars().all())
    all_active_residents = set((await db.execute(base)).scalars().all())
    return scoped_ids & all_active_residents


async def create_proposal(
    db: AsyncSession, society_id: uuid.UUID, created_by: uuid.UUID, body: ProposalCreateIn
) -> Proposal:
    if body.scope_type != ProposalScope.SOCIETY:
        location = (
            await db.execute(
                select(SocietyLocation).where(
                    SocietyLocation.id == body.scope_location_id, SocietyLocation.society_id == society_id
                )
            )
        ).scalar_one_or_none()
        if location is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Location not found in this society")
        # A Row proposal must name a Row and a Wing proposal a Wing — a
        # Bungalow society has only Rows, a Flats society only Wings.
        if location.location_type.value != body.scope_type.value:
            raise HTTPException(
                422,  # literal: the status-name constant differs across Starlette versions
                f"{location.name} is a {location.location_type.value.title()}, not a {body.scope_type.value.title()}",
            )

    eligible_residents = await _eligible_resident_ids(
        db, society_id, body.scope_type, body.scope_location_id
    )
    active_subadmins = await _active_subadmin_ids(db, society_id)
    if len(eligible_residents) == 0:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Cannot create proposal — 0 eligible Residents in this scope"
        )
    if len(active_subadmins) == 0:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Cannot create proposal — society has 0 active Sub-admins"
        )

    proposal = Proposal(
        society_id=society_id,
        scope_type=body.scope_type,
        scope_location_id=body.scope_location_id,
        title=body.title,
        description=body.description,
        status=ProposalStatus.OPEN,
        created_by=created_by,
    )
    db.add(proposal)
    await db.commit()
    await db.refresh(proposal)
    return proposal


async def get_proposal(db: AsyncSession, society_id: uuid.UUID, proposal_id: uuid.UUID) -> Proposal:
    proposal = (
        await db.execute(select(Proposal).where(Proposal.id == proposal_id, Proposal.society_id == society_id))
    ).scalar_one_or_none()
    if proposal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Proposal not found in this society")
    return proposal


def _resident_location_ids_query(society_id: uuid.UUID, resident_id: uuid.UUID):
    """Wings/Rows of the houses this Resident is actively linked to."""
    return (
        select(Property.location_id)
        .join(PropertyResident, PropertyResident.property_id == Property.id)
        .where(
            PropertyResident.society_id == society_id,
            PropertyResident.resident_id == resident_id,
            PropertyResident.is_active.is_(True),
        )
    )


async def list_proposals(
    db: AsyncSession, society_id: uuid.UUID, skip: int = 0, limit: int = 20,
    visible_to_resident: uuid.UUID | None = None,
) -> tuple[list[Proposal], int]:
    """All of the society's proposals — or, for a Resident (user-requested),
    only the ones they can vote on: whole-society ones plus those for a
    Wing/Row they live in. A Sub-admin can vote on every proposal, so they
    see them all."""
    from sqlalchemy import func, or_
    conditions = [Proposal.society_id == society_id]
    if visible_to_resident is not None:
        conditions.append(
            or_(
                Proposal.scope_type == ProposalScope.SOCIETY,
                Proposal.scope_location_id.in_(_resident_location_ids_query(society_id, visible_to_resident)),
            )
        )
    total = (await db.execute(select(func.count()).select_from(Proposal).where(*conditions))).scalar_one()
    rows = (
        await db.execute(
            select(Proposal).where(*conditions)
            .order_by(Proposal.created_at.desc()).offset(skip).limit(limit)
        )
    ).scalars().all()
    return rows, total


async def ensure_visible_to_resident(db: AsyncSession, proposal: Proposal, resident_id: uuid.UUID) -> None:
    """404 (same as a missing proposal) for a Wing/Row proposal outside the
    Resident's own Wings/Rows."""
    if proposal.scope_type == ProposalScope.SOCIETY:
        return
    location_ids = set(
        (await db.execute(_resident_location_ids_query(proposal.society_id, resident_id))).scalars().all()
    )
    if proposal.scope_location_id not in location_ids:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Proposal not found in this society")


async def location_names(db: AsyncSession, proposals: list[Proposal]) -> dict[uuid.UUID, str]:
    ids = {p.scope_location_id for p in proposals if p.scope_location_id is not None}
    if not ids:
        return {}
    return dict((await db.execute(select(SocietyLocation.id, SocietyLocation.name).where(SocietyLocation.id.in_(ids)))).all())


async def compute_status_detail(db: AsyncSession, proposal: Proposal) -> dict:
    """Section 49.1 — live calculation, dual-role counting. A voter's single
    APPROVE counts toward BOTH tallies if they qualify for both. No
    filtering on the stored voter_role snapshot column."""
    eligible_residents = await _eligible_resident_ids(
        db, proposal.society_id, proposal.scope_type, proposal.scope_location_id
    )
    active_subadmins = await _active_subadmin_ids(db, proposal.society_id)

    votes = (
        await db.execute(select(ProposalVote).where(ProposalVote.proposal_id == proposal.id))
    ).scalars().all()
    approve_voter_ids = {v.voter_id for v in votes if v.vote == Vote.APPROVE}

    resident_approve_count = len(approve_voter_ids & eligible_residents)
    subadmin_approve_count = len(approve_voter_ids & active_subadmins)

    resident_pct = (
        (resident_approve_count / len(eligible_residents)) * 100 if eligible_residents else 0.0
    )
    subadmin_pct = (
        (subadmin_approve_count / len(active_subadmins)) * 100 if active_subadmins else 0.0
    )

    return {
        "resident_approve_count": resident_approve_count,
        "resident_eligible_count": len(eligible_residents),
        "resident_percent": round(resident_pct, 2),
        "subadmin_approve_count": subadmin_approve_count,
        "subadmin_eligible_count": len(active_subadmins),
        "subadmin_percent": round(subadmin_pct, 2),
        "resident_threshold_met": resident_pct >= RESIDENT_THRESHOLD_PERCENT,
        "subadmin_threshold_met": subadmin_pct >= SUBADMIN_THRESHOLD_PERCENT,
    }


async def list_vote_history(db: AsyncSession, proposal_id: uuid.UUID) -> list[dict]:
    """Every vote cast/changed on this proposal, newest first — the
    ProposalVoteHistory row is already written on every cast_vote call
    (Section 22), this just surfaces it (Admin/Sub-admin oversight)."""
    rows = (
        await db.execute(
            select(ProposalVoteHistory.id, User.full_name, ProposalVoteHistory.old_vote,
                   ProposalVoteHistory.new_vote, ProposalVoteHistory.changed_at)
            .join(User, User.id == ProposalVoteHistory.voter_id)
            .where(ProposalVoteHistory.proposal_id == proposal_id)
            .order_by(ProposalVoteHistory.changed_at.desc())
        )
    ).all()
    return [
        {"id": r[0], "voter_name": r[1], "old_vote": r[2], "new_vote": r[3], "changed_at": r[4]}
        for r in rows
    ]


async def get_my_vote(db: AsyncSession, proposal_id: uuid.UUID, voter_id: uuid.UUID) -> Vote | None:
    vote_row = (
        await db.execute(
            select(ProposalVote).where(ProposalVote.proposal_id == proposal_id, ProposalVote.voter_id == voter_id)
        )
    ).scalar_one_or_none()
    return vote_row.vote if vote_row is not None else None


async def cast_vote(
    db: AsyncSession,
    society_id: uuid.UUID,
    voter_id: uuid.UUID,
    voter_active_role: Role,
    proposal_id: uuid.UUID,
    vote: Vote,
) -> ProposalVote:
    # Row lock (Transactions — proposal voting concurrency): serializes
    # concurrent votes on the same proposal so the threshold re-check below
    # always sees a consistent, up-to-date vote count before deciding
    # whether to flip status to APPROVED.
    proposal = (
        await db.execute(
            select(Proposal)
            .where(Proposal.id == proposal_id, Proposal.society_id == society_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if proposal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Proposal not found in this society")
    if proposal.status != ProposalStatus.OPEN:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Proposal is {proposal.status.value}, voting closed")

    eligible_residents = await _eligible_resident_ids(
        db, society_id, proposal.scope_type, proposal.scope_location_id
    )
    active_subadmins = await _active_subadmin_ids(db, society_id)
    is_eligible_resident = voter_id in eligible_residents
    is_active_subadmin = voter_id in active_subadmins
    if not is_eligible_resident and not is_active_subadmin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You are not eligible to vote on this proposal")

    stored_role = (
        VoterRole.SUB_ADMIN if voter_active_role == Role.SUB_ADMIN and is_active_subadmin
        else VoterRole.RESIDENT
    )

    now = datetime.now(timezone.utc)
    existing = (
        await db.execute(
            select(ProposalVote).where(ProposalVote.proposal_id == proposal_id, ProposalVote.voter_id == voter_id)
        )
    ).scalar_one_or_none()

    if existing is None:
        vote_row = ProposalVote(
            proposal_id=proposal_id, voter_id=voter_id, voter_role=stored_role, vote=vote, voted_at=now
        )
        db.add(vote_row)
        db.add(
            ProposalVoteHistory(
                proposal_id=proposal_id, voter_id=voter_id, old_vote=None, new_vote=vote, changed_at=now
            )
        )
    else:
        old_vote = existing.vote
        existing.vote = vote
        existing.voted_at = now
        vote_row = existing
        db.add(
            ProposalVoteHistory(
                proposal_id=proposal_id, voter_id=voter_id, old_vote=old_vote, new_vote=vote, changed_at=now
            )
        )

    await db.flush()

    detail = await compute_status_detail(db, proposal)
    if detail["resident_threshold_met"] and detail["subadmin_threshold_met"]:
        proposal.status = ProposalStatus.APPROVED

    await db.commit()
    await db.refresh(vote_row)
    return vote_row


async def withdraw_proposal(
    db: AsyncSession, society_id: uuid.UUID, proposal_id: uuid.UUID, withdrawn_by: uuid.UUID
) -> Proposal:
    # Row lock (audit fix — lost-update race with cast_vote): get_proposal's
    # plain SELECT doesn't wait for cast_vote's row lock, so a withdraw
    # arriving while the deciding vote's transaction is in flight could read
    # OPEN, then — once that vote commits APPROVED — blindly overwrite it
    # back to WITHDRAWN on its own commit (SQLAlchemy's UPDATE has no WHERE
    # on the old status). Locking here forces this read to see the current,
    # post-vote status, so the OPEN check below is no longer stale.
    proposal = (
        await db.execute(
            select(Proposal).where(Proposal.id == proposal_id, Proposal.society_id == society_id).with_for_update()
        )
    ).scalar_one_or_none()
    if proposal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Proposal not found in this society")
    if proposal.status != ProposalStatus.OPEN:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Proposal is already {proposal.status.value}")
    proposal.status = ProposalStatus.WITHDRAWN
    proposal.withdrawn_by = withdrawn_by
    proposal.withdrawn_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(proposal)
    return proposal
