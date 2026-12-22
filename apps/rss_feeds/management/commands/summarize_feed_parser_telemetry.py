import datetime
import json

from django.core.management.base import BaseCommand

from apps.rss_feeds.parser_telemetry import summarize, summarize_v2, summarize_v3


class Command(BaseCommand):
    help = "Summarize bounded natural feed parser telemetry for a UTC date range."

    def add_arguments(self, parser):
        parser.add_argument("--since", default=None)
        parser.add_argument("--until", default=None)
        parser.add_argument("--schema", choices=("v1", "v2", "v3"), default="v3")
        parser.add_argument("--source", default=None)
        parser.add_argument("--runtime", default=None)
        parser.add_argument("--cohort", default=None)
        parser.add_argument("--binary", default=None)
        parser.add_argument("--stage", default=None)
        parser.add_argument("--limit", type=int, default=50)
        parser.add_argument("--hours", type=int, default=24)

    def handle(self, *args, **options):
        since = options.get("since")
        until = options.get("until")
        if not since and not until and options.get("schema") != "v1":
            now = datetime.datetime.now(datetime.timezone.utc)
            hours = max(1, min(168, int(options.get("hours") or 24)))
            since = (now - datetime.timedelta(hours=hours)).date().isoformat()
            until = now.date().isoformat()
        schema = options.get("schema") or "v3"
        if schema == "v1":
            result = summarize(since, until)
        elif schema == "v2":
            result = summarize_v2(
                since, until,
                source=options.get("source"), runtime=options.get("runtime"),
                cohort=options.get("cohort"),
            )
            result["window_hours"] = int(options.get("hours") or 24)
        else:
            hours = None if (since or until) else int(options.get("hours") or 24)
            result = summarize_v3(
                since=since, until=until, hours=hours,
                source=options.get("source"), runtime=options.get("runtime"),
                binary=options.get("binary"), cohort=options.get("cohort"),
                stage=options.get("stage"), limit=options.get("limit") or 50,
            )
        self.stdout.write(json.dumps(result, sort_keys=True))
