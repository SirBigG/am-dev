import os

from settings.settings import *  # noqa: F403

STATIC_URL = "/static/releases/" + os.environ["REHEARSAL_RELEASE"] + "/"
ROOT_URLCONF = "rehearsal_urls"
