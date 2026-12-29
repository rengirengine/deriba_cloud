"""The first migration in Azure, where the administrator of the database is not a superuser.

The test applies the restrictions from Azure's documentation to a new database. It runs the command in a
separate process, because this one has already loaded the migrations.
"""

import os
import subprocess
import sys

import psycopg
import pytest
from django.conf import settings
from django.db.migrations import AddField
from django.db.migrations.loader import MigrationLoader


def _connect(user: str, database: str) -> psycopg.Connection:
    server = settings.DATABASES["default"]
    return psycopg.connect(
        host=server["HOST"], port=server["PORT"], dbname=database, user=user, password="local", autocommit=True
    )


@pytest.fixture
def database_like_in_azure():
    name = f"prepared_{settings.DATABASES['default']['NAME']}"
    admin, admins = f"{name}_admin", f"{name}_admins"
    remove = [f'DROP DATABASE IF EXISTS "{name}"', f'DROP ROLE IF EXISTS "{admin}"', f'DROP ROLE IF EXISTS "{admins}"']
    with _connect("postgres", "postgres") as connection:
        for statement in remove:
            connection.execute(statement)
        connection.execute(f'CREATE ROLE "{admins}"')
        connection.execute(f'CREATE ROLE "{admin}" LOGIN PASSWORD \'local\' CREATEROLE CREATEDB IN ROLE "{admins}"')
        # PostgreSQL grants this to a role that created the others.
        connection.execute(
            f'GRANT deriba_owner, deriba_app, deriba_reports TO "{admin}" WITH ADMIN TRUE, INHERIT FALSE, SET FALSE'
        )
        connection.execute(f'CREATE DATABASE "{name}" OWNER deriba_owner')
    with _connect("postgres", name) as connection:
        connection.execute(f'ALTER SCHEMA public OWNER TO "{admins}"')
        connection.execute("GRANT CREATE ON SCHEMA public TO PUBLIC")
        connection.execute(
            """
            CREATE FUNCTION refuse() RETURNS event_trigger LANGUAGE plpgsql AS
                $$ BEGIN RAISE EXCEPTION 'extension "plpgsql" is not allow-listed'; END $$;
            CREATE EVENT TRIGGER no_extensions ON ddl_command_start WHEN TAG IN ('CREATE EXTENSION')
                EXECUTE FUNCTION refuse();
            """
        )
    yield name, admin
    with _connect("postgres", "postgres") as connection:
        for statement in remove:
            connection.execute(statement)


def test_an_administrator_without_all_rights_can_prepare_the_database(database_like_in_azure):
    name, admin = database_like_in_azure
    variables = {
        "DERIBA_LOCAL": "1", "DERIBA_DATABASE_NAME": name,
        "DERIBA_DATABASE_ROLE": "deriba_owner", "DERIBA_DATABASE_PASSWORD": "local",
        "DERIBA_DATABASE_ADMIN": admin, "DERIBA_DATABASE_ADMIN_PASSWORD": "local",
        "DERIBA_DATABASE_OWNER_PASSWORD": "local", "DERIBA_DATABASE_APP_PASSWORD": "local",
        "DERIBA_DATABASE_REPORTS_PASSWORD": "local",
    }  # fmt: skip
    # The second run simulates the next version or new passwords.
    for _ in range(2):
        result = subprocess.run(
            [sys.executable, "manage.py", "prepare_database"],
            cwd=settings.BASE_DIR, env=os.environ | variables, capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert result.returncode == 0, result.stderr

    with _connect("deriba_app", name) as connection:
        assert connection.execute("SELECT count(*) FROM procrastinate_jobs").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM fleet_mac").fetchone() == (0,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="schema public"):
            connection.execute("CREATE TABLE mine (id int)")


def test_the_old_version_can_store_rows_during_an_update():
    """The old version runs until the new one is ready, and it does not know the latest columns."""
    added = {
        (migration, operation.name): operation.field
        for (app, migration), content in MigrationLoader(None).disk_migrations.items()
        # The earlier migrations do not follow this rule.
        if app == "fleet" and migration > "0012_tasks"
        for operation in content.operations
        if isinstance(operation, AddField)
    }
    assert ("0013_plans", "is_outside_plan") in added
    assert [name for name, field in added.items() if not (field.null or field.has_db_default())] == []
