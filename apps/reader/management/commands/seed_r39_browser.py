"""Seed the isolated R39 browser-behavior fixture.

Only runs when R39_BROWSER_SEED=1.  The command writes the real feed id and
story hashes to an optional env file so CI never assumes a primary key.
"""

import datetime
import json
import os
import zlib

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.reader.models import UserSubscription, UserSubscriptionFolders
from apps.rss_feeds.models import Feed, MStory


COMPLEX_HTML = """
<p><strong>R39 START.</strong> 这是一段用于测试网格阅读器重排的中文正文。它包含一个非常长的 URL：https://example.com/very/long/path/with/many/segments/and/query?alpha=1234567890&amp;beta=abcdefghijklmnopqrstuvwxyz&amp;gamma=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA</p>
<div style="width:1600px;min-width:1600px;white-space:nowrap;background:#fee;">FIXED-WIDTH-BLOCK: this block is intentionally 1600px wide and nowrap; it must wrap rather than force horizontal scrolling.</div>
<table class="newsletter" style="width:1400px;min-width:1400px" cellpadding="8"><tr><td style="width:50%">NEWSLETTER LEFT CELL: 这是邮件布局左栏，包含 <a href="https://example.com/newsletter">newsletter link</a>。</td><td style="width:50%">NEWSLETTER RIGHT CELL: 右栏内容也必须完整可见。</td></tr></table>
<table border="1" cellpadding="4" cellspacing="0">
<caption>R39 eight-column data table</caption>
<thead><tr><th>Row</th><th>Name</th><th>Status</th><th>Owner</th><th>Metric A</th><th>Metric B</th><th>Metric C</th><th>Long note</th></tr></thead>
<tbody>
<tr><td rowspan="2">1</td><td>Alpha</td><td>Open</td><td>Alice</td><td>123456789</td><td>987654321</td><td>555555555</td><td>LONG-NOTE-ALPHA-ABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZ</td></tr>
<tr><td colspan="2">Merged status cell</td><td>Bob</td><td>111</td><td>222</td><td>333</td><td>LONG-NOTE-BETA</td></tr>
<tr><td>2</td><td>Gamma</td><td>Closed</td><td>Carol</td><td>444</td><td>555</td><td>666</td><td>LONG-NOTE-GAMMA</td></tr>
</tbody></table>
<pre><code><span style="color:#0a7">def long_function_name(argument_one, argument_two, argument_three, argument_four, argument_five, argument_six):</span>
    return "ABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZ"
# CJK_CODE_LINE：这是一行很长的代码注释，用来验证 pre 中的中文也能软换行。</code></pre>
<p><code>inline_code_with_a_very_long_token_ABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZ</code></p>
<blockquote><p>Blockquote: 引用内容应当完整换行，并保持可读。</p></blockquote>
<ul><li>List item one with a long URL https://example.com/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa</li><li>List item two 中文列表项。</li></ul>
<h3>R39 multi-level header table</h3>
<table id="r39-multilevel" border="1" cellpadding="4">
<caption>R39 multi-level header</caption>
<thead>
<tr><th rowspan="2">ID</th><th colspan="2">Person</th><th colspan="2">Metrics</th></tr>
<tr><th>Name</th><th>Role</th><th>Score</th><th>Rank</th></tr>
</thead>
<tbody>
<tr><td>1</td><td>Alice</td><td>Lead</td><td>111</td><td>A</td></tr>
<tr><td>2</td><td>Bob</td><td>Engineer</td><td>222</td><td>B</td></tr>
</tbody>
<tfoot><tr><td colspan="5">TOTAL 333</td></tr></tfoot>
</table>
<h3>R39 headerless table</h3>
<table id="r39-headerless" border="1" cellpadding="4">
<tbody>
<tr><td>H1</td><td>H2</td><td>H3</td><td>H4</td></tr>
<tr><td>111</td><td>222</td><td>333</td><td>444</td></tr>
</tbody>
</table>
<h3>R41 rowspan zero table</h3>
<table id="r41-rowspan0" border="1" cellpadding="4" style="min-width:480px">
<thead><tr><th>Group</th><th>Key</th><th>Value</th><th>Extra</th></tr></thead>
<tbody>
<tr><td rowspan="0">TOTAL GROUP</td><td>k1</td><td>v1</td><td>extra 1</td></tr>
<tr><td>k2</td><td>v2</td><td>extra 2</td></tr>
</tbody>
</table>
<h3>R41 explicit headers table</h3>
<table id="r41-headers" border="1" cellpadding="4" style="min-width:480px">
<thead><tr><th id="r41-h-name">Name</th><th id="r41-h-status">Status</th><th id="r41-h-note">Note</th><th id="r41-h-extra">Extra</th></tr></thead>
<tbody><tr><td headers="r41-h-status">Open</td><td headers="r41-h-name">Alice</td><td headers="r41-h-note">Long note R41</td><td headers="r41-h-extra">extra</td></tr></tbody>
</table>
<h3>R41 single column scroll table</h3>
<table id="r41-single" border="1" cellpadding="4" style="width:700px"><tbody><tr><td style="white-space:nowrap"><div style="width:700px">LONG_SINGLE_COLUMN_TOKEN_ABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZ</div></td></tr></tbody></table>
<h3>R41 nested duplicate header id table</h3>
<table id="r41-dup-outer" border="1" cellpadding="4" style="min-width:480px">
<thead><tr><th id="r41-dup-id">Outer Name</th><th>Outer Value</th><th>Outer C</th><th>Outer D</th></tr></thead>
<tbody><tr><td>outer data</td><td><table id="r41-dup-inner"><thead><tr><th id="r41-dup-id">Inner Name</th><th>Inner Value</th></tr></thead><tbody><tr><td>inner data</td><td>inner value</td></tr></tbody></table></td><td>outer c</td><td>outer d</td></tr></tbody>
</table>
<h3>R39 nested table</h3>
<table id="r39-nested" border="1" cellpadding="4">
<thead><tr><th>Outer A</th><th>Outer B</th><th>Outer C</th><th>Outer D</th></tr></thead>
<tbody>
<tr><td>outer <a href="https://example.com/r39-outer">outer link</a></td><td colspan="3">
<table id="r39-inner" border="1"><thead><tr><th>Inner 1</th><th>Inner 2</th></tr></thead><tbody><tr><td>inner a</td><td>inner b</td></tr></tbody></table>
</td></tr>
</tbody>
</table>
<h3>R42 rowgroup and proto header table</h3>
<table id="r42-rowgroups" border="1" cellpadding="4" style="min-width:480px">
<thead><tr><th id="__proto__">Proto</th><th>Row group</th><th>Value</th><th>Extra</th></tr></thead>
<tbody><tr><td>P1</td><td rowspan="2">GROUP A</td><td>v1</td><td>e1</td></tr><tr><td>P2</td><td>v2</td><td>e2</td></tr></tbody>
</table>
<p>R39 END SENTINEL: THE_LAST_WORD_R39.</p>
"""


class Command(BaseCommand):
    help = "Create the R39 browser-behavior user, feed, stories and saved full texts."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="r39browser")
        parser.add_argument("--password", default="r39-browser-password")
        parser.add_argument("--env-file", default="")

    def handle(self, *args, **options):
        if os.environ.get("R39_BROWSER_SEED") != "1":
            raise CommandError("R39_BROWSER_SEED=1 is required; refusing to seed outside the isolated test database.")
        username = options["username"]
        user, _ = User.objects.get_or_create(username=username, defaults={"email": "%s@example.invalid" % username})
        user.set_password(options["password"])
        user.save()
        profile = user.profile
        profile.preferences = json.dumps({"language": "zh-hans", "story_fulltext_preference": "cached"})
        profile.timezone = "Asia/Shanghai"
        profile.tutorial_finished = True
        profile.save()

        feed, _ = Feed.objects.get_or_create(
            feed_address="http://example.invalid/r39-browser.xml",
            defaults={"feed_title": "R39 Browser Feed", "feed_link": "http://example.invalid"},
        )
        feed.feed_title = "R39 Browser Feed"
        feed.last_update = timezone.now()
        feed.save()
        now = timezone.now()

        def upsert(guid, title, body):
            story = MStory.objects.filter(story_guid=guid).first() or MStory()
            story.story_feed_id = feed.pk
            story.story_guid = guid
            story.story_title = title
            story.story_permalink = "https://example.invalid/%s" % guid
            story.story_content_z = zlib.compress(body.encode("utf-8"))
            story.story_date = now - datetime.timedelta(minutes=10)
            story.save()
            return story

        story_a = upsert("r38-complex-layout", "R39 complex layout and table semantics", COMPLEX_HTML)
        story_b = upsert("r37-local-0", "R39 cached fulltext B", "<p>R39 B RSS body.</p>")
        story_c = upsert("r37-local-1", "R39 cached fulltext C", "<p>R39 C RSS body.</p>")

        for story, marker in ((story_a, "A"), (story_b, "B"), (story_c, "C")):
            fulltext = (
                "<p>SAVED_FULLTEXT_%s: 这是已保存的全文段落，用于验证缓存全文请求不会被取消。</p>"
                "<p>Second paragraph with a long token ABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZ.</p>"
            ) % story.story_hash
            story.original_text_z = zlib.compress(fulltext.encode("utf-8"))
            story.original_text_meta = {
                "status": "saved",
                "reason": "quality_better",
                "candidate": {"chars": 120, "score": 0.9, "paragraphs": 2},
                "fetched_at": now.isoformat(),
            }
            story.save(update_fields=["original_text_z", "original_text_meta"])

        UserSubscription.objects.update_or_create(
            user=user, feed=feed,
            defaults={"active": True, "unread_count_positive": 3, "oldest_unread_story_date": now - datetime.timedelta(minutes=10)},
        )
        UserSubscriptionFolders.objects.update_or_create(
            user=user, defaults={"folders": json.dumps([feed.pk])}
        )

        if os.environ.get("R40_BROWSER_SEED") == "1":
            from apps.rss_feeds import feed_diagnostics
            from utils.feed_parser_adapter import PROTOCOL_VERSION, SCHEMA
            cache.set(feed_diagnostics.parser_cache_key(feed.pk), {
                "schema": SCHEMA,
                "protocol_version": PROTOCOL_VERSION,
                "mode": "shadow",
                "effective_mode": "shadow",
                "feed_id": feed.pk,
                "used": "python",
                "eligible": True,
                "rust_attempted": True,
                "rust_ok": True,
                "fallback": False,
                "error": None,
                "mismatches": [],
                "entries": 3,
                "checked_at": timezone.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                "source": "refresh",
                "runtime_commit": os.environ.get("RUNTIME_COMMIT", "unknown"),
                "app_version": os.environ.get("APP_VERSION", "0.40.0"),
                "binary_sha256": "b" * 64,
                "attempt_id": "r40seedattempt0000000001",
                "ingest": {
                    "ok": True, "lease_lost": False, "new": 3, "updated": 0,
                    "same": 0, "error": 0, "stories": 3,
                    "attempt_id": "r40seedattempt0000000001",
                    "at": timezone.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
            }, timeout=3600)

        lines = [
            "R39_FEED_ID=%s" % feed.pk,
            "R39_GUID_A=%s" % story_a.story_guid,
            "R39_GUID_B=%s" % story_b.story_guid,
            "R39_GUID_C=%s" % story_c.story_guid,
            "R39_USERNAME=%s" % username,
            "R39_PASSWORD=%s" % options["password"],
        ]
        if options["env_file"]:
            with open(options["env_file"], "w", encoding="utf-8") as handle:
                handle.write("\n".join(lines) + "\n")
        self.stdout.write("\n".join(lines))
