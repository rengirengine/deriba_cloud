"""Companies cannot read or change rows of other companies, not even with raw SQL."""

import pytest
from django.db import ProgrammingError, connection, transaction
from django.utils import timezone

from fleet import jobs, tenancy
from fleet.models import Company, Mac, Membership, User

from .company import InventedCompany


def make_company(name: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute("SELECT nextval(pg_get_serial_sequence('fleet_company', 'id'))")
        (company_id,) = cursor.fetchone()
    with tenancy.of_companies([company_id]):
        Company.objects.create(id=company_id, name=name)
        Mac.objects.create(company_id=company_id, machine="1", token_digest=f"digest of {name}", name=f"Mac of {name}")
    return company_id


def rows(query: str) -> list[tuple]:
    with connection.cursor() as cursor:
        cursor.execute(query)
        return cursor.fetchall()


@pytest.mark.django_db
def test_the_tests_have_only_the_rights_of_the_server():
    assert rows("SELECT current_user") == [("deriba_app",)]


@pytest.mark.django_db
def test_every_table_of_a_company_has_policies():
    unprotected = rows(
        """
        SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'company_id'
        WHERE c.relkind IN ('r', 'p') AND NOT c.relispartition AND NOT (c.relrowsecurity AND c.relforcerowsecurity)
        """
    )
    assert unprotected == []
    # Partitions do not have their own policies, so the server must not be able to read them directly.
    readable = rows(
        "SELECT relname FROM pg_class WHERE relispartition AND relkind = 'r' AND has_table_privilege('deriba_app', oid, 'SELECT')"
    )
    assert readable == []


@pytest.mark.django_db(transaction=True)
def test_companies_are_apart():
    first, second = make_company("First"), make_company("Second")
    with tenancy.of_companies([first]):
        assert rows("SELECT name FROM fleet_mac") == [("Mac of First",)]
        assert rows(f"SELECT name FROM fleet_company WHERE id = {second}") == []
        assert rows(f"UPDATE fleet_mac SET name = 'stolen' WHERE company_id = {second} RETURNING id") == []
        with pytest.raises(ProgrammingError, match="row-level security"), transaction.atomic():
            Mac.objects.create(company_id=second, machine="2", token_digest="2", name="foreign")
    # Without a company, a transaction does not see any rows, and the setting ends with the transaction.
    with transaction.atomic():
        assert rows("SELECT name FROM fleet_mac") == []
        assert rows("SELECT name FROM fleet_company") == []
    with tenancy.of_companies([first, second]):
        assert Mac.objects.count() == 2
    assert tenancy.all_company_ids() == [first, second]


@pytest.mark.django_db(transaction=True)
def test_a_proof_opens_only_its_own_row():
    make_company("First")
    make_company("Second")
    with tenancy.of_proof("digest of First"):
        assert rows("SELECT name FROM fleet_mac") == [("Mac of First",)]
        assert rows("UPDATE fleet_mac SET name = 'changed' RETURNING id") == []


@pytest.mark.django_db(transaction=True)
def test_a_person_sees_only_their_companies():
    first, second = make_company("First"), make_company("Second")
    person = User.objects.create_user("anna@example.com")
    with tenancy.of_companies([first]):
        Membership.objects.create(company_id=first, user=person, role="helper")
    with tenancy.of_user(person.id) as mine:
        assert mine == {first: "helper"}
        assert [company.name for company in Company.objects.all()] == ["First"]
        assert not Company.objects.filter(id=second).exists()


@pytest.mark.django_db(transaction=True)
def test_the_reports_see_numbers_and_nothing_else(no_jobs):
    company = InventedCompany()
    macs = company.add_macs(4)
    company.name_berlin()
    macs[0].contact(
        problems=[{"key": "p", "cause": "wifi", "started_unix_seconds": int(timezone.now().timestamp()) - 60}]
    )
    jobs.keep_measurements.func()
    jobs.keep_measurements.func()
    readable = rows(
        """
        SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm') AND has_table_privilege('deriba_reports', c.oid, 'SELECT')
        """
    )
    assert readable == [("fleet_figure",)]
    changes = "SELECT has_table_privilege('deriba_reports', 'fleet_figure', 'INSERT, UPDATE, DELETE')"
    assert rows(changes) == [(False,)]
    with company.inside():
        found = rows("SELECT kind, name, detail, number, macs FROM fleet_figure ORDER BY kind")
        assert found[1] == ("problem", "wifi", "office", 1, 1)
        assert (found[0][0], found[0][3]) == ("macs", 4)
