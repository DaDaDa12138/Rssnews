"""R23 personal archive export endpoints (owner-scoped, no AI calls)."""

import json as stdlib_json
from urllib.parse import quote

from django.views.decorators.http import require_POST

from ._base import *  # noqa: F401,F403
from apps.reader import archive_export as archive


def _int_or_none(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _attachment_header(filename):
    ascii_name = re.sub(r"[^A-Za-z0-9._-]", "_", filename) or "export"
    return "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (ascii_name, quote(filename))


@ajax_login_required
@json.json_view
def archive_preview(request):
    user = get_user(request)
    kind = (request.GET.get("kind") or "articles").strip()
    include_private = archive.bool_arg(request.GET.get("include_private"))
    include_excerpt = archive.bool_arg(request.GET.get("include_excerpt"))
    hashes = archive.parse_hashes(request.GET.get("hashes"))
    range_type = (request.GET.get("range") or "").strip()
    q = (request.GET.get("q") or "").strip()
    tag = (request.GET.get("tag") or "").strip()
    scope = (request.GET.get("scope") or "saved").strip()
    source = _int_or_none(request.GET.get("source"))
    digest_id = _int_or_none(request.GET.get("digest_id"))
    if kind == "digest":
        if not digest_id:
            return {"code": -1, "message": gettext("Choose a research answer or brief.")}
    elif not hashes and not range_type:
        return {"code": -1, "message": gettext("Choose stories or an export range.")}
    try:
        info = archive.preview(
            user,
            kind=kind,
            digest_id=digest_id,
            hashes=hashes,
            range_type=range_type,
            q=q,
            tag=tag,
            scope=scope,
            source=source,
            include_private=include_private,
            include_excerpt=include_excerpt,
        )
    except archive.ArchiveError as exc:
        return {"code": -1, "message": str(exc)}
    payload = info.pop("snapshot_payload", {})
    token = archive.store_snapshot(user, payload)
    info["snapshot"] = token
    info["expires_in"] = archive.SNAPSHOT_TTL
    info["code"] = 1
    return info


@ajax_login_required
@require_POST
def archive_export(request):
    user = get_user(request)
    try:
        if request.content_type == "application/json":
            payload = stdlib_json.loads(request.body.decode("utf-8") or "{}")
        else:
            payload = request.POST.dict()
    except (UnicodeDecodeError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    token = str(payload.get("snapshot") or "").strip()
    snapshot = archive.load_snapshot(user, token)
    if not snapshot:
        return HttpResponse(
            stdlib_json.dumps({
                "code": -1,
                "message": gettext("This export preview expired or belongs to another account. Preview it again."),
            }),
            content_type="application/json; charset=utf-8",
            status=410,
        )
    try:
        filename, content_type, data = archive.build_export(user, snapshot)
    except archive.ArchiveError as exc:
        return HttpResponse(
            stdlib_json.dumps({"code": -1, "message": str(exc)}),
            content_type="application/json; charset=utf-8",
            status=409,
        )
    response = HttpResponse(data, content_type=content_type)
    response["Content-Disposition"] = _attachment_header(filename)
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["Pragma"] = "no-cache"
    response["X-Content-Type-Options"] = "nosniff"
    return response
