"""Seed the isolated RC2 Astra mobile reader browser fixture.

Only runs when RC2_ASTRA_BROWSER_SEED=1.  Before writing anything, verifies
that this process is attached to the disposable CI test environment: the
expected database name, the R02_TEST_ENV_TOKEN marker in PostgreSQL, Redis and
the media root, and the expected Redis host.  Writes synthetic LTR list and
magazine feeds plus an RTL user/feed, ten cached-fulltext stories per feed, and
an env file with exact story hashes for the browser contract.
"""

import datetime
import hashlib
import json
import os
import pathlib
import zlib

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from apps.reader.models import UserSubscription, UserSubscriptionFolders
from apps.rss_feeds import fulltext_cache
from apps.rss_feeds.models import Feed, MStory


class Command(BaseCommand):
    help = "Create the RC2 Astra browser-behavior users, feeds, stories and saved full texts."

    def add_arguments(self, parser):
        parser.add_argument("--env-file", default="")

    def _validate_target(self):
        if os.environ.get("RC2_ASTRA_BROWSER_SEED") != "1":
            raise CommandError(
                "RC2_ASTRA_BROWSER_SEED=1 is required; refusing to seed outside the isolated test database."
            )
        if not getattr(settings, "R02_TEST_ISOLATION", False):
            raise CommandError("R02_TEST_ISOLATION is not enabled; refusing to seed")
        token = (getattr(settings, "R02_TEST_ENV_TOKEN", "") or "").strip()
        if not token:
            raise CommandError("R02_TEST_ENV_TOKEN is not set; run test_env_init first")
        expected_db = os.environ.get("RC2_ASTRA_EXPECTED_DB", "").strip()
        if not expected_db:
            raise CommandError("RC2_ASTRA_EXPECTED_DB is required for seed preflight")
        expected_redis_host = os.environ.get("RC2_ASTRA_EXPECTED_REDIS_HOST", "").strip()
        if not expected_redis_host:
            raise CommandError("RC2_ASTRA_EXPECTED_REDIS_HOST is required for seed preflight")
        expected_media = os.environ.get("RC2_ASTRA_EXPECTED_MEDIA_ROOT", "").strip()
        if not expected_media:
            raise CommandError("RC2_ASTRA_EXPECTED_MEDIA_ROOT is required for seed preflight")

        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_database()")
                database_name = cursor.fetchone()[0]
                cursor.execute("SELECT token FROM r02_test_env LIMIT 1")
                row = cursor.fetchone()
        except Exception as error:  # noqa: BLE001
            raise CommandError("seed preflight failed reading r02_test_env: %s" % type(error).__name__)
        if database_name != expected_db:
            raise CommandError(
                "seed preflight database mismatch: connected %r expected %r" % (database_name, expected_db)
            )
        if not row or row[0] != token:
            raise CommandError("seed preflight r02_test_env token does not match R02_TEST_ENV_TOKEN")
        if settings.REDIS_HOST != expected_redis_host:
            raise CommandError(
                "seed preflight Redis host mismatch: %r expected %r" % (settings.REDIS_HOST, expected_redis_host)
            )
        client = redis.Redis(
            host=settings.REDIS_HOST, port=settings.REDIS_PORT, db=0, decode_responses=True, socket_timeout=5
        )
        if client.get("r02:test:env") != token:
            raise CommandError("seed preflight Redis marker does not match R02_TEST_ENV_TOKEN")
        media_root = pathlib.Path(settings.MEDIA_ROOT).resolve()
        if media_root != pathlib.Path(expected_media).resolve():
            raise CommandError(
                "seed preflight media root mismatch: %r expected %r" % (str(media_root), expected_media)
            )
        marker = media_root / ".r02-test-env"
        if not marker.exists() or marker.read_text(encoding="utf-8").strip() != token:
            raise CommandError("seed preflight media marker does not match R02_TEST_ENV_TOKEN")
        return {
            "database": database_name,
            "postgres_host": str(settings.DATABASES["default"].get("HOST", "")),
            "redis_host": settings.REDIS_HOST,
            "redis_port": settings.REDIS_PORT,
            "media_root": str(media_root),
            "token_present": True,
            "token_sha256_prefix": hashlib.sha256(token.encode("utf-8")).hexdigest()[:12],
        }

    def _create_feed(self, user, address, title, prefix, count=16):
        feed, _ = Feed.objects.get_or_create(
            feed_address=address,
            defaults={"feed_title": title, "feed_link": "http://example.invalid"},
        )
        feed.feed_title = title
        feed.last_update = timezone.now()
        feed.save()
        now = timezone.now()
        stories = []
        for index in range(1, count + 1):
            guid = "rc2-%s-%02d" % (prefix, index)
            story_title = (
                "RC2 Astra %s 长标题 %02d：手机文本模式返回、下一篇与两行截断验证，"
                "这是一段足够长以确保标题换行并在手机上保持两行截断的文字。" % (prefix, index)
            )
            body = (
                "<p>RC2 Astra %s RSS 摘要 %02d：用于列表/杂志布局、文本模式返回栏和未读圆点验证。</p>"
                "<p>第二段包含足够的文字，让内容预览和正文都能正常显示。</p>" % (prefix, index)
            )
            story = MStory.objects.filter(story_guid=guid).first() or MStory()
            story.story_feed_id = feed.pk
            story.story_guid = guid
            story.story_title = story_title
            story.story_permalink = "https://example.invalid/%s" % guid
            story.story_content_z = zlib.compress(body.encode("utf-8"))
            # Seed an inline Magazine cover. Loading/decoding this data URI has
            # no dedicated assertion in the hosted Chromium contract.
            story.image_urls = [
                "data:image/svg+xml,%3Csvg%20xmlns=%22http://www.w3.org/2000/svg%22%20"
                "width=%22160%22%20height=%2290%22%20viewBox=%220%200%20160%2090%22%3E"
                "%3Crect%20width=%22160%22%20height=%2290%22%20fill=%22%23355580%22/%3E"
                "%3Ccircle%20cx=%2280%22%20cy=%2245%22%20r=%2227%22%20fill=%22%23ebbc69%22/%3E%3C/svg%3E"
            ] if prefix == "mag" and index == 6 else []
            story.story_date = now - datetime.timedelta(minutes=index)
            story.save()
            stories.append(story)

        for index, story in enumerate(stories, 1):
            text = (
                "<p>RC2_ASTRA_FULLTEXT_%s：这是合成保存全文的第一段，用于验证文本模式下的返回栏与下一篇。</p>"
                "<p>第二段：在 390px 手机上，列表与杂志布局都应保留可见的返回按钮、下一篇按钮和正确的列表锚点。</p>"
            ) % story.story_hash
            # A real middle-of-paragraph position, well away from both scroll
            # limits. Keep the paging, card and dot fixtures short as before.
            extended = (prefix, index) in {('list', 3), ('mag', 5)}
            if extended:
                text += ''.join('<p>RC2_BODY_%s_%02d：%s</p>' % (story.story_hash, n,
                                '跨栏重排后仍应读到同一段落与字符，不能跳到另一处。' * 8) for n in range(14))
            revision = fulltext_cache.text_revision(text)
            story.original_text_z = zlib.compress(text.encode("utf-8"))
            story.original_text_meta = {
                "status": "saved",
                "reason": "quality_better",
                "candidate": {"chars": len(text), "score": 0.9, "paragraphs": 16 if extended else 2},
                "fetched_at": now.isoformat(),
                "cache_revision": revision,
                "content_sha256": revision,
                "chars": len(text),
                "cache_valid": True,
                "cache_reason": "",
            }
            story.save()

        UserSubscription.objects.update_or_create(
            user=user, feed=feed,
            defaults={
                "active": True,
                "unread_count_positive": len(stories),
                "oldest_unread_story_date": now - datetime.timedelta(minutes=len(stories)),
            },
        )
        return feed, [story.story_hash for story in stories]

    def _create_user(self, username, password, email, language):
        user, _ = User.objects.get_or_create(username=username, defaults={"email": email})
        user.email = email
        user.set_password(password)
        user.save()
        profile = user.profile
        profile.preferences = json.dumps({
            "language": language,
            "story_fulltext_preference": "cached",
            "show_content_preview": "medium",
            "dateformat": "24",
            "read_story_delay": 0,
        })
        profile.timezone = "Asia/Shanghai"
        profile.tutorial_finished = True
        profile.save()
        return user

    def handle(self, *args, **options):
        target = self._validate_target()
        username = os.environ.get("RC2_ASTRA_USERNAME", "rc2astra")
        password = os.environ.get("RC2_ASTRA_PASSWORD", "rc2-astra-browser-only")
        email = os.environ.get("RC2_ASTRA_EMAIL", "rc2astra@example.invalid")
        rtl_username = os.environ.get("RC2_ASTRA_RTL_USERNAME", "rc2astra_rtl")
        rtl_password = os.environ.get("RC2_ASTRA_RTL_PASSWORD", "rc2-astra-rtl-browser-only")
        rtl_email = os.environ.get("RC2_ASTRA_RTL_EMAIL", "rc2astra-rtl@example.invalid")

        with transaction.atomic():
            user = self._create_user(username, password, email, "zh-hans")
            feed_list, hashes_list = self._create_feed(
                user, "http://example.invalid/rc2-astra-list.xml", "RC2 Astra List Feed", "list"
            )
            feed_magazine, hashes_magazine = self._create_feed(
                user, "http://example.invalid/rc2-astra-magazine.xml", "RC2 Astra Magazine Feed", "mag"
            )
            feed_paginate_ok, hashes_paginate_ok = self._create_feed(
                user, "http://example.invalid/rc2-astra-paginate-ok.xml", "RC2 Astra Paginate OK Feed", "pagok"
            )
            feed_paginate_cancel, hashes_paginate_cancel = self._create_feed(
                user, "http://example.invalid/rc2-astra-paginate-cancel.xml", "RC2 Astra Paginate Cancel Feed", "pagcancel"
            )
            UserSubscriptionFolders.objects.update_or_create(
                user=user,
                defaults={"folders": json.dumps([
                    feed_list.pk, feed_magazine.pk, feed_paginate_ok.pk, feed_paginate_cancel.pk
                ])},
            )
            rtl_user = self._create_user(rtl_username, rtl_password, rtl_email, "ar")
            feed_rtl, hashes_rtl = self._create_feed(
                rtl_user, "http://example.invalid/rc2-astra-rtl.xml", "RC2 Astra RTL Feed", "rtl"
            )
            UserSubscriptionFolders.objects.update_or_create(
                user=rtl_user, defaults={"folders": json.dumps([feed_rtl.pk])}
            )

        lines = [
            "RC2_ASTRA_USERNAME=%s" % username,
            "RC2_ASTRA_PASSWORD=%s" % password,
            "RC2_ASTRA_EMAIL=%s" % email,
            "RC2_ASTRA_FEED_LIST=%s" % feed_list.pk,
            "RC2_ASTRA_HASHES_LIST=%s" % ",".join(hashes_list),
            "RC2_ASTRA_FEED_MAGAZINE=%s" % feed_magazine.pk,
            "RC2_ASTRA_HASHES_MAGAZINE=%s" % ",".join(hashes_magazine),
            "RC2_ASTRA_FEED_PAGINATE_OK=%s" % feed_paginate_ok.pk,
            "RC2_ASTRA_HASHES_PAGINATE_OK=%s" % ",".join(hashes_paginate_ok),
            "RC2_ASTRA_FEED_PAGINATE_CANCEL=%s" % feed_paginate_cancel.pk,
            "RC2_ASTRA_HASHES_PAGINATE_CANCEL=%s" % ",".join(hashes_paginate_cancel),
            "RC2_ASTRA_RTL_USERNAME=%s" % rtl_username,
            "RC2_ASTRA_RTL_PASSWORD=%s" % rtl_password,
            "RC2_ASTRA_RTL_EMAIL=%s" % rtl_email,
            "RC2_ASTRA_FEED_RTL=%s" % feed_rtl.pk,
            "RC2_ASTRA_HASHES_RTL=%s" % ",".join(hashes_rtl),
        ]
        if options["env_file"]:
            with open(options["env_file"], "w", encoding="utf-8") as handle:
                handle.write("\n".join(lines) + "\n")
        self.stdout.write(json.dumps({"ok": True, "target": target, "env_keys": [line.split("=", 1)[0] for line in lines]}, sort_keys=True))
