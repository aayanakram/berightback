"""Phone alerts. To add a service, implement Service and list it in make_service()."""
from __future__ import annotations

from ..config import Config, ConfigError
from .base import Alert, Notifier, PhoneLink, Service, describe
from .ntfy import Ntfy
from .telegram import Telegram


def make_service(cfg: Config) -> Service | None:
    alerts = cfg.alerts
    if alerts.service == "ntfy":
        if not alerts.ntfy.topic:
            raise ConfigError("no phone is connected yet; connect it in Settings")
        return Ntfy(alerts.ntfy.server, alerts.ntfy.topic, alerts.ntfy.access_token)
    if alerts.service == "telegram":
        if not alerts.telegram.bot_token or not str(alerts.telegram.chat_id):
            raise ConfigError("alerts.telegram needs bot_token and chat_id ; connect it in Settings")
        return Telegram(alerts.telegram.bot_token, str(alerts.telegram.chat_id))
    return None


__all__ = ["Alert", "Notifier", "PhoneLink", "Service", "describe", "make_service"]
