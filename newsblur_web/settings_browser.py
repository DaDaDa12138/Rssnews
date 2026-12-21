"""Settings for local/CI browser checks.

`settings_test` deliberately disables DEBUG, which also disables Django's
staticfiles development server. Browser checks need the real built JS/CSS,
so enable DEBUG and let runserver serve STATIC_ROOT.
"""
from newsblur_web.settings_test import *  # noqa: F401,F403

DEBUG = True
DEV_AUTOLOGIN_ENABLED = False
