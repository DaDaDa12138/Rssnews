"""Audit and remove full-text caches that are social embed shells.

R48: the R47 quality score could prefer a short Telegram/Instagram widget shell
over the readable RSS body.  Removal is explicit, bounded and reversible from
the pre-run database backup; the story body itself is never touched.
"""
import datetime
import hashlib
import zlib

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.encoding import smart_str

from apps.rss_feeds.models import MStory
from apps.rss_feeds.text_importer import is_embedded_shell_text


class Command(BaseCommand):
    help = "Find saved full-text copies that are embed widget shells; --apply clears only those copies."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Clear flagged original_text_z copies.")
        parser.add_argument("--limit", type=int, default=100, help="Maximum rows to inspect (1-200).")
        parser.add_argument("--hash", action="append", dest="hashes", help="Inspect one story hash; repeatable.")

    def handle(self, *args, **options):
        limit = max(1, min(200, int(options.get("limit") or 100)))
        qs = MStory.objects.exclude(original_text_z=None).only(
            "id", "story_hash", "original_text_z", "original_text_meta"
        ).order_by("id")
        if options.get("hashes"):
            qs = qs.filter(story_hash__in=options["hashes"][:limit])
        else:
            qs = qs[:limit]
        flagged = []
        for story in qs:
            try:
                text = smart_str(zlib.decompress(story.original_text_z))
            except Exception:
                continue
            if not is_embedded_shell_text(text):
                continue
            flagged.append({
                "story_hash": story.story_hash,
                "chars": len(text),
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "removed": False,
            })
            if options.get("apply"):
                with transaction.atomic():
                    locked = MStory.objects.select_for_update().get(pk=story.pk)
                    meta = locked.original_text_meta if isinstance(locked.original_text_meta, dict) else {}
                    meta = dict(meta)
                    meta.update({
                        "status": "failed",
                        "reason": "embedded_shell",
                        "removed_shell_sha256": flagged[-1]["sha256"],
                        "removed_shell_chars": flagged[-1]["chars"],
                        "cleanup_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    })
                    locked.original_text_z = None
                    locked.original_text_meta = meta
                    locked.save(update_fields=["original_text_z", "original_text_meta"])
                flagged[-1]["removed"] = True
        result = {
            "apply": bool(options.get("apply")),
            "inspected": len(qs),
            "flagged": len(flagged),
            "removed": sum(1 for item in flagged if item["removed"]),
            "items": flagged,
        }
        self.stdout.write(self.style.SUCCESS("embedded fulltext audit: %s" % result))
