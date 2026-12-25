import gettext

from .paths import MY_REPO_DIR

locales_dir = MY_REPO_DIR.joinpath("locales")
translation = gettext.translation(
    "router_target", localedir=locales_dir, fallback=True
)
_ = translation.gettext
n_ = translation.ngettext
