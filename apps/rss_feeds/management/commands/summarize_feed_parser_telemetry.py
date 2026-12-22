from django.core.management.base import BaseCommand

from apps.rss_feeds.parser_telemetry import summarize


class Command(BaseCommand):
    help = "Summarize bounded natural feed parser telemetry for a UTC date range."

    def add_arguments(self, parser):
        parser.add_argument("--since", default=None)
        parser.add_argument("--until", default=None)

    def handle(self, *args, **options):
        self.stdout.write(__import__("json").dumps(
            summarize(options.get("since"), options.get("until")), sort_keys=True
        ))
