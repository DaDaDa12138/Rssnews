"""Landing pages, authentication and redirects.

Split from apps/reader/views.py; see apps/reader/views/__init__.py.
"""

from ._base import *  # noqa: F401,F403

import ipaddress

from django.db.models import Sum
from django.utils.http import url_has_allowed_host_and_scheme

from apps.reader.models import AIDigest, SavedSearch
from .saved_searches import serialize_search


def _safe_redirect_target(request, value):
    """Only follow a ?next= that stays on this host.

    apps/reader/views/pages.py
    """
    if value and url_has_allowed_host_and_scheme(
        value,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return value
    return None



@never_cache
@ensure_csrf_cookie
@render_to("reader/dashboard.xhtml")
def index(request, **kwargs):
    if request.user.is_anonymous:
        return welcome(request, **kwargs)
    else:
        return dashboard(request, **kwargs)



def dashboard(request, **kwargs):
    """The signed-in shell: the feed list plus the dashboard modules in the splash.

    The personal edition has no social graph, no billing and no recommendation
    queue, so the dashboard only needs the user's rivers, their custom styling
    and their preferences.
    """
    user = request.user
    custom_styling = MCustomStyling.get_user(user.pk)
    dashboard_rivers = MDashboardRiver.get_user_rivers(user.pk)
    dashboard_rivers_left = [r for r in dashboard_rivers if r.river_side == "left"]
    dashboard_rivers_right = [r for r in dashboard_rivers if r.river_side == "right"]
    preferences = json.decode(user.profile.preferences)

    subscriptions = UserSubscription.objects.filter(user=user, active=True)
    totals = subscriptions.aggregate(
        positive=Sum("unread_count_positive"),
        neutral=Sum("unread_count_neutral"),
        negative=Sum("unread_count_negative"),
    )
    unread_count = sum(value or 0 for value in totals.values())
    subscription_count = subscriptions.count()

    topic_rows = list(
        SavedSearch.objects.filter(user=user, kind=SavedSearch.KIND_TOPIC, active=True)
        .order_by("name")[:4]
    )
    topic_total = SavedSearch.objects.filter(
        user=user, kind=SavedSearch.KIND_TOPIC, active=True
    ).count()
    topics = [serialize_search(topic, user=user, with_new=True) for topic in topic_rows]
    recent_briefs = list(
        AIDigest.objects.filter(user=user)
        .exclude(input_kind="research")
        .order_by("-created_at")[:3]
        .values("id", "created_at", "overview", "status")
    )
    research_count = AIDigest.objects.filter(user=user, input_kind="research").count()

    logging.user(request, "~FBLoading dashboard")

    return {
        "user_profile": user.profile,
        "preferences": preferences,
        "custom_styling": custom_styling,
        "dashboard_rivers": dashboard_rivers,
        "dashboard_rivers_left": dashboard_rivers_left,
        "dashboard_rivers_right": dashboard_rivers_right,
        "account_images": list(range(1, 4)),
        "debug": settings.DEBUG,
        "debug_assets": settings.DEBUG_ASSETS,
        "home": {
            "unread_count": unread_count,
            "subscription_count": subscription_count,
            "topics": topics,
            "topic_total": topic_total,
            "recent_briefs": recent_briefs,
            "research_count": research_count,
        },
    }, "reader/dashboard.xhtml"



@ensure_csrf_cookie
@render_to("reader/dashboard.xhtml")
def welcome_req(request, **kwargs):
    return welcome(request, **kwargs)



def welcome(request, **kwargs):
    user = get_user(request)
    if request.method == "POST":
        # views.py tells the two welcome forms apart by their fields, since the button label is translated.
        if "login-username" in request.POST:
            login_form = LoginForm(request.POST, prefix="login")
            signup_form = SignupForm(prefix="signup")
        else:
            signup_form = SignupForm(request.POST, prefix="signup")
            return {"form": signup_form}, "accounts/signup.html"
    else:
        login_form = LoginForm(prefix="login")
        signup_form = SignupForm(prefix="signup")

    logging.user(request, "~FBLoading welcome")

    return {
        "user_profile": hasattr(user, "profile") and user.profile,
        "login_form": login_form,
        "signup_form": signup_form,
        "post_request": request.method == "POST",
    }, "reader/welcome.xhtml"



@never_cache
def login(request):
    code = -1
    message = ""
    if request.method == "POST":
        form = LoginForm(request.POST, prefix="login")
        if form.is_valid():
            login_user(request, form.get_user(), backend="django.contrib.auth.backends.ModelBackend")
            if request.POST.get("api"):
                logging.user(form.get_user(), "~FG~BB~SKiPhone Login~FW")
                code = 1
            else:
                logging.user(form.get_user(), "~FG~BBLogin~FW")
                next_url = _safe_redirect_target(request, request.POST.get("next", ""))
                if next_url:
                    return HttpResponseRedirect(next_url)
                return HttpResponseRedirect(reverse("index"))
        else:
            message = list(form.errors.items())[0][1][0]

    if request.POST.get("api"):
        return HttpResponse(json.encode(dict(code=code, message=message)), content_type="application/json")
    else:
        return index(request)



@never_cache
@ensure_csrf_cookie
@render_to("accounts/signup.html")
def signup(request):
    if request.method == "POST":
        if settings.ENFORCE_SIGNUP_CAPTCHA:
            signup_form = SignupForm(request.POST, prefix="signup")
            return {"form": signup_form}

        form = SignupForm(prefix="signup", data=request.POST)
        if form.is_valid():
            new_user = form.save(request=request)
            login_user(request, new_user, backend="django.contrib.auth.backends.ModelBackend")
            logging.user(new_user, "~FG~SB~BBNEW SIGNUP: ~FW%s" % new_user.email)

            if not new_user.is_active:
                url = "https://%s%s" % (Site.objects.get_current().domain, reverse("stripe-form"))
                return HttpResponseRedirect(url)
            else:
                return HttpResponseRedirect(reverse("index"))

    # GET: show signup form, with referrer/gift context if present
    referrer_username = request.GET.get("ref") or request.COOKIES.get("nb_referrer")
    gift_code = request.GET.get("gift") or request.COOKIES.get("nb_gift_code")
    form = SignupForm(prefix="signup")

    return {
        "form": form,
        "referrer": referrer_username,
        "gift_code": gift_code,
    }



@never_cache
def logout(request):
    logging.user(request, "~FG~BBLogout~FW")
    logout_user(request)

    if request.GET.get("api"):
        return HttpResponse(json.encode(dict(code=1)), content_type="application/json")
    else:
        return HttpResponseRedirect(reverse("index"))



def autologin(request, username, secret):
    next = request.GET.get("next", "")

    if not username or not secret:
        return HttpResponseForbidden()

    profile = Profile.objects.filter(user__username=username, secret_token=secret)
    if not profile:
        return HttpResponseForbidden()

    user = profile[0].user
    user.backend = settings.AUTHENTICATION_BACKENDS[0]
    login_user(request, user, backend="django.contrib.auth.backends.ModelBackend")
    logging.user(user, "~FG~BB~SKAuto-Login. Next stop: %s~FW" % (next if next else "Homepage",))

    next = _safe_redirect_target(request, next)
    if next:
        return HttpResponseRedirect(next)
    else:
        return HttpResponseRedirect(reverse("index"))



def dev_autologin(request, username=None):
    """Development-only autologin. Never trust the Host header for this.

    The Host header is attacker-controlled, so a request with ``Host: 10.0.0.1``
    used to pass the "private network" test and log in as any user, including a
    superuser. The socket peer address cannot be spoofed this way.
    apps/reader/views/pages.py
    """
    if not settings.DEBUG or not getattr(settings, "DEV_AUTOLOGIN_ENABLED", False):
        return HttpResponseForbidden("Dev autologin is disabled")

    remote_addr = (request.META.get("REMOTE_ADDR") or "").split("%")[0]
    try:
        is_local_peer = ipaddress.ip_address(remote_addr).is_loopback
    except ValueError:
        is_local_peer = False
    if not is_local_peer:
        return HttpResponseForbidden("Dev autologin only available from localhost")

    next_url = _safe_redirect_target(request, request.GET.get("next", ""))

    if not username:
        username = getattr(settings, "DEV_AUTOLOGIN_USERNAME", None)
        if not username:
            return HttpResponseForbidden("No username provided and DEV_AUTOLOGIN_USERNAME not set")

    try:
        user = User.objects.get(username__iexact=username)
    except User.DoesNotExist:
        return HttpResponseForbidden(f"User '{username}' not found")

    user.backend = settings.AUTHENTICATION_BACKENDS[0]
    login_user(request, user, backend="django.contrib.auth.backends.ModelBackend")
    logging.user(user, "~FG~BB~SK[DEV] Auto-Login. Next: %s~FW" % (next_url or "Homepage"))

    if next_url:
        return HttpResponseRedirect(next_url)
    return HttpResponseRedirect(reverse("index"))



def iframe_buster(request):
    logging.user(request, "~FB~SBiFrame bust!")
    return HttpResponse(status=204)
