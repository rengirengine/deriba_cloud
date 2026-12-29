"""The policies that keep the companies apart, and the table of the minutes.

`FORCE` also applies the policies to the owner of the tables. tests/test_tenants.py checks that
no table of a company is without them.
"""

from django.db import migrations

TABLES = [
    "membership", "invitation", "joincode", "place", "mac", "problem", "repair", "card", "cardmac", "command", "rule",
    "message", "question", "cost", "hour", "minute",
]  # fmt: skip

MINUTES = """
CREATE TABLE fleet_minute (
    company_id bigint NOT NULL,
    mac_id bigint NOT NULL,
    target varchar(40) NOT NULL,
    at timestamptz NOT NULL,
    lost_percent real NOT NULL,
    milliseconds real,
    PRIMARY KEY (mac_id, target, at)
) PARTITION BY RANGE (at);

-- The server may not create or delete tables. It calls this function each day. A partition of
-- one day disappears at once, without a slow deletion of its rows.
CREATE FUNCTION fleet_keep_partitions(kept_days integer) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    today date := (now() AT TIME ZONE 'UTC')::date;
    day date;
    old record;
BEGIN
    FOR day IN SELECT generate_series(today - kept_days, today + 3, interval '1 day')::date LOOP
        EXECUTE format(
            'CREATE TABLE IF NOT EXISTS %I PARTITION OF fleet_minute FOR VALUES FROM (%L) TO (%L)',
            'fleet_minute_' || to_char(day, 'YYYYMMDD'),
            day::timestamp AT TIME ZONE 'UTC', (day + 1)::timestamp AT TIME ZONE 'UTC'
        );
    END LOOP;
    FOR old IN
        SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
        WHERE i.inhparent = 'fleet_minute'::regclass AND c.relname < 'fleet_minute_' || to_char(today - kept_days, 'YYYYMMDD')
    LOOP
        EXECUTE format('DROP TABLE %I', old.relname);
    END LOOP;
END $$;
SELECT fleet_keep_partitions(30);
"""

FUNCTION = """
CREATE FUNCTION fleet_companies() RETURNS bigint[] LANGUAGE sql STABLE AS $$
    SELECT string_to_array(NULLIF(current_setting('deriba.companies', true), ''), ',')::bigint[]
$$;
"""


def policies() -> str:
    lines = []
    for table in [*TABLES, "company"]:
        column = "id" if table == "company" else "company_id"
        condition = f"{column} = ANY (fleet_companies())"
        lines += [
            f"ALTER TABLE fleet_{table} ENABLE ROW LEVEL SECURITY;",
            f"ALTER TABLE fleet_{table} FORCE ROW LEVEL SECURITY;",
            f"CREATE POLICY of_company ON fleet_{table} USING ({condition}) WITH CHECK ({condition});",
        ]
    # A request reads these rows before the server knows its company.
    before = {
        "membership": "user_id::text = current_setting('deriba.user', true)",
        "mac": "token_digest = current_setting('deriba.proof', true)",
        "joincode": "digest = current_setting('deriba.proof', true)",
        "invitation": "email = current_setting('deriba.proof', true)",
        "company": "current_setting('deriba.lists_companies', true) = 'on'",
    }
    lines += [
        f"CREATE POLICY before_company ON fleet_{table} FOR SELECT USING ({rule});" for table, rule in before.items()
    ]
    return "\n".join(lines)


class Migration(migrations.Migration):
    dependencies = [("fleet", "0001_first")]
    operations = [
        migrations.RunSQL(FUNCTION, "DROP FUNCTION fleet_companies()"),
        migrations.RunSQL(MINUTES, "DROP FUNCTION fleet_keep_partitions(integer); DROP TABLE fleet_minute"),
        migrations.RunSQL(policies(), migrations.RunSQL.noop),
    ]
