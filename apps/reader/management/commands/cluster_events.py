"""Backfill or inspect event clusters without touching article data."""

import datetime

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.reader.event_clustering import cluster_recent, cluster_story
from apps.reader.models import EventCluster, EventClusterMember
from apps.rss_feeds.models import MStory


class Command(BaseCommand):
    help = "Cluster recent stories into events (bounded; no story data is modified)."

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=72)
        parser.add_argument("--limit", type=int, default=300)
        parser.add_argument("--story-hash", default="")
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Delete event links in the window and mark those stories unchecked.",
        )
        parser.add_argument("--stats", action="store_true")

    def handle(self, *args, **options):
        if options["stats"]:
            self.stdout.write(
                self.style.SUCCESS(
                    "clusters=%s members=%s unclustered_recent=%s"
                    % (
                        EventCluster.objects.count(),
                        EventClusterMember.objects.count(),
                        MStory.objects.filter(
                            story_date__gte=timezone.now() - datetime.timedelta(hours=options["hours"]),
                            cluster_checked=False,
                        ).count(),
                    )
                )
            )
            return

        if options["reset"]:
            since = timezone.now() - datetime.timedelta(hours=options["hours"])
            hashes = list(
                MStory.objects.filter(story_date__gte=since).values_list("story_hash", flat=True)
            )
            members = EventClusterMember.objects.filter(story_hash__in=hashes)
            cluster_ids = list(members.values_list("cluster_id", flat=True).distinct())
            members.delete()
            EventCluster.objects.filter(pk__in=cluster_ids).delete()
            MStory.objects.filter(story_hash__in=hashes).update(cluster_checked=False)
            self.stdout.write(self.style.SUCCESS("reset %s stories" % len(hashes)))
            return

        if options["story_hash"]:
            result = cluster_story(options["story_hash"], force=True)
            self.stdout.write(self.style.SUCCESS(str(result)))
            return

        result = cluster_recent(hours=options["hours"], limit=options["limit"])
        self.stdout.write(self.style.SUCCESS(str(result)))
