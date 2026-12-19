import os

from settings.live import *  # noqa: F403
from settings.live import STATIC_URL as LIVE_STATIC_URL
from settings.live import STORAGES as LIVE_STORAGES

prefix = os.environ["AGRO_STATIC_PREFIX"]
STORAGES = {
    **LIVE_STORAGES,
    "staticfiles": {
        **LIVE_STORAGES["staticfiles"],
        "OPTIONS": {
            **LIVE_STORAGES["staticfiles"]["OPTIONS"],
            "location": prefix,
            "file_overwrite": True,
        },
    },
}
STATIC_URL = LIVE_STATIC_URL.removesuffix("static/") + prefix + "/"
