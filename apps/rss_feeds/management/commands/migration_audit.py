"""Report migrations that cannot be undone, before a deploy runs them.

`release.sh` calls `migration_audit --pending --json` with the new image while the
old container is still serving. It refuses to migrate when a pending migration
drops data and the operator did not acknowledge it. CI calls `--check` to stop a
new irreversible migration from landing without the explicit
`ALLOW_IRREVERSIBLE = True` marker on the Migration class.

`--schema --json` prints the applied migration set, which release.sh hashes to
decide whether rolling the image back would leave the database ahead of the code.
"""

import json

from django.core.management.base import BaseCommand
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.operations.models import DeleteModel, RemoveField
from django.db.migrations.operations.special import RunPython, RunSQL, SeparateDatabaseAndState


# Operations that destroy rows or columns. Renames, index drops and AlterField are
# not in this list: their data survives, and flagging every ordinary schema change
# would train the operator to ignore the gate. The two below delete data.
DESTRUCTIVE_OPERATIONS = (DeleteModel, RemoveField)

# Django's own migrations ship without our marker and are not ours to annotate.
EXEMPT_APP_LABELS = {"admin", "auth", "contenttypes", "sessions", "sites"}


def _walk(operations):
    for operation in operations:
        if isinstance(operation, SeparateDatabaseAndState):
            yield from _walk(operation.database_operations)
            yield from _walk(operation.state_operations)
        else:
            yield operation


def _describe(operation):
    if isinstance(operation, RunPython):
        if operation.reverse_code is None or operation.reverse_code is RunPython.noop:
            return "RunPython without a real reverse_code"
        return None
    if isinstance(operation, RunSQL):
        if not operation.reverse_sql:
            return "RunSQL without reverse_sql"
        return None
    if isinstance(operation, DESTRUCTIVE_OPERATIONS):
        name = getattr(operation, "name", "") or getattr(operation, "model_name", "")
        return "%s(%s)" % (type(operation).__name__, name) if name else type(operation).__name__
    return None


def inspect_migration(migration):
    irreversible = []
    destructive = []
    for operation in _walk(migration.operations):
        reason = _describe(operation)
        if not reason:
            continue
        if isinstance(operation, (RunPython, RunSQL)):
            irreversible.append(reason)
        else:
            destructive.append(reason)
    return irreversible, destructive


class Command(BaseCommand):
    help = "List pending migrations and flag irreversible or destructive operations."

    def add_arguments(self, parser):
        parser.add_argument(
            "--pending",
            action="store_true",
            help="Only migrations that have not been applied to the current database.",
        )
        parser.add_argument(
            "--check",
            action="store_true",
            help="Exit non-zero when a migration lacks ALLOW_IRREVERSIBLE = True.",
        )
        parser.add_argument(
            "--schema",
            action="store_true",
            help="Print the applied migration set instead of an audit.",
        )
        parser.add_argument("--json", action="store_true", help="Machine-readable output.")

    def handle(self, *args, **options):
        if options["schema"]:
            return self._schema(json_output=options["json"])
        return self._audit(
            pending=options["pending"],
            check=options["check"],
            json_output=options["json"],
        )

    def _schema(self, json_output):
        with connection.cursor() as cursor:
            cursor.execute("SELECT app, name FROM django_migrations ORDER BY app, name")
            applied = ["%s.%s" % row for row in cursor.fetchall()]
        if json_output:
            self.stdout.write(json.dumps({"applied": applied}, ensure_ascii=False))
        else:
            self.stdout.write("\n".join(applied))
        return None

    def _audit(self, pending, check, json_output):
        executor = MigrationExecutor(connection)
        loader = executor.loader

        pending_count = 0
        if pending:
            targets = loader.graph.leaf_nodes()
            plan = executor.migration_plan(targets)
            migrations = [migration for migration, backwards in plan if not backwards]
            pending_count = len(migrations)
        else:
            migrations = [
                loader.disk_migrations[key]
                for key in sorted(loader.disk_migrations)
            ]

        rows = []
        for migration in migrations:
            if migration.app_label in EXEMPT_APP_LABELS:
                continue
            irreversible, destructive = inspect_migration(migration)
            if not irreversible and not destructive:
                continue
            acknowledged = bool(getattr(migration, "ALLOW_IRREVERSIBLE", False))
            rows.append(
                {
                    "app": migration.app_label,
                    "name": migration.name,
                    "irreversible": irreversible,
                    "destructive": destructive,
                    "acknowledged": acknowledged,
                }
            )

        unacknowledged = [row for row in rows if not row["acknowledged"]]
        payload = {
            "pending_only": bool(pending),
            "pending_count": pending_count,
            "migrations": rows,
            "irreversible_count": sum(1 for row in rows if row["irreversible"]),
            "destructive_count": sum(1 for row in rows if row["destructive"]),
            "unacknowledged_count": len(unacknowledged),
        }

        if json_output:
            self.stdout.write(json.dumps(payload, ensure_ascii=False))
        else:
            if not rows:
                self.stdout.write("No irreversible or destructive migrations found.")
            for row in rows:
                marker = "ok" if row["acknowledged"] else "UNACKNOWLEDGED"
                self.stdout.write(
                    "%s.%s [%s] %s"
                    % (
                        row["app"],
                        row["name"],
                        marker,
                        ", ".join(row["irreversible"] + row["destructive"]),
                    )
                )

        if check and unacknowledged:
            raise SystemExit(1)
        return None
