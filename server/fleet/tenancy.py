"""Separates the data of the companies.

The row-level security of the database (migrations/0002_tenants.py) reads these settings of the transaction.
Without them, queries do not return rows of any company.
"""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager

from django.db import connection, transaction

_NAMES = ("deriba.companies", "deriba.user", "deriba.proof", "deriba.lists_companies")


LOCK_OF_CARDS = 1
LOCK_OF_CONTACTS = 2


def _set(name: str, value: str) -> None:
    with connection.cursor() as cursor:
        # The setting ends with the transaction and therefore cannot affect the next request.
        cursor.execute("SELECT set_config(%s, %s, true)", [name, value])


@contextmanager
def _transaction(**values: str) -> Iterator[None]:
    with transaction.atomic(durable=True):
        with connection.cursor() as cursor:
            # One query for all settings, because each contact of a Mac runs this twice.
            settings = [value for name in _NAMES for value in (name, values.get(name.removeprefix("deriba."), ""))]
            cursor.execute("SELECT " + ", ".join(["set_config(%s, %s, true)"] * len(_NAMES)), settings)
        yield


@contextmanager
def of_companies(company_ids: Iterable[int]) -> Iterator[None]:
    """Opens a transaction that can access the rows of these companies."""
    with _transaction(companies=",".join(str(int(company_id)) for company_id in company_ids)):
        yield


@contextmanager
def of_user(user_id: int) -> Iterator[dict[int, str]]:
    """Opens a transaction for all companies of a person and returns the role in each."""
    from .models import Membership

    with _transaction(user=str(int(user_id))):
        roles = dict(Membership.objects.filter(user_id=user_id).values_list("company_id", "role"))
        enter_companies(roles)
        yield roles


@contextmanager
def of_proof(proof: str) -> Iterator[None]:
    """Opens a transaction that can access only the rows with this value, such as a token, a code or an
    address."""
    with _transaction(proof=proof):
        yield


def enter_companies(company_ids: Iterable[int]) -> None:
    """Adds companies to the current transaction. The caller must have checked the permission."""
    _set("deriba.companies", ",".join(str(int(company_id)) for company_id in company_ids))


def somebody_has_several(user_ids: Iterable[int]) -> bool:
    """Whether one of these people belongs to several companies. A transaction for one company cannot see
    the others, so this uses a query for each person."""
    from .models import Membership

    found = False
    for user_id in user_ids:
        _set("deriba.user", str(int(user_id)))
        found = found or Membership.objects.filter(user_id=user_id).count() > 1
    _set("deriba.user", "")
    return found


def lock_cards(company_id: int) -> None:
    """Locks the cards of the company until the transaction ends. Answers and reports would otherwise
    overwrite each other or cause deadlocks."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [LOCK_OF_CARDS, company_id % 2**31])


def is_only_contact(mac_id: int) -> bool:
    """Returns False if another contact of this Mac is still running. Waiting for it would occupy a
    database connection."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_xact_lock(%s, %s)", [LOCK_OF_CONTACTS, mac_id % 2**31])
        return cursor.fetchone()[0]


def all_company_ids() -> list[int]:
    """The IDs of all companies, for jobs that process them one after the other."""
    from .models import Company

    with _transaction(lists_companies="on"):
        return list(Company.objects.order_by("id").values_list("id", flat=True))
