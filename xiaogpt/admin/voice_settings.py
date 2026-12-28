"""Validated public speaker options shared by settings and portable backups."""

from xiaogpt.config import Config, validate_voice

FIELDS = (
    "followup_seconds",
    "notice_delay_ms",
    "wake_diagnostics",
    "quiet_hours",
    "brief_voice",
    "health_notifications",
)


def voice_public(raw):
    return {name: raw.get(name, getattr(Config, name)) for name in FIELDS}


def voice_update(raw, data):
    from .settings import Invalid

    options = voice_public(raw)
    changes = {name: data[name] for name in FIELDS if name in data}
    try:
        validate_voice(**(options | changes))
    except ValueError as exc:
        raise Invalid(str(exc)) from exc
    raw.update(changes)
