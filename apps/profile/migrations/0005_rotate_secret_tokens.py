"""Rotate legacy secret tokens and disable empty passwords.

Tokens used to be ``sha256("<username> <SECRET_KEY>")[:12]``: anyone who knew the
username and the signing key could derive them offline and impersonate the user
through ``?secret_token=``, the starred RSS feeds, or the autologin links. This
migration replaces every stored token with 32 bytes from ``secrets`` and turns
empty passwords into unusable ones (``set_password("")`` stores a valid hash of
the empty string, so it authenticates).

Existing starred-RSS and share-extension URLs stop working after this migration;
the token is re-readable from the UI. No user data is deleted.
"""

import secrets

# Rotating a token cannot be undone: the old value is gone, so the reverse is a
# noop. The deploy gate requires this acknowledgement for that reason.
ALLOW_IRREVERSIBLE = True

from django.contrib.auth.hashers import check_password, identify_hasher, make_password
from django.db import migrations, models


def rotate_tokens(apps, schema_editor):
    Profile = apps.get_model("profile", "Profile")
    for profile in Profile.objects.all().only("pk", "secret_token"):
        profile.secret_token = secrets.token_urlsafe(32)
        profile.save(update_fields=["secret_token"])


def disable_empty_passwords(apps, schema_editor):
    User = apps.get_model("auth", "User")
    for user in User.objects.all():
        if not user.password:
            user.password = make_password(None)
            user.save(update_fields=["password"])
            continue
        try:
            identify_hasher(user.password)
        except ValueError:
            continue
        if check_password("", user.password):
            user.password = make_password(None)
            user.save(update_fields=["password"])


class Migration(migrations.Migration):
    # Rotating tokens cannot be reversed; the deploy gate reads this attribute.
    ALLOW_IRREVERSIBLE = True

    dependencies = [
        ("profile", "0004_delete_mpremiumtrial_and_more"),
    ]

    operations = [
        migrations.AlterField(
            model_name="profile",
            name="secret_token",
            field=models.CharField(blank=True, max_length=64, null=True),
        ),
        migrations.RunPython(rotate_tokens, migrations.RunPython.noop),
        migrations.RunPython(disable_empty_passwords, migrations.RunPython.noop),
    ]
