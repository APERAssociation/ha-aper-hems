"""The notifications the APER sends to the members (page "Versions" of the administration): which ones to show, without Home
Assistant (tested). The site gives the last one of all and those for this member after the last one known here; a plugin that knows
none yet shows nothing and only notes the last one: a new installation never gets the old ones."""

from __future__ import annotations


def news_url(known: int | None, base: str) -> str:
    return base if known is None else f"{base}?after={int(known)}"


def to_show(known: int | None, answer: object) -> tuple[list[dict], int | None]:
    """The notifications to show (title, message), oldest first, and the last id to keep; a strange answer changes nothing."""
    if not isinstance(answer, dict) or not isinstance(answer.get("latestId"), int):
        return [], known
    latest = answer["latestId"]
    if known is None:
        return [], latest
    shown = []
    for item in answer.get("items") or []:
        if not isinstance(item, dict) or not isinstance(item.get("id"), int) or item["id"] <= known:
            continue
        message = item.get("message")
        if not isinstance(message, str) or not message.strip():
            continue
        title = item.get("title") if isinstance(item.get("title"), str) and item["title"].strip() else "APER HEMS"
        shown.append({"id": item["id"], "title": title.strip()[:80], "message": message.strip()[:600]})
    shown.sort(key=lambda item: item["id"])
    return shown, max([latest, known, *(item["id"] for item in shown)])
