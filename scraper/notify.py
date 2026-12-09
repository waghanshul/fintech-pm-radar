"""Optional Telegram alerts for newly found roles. Does nothing unless both secrets are set."""

from __future__ import annotations

import json
import os
import urllib.request

MAX_LISTED = 15


def _send(token: str, chat_id: str, text: str) -> None:
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                         "disable_web_page_preview": True}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    urllib.request.urlopen(req, timeout=20).read()


def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def notify_new_jobs(new_jobs: list[dict], first_run: bool = False) -> None:
    token, chat_id = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id or not new_jobs:
        return
    try:
        if first_run:
            _send(token, chat_id, f"Fintech PM Radar is live: {len(new_jobs)} roles listed. "
                                  "From now on you'll get only new ones here.")
            return
        lines = [f"<b>{len(new_jobs)} new early-PM fintech role{'s' if len(new_jobs) != 1 else ''}</b>"]
        for j in new_jobs[:MAX_LISTED]:
            exp = f" · {_esc(j['experience'])}" if j.get("experience") else ""
            lines.append(f"• <a href=\"{_esc(j['url'])}\">{_esc(j['title'])}</a> — {_esc(j['company'])} "
                         f"({_esc(j['location_type'])}{exp})")
        if len(new_jobs) > MAX_LISTED:
            lines.append(f"…and {len(new_jobs) - MAX_LISTED} more on the site.")
        _send(token, chat_id, "\n".join(lines))
    except Exception as e:  # alerts must never fail the run
        print(f"Telegram alert failed: {e}")
