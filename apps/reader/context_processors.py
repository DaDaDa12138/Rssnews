import hashlib
import json
import os
from functools import lru_cache

from django.conf import settings

from apps.reader.url_map import build_url_map
from utils.templatetags.utils_tags import current_domain


@lru_cache(maxsize=1)
def _build_identity():
    """Read the metadata baked into the image at build time.

    The values come from build args and the collected static manifest, never from
    request input. Missing files are a normal local-development state, not a 500.
    """
    info = {
        "app_version": os.environ.get("APP_VERSION", "0.31.0-dev"),
        "runtime_commit": os.environ.get("RUNTIME_COMMIT", "unknown"),
        "static_manifest_sha256": "unknown",
        "static_version": "unknown",
    }
    build_info_path = os.path.join(settings.NEWSBLUR_DIR, "build-info.json")
    try:
        with open(build_info_path, encoding="utf-8") as handle:
            stored = json.load(handle)
        if isinstance(stored, dict):
            for key in ("app_version", "runtime_commit", "static_manifest_sha256"):
                value = stored.get(key)
                if isinstance(value, str) and value:
                    info[key] = value
    except (OSError, ValueError):
        pass

    manifest_path = os.path.join(settings.STATIC_ROOT, "staticfiles.json")
    try:
        with open(manifest_path, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        info["static_manifest_sha256"] = digest
        info["static_version"] = digest[:12]
    except OSError:
        pass
    return info


def build_identity(request):
    return {"build_identity": dict(_build_identity())}


def url_map(request):
    """Hand the generated route table to base.html, which ships it as NEWSBLUR.URLs."""
    urls = dict(build_url_map())
    urls["domain"] = current_domain()
    return {"newsblur_urls": urls}
