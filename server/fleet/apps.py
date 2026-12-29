from django.apps import AppConfig
from django.db import connections
from django.db.models.signals import post_migrate


def grant_to_the_app(using: str, **_: object) -> None:
    """Gives the role deriba_app access to the tables. It never receives access to the partitions, because
    the row-level security applies only to their parent table."""
    if connections[using].settings_dict["USER"] == "deriba_app":
        # Tests delete the content of the tables, including the permissions.
        return
    with connections[using].cursor() as cursor:
        cursor.execute(
            """
            GRANT USAGE ON SCHEMA public TO deriba_app;
            GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO deriba_app;
            GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO deriba_app;
            GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO deriba_app;
            REVOKE INSERT, UPDATE, DELETE ON django_migrations FROM deriba_app;
            """
        )
        cursor.execute(
            "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
            "WHERE i.inhparent = 'fleet_minute'::regclass"
        )
        for (partition,) in cursor.fetchall():
            cursor.execute(f'REVOKE ALL ON "{partition}" FROM deriba_app')


class FleetConfig(AppConfig):
    name = "fleet"
    verbose_name = "Deriba"

    def ready(self) -> None:
        post_migrate.connect(grant_to_the_app, sender=self)
