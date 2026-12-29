"""The tests use the database role deriba_app, like the server. The owner role creates the tables."""

import pytest
from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.utils import timezone

from fleet import jobs


def _use(role: str) -> None:
    connection.close()
    # The pool would otherwise reuse connections of the other role.
    connection.close_pool()
    connection.settings_dict["USER"] = role


@pytest.fixture(scope="session")
def django_db_setup(django_test_environment, django_db_blocker):
    with django_db_blocker.unblock():
        name = connection.settings_dict["NAME"]
        _use("deriba_owner")
        connection.creation.create_test_db(verbosity=0, autoclobber=True, serialize=False)
        with connection.cursor() as cursor:
            # Tests with several transactions empty the tables afterwards.
            cursor.execute("GRANT TRUNCATE ON ALL TABLES IN SCHEMA public TO deriba_app")
        _use("deriba_app")
    yield
    with django_db_blocker.unblock():
        _use("deriba_owner")
        connection.creation.destroy_test_db(name, verbosity=0)


@pytest.fixture
def no_jobs(transactional_db):
    """The library excludes its own tables from the cleanup."""
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM procrastinate_events")
        cursor.execute("DELETE FROM procrastinate_jobs")


@pytest.fixture(autouse=True, scope="session")
def static_files(django_test_environment, tmp_path_factory):
    settings.STATIC_ROOT = tmp_path_factory.getbasetemp()


@pytest.fixture(autouse=True)
def quick_settings(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def working_server(monkeypatch):
    """Simulates a server and jobs that have run without interruption."""
    cache.delete("server_was_away")
    cache.set("last_look", timezone.now(), None)
    monkeypatch.setattr(jobs, "answers_itself", lambda: True)


assert settings.IS_LOCAL
