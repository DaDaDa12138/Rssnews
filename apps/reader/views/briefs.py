"""Dedicated AI briefs workspace.

The reader keeps the full AI digest page for composing a new multi-source
summary. This page is the durable workspace: latest result, history and the
scheduled plans, without opening a modal or losing the reading pane.
"""

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie

from apps.reader.models import AIDigest, ReaderNotification, ScheduledDigest


@login_required
@ensure_csrf_cookie
def briefs_workspace(request):
    digests = list(
        AIDigest.objects.filter(user=request.user)
        .exclude(status="cancelled")
        .exclude(input_kind="research")
        .order_by("-created_at")[:100]
    )
    schedules = list(
        ScheduledDigest.objects.filter(user=request.user)
        .prefetch_related("runs")
        .order_by("-active", "name")[:24]
    )
    for schedule in schedules:
        schedule.recent_runs = list(schedule.runs.all()[:4])
    notifications = list(
        ReaderNotification.objects.filter(user=request.user).order_by("-created_at")[:8]
    )
    latest = next((digest for digest in digests if digest.status == "done"), None)
    tabs = ["latest", "history", "schedules"]
    if notifications:
        tabs.append("alerts")
    active_tab = request.GET.get("tab") or "latest"
    if active_tab not in tabs:
        active_tab = "latest"
    return render(
        request,
        "reader/briefs.xhtml",
        {
            "latest": latest,
            "digests": digests,
            "schedules": schedules,
            "notifications": notifications,
            "active_tab": active_tab,
        },
    )
