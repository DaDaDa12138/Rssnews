"""R13: the dedicated briefs workspace is reachable from normal navigation."""

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.reader.models import AIDigest, ScheduledDigest


class BriefsWorkspaceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("briefs", password="x")
        self.client.force_login(self.user)

    def test_workspace_lists_latest_and_schedules(self):
        AIDigest.objects.create(
            user=self.user, input_kind="feed", status="done", story_count=3,
            overview="A summary", options={"output_language": "zh-Hans"},
        )
        ScheduledDigest.objects.create(
            user=self.user, name="Morning", local_time="09:00", timezone="Asia/Shanghai",
            language="auto",
        )
        response = self.client.get(reverse("briefs-workspace"), HTTP_USER_AGENT="Mozilla/5.0")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A summary")
        self.assertNotContains(response, "Morning")

        response = self.client.get(
            reverse("briefs-workspace") + "?tab=schedules", HTTP_USER_AGENT="Mozilla/5.0"
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Morning")
        self.assertNotContains(response, "A summary")
        self.assertContains(response, 'aria-current="page"')

    def test_workspace_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("briefs-workspace"), HTTP_USER_AGENT="Mozilla/5.0")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response["Location"])
