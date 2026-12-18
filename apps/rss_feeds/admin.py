from django.contrib import admin

from apps.rss_feeds.models import Feed, NetworkRouteProfile


class FeedAdmin(admin.ModelAdmin):
    raw_id_fields = ["branch_from_feed", "similar_feeds", "route_profile"]


class NetworkRouteProfileAdmin(admin.ModelAdmin):
    list_display = ["name", "kind", "proxy_host", "proxy_port", "enabled", "last_test_ok", "last_test_at"]
    list_filter = ["enabled", "kind"]
    exclude = []


admin.site.register(Feed, FeedAdmin)
admin.site.register(NetworkRouteProfile, NetworkRouteProfileAdmin)
