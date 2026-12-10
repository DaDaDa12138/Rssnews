"""R02-C4: drill the irreversible profile.0005_rotate_secret_tokens migration.

The migration is the one irreversible step in R01. It must:

* turn an account whose password hash is the empty string into an unusable
  password (never a blank password that still authenticates);
* leave a normal password working;
* rotate every gReader secret token, which also changes private RSS URLs and
  invalidates old share-extension tokens.

The test migrates the real schema backwards and forwards, so it is a
TransactionTestCase and only runs in the isolated test database.
"""

from django.contrib.auth.hashers import check_password, is_password_usable, make_password
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class RotateSecretTokensMigrationTests(TransactionTestCase):
    old = [("profile", "0004_delete_mpremiumtrial_and_more")]
    new = [("profile", "0005_rotate_secret_tokens")]

    def _migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        self._migrate(self.new)
        super().tearDown()

    def test_blank_password_becomes_unusable_and_tokens_rotate(self):
        apps = self._migrate(self.old)
        User = apps.get_model("auth", "User")
        Profile = apps.get_model("profile", "Profile")

        legacy = User.objects.create(
            username="legacy-blank", password=make_password(""), is_active=True
        )
        normal = User.objects.create(
            username="normal-user", password=make_password("real-password"), is_active=True
        )
        Profile.objects.create(user=legacy, secret_token="short-token")
        Profile.objects.create(user=normal, secret_token="anothershort")

        apps = self._migrate(self.new)
        User = apps.get_model("auth", "User")
        Profile = apps.get_model("profile", "Profile")

        legacy = User.objects.get(pk=legacy.pk)
        normal = User.objects.get(pk=normal.pk)
        self.assertFalse(is_password_usable(legacy.password))
        self.assertFalse(check_password("", legacy.password))
        self.assertTrue(is_password_usable(normal.password))
        self.assertTrue(check_password("real-password", normal.password))

        for user in (legacy, normal):
            token = Profile.objects.get(user=user).secret_token
            self.assertGreaterEqual(len(token), 32)
            self.assertNotIn(token, ("short-token", "anothershort"))
