from __future__ import annotations

import json

import requests

from .base import check, listen_forever


class Telegram:
    """Obeys only the chat named in the config file."""

    def __init__(self, bot_token: str, chat_id: str):
        self.api = f"https://api.telegram.org/bot{bot_token}"
        self.chat_id = chat_id

    def _call(self, method: str, limit, files=None, **data):
        response = requests.post(f"{self.api}/{method}", data=data, files=files, timeout=limit)
        check(response)
        return response.json()["result"]

    def send(self, alert, timeout):
        data = {"chat_id": self.chat_id, "disable_notification": alert.quiet}
        if alert.buttons:
            row = [{"text": label, "callback_data": command} for label, command in alert.buttons]
            data["reply_markup"] = json.dumps({"inline_keyboard": [row]})
        body = f"{alert.title}\n{alert.text}"
        if alert.jpeg:
            self._call("sendPhoto", timeout, files={"photo": ("snapshot.jpg", alert.jpeg)},
                       caption=body, **data)
        else:
            self._call("sendMessage", timeout, text=body, **data)

    def listen(self, on_message, stop):
        offset = 0

        def poll():
            nonlocal offset
            for update in self._call("getUpdates", (10, 40), offset=offset, timeout=25,
                                     allowed_updates='["callback_query"]'):
                offset = update["update_id"] + 1
                query = update.get("callback_query") or {}
                chat = (query.get("message") or {}).get("chat") or {}
                if stop.is_set() or str(chat.get("id")) != self.chat_id:
                    continue
                on_message(query.get("data", ""))
                try:  # Only stops the button's spinner, so a failure does not matter.
                    self._call("answerCallbackQuery", 10, callback_query_id=query["id"],
                               text="Received")
                except Exception:
                    pass

        listen_forever(poll, stop)

    def recent_chats(self) -> dict[str, str]:
        """Private chats that wrote to the bot lately, as {chat id: name}. Used to connect."""
        chats = {}
        for update in self._call("getUpdates", 10):
            chat = (update.get("message") or {}).get("chat") or {}
            if chat.get("type") == "private":
                chats[str(chat["id"])] = chat.get("first_name", "")
        return chats
