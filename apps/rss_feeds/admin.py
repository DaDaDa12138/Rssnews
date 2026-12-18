from django.contrib import admin

from apps.rss_feeds.models import Feed, NetworkRouteProfile


class FeedAdmin(admin.ModelAdmin):
    raw_id_fields = ["branch_from_feed", "similar_feeds", "route_profile"]
    list_display = ["feed_title", "feed_address", "route_profile", "fetch_interval", "last_update"]
    list_filter = ["route_profile"]
    search_fields = ["feed_title", "feed_address"]


class NetworkRouteProfileAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "kind",
        "proxy_host",
        "proxy_port",
        "enabled",
        "secret_configured_display",
        "availability_display",
        "last_test_ok",
        "last_test_at",
    ]
    list_filter = ["enabled", "kind"]
    search_fields = ["name", "proxy_host"]
    readonly_fields = [
        "secret_configured_display",
        "availability_display",
        "last_test_at",
        "last_test_ok",
        "last_test_ms",
        "last_test_error",
        "created_at",
        "updated_at",
    ]
    exclude = []
    fields = [
        "name",
        "kind",
        "proxy_host",
        "proxy_port",
        "username",
        "secret_env",
        "secret_configured_display",
        "enabled",
        "availability_display",
        "last_test_at",
        "last_test_ok",
        "last_test_ms",
        "last_test_error",
        "created_at",
        "updated_at",
    ]

    @admin.display(description="Secret configured", boolean=True)
    def secret_configured_display(self, obj):
        # Displays whether the referenced environment variable is present; the
        # secret value itself is never read into the admin or stored in the DB.
        return obj.secret_configured

    @admin.display(description="Availability")
    def availability_display(self, obj):
        available, reason = obj.availability()
        return "available" if available else "unavailable (%s)" % reason


admin.site.register(Feed, FeedAdmin)
admin.site.register(NetworkRouteProfile, NetworkRouteProfileAdmin)
