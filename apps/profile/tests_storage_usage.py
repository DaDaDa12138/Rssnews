from django.contrib.auth.models import User
from django.test import Client, TestCase


class StorageUsagePermissionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("storage-reader", password="x")
        self.staff = User.objects.create_user("storage-staff", password="x", is_staff=True)
        self.client = Client()

    def test_ordinary_reader_does_not_see_host_capacity(self):
        self.client.force_login(self.user)
        response = self.client.get("/profile/storage_usage")
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(b"host_total", response.content)

    def test_staff_can_read_operator_diagnostics(self):
        self.client.force_login(self.staff)
        response = self.client.get("/profile/storage_usage")
        self.assertEqual(response.status_code, 200)
        self.assertIn("host_total", response.json())
