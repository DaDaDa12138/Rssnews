"""Audit and remove full-text caches that are social embed shells.

R48: the R47 quality score could prefer a short Telegram/Instagram widget shell
over the readable RSS body.  Removal is explicit, bounded and reversible: the removed compressed
copy and its previous metadata are kept in the same row, and --restore puts
them back. The story body itself is never touched.
"""
import base64
import datetime
import hashlib
import zlib

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.encoding import smart_str

from apps.rss_feeds import fulltext_cache
from apps.rss_feeds.models import MStory
from apps.rss_feeds.text_importer import is_embedded_shell_text


class Command(BaseCommand):
    help = "Find saved full-text copies that are embed widget shells; --apply clears only those copies."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Clear flagged original_text_z copies.")
        parser.add_argument("--restore", action="store_true", help="Restore copies removed by --apply.")
        parser.add_argument("--limit", type=int, default=100, help="Maximum rows to inspect (1-200).")
        parser.add_argument("--hash", action="append", dest="hashes", help="Inspect one story hash; repeatable.")

    def handle(self, *args, **options):
        limit = max(1, min(200, int(options.get("limit") or 100)))
        if options.get("apply") and options.get("restore"):
            raise CommandError("--apply and --restore are mutually exclusive")
        if options.get("restore"):
            return self._restore(limit, options.get("hashes"))
        qs = MStory.objects.exclude(original_text_z=None).only(
            "id", "story_hash", "original_text_z", "original_text_meta"
        ).order_by("id")
        if options.get("hashes"):
            qs = qs.filter(story_hash__in=options["hashes"][:limit])
        else:
            qs = qs[:limit]
        flagged = []
        skipped_changed = 0
        skipped_invalid = 0
        for story in qs:
            scanned_z = fulltext_cache.as_bytes(story.original_text_z)
            text = fulltext_cache.decode_text(scanned_z)
            if text is None:
                skipped_invalid += 1
                continue
            if not is_embedded_shell_text(text):
                continue
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            entry = {
                "story_hash": story.story_hash,
                "chars": len(text),
                "sha256": digest,
                "removed": False,
                "skipped": None,
            }
            flagged.append(entry)
            if options.get("apply"):
                with transaction.atomic():
                    locked = MStory.objects.select_for_update().only(
                        "id", "story_hash", "original_text_z", "original_text_meta"
                    ).get(pk=story.pk)
                    locked_z = fulltext_cache.as_bytes(locked.original_text_z)
                    if locked_z != scanned_z:
                        entry["skipped"] = "changed"
                        skipped_changed += 1
                        continue
                    locked_text = fulltext_cache.decode_text(locked_z)
                    if locked_text is None:
                        entry["skipped"] = "invalid"
                        skipped_invalid += 1
                        continue
                    if not is_embedded_shell_text(locked_text):
                        entry["skipped"] = "changed"
                        skipped_changed += 1
                        continue
                    locked_digest = hashlib.sha256(locked_text.encode("utf-8")).hexdigest()
                    meta = locked.original_text_meta if isinstance(locked.original_text_meta, dict) else {}
                    meta = dict(meta)
                    previous_meta = dict(meta)
                    generation = int(previous_meta.get("cleanup_generation") or 0) + 1
                    meta.update({
                        "status": "failed",
                        "reason": "embedded_shell",
                        "removed_shell_sha256": locked_digest,
                        "removed_shell_chars": len(locked_text),
                        "cleanup_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        "cleanup_generation": generation,
                        "removed_previous_meta": previous_meta,
                        "removed_fulltext_z_b64": base64.b64encode(locked_z).decode("ascii"),
                        "removed_fulltext_z_encoding": "zlib-base64",
                    })
                    locked.original_text_z = None
                    locked.original_text_meta = meta
                    locked.save(update_fields=["original_text_z", "original_text_meta"])
                entry["removed"] = True
        result = {
            "apply": bool(options.get("apply")),
            "inspected": len(qs),
            "flagged": len(flagged),
            "removed": sum(1 for item in flagged if item["removed"]),
            "skipped_changed": skipped_changed,
            "skipped_invalid": skipped_invalid,
            "items": flagged,
        }
        self.stdout.write(self.style.SUCCESS("embedded fulltext audit: %s" % result))

    def _restore(self, limit, hashes):
        qs = MStory.objects.filter(
            original_text_z=None, original_text_meta__reason="embedded_shell"
        ).only("id", "story_hash", "original_text_z", "original_text_meta").order_by("id")
        if hashes:
            qs = qs.filter(story_hash__in=hashes[:limit])
        else:
            qs = qs[:limit]
        restored = []
        skipped_changed = 0
        skipped_invalid = 0
        for story in qs:
            meta = story.original_text_meta if isinstance(story.original_text_meta, dict) else {}
            encoded = meta.get("removed_fulltext_z_b64")
            if not encoded:
                skipped_invalid += 1
                continue
            try:
                raw = base64.b64decode(encoded)
                archive_text = fulltext_cache.decode_text(raw)
                if archive_text is None:
                    raise ValueError("unreadable archive")
            except Exception:
                skipped_invalid += 1
                continue
            archive_sha = hashlib.sha256(archive_text.encode("utf-8")).hexdigest()
            if meta.get("removed_shell_sha256") and archive_sha != meta.get("removed_shell_sha256"):
                skipped_invalid += 1
                continue
            with transaction.atomic():
                locked = MStory.objects.select_for_update().only(
                    "id", "story_hash", "original_text_z", "original_text_meta"
                ).get(pk=story.pk)
                locked_meta = locked.original_text_meta if isinstance(locked.original_text_meta, dict) else {}
                if locked.original_text_z is not None or locked_meta.get("reason") != "embedded_shell":
                    skipped_changed += 1
                    continue
                if locked_meta.get("removed_fulltext_z_b64") != encoded:
                    skipped_changed += 1
                    continue
                previous = locked_meta.get("removed_previous_meta")
                restore_meta = dict(previous) if isinstance(previous, dict) else {
                    "status": "saved", "reason": "restored_after_shell_audit"
                }
                restore_meta.update({
                    "cache_revision": archive_sha,
                    "content_sha256": archive_sha,
                    "chars": len(archive_text),
                    "cache_valid": True,
                    "restored_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                })
                locked.original_text_z = raw
                locked.original_text_meta = restore_meta
                locked.save(update_fields=["original_text_z", "original_text_meta"])
            restored.append({"story_hash": story.story_hash, "restored": True})
        self.stdout.write(self.style.SUCCESS(
            "embedded fulltext restore: %s" % {
                "restore": True,
                "restored": len(restored),
                "skipped_changed": skipped_changed,
                "skipped_invalid": skipped_invalid,
                "items": restored,
            }))
