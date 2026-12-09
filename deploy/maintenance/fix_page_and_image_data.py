"""One-off data repair for two defects found in the production logs.

Run on the server inside the app container:

    docker exec -i newsblur_web python manage.py shell < deploy/maintenance/fix_page_and_image_data.py

1. Stories whose image_urls end in a JavaScript placeholder (".../undefined") keep 404ing
   through /imageproxy on every reader page. New stories are filtered at extraction time
   (apps/rss_feeds/models.py::is_placeholder_image_url) and their content is cleaned at
   ingest (utils/story_functions.py::strip_placeholder_images); this rewrites the rows
   already stored, both the image_urls list and the stored story content.
2. Feeds flagged has_page_exception while the ban list matched substrings of the whole link
   (hellogithub.com contains github.com) stay flagged until someone opens one of their
   stories. Clear the flag for every feed whose page is no longer banned.

Idempotent: running it twice changes nothing the second time.
"""

import zlib

from django.utils.encoding import smart_bytes

from apps.rss_feeds.models import Feed, MStory, is_placeholder_image_url
from apps.rss_feeds.page_importer import is_broken_page_url
from utils.story_functions import strip_placeholder_images

cleaned_stories = 0
cleaned_urls = 0
for story in MStory.objects.exclude(image_urls=[]).iterator(chunk_size=500):
    urls = story.image_urls or []
    kept = [url for url in urls if not is_placeholder_image_url(url)]
    if len(kept) == len(urls):
        continue
    MStory.objects.filter(pk=story.pk).update(image_urls=kept)
    cleaned_stories += 1
    cleaned_urls += len(urls) - len(kept)

print(f"[images] stories rewritten: {cleaned_stories}, placeholder urls dropped: {cleaned_urls}")

content_cleaned = 0
for story in MStory.objects.iterator(chunk_size=500):
    if story.story_content_z:
        try:
            raw = zlib.decompress(story.story_content_z).decode("utf-8", "replace")
        except (zlib.error, TypeError, ValueError):
            continue
        cleaned = strip_placeholder_images(raw)
        if cleaned != raw:
            MStory.objects.filter(pk=story.pk).update(story_content_z=zlib.compress(smart_bytes(cleaned)))
            content_cleaned += 1
    elif story.story_content:
        cleaned = strip_placeholder_images(story.story_content)
        if cleaned != story.story_content:
            MStory.objects.filter(pk=story.pk).update(story_content=cleaned)
            content_cleaned += 1

print(f"[content] stories with placeholder <img> stripped: {content_cleaned}")

reset_feeds = []
still_banned = []
for feed in Feed.objects.filter(has_page_exception=True):
    if is_broken_page_url(feed.feed_link):
        still_banned.append(feed.pk)
        continue
    Feed.objects.filter(pk=feed.pk).update(has_page_exception=False)
    reset_feeds.append(feed.pk)

print(f"[pages] page exception cleared on feeds: {reset_feeds}")
print(f"[pages] still banned (expected): {still_banned}")
