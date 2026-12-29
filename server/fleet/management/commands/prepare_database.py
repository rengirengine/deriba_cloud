"""Creates or updates the database: roles, passwords and tables.

The command connects as the PostgreSQL administrator and runs before each new version. For local development,
roles.sql does the same.
"""

import os
from typing import Any

import psycopg
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from procrastinate.contrib.django.migrations_utils import list_migration_files
from psycopg import sql

# The owner changes tables, the app runs the server, and the reports role reads one table.
ROLES = {"deriba_owner": "OWNER", "deriba_app": "APP", "deriba_reports": "REPORTS"}


class Command(BaseCommand):
    help = "Creates the roles, the database and the tables, and sets the passwords of the roles."

    def handle(self, *_: Any, **__: Any) -> None:
        name = settings.DATABASES["default"]["NAME"]
        with self._administrator("postgres") as connection:
            known = {role for (role,) in connection.execute("SELECT rolname FROM pg_roles")}
            for role, variable in ROLES.items():
                password = os.environ[f"DERIBA_DATABASE_{variable}_PASSWORD"]
                change = "ALTER" if role in known else "CREATE"
                # New roles are subject to row-level security by default.
                connection.execute(
                    sql.SQL(change + " ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role), password)
                )
            # Cloud administrators are not superusers and must become members first.
            connection.execute("GRANT deriba_owner TO CURRENT_USER")
            if not connection.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name]).fetchone():
                connection.execute(sql.SQL("CREATE DATABASE {} OWNER deriba_owner").format(sql.Identifier(name)))
            connection.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
            for role in ROLES:
                connection.execute(
                    sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(name), sql.Identifier(role))
                )
        with self._administrator(name) as connection:
            # In Azure, this schema belongs to the administrators.
            connection.execute("ALTER SCHEMA public OWNER TO deriba_owner")
            connection.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")

        # Azure refuses this statement, but its databases already have the extension.
        files = list_migration_files()
        first = "00.00.00_01_initial.sql"
        files[first] = files[first].replace("CREATE EXTENSION IF NOT EXISTS plpgsql WITH SCHEMA pg_catalog;", "")
        call_command("migrate", interactive=False)
        self.stdout.write("The database is ready.")

    def _administrator(self, database: str) -> psycopg.Connection:
        default = settings.DATABASES["default"]
        return psycopg.connect(
            host=default["HOST"], port=default["PORT"], dbname=database, autocommit=True,
            user=os.environ["DERIBA_DATABASE_ADMIN"], password=os.environ["DERIBA_DATABASE_ADMIN_PASSWORD"],
            sslmode=default["OPTIONS"].get("sslmode", "prefer"),
        )  # fmt: skip
