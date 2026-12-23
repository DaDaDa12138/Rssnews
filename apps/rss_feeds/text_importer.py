import datetime
import re
import ssl
import zlib
from socket import error as SocketError
from urllib.parse import urljoin, urlparse

import requests
import trafilatura
from bs4 import BeautifulSoup
from django.utils.encoding import smart_bytes, smart_str
from lxml.etree import ParserError
from utils.documents import NotUniqueError
from urllib3.exceptions import LocationParseError, LocationValueError

from utils import log as logging
from utils.feed_functions import TimeoutError, timelimit
from utils.story_functions import _normalize_image_url_for_dedup
from utils.url_safety import UnsafeUrlError, safe_requests_get, validate_public_url
from vendor import readability
from vendor.readability.readability import Unparseable

BROKEN_URLS = [
    "gamespot.com",
    "thedailyskip.com",
]

INVALID_XML_CONTROL_CHARACTERS = dict.fromkeys((*range(0x00, 0x09), 0x0B, 0x0C, *range(0x0E, 0x20)))

# Google answers requests from the EU (where NewsBlur's servers are) with a cookie consent
# interstitial on these hosts instead of the page asked for. Extracting it yields "We use
# cookies and data..." as the story text (forum #13827), so a fetch that ends up here is
# treated as a failure. apps/rss_feeds/text_importer.py
GOOGLE_CONSENT_HOSTS = ("consent.google.com", "consent.youtube.com")


# The opening line of that interstitial, as extracted by Mercury or readability, plus the
# controls that only the consent page itself carries. Stories fetched before the fix cached
# it as their original text; see MStory.fetch_original_text. An article that merely quotes
# the opening line does not match: it also needs the privacy-tools link or both buttons.
GOOGLE_CONSENT_PHRASE = "We use cookies and data, including IP addresses"
GOOGLE_CONSENT_MARKERS = ("g.co/privacytools", "Accept all", "Reject all")


def is_google_news_url(url):
    """True for a Google News story link (news.google.com/.../articles/<token>)."""
    try:
        parsed = urlparse(url or "")
    except ValueError:
        return False
    return parsed.hostname == "news.google.com" and "/articles/" in parsed.path


def is_google_consent_url(url):
    """True when a fetch was redirected to Google's cookie consent wall."""
    try:
        return urlparse(url or "").hostname in GOOGLE_CONSENT_HOSTS
    except ValueError:
        return False


def is_google_consent_text(text):
    """True when extracted or cached original text is Google's cookie consent wall: the
    opening line plus either the privacy-tools link or both the Accept and Reject buttons."""
    if not text:
        return False
    text = smart_str(text)
    if GOOGLE_CONSENT_PHRASE not in text:
        return False
    privacy_link, accept, reject = (marker in text for marker in GOOGLE_CONSENT_MARKERS)
    return privacy_link or (accept and reject)


# R48: some sites answer a link with an embed shell instead of the article. The
# shell is a handful of UI labels and a widget script, and its length can beat a
# short RSS body. Keep these markers structural: an article that quotes the word
# "Copy" or embeds a social post inside real prose must still pass.
_EMBED_SCRIPT_RE = re.compile(
    r"(?:data-telegram-post|telegram-widget\.js|data-instgrm-permalink|"
    r"instagram\.com/embed|platform\.twitter\.com/widgets|"
    r"&lt;\s*(?:script|iframe)\b|<\s*(?:script|iframe)\b)",
    re.IGNORECASE,
)
_EMBED_LABELS = (
    "download for mac", "download for pc", "download app", "view in channel",
    "open in app", "context", "embed", "copy", "share", "follow channel",
    "join channel", "view post", "see more",
)


def is_embedded_shell_text(text):
    """True for a short embed-widget shell that is not article text.

    A widget script or escaped widget markup must be present.  The shell labels
    then confirm it: either several labels or a strong channel/download pair.
    Normal articles can contain "Copy" or an iframe inside substantive prose,
    so the visible text is bounded as well.
    """
    if not text:
        return False
    raw = smart_str(text)
    visible = BeautifulSoup(raw, "lxml").get_text(" ", strip=True)
    lowered = visible.lower()
    if len(lowered) > 360:
        return False
    if not _EMBED_SCRIPT_RE.search(raw) and "data-telegram-post" not in raw.lower():
        return False
    hits = [label for label in _EMBED_LABELS if label in lowered]
    strong = ("view in channel" in lowered or "open in app" in lowered) and (
        "download for mac" in lowered or "download for pc" in lowered or "download app" in lowered
    )
    return len(hits) >= 2 or strong


# A site that blocks NewsBlur's servers answers an article-page request with one of these
# statuses, or with a 200 whose body is a bot challenge instead of the article. Shared by
# TextImporter (Text view) and PageImporter (Story view), which fall back to ScrapingBee.
# The markup markers are specific to Cloudflare's and Anubis's challenge pages. The titles
# are those pages' own <title> text, compared whole after trimming and lowercasing, so an
# article headlined "Attention Required at the Border" or "Checking Your Browser Privacy
# Settings" is still an article. apps/rss_feeds/text_importer.py
BLOCKED_STATUS_CODES = (403, 429, 503)
BOT_CHALLENGE_MARKUP = (
    b"cf-browser-verification",
    b"_cf_chl",
    b"cf-challenge",
    b"challenge-platform",
    b"anubis-challenge",
)
# Linux.do serves a 200 anti-AI prompt embedded deep in a large HTML page. It is not an
# article; both sentences are checked over the body, not just the first 4 KB markup window.
ANTI_AI_PROMPT_MARKERS = (
    b"strictly prohibits all ai-generated content",
    b"this policy is enforced with zero tolerance",
)
BOT_CHALLENGE_TITLES = (
    "just a moment...",
    "attention required! | cloudflare",
    "making sure you're not a bot!",
    "making sure you're not a bot",
)
PAGE_TITLE_RE = re.compile(rb"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def is_bot_challenge_title(title):
    """True when a page title is, whole, one of the challenge pages' own ("Just a moment...").
    Whitespace is collapsed and case ignored; a title that merely contains the words is not
    a match."""
    if not title:
        return False
    normalized = " ".join(smart_str(title, errors="replace").split()).lower()
    return normalized in BOT_CHALLENGE_TITLES


def is_blocked_response(response):
    """True when an article-page response is the site blocking us rather than the article:
    a 403, 429 or 503, or a 200 whose first bytes carry challenge-page markup or whose
    <title> is a challenge page's."""
    if response.status_code in BLOCKED_STATUS_CODES:
        return True
    if response.status_code != 200:
        return False
    content = (response.content or b"")[:2_000_000]
    content_start = content[:4096].lower()
    if any(marker in content_start for marker in BOT_CHALLENGE_MARKUP):
        return True
    lowered = content.lower()
    if all(marker in lowered for marker in ANTI_AI_PROMPT_MARKERS):
        return True
    title = PAGE_TITLE_RE.search(content_start)
    return bool(title) and is_bot_challenge_title(title.group(1))


def http_failure_reason(response):
    """Classify an article-page HTTP response without guessing from status alone.

    429/5xx (and 408/425) are transient; a 4xx refusal is permanent for this
    route. A 200 bot-challenge page is still a block. ``None`` means the
    response is a normal page.
    """
    if response is None:
        return "http_error"
    status = getattr(response, "status_code", 0) or 0
    if status in (408, 425, 429, 503) or status >= 500:
        return "http_error"
    if is_blocked_response(response):
        return "blocked"
    if status >= 400:
        return "http_permanent"
    return None


class TextImporter:
    def __init__(self, story=None, feed=None, story_url=None, request=None, debug=False):
        self.story = story
        self.story_url = story_url
        if self.story and not self.story_url:
            self.story_url = self.story.story_permalink
        if self.story_url:
            from apps.rss_feeds.models import Feed

            self.story_url = Feed.resolve_google_redirect_url(self.story_url)
            self.story_url = Feed.resolve_google_news_article_url(self.story_url)
        self.feed = feed
        self.request = request
        self.debug = debug
        # One bounded HTTP response is shared by every extractor for this import.
        # Without this, a thin trafilatura result made readability download the
        # same article a second time (R30-FETCH-FULLTEXT).
        self._response = None
        self._response_fetched = False
        self._fetch_error = None
        # Explicit fulltext refresh may replace an old HelloGithub cache that
        # contains the repository chrome with the cleaned article even though
        # the cleaned text is shorter than the chrome-heavy RSS body.
        self.allow_hellogithub_cleanup = False

    @property
    def headers(self):
        num_subscribers = getattr(self.feed, "num_subscribers", 0)
        return {
            "User-Agent": "NewsBlur Content Fetcher - %s subscriber%s - %s %s"
            % (
                num_subscribers,
                "s" if num_subscribers != 1 else "",
                getattr(self.feed, "permalink", ""),
                getattr(self.feed, "fake_user_agent", ""),
            ),
        }

    def record_original_text_meta(self, status, reason, candidate=None, existing=None):
        """Persist why the fetched text was kept or refused for reader status."""
        if not self.story:
            return
        meta = {
            "status": status,
            "reason": reason,
            "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
        if candidate:
            meta["candidate"] = candidate
        if existing:
            meta["existing"] = existing
        self.story.original_text_meta = meta
        if not self._skip_meta_save:
            try:
                self.story.save()
            except NotUniqueError:
                logging.debug("   ---> ~SN~FRNotUniqueError saving original text meta")

    _skip_meta_save = False

    def fetch(self, skip_save=False, return_document=False):
        self._skip_meta_save = bool(skip_save)
        if self.story_url and any(broken_url in self.story_url for broken_url in BROKEN_URLS):
            logging.user(self.request, "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: banned")
            self.record_original_text_meta("failed", "banned_url")
            return

        # Both extractors read the same bounded response. A thin or failed
        # trafilatura pass must not turn readability into a second HTTP request.
        candidates = []
        trafilatura_candidate = self.fetch_trafilatura(
            skip_save=True, return_document=True, raw_candidate=True
        )
        if trafilatura_candidate:
            candidates.append(trafilatura_candidate)

        manual_candidate = self.fetch_manually(
            skip_save=True, return_document=True, raw_candidate=True
        )
        if manual_candidate:
            candidates.append(manual_candidate)

        if not candidates:
            self.record_original_text_meta("failed", self._fetch_error or "no_candidates")
            return None

        # Prefer the candidate with more article text and paragraphs; a shorter
        # but denser extraction beats a long navigation-heavy one. This is a
        # comparison between two real candidates, not a fixed length cutoff.
        best = max(candidates, key=lambda item: self.content_quality(item.get("content"))["score"])
        if len(candidates) > 1:
            logging.user(
                self.request,
                "~SN~FYCompared ~SB%d~FY extraction candidates; selected ~SB%s~FY chars"
                % (len(candidates), self.content_quality(best.get("content"))["chars"]),
                warn_color=False,
            )

        return self.process_content(
            best.get("content"),
            best.get("title"),
            best.get("url"),
            best.get("image"),
            skip_save=skip_save,
            return_document=return_document,
            original_text_doc=best.get("doc"),
        )

    def content_quality(self, content):
        """Comparable quality metrics for a fetched candidate.

        HTML markup length is not article length: a page full of layout tags can
        beat a complete readable article. Compare visible paragraphs and text,
        discount link-heavy navigation and keep CJK characters as meaningful text.
        """
        if isinstance(content, dict):
            content = content.get("content") or content.get("text") or ""
        soup = BeautifulSoup(content or "", "lxml")
        for tag in soup(["script", "style", "noscript", "template"]):
            tag.decompose()
        link_chars = sum(len(node.get_text(" ", strip=True)) for node in soup.find_all("a"))
        paragraphs = [
            node.get_text(" ", strip=True)
            for node in soup.find_all(["p", "li", "blockquote", "pre", "h2", "h3"])
        ]
        paragraphs = [p for p in paragraphs if p]
        text = " ".join(paragraphs) if paragraphs else soup.get_text(" ", strip=True)
        text = re.sub(r"\s+", " ", text).strip()
        cjk = len(re.findall(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]", text))
        visible_chars = len(text)
        density = (visible_chars - link_chars) / max(visible_chars, 1)
        paragraph_bonus = min(len(paragraphs), 40) * 35
        score = max(0, visible_chars * max(0.25, density)) + paragraph_bonus
        return {
            "chars": visible_chars,
            "paragraphs": len(paragraphs),
            "cjk": cjk,
            "density": round(density, 3),
            "score": round(score, 2),
        }

    # Below this many characters the extraction is a stub, not an article. Chinese
    # and Japanese text carries far more meaning per character, so the floor is
    # lower for CJK-heavy output.
    MIN_CONTENT_CHARS = 400
    MIN_CONTENT_CHARS_CJK = 180

    def is_thin_content(self, results):
        if isinstance(results, dict):
            text = results.get("content") or results.get("text") or ""
        else:
            text = results or ""
        if not isinstance(text, str):
            text = str(text)
        text = re.sub(r"<[^>]+>", "", text).strip()
        cjk = len(re.findall(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]", text))
        floor = self.MIN_CONTENT_CHARS_CJK if cjk >= len(text) * 0.2 else self.MIN_CONTENT_CHARS
        return len(text) < floor

    def fetch_trafilatura(self, skip_save=False, return_document=False, raw_candidate=False):
        # text_importer.py: trafilatura replaced the Mercury sidecar. It runs in process,
        # needs no extra service, and benchmarks better than readability on article pages.
        try:
            resp = self.fetch_request()
        except TimeoutError:
            logging.user(self.request, "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: timed out")
            return
        except requests.exceptions.TooManyRedirects:
            logging.user(self.request, "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: too many redirects")
            return

        failure = http_failure_reason(resp)
        if failure:
            # Rate limits and temporary server failures are retryable; the
            # browser must not treat them like a permanent 404.
            self._fetch_error = failure
            return

        if is_google_consent_url(getattr(resp, "url", None)):
            self._fetch_error = "consent_wall"
            logging.user(
                self.request,
                "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: Google consent wall at %s" % resp.url,
            )
            return

        try:
            content = trafilatura.extract(
                resp.content,
                url=getattr(resp, "url", self.story_url),
                include_comments=False,
                include_tables=True,
                include_formatting=True,
                include_links=True,
                output_format="html",
            )
        except Exception as e:
            logging.user(self.request, "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: %s" % e)
            return

        if not content:
            return

        try:
            metadata = trafilatura.extract_metadata(resp.content)
        except Exception:
            metadata = None

        title = getattr(metadata, "title", "") or ""
        url = getattr(metadata, "url", None) or getattr(resp, "url", self.story_url)
        image = getattr(metadata, "image", None)

        if is_google_consent_url(url) or (is_google_news_url(self.story_url) and is_google_consent_text(content)):
            logging.user(
                self.request, "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: Google consent wall at %s" % url
            )
            return

        if is_bot_challenge_title(title):
            logging.user(
                self.request, "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: bot challenge page at %s" % url
            )
            return

        if image and ("http://" in image[1:] or "https://" in image[1:]):
            logging.user(self.request, "~SN~FRRemoving broken image from text: %s" % image)
            image = None

        if raw_candidate:
            return dict(content=content, title=title, url=url, image=image, doc=None)

        return self.process_content(
            content, title, url, image, skip_save=skip_save, return_document=return_document
        )

    def fetch_manually(self, skip_save=False, return_document=False, raw_candidate=False):
        try:
            resp = self.fetch_request()
        except TimeoutError:
            logging.user(self.request, "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: timed out")
            resp = None
        except requests.exceptions.TooManyRedirects:
            logging.user(self.request, "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: too many redirects")
            resp = None

        # A requests.Response is falsy for any 4xx or 5xx, so the check has to be against
        # None or a 403 would return here before the block detection below ever ran.
        if resp is None:
            return

        failure = http_failure_reason(resp)
        if failure == "http_error":
            self._fetch_error = "http_error"
            return
        if is_blocked_response(resp):
            self._fetch_error = "blocked"
            # Forum #13832: TMZ's CDN answers every article-page request from NewsBlur's
            # servers with a 403. The feed fetcher already rescues the feed through the paid
            # proxy, but Text view (and the thumbnails MStory.extract_image_urls saves from it)
            # came through here with no fallback, so readers got the summary and no images.
            # A 200 bot challenge page used to be extracted as the article text; now it is
            # recognized as a block too.
            # A blocked page carries no article text, so the story keeps its feed
            # summary. The paid proxy fallback is gone in the personal edition.
            return
        elif resp.status_code >= 400:
            # Any other error page has nothing to extract, which is what the falsy response
            # used to mean here. 4xx is a policy/address refusal, not a transient retry.
            self._fetch_error = "http_permanent"
            return

        if is_google_consent_url(getattr(resp, "url", None)):
            self._fetch_error = "consent_wall"
            logging.user(
                self.request,
                "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: Google consent wall at %s" % resp.url,
            )
            return

        @timelimit(5)
        def extract_text(resp):
            try:
                # When servers don't specify charset in Content-Type header, requests
                # defaults to ISO-8859-1 per RFC 2616, but most modern sites use UTF-8.
                # Check if we should try UTF-8 first.
                encoding = resp.encoding
                content = resp.content

                # If requests detected ISO-8859-1 (the default when no charset is specified),
                # check if the HTML declares UTF-8 charset and use that instead
                if encoding and encoding.lower() in ("iso-8859-1", "latin-1", "latin1"):
                    # Check for UTF-8 BOM or HTML charset declaration
                    content_start = content[:1024].lower()
                    if (
                        content.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM
                        or b'charset="utf-8"' in content_start
                        or b"charset='utf-8'" in content_start
                        or b"charset=utf-8" in content_start
                    ):
                        encoding = "utf-8"

                # Try decoding with the determined encoding
                try:
                    text = content.decode(encoding or "utf-8")
                except (UnicodeDecodeError, LookupError):
                    # Fall back to UTF-8 with error replacement
                    text = content.decode("utf-8", errors="replace")
            except (LookupError, TypeError):
                text = resp.content
            return text

        try:
            text = extract_text(resp)
        except TimeoutError:
            logging.user(self.request, "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: timed out on resp.text")
            return

        # if self.debug:
        #     logging.user(self.request, "~FBOriginal text's website: %s" % text)

        # if resp.encoding and resp.encoding != 'utf-8':
        #     try:
        #         text = text.encode(resp.encoding)
        #     except (LookupError, UnicodeEncodeError):
        #         pass

        if text:
            # text_importer.py: lxml rejects XML 1.0 control characters while rewriting links.
            text = text.translate(INVALID_XML_CONTROL_CHARACTERS)
            text = text.replace("\xc2\xa0", " ")  # Non-breaking space, is mangled when encoding is not utf-8
            text = text.replace("\\u00a0", " ")  # Non-breaking space, is mangled when encoding is not utf-8

        original_text_doc = readability.Document(
            text, url=resp.url, positive_keywords="post, entry, postProp, article, postContent, postField"
        )
        try:
            content = original_text_doc.summary(html_partial=True)
        except (ParserError, Unparseable) as e:
            logging.user(self.request, "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: %s" % e)
            return

        try:
            title = original_text_doc.title()
        except TypeError:
            title = ""

        url = resp.url

        if raw_candidate:
            return dict(content=content, title=title, url=url, image=None, doc=original_text_doc)

        return self.process_content(
            content,
            title,
            url,
            image=None,
            skip_save=skip_save,
            return_document=return_document,
            original_text_doc=original_text_doc,
        )

    # Page chrome that readability/trafilatura occasionally keep when an
    # article is rendered inside a card or documentation shell.  These are
    # structural page elements, not article text; removing them is deliberately
    # limited to obvious containers and exact short UI labels.
    _NOISE_TAGS = ("nav", "footer", "aside", "form", "button", "dialog", "menu")
    _NOISE_CLASS_RE = re.compile(
        r"(?:^|[-_\s])(?:share|sharing|social|rating|ratings|breadcrumb|breadcrumbs|"
        r"pagination|pager|newsletter|cookie|consent|toolbar|repo-details|repository-details)(?:$|[-_\s])",
        re.IGNORECASE,
    )
    _NOISE_LINE_RE = re.compile(
        r"^(?:repository details|shared by|use arrow keys.*|escape to dismiss\.?|"
        r"\d+\s+ratings?|read more|show more|load more)$",
        re.IGNORECASE,
    )

    _HELLOGITHUB_LABELS = {
        "stars", "language", "active", "contributors", "issues",
        "organization", "latest", "forks", "license",
    }
    _HELLOGITHUB_EXACT = {
        "Repository Details", "HelloGitHub Rating", "10.0", "1 ratings",
        "No", "Yes", "Chinese", "None",
    }
    _KEYBOARD_HINT_RE = re.compile(
        r"(?:use arrow keys|home and end|escape to dismiss)", re.IGNORECASE
    )

    def is_hellogithub(self):
        urls = [self.story_url]
        if self.story:
            urls.append(getattr(self.story, "story_permalink", None))
        if self.feed:
            urls.append(getattr(self.feed, "feed_link", None))
        for url in urls:
            if url and "hellogithub.com" in (urlparse(url).netloc or "").lower():
                return True
        return False

    def has_hellogithub_chrome(self, content):
        if not content:
            return False
        soup = BeautifulSoup(content, "lxml")
        text = soup.get_text(" ", strip=True)
        return "hellogithub.com" in str(content) and (
            "HelloGitHub Rating" in text or "Repository Details" in text
        )

    def is_clean_hellogithub_candidate(self, content):
        if not content:
            return False
        soup = BeautifulSoup(content, "lxml")
        text = soup.get_text(" ", strip=True)
        if "HelloGitHub Rating" in text or "Repository Details" in text:
            return False
        return ("Author" in text or bool(soup.find("a", href=re.compile(r"hellogithub\.com", re.I)))) and len(text) >= 80

    def _clean_hellogithub_chrome(self, soup):
        """Remove HelloGithub's repository shell while keeping the article.

        The feed wraps each project in a flat sequence of short paragraphs:
        repository labels, rating chrome, a star-history table, metadata pairs
        and keyboard hints.  The star table, author link, intro and final
        description are the meaningful parts and stay.
        """
        if "hellogithub.com" not in str(soup):
            return
        for anchor in soup.find_all("a", href=True):
            if "hellogithub.com" in anchor["href"] and anchor.get_text(" ", strip=True).lower() == "shared by":
                anchor.string = "Author"
        for tag in list(soup.find_all(True)):
            label = tag.get_text(" ", strip=True)
            if label in self._HELLOGITHUB_EXACT:
                tag.decompose()
        for tag in list(soup.find_all(["p", "div", "span", "li"])):
            label = tag.get_text(" ", strip=True).lower()
            if label not in self._HELLOGITHUB_LABELS:
                continue
            previous = tag.find_previous_sibling()
            if previous is not None and previous.name in ("p", "div", "span", "li"):
                value = previous.get_text(" ", strip=True)
                if value and len(value) <= 40 and not previous.find("a"):
                    previous.decompose()
            tag.decompose()
        for table in list(soup.find_all("table")):
            table_text = table.get_text(" ", strip=True)
            if "Star history" in table_text or re.search(r"\bDate\b.*\bStar\b.*\bDaily change\b", table_text):
                table.decompose()
        for tag in list(soup.find_all(["p", "div", "span", "li"])):
            text = tag.get_text(" ", strip=True)
            if re.match(r"^Past \d+ days Received .*stars", text, re.I):
                tag.decompose()
        for node in list(soup.find_all(string=True)):
            if self._KEYBOARD_HINT_RE.search(str(node)):
                node.extract()
        for tag in list(soup.find_all(["p", "div", "span", "li"])):
            if not tag.get_text(" ", strip=True) and not tag.find(["img", "table", "pre", "figure"]):
                tag.decompose()

    def clean_extracted_content(self, content):
        """Drop obvious page chrome while keeping article structure and media.

        The extractor already picks an article candidate; this pass is a small
        defensive cleanup for sites that wrap an article in UI controls.  It
        never removes a paragraph just because it contains a word like
        "rating"; only exact short labels and explicit chrome containers go.
        """
        if not content:
            return content
        original_content = content
        soup = BeautifulSoup(content, "lxml")
        self._clean_hellogithub_chrome(soup)
        for tag in list(soup.find_all(self._NOISE_TAGS)):
            tag.decompose()
        for tag in list(soup.find_all(True)):
            if tag.attrs is None:
                continue
            classes = " ".join(tag.get("class") or [])
            role = (tag.get("role") or "").lower()
            if role in ("navigation", "banner", "contentinfo", "dialog", "menu"):
                tag.decompose()
                continue
            if classes and self._NOISE_CLASS_RE.search(classes):
                text = tag.get_text(" ", strip=True)
                if len(text) <= 240:
                    tag.decompose()
                    continue
            if tag.name in ("p", "div", "span", "li", "small", "label", "figcaption"):
                text = tag.get_text(" ", strip=True)
                if text and len(text) <= 160 and self._NOISE_LINE_RE.match(text):
                    tag.decompose()
        for tag in list(soup.find_all(["p", "div", "li", "span"])):
            if not tag.get_text(" ", strip=True) and not tag.find(["img", "table", "pre", "figure"]):
                tag.decompose()
        cleaned = str(soup)
        original_quality = self.content_quality(original_content)
        cleaned_quality = self.content_quality(cleaned)
        if original_quality["chars"] >= 300 and cleaned_quality["chars"] < max(80, original_quality["chars"] * 0.20):
            return original_content
        return cleaned

    def process_content(
        self, content, title, url, image, skip_save=False, return_document=False, original_text_doc=None
    ):
        content = self.clean_extracted_content(content)
        original_story_content = (
            self.story and self.story.story_content_z and zlib.decompress(self.story.story_content_z)
        )
        if not original_story_content:
            original_story_content = ""
        story_image_urls = self.story and self.story.image_urls
        if not story_image_urls:
            story_image_urls = []

        content = self.add_hero_image(content, story_image_urls)
        if content:
            content = self.rewrite_content(content, base_url=url)

        candidate_quality = self.content_quality(content)
        existing_quality = self.content_quality(original_story_content)
        if content and is_embedded_shell_text(content):
            if self.story and not skip_save:
                self.story.original_text_meta = {
                    "status": "failed",
                    "reason": "embedded_shell",
                    "candidate": candidate_quality,
                    "existing": existing_quality,
                    "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                }
                try:
                    self.story.save()
                except NotUniqueError:
                    pass
            logging.user(
                self.request,
                "~SN~FRRefused~FY full text: embedded widget shell, not article text",
                warn_color=False,
            )
            return
        allow_hellogithub_cleanup = (
            self.allow_hellogithub_cleanup
            and not (self.feed and self.feed.is_newsletter)
            and self.is_hellogithub()
            and self.has_hellogithub_chrome(original_story_content)
            and self.is_clean_hellogithub_candidate(content)
            and candidate_quality["chars"] >= 300
        )
        full_content_is_longer = False
        if self.feed and self.feed.is_newsletter:
            full_content_is_longer = True
        elif allow_hellogithub_cleanup:
            full_content_is_longer = True
        elif not original_story_content:
            full_content_is_longer = bool(content)
        elif candidate_quality["score"] > existing_quality["score"]:
            full_content_is_longer = True

        if content and full_content_is_longer:
            if self.story and not skip_save:
                self.story.original_text_z = zlib.compress(smart_bytes(content))
                self.story.original_text_meta = {
                    "status": "saved",
                    "reason": "newsletter" if self.feed and self.feed.is_newsletter else (
                        "hellogithub_cleanup" if allow_hellogithub_cleanup else (
                            "empty_rss" if not existing_quality["chars"] else "quality_better"
                        )
                    ),
                    "candidate": candidate_quality,
                    "existing": existing_quality,
                    "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                }
                try:
                    self.story.save()
                except NotUniqueError as e:
                    logging.user(
                        self.request, ("~SN~FYFetched ~FGoriginal text~FY: %s" % (e)), warn_color=False
                    )
            logging.user(
                self.request,
                (
                    "~SN~FYFetched ~FGoriginal text~FY: ~SB%s chars/%s paragraphs~SN vs. was ~SB%s chars/%s paragraphs~SN"
                    % (
                        candidate_quality["chars"],
                        candidate_quality["paragraphs"],
                        existing_quality["chars"],
                        existing_quality["paragraphs"],
                    )
                ),
                warn_color=False,
            )
        else:
            if self.story and not skip_save:
                self.story.original_text_meta = {
                    "status": "rss_kept",
                    "reason": "quality_not_better",
                    "candidate": candidate_quality,
                    "existing": existing_quality,
                    "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                }
                try:
                    self.story.save()
                except NotUniqueError:
                    pass
            logging.user(
                self.request,
                (
                    "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: was ~SB%s chars~SN, candidate ~SB%s chars~SN"
                    % (existing_quality["chars"], candidate_quality["chars"])
                ),
                warn_color=False,
            )
            return

        if return_document:
            return dict(content=content, title=title, url=url, doc=original_text_doc, image=image)

        return content

    def add_hero_image(self, content, image_urls):
        # Need to have images in the original story to add to the text that may not have any images
        if not len(image_urls):
            return content

        content_soup = BeautifulSoup(content, features="lxml")

        content_imgs = content_soup.findAll("img")
        for img in content_imgs:
            if not img.get("src"):
                continue
            img_normalized = _normalize_image_url_for_dedup(img.get("src"))
            if not img_normalized:
                continue
            image_urls = [u for u in image_urls if _normalize_image_url_for_dedup(u) != img_normalized]

        if len(image_urls):
            image_content = f'<img src="{image_urls[0]}">'
            content = f"{image_content}\n {content}"

        return content

    def rewrite_content(self, content, base_url=None):
        # base_url is the address the page was actually served from (after any redirect the
        # proxy followed); the story link is the fallback. apps/rss_feeds/text_importer.py
        soup = BeautifulSoup(content, features="lxml")

        for noscript in soup.findAll("noscript"):
            if len(noscript.contents) > 0:
                noscript.replaceWith(noscript.contents[0])

        # Make relative image URLs absolute by modifying soup elements directly
        # (string replacement would corrupt absolute URLs that contain relative paths as substrings)
        for img in soup.findAll("img"):
            if "src" in img.attrs:
                src = img["src"]
                if not src.startswith(("http://", "https://", "//")):
                    img["src"] = urljoin(base_url or self.story_url, src)

        return str(soup)

    @timelimit(10)
    def fetch_request(self):
        if self._response_fetched:
            return self._response
        self._response_fetched = True

        headers = self.headers
        url = self.story_url

        try:
            validate_public_url(url)
        except UnsafeUrlError as e:
            self._fetch_error = "unsafe_url"
            logging.user(self.request, "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: %s" % e)
            return

        try:
            route_profile = getattr(self.feed, "route_profile", None)
            r = safe_requests_get(url, headers=headers, timeout=15, route_profile=route_profile)
            if getattr(r, "connection", None):
                r.connection.close()
        except (
            UnsafeUrlError,
            AttributeError,
            SocketError,
            requests.ConnectionError,
            requests.models.MissingSchema,
            requests.sessions.InvalidSchema,
            requests.sessions.TooManyRedirects,
            requests.models.InvalidURL,
            requests.models.ChunkedEncodingError,
            requests.models.ContentDecodingError,
            requests.adapters.ReadTimeout,
            LocationValueError,
            LocationParseError,
            ssl.SSLError,
        ) as e:
            self._fetch_error = "network_error"
            logging.user(self.request, "~SN~FRFailed~FY to fetch ~FGoriginal text~FY: %s" % e)
            return
        self._response = r
        return r
