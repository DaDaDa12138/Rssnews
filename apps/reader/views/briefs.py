"""Dedicated AI briefs workspace.

The reader keeps the full AI digest page for composing a new multi-source
summary. This page is the durable workspace: latest result, history and the
scheduled plans, without opening a modal or losing the reading pane.
"""

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from apps.reader.models import AIDigest, ReaderNotification, ScheduledDigest


@login_required
def briefs_workspace(request):
    digests = list(
        AIDigest.objects.filter(user=request.user)
        .exclude(status="cancelled")
        .order_by("-created_at")[:24]
    )
    schedules = list(
        ScheduledDigest.objects.filter(user=request.user).order_by("active", "name")[:24]
    )
    notifications = list(
        ReaderNotification.objects.filter(user=request.user).order_by("-created_at")[:8]
    )
    latest = next((digest for digest in digests if digest.status == "done"), None)
    return render(
        request,
        "reader/briefs.xhtml",
        {
            "latest": latest,
            "digests": digests,
            "schedules": schedules,
            "notifications": notifications,
        },
    )
