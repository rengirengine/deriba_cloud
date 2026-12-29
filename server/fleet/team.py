"""The people of a company and their roles. roles.py contains the permissions.

Each change locks the company and then reads the roles again. Otherwise, two owners could remove each
other at the same moment.
"""

from datetime import datetime
from typing import Any

from . import jobs, limits, roles
from .cards import NeedsFreshSignInError, NotPossibleError
from .models import Activity, Company, Invitation, JoinCode, Mac, Membership, Role, Subscription, User

SHOWN_ACTIVITIES = 50


def page(company: Company, user: User, role: str) -> dict[str, Any]:
    """All roles can read this page, so that they know whom to ask."""
    people = Membership.objects.filter(company=company).select_related("user").order_by("user__email")
    invited = Invitation.objects.filter(company=company).order_by("email")
    activity = Activity.objects.filter(company=company).order_by("-at", "-id")[:SHOWN_ACTIVITIES]
    return {
        "company": {"id": company.id, "name": company.name},
        "you": {"role": role},
        "people": [
            {"email": member.user.email, "name": member.user.name, "role": member.role, "is_you": member.user == user}
            for member in people
        ],
        "invited": list(invited.values("email", "role")),
        "roles": [{"role": each, "name": each.label, "summary": roles.SUMMARIES[each]} for each in Role],
        "may_give": roles.may_give(role),
        "activity": [{"at": entry.at.isoformat(), "person": entry.person, "text": entry.text} for entry in activity],
    }


def lock(company_id: int) -> None:
    """Other changes to this team wait until the present transaction ends."""
    Company.objects.select_for_update(no_key=True).get(id=company_id)


def _lock_and_check(company: Company, user: User) -> str:
    """The role of the person after all earlier changes."""
    lock(company.id)
    member = Membership.objects.filter(company=company, user=user).first()
    if member is None:
        raise NotPossibleError("You are no longer a member of this company.")
    return member.role


def invite(company: Company, user: User, email: str, role: Role, *, has_signed_in_now: bool) -> None:
    own_role = _lock_and_check(company, user)
    _check_role(company, own_role, role)
    if Membership.objects.filter(company=company, user__email__iexact=email).exists():
        raise NotPossibleError(f"{email} is already a member of your company.")
    if not has_signed_in_now:
        raise NeedsFreshSignInError
    invitation = Invitation.objects.filter(company=company, email=email).first()
    if invitation:
        # The person may have lost the first e-mail.
        change_role(company, user, email, role, has_signed_in_now=has_signed_in_now)
    else:
        invitation = Invitation.objects.create(company=company, email=email, role=role, inviter=user.email)
        roles.note(company.id, user, f"Invited {email} with the role {role.label}.")
    limits.count_mail(user)
    jobs.send_invitation.defer(company_id=company.id, invitation_id=invitation.id)


def change_role(company: Company, user: User, email: str, role: Role, *, has_signed_in_now: bool) -> None:
    """Changes the role of a person, or the one in an open invitation."""
    own_role = _lock_and_check(company, user)
    entry = _entry(company, email)
    _check_role(company, own_role, entry.role)
    _check_role(company, own_role, role)
    if role == entry.role:
        return
    if roles.is_more(role, than=entry.role) and not has_signed_in_now:
        raise NeedsFreshSignInError
    if isinstance(entry, Membership):
        _keep_an_owner(entry, "Your company requires at least one owner. Make another member an owner first.")
        _withdraw_invitations(company, email, role)
    else:
        # The invitation now depends on the permissions of this person.
        entry.inviter = user.email
    entry.role = role
    entry.save()
    roles.note(company.id, user, f"Changed the role of {email} to {role.label}.")


def remove(company: Company, user: User, email: str, *, has_signed_in_now: bool) -> None:
    """Removes a person or an open invitation. Everybody can leave."""
    own_role = _lock_and_check(company, user)
    entry = _entry(company, email)
    is_leaving = isinstance(entry, Membership) and entry.user_id == user.id
    if not is_leaving:
        _check_role(company, own_role, entry.role)
    if not has_signed_in_now:
        raise NeedsFreshSignInError
    if isinstance(entry, Membership):
        _keep_an_owner(entry, "Your company requires at least one owner. Make another member an owner first.")
        _withdraw_invitations(company, email, None)
    entry.delete()
    text = f"Removed {email} from the company."
    if isinstance(entry, Invitation):
        text = f"Withdrew the invitation to {email}."
    roles.note(company.id, user, "Left the company." if is_leaving else text)


def close(company: Company, user: User, name: str, now: datetime, *, has_signed_in_now: bool) -> None:
    """Locks out all people and Macs immediately. A job then deletes the data, which can take some time."""
    roles.check(company.id, _lock_and_check(company, user), "company")
    # A paused subscription can continue, and Paddle would then charge the company again.
    if Subscription.objects.filter(company=company).exclude(status="canceled").exists():
        raise NotPossibleError(
            "Cancel the seats of the company first. You can delete the company as soon as the paid month has ended."
        )
    if name.strip() != company.name:
        raise NotPossibleError(f'Enter the name "{company.name}" to confirm the deletion of this company.')
    if not has_signed_in_now:
        raise NeedsFreshSignInError
    for model in (Membership, Invitation, JoinCode):
        model.objects.filter(company=company).delete()
    Mac.objects.filter(company=company, removed_at=None).update(removed_at=now)
    jobs.delete_company.defer(company_id=company.id)


def leave_all(user: User) -> None:
    """Removes a person who deletes their account from all companies. The caller has entered them."""
    mine = Membership.objects.filter(user=user).order_by("company_id")
    for company_id in list(mine.values_list("company_id", flat=True)):
        lock(company_id)
        # Somebody else could have removed this person before the lock.
        for member in mine.filter(company_id=company_id).select_related("company"):
            _keep_an_owner(
                member,
                f"You are the last owner of {member.company.name}. Make another member an owner, or delete the company "
                "before you delete your account.",
            )
            _withdraw_invitations(member.company, user.email, None)
            member.delete()
            roles.note(company_id, user, "Left the company.")


def _entry(company: Company, email: str) -> Membership | Invitation:
    entry = (
        Membership.objects.filter(company=company, user__email__iexact=email).first()
        or Invitation.objects.filter(company=company, email=email).first()
    )
    if entry is None:
        raise NotPossibleError(f"{email} is not a member of your company and does not have an open invitation.")
    return entry


def _check_role(company: Company, own_role: str, role: str) -> None:
    if role not in roles.may_give(own_role):
        # Administrators can assign only the two lower roles.
        roles.check(company.id, own_role, "roles" if roles.includes(own_role, "invite") else "invite")


def _keep_an_owner(member: Membership, sentence: str) -> None:
    owners = Membership.objects.filter(company_id=member.company_id, role=Role.OWNER, user__is_active=True)
    if member.role == Role.OWNER and not owners.exclude(id=member.id).exists():
        raise NotPossibleError(sentence)


def _withdraw_invitations(company: Company, inviter: str, role: str | None) -> None:
    """Withdraws invitations to roles that the inviter can no longer assign."""
    kept = roles.may_give(role) if role else []
    # An address from Google or Microsoft can contain capitals.
    Invitation.objects.filter(company=company, inviter__iexact=inviter).exclude(role__in=kept).delete()


def join(invitation: Invitation, user: User) -> None:
    """The caller holds the lock."""
    _, is_new = Membership.objects.get_or_create(
        company_id=invitation.company_id, user=user, defaults={"role": invitation.role}
    )
    invitation.delete()
    if is_new:
        roles.note(invitation.company_id, user, f"Joined the company with the role {invitation.get_role_display()}.")
