from django.core.management.base import BaseCommand

from apps.rss_feeds.models import MStarredStory, SEARCH_INDEX_VERSION


class Command(BaseCommand):
    help = (
        "Rebuild the derived search fields for saved stories in bounded batches. "
        "Safe to re-run; no AI provider is called."
    )

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=200)
        parser.add_argument("--user-id", type=int, default=None)
        parser.add_argument("--start-id", type=int, default=None)
        parser.add_argument("--dry-run", action="store_true", dest="dry_run")

    def handle(self, *args, **options):
        batch_size = max(1, min(2000, int(options["batch_size"] or 200)))
        queryset = MStarredStory.objects.order_by("pk")
        if options.get("user_id"):
            queryset = queryset.filter(user_id=options["user_id"])
        if options.get("start_id"):
            queryset = queryset.filter(pk__gte=options["start_id"])
        scanned = 0
        updated = 0
        batch = []
        for row in queryset.iterator(chunk_size=batch_size):
            scanned += 1
            values = row._search_index_values()
            changed = any(getattr(row, field) != value for field, value in values.items())
            if changed:
                for field, value in values.items():
                    setattr(row, field, value)
                batch.append(row)
            if len(batch) >= batch_size:
                if not options.get("dry_run"):
                    MStarredStory.objects.bulk_update(
                        batch, ["search_text", "search_notes", "search_tags"]
                    )
                updated += len(batch)
                batch = []
        if batch:
            if not options.get("dry_run"):
                MStarredStory.objects.bulk_update(
                    batch, ["search_text", "search_notes", "search_tags"]
                )
            updated += len(batch)
        self.stdout.write(
            "search_index_version=%s scanned=%s updated=%s dry_run=%s"
            % (SEARCH_INDEX_VERSION, scanned, updated, bool(options.get("dry_run")))
        )
