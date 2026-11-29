"""The shared settings machinery: a Setting (its key, default and range), and get and
save for it. Stored in app_settings, read by the pipeline and set on the Settings
page. A stored value that's missing or out of range falls back to the default, and
save() refuses a value out of range. Each feature's settings live in its own module
(alert_settings, ask_settings, classifier_settings) and use these.
"""
import logging
from dataclasses import dataclass

from database_functions import get_setting, set_setting

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Setting:
    key: str
    default: object
    low: float | None = None
    high: float | None = None
    choices: tuple | None = None


def _valid(setting: Setting, value) -> bool:
    if isinstance(setting.default, bool):
        return isinstance(value, bool)
    if setting.choices is not None:
        return value in setting.choices
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return setting.low is None or setting.low <= value <= setting.high


def get(setting: Setting):
    """The saved value, or the default when it's unset. The default is also used when the database can't be
    read, or the stored value is out of range -- but both are logged, so a setting that quietly reverted to its
    default is visible rather than looking like the saved value."""
    try:
        value = get_setting(setting.key, setting.default)
    except Exception as e:
        log.error(f"Couldn't read the setting {setting.key}, using its default {setting.default!r}: "
                  f"{type(e).__name__}: {e}")
        return setting.default
    if isinstance(setting.default, int) and not isinstance(setting.default, bool) and isinstance(value, float):
        value = int(value)
    if _valid(setting, value):
        return value
    log.warning(f"The stored value {value!r} for {setting.key} is out of range; using its default {setting.default!r}")
    return setting.default


def save(setting: Setting, value) -> None:
    """Save a value. Raises ValueError for one outside the setting's range."""
    if isinstance(setting.default, int) and not isinstance(setting.default, bool) and isinstance(value, float):
        value = int(value)
    if not _valid(setting, value):
        raise ValueError(f"{setting.key} must be {setting.choices or f'between {setting.low} and {setting.high}'}")
    set_setting(setting.key, value)
