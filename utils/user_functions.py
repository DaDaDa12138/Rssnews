"""User authentication helpers: AJAX login decorators, OAuth, and user-agent extraction.

Provides ajax_login_required and admin_only decorators for views,
OAuth token verification, and request user-agent/platform detection.
"""

import secrets

from django.conf import settings
from django.contrib.auth.models import User
from django.http import HttpResponseForbidden



def ajax_login_required(function=None):
    def _dec(view_func):
        def _view(request, *args, **kwargs):
            if request.user.is_anonymous:
                return HttpResponseForbidden()
            else:
                return view_func(request, *args, **kwargs)

        _view.__name__ = view_func.__name__
        _view.__dict__ = view_func.__dict__
        _view.__doc__ = view_func.__doc__

        return _view

    if function is None:
        return _dec
    else:
        return _dec(function)


def admin_only(function=None):
    def _dec(view_func):
        def _view(request, *args, **kwargs):
            if not request.user.is_staff:
                return HttpResponseForbidden()
            else:
                return view_func(request, *args, **kwargs)

        _view.__name__ = view_func.__name__
        _view.__dict__ = view_func.__dict__
        _view.__doc__ = view_func.__doc__

        return _view

    if function is None:
        return _dec
    else:
        return _dec(function)


def get_user(request):
    if not hasattr(request, "user"):
        user = request
    else:
        user = request.user

    if user.is_anonymous and hasattr(request, "POST"):
        # Check secret_token parameter
        secret_token = request.POST.get("secret_token", None) or request.GET.get("secret_token", None)
        if secret_token:
            try:
                user = User.objects.get(profile__secret_token=secret_token)
                request.user = user
            except User.DoesNotExist:
                pass

    if user.is_anonymous:
        try:
            user = User.objects.get(username=settings.HOMEPAGE_USERNAME)
        except User.DoesNotExist:
            user = User.objects.create(username=settings.HOMEPAGE_USERNAME)
            # The homepage user exists so anonymous visitors can browse the public
            # dashboard. It must never be a valid credential: an empty password is a
            # hash of "" and would authenticate successfully. utils/user_functions.py
            user.set_unusable_password()
            user.save()
    return user


def generate_secret_token(phrase, size=12):
    """Generate an unguessable token for starred RSS feeds and autologin links.

    The phrase argument is kept for call-site compatibility; tokens must not be
    derivable from the username and SECRET_KEY, which made every token forgeable
    offline. utils/user_functions.py
    """
    return secrets.token_urlsafe(max(size, 32))[:max(size, 32)]


def extract_user_agent(request):
    user_agent = request.environ.get("HTTP_USER_AGENT", "").lower()
    platform = "------"
    if "mac app" in user_agent:
        platform = "Mac"
    elif "ipad app" in user_agent:
        platform = "iPad"
    elif "iphone app" in user_agent:
        platform = "iPhone"
    elif "blar" in user_agent:
        platform = "Blar"
    elif "Android app" in user_agent:
        platform = "Androd"
    elif "android" in user_agent:
        platform = "androd"
    elif "pluggio" in user_agent:
        platform = "Plugio"
    elif "msie" in user_agent:
        platform = "IE"
        if "msie 9" in user_agent:
            platform += "9"
        elif "msie 10" in user_agent:
            platform += "10"
        elif "msie 8" in user_agent:
            platform += "8"
    elif "trident/7" in user_agent:
        platform = "IE11"
    elif "chrome" in user_agent:
        platform = "Chrome"
    elif "safari" in user_agent:
        platform = "Safari"
    elif "meego" in user_agent:
        platform = "MeeGo"
    elif "firefox" in user_agent:
        platform = "FF"
    elif "opera" in user_agent:
        platform = "Opera"
    elif "wp7" in user_agent:
        platform = "WP7"
    elif "wp8" in user_agent:
        platform = "WP8"
    elif "tafiti" in user_agent:
        platform = "Tafiti"
    elif "readkit" in user_agent:
        platform = "ReadKt"
    elif "reeder" in user_agent:
        platform = "Reeder"
    elif "metroblur" in user_agent:
        platform = "Metrob"
    elif "feedme" in user_agent:
        platform = "FeedMe"
    elif "theoldreader" in user_agent:
        platform = "OldRdr"
    elif "fever" in user_agent:
        platform = "Fever"
    elif "superfeedr" in user_agent:
        platform = "Suprfd"
    elif "feed reader-window" in user_agent:
        platform = "FeedRe"
    elif "feed reader-background" in user_agent:
        platform = "FeReBg"
    elif "netnewswire" in user_agent:
        platform = "NNWire"

    return platform
