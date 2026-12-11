"""Small, non-personal usage ledger for provider calls.

Raw attempts are operational detail and are reaped after 30 days. This ledger is
the durable answer to "did the provider get called, and how many tokens did it
report?" after a test account or digest is removed.
"""

from django.db import IntegrityError, transaction
from django.db.models import F

from apps.reader.models import AIUsageDaily


def record(attempt):
    """Fold one saved ``AIProviderAttempt`` into its UTC day/category/model row."""
    day = attempt.created_at.date()
    category = attempt.category or "manual"
    model = (attempt.model or "")[:120]
    usage = attempt.usage_source or "unknown"
    with transaction.atomic():
        try:
            with transaction.atomic():
                row, created = (
                    AIUsageDaily.objects.select_for_update()
                    .get_or_create(day=day, category=category, model=model)
                )
        except IntegrityError:
            # Two workers can both miss the row and race the unique insert.
            # The winner's row is the one we must lock and update.
            row = AIUsageDaily.objects.select_for_update().get(
                day=day, category=category, model=model
            )
            created = False
        if created:
            row.attempts = 1
            row.ok_attempts = 1 if attempt.status == "ok" else 0
            row.error_attempts = 0 if attempt.status == "ok" else 1
            row.prompt_tokens = attempt.prompt_tokens or 0
            row.completion_tokens = attempt.completion_tokens or 0
            row.total_tokens = attempt.total_tokens or 0
            row.provider_usage_attempts = 1 if usage == "provider" else 0
            row.estimated_usage_attempts = 1 if usage == "estimated" else 0
            row.unknown_usage_attempts = 1 if usage == "unknown" else 0
            row.may_have_billed_attempts = 1 if attempt.may_have_billed else 0
            row.save()
            return row

        updates = {
            "attempts": F("attempts") + 1,
            "ok_attempts": F("ok_attempts") + (1 if attempt.status == "ok" else 0),
            "error_attempts": F("error_attempts") + (0 if attempt.status == "ok" else 1),
            "prompt_tokens": F("prompt_tokens") + (attempt.prompt_tokens or 0),
            "completion_tokens": F("completion_tokens") + (attempt.completion_tokens or 0),
            "total_tokens": F("total_tokens") + (attempt.total_tokens or 0),
            "provider_usage_attempts": F("provider_usage_attempts") + (1 if usage == "provider" else 0),
            "estimated_usage_attempts": F("estimated_usage_attempts") + (1 if usage == "estimated" else 0),
            "unknown_usage_attempts": F("unknown_usage_attempts") + (1 if usage == "unknown" else 0),
            "may_have_billed_attempts": F("may_have_billed_attempts") + (1 if attempt.may_have_billed else 0),
        }
        AIUsageDaily.objects.filter(pk=row.pk).update(**updates)
        row.refresh_from_db()
        return row
