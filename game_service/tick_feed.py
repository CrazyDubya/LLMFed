"""Who sees which line of a day's live feed.

Most of what happens in a world is public: shows, signings, injuries, news.
A few lines are about one promotion's own plans, like its queued actions or
its creative plan, and go only to the people who run it (and admins), so a
rival in a shared world doesn't read them.
"""

from __future__ import annotations

from typing import Iterable, List, Optional


def entry(text: str, to: Optional[Iterable[str]] = None) -> dict:
    """A feed line, for everyone (``to`` None) or only for these user ids."""
    return {"text": text, "to": sorted(set(to)) if to is not None else None}


def events_for(day: dict, user_id: Optional[str], is_admin: bool = False) -> List[str]:
    """The lines of one day's feed this user may see, in the order they happened."""
    feed = day.get("feed")
    if feed is None:
        return list(day.get("events", []))
    return [
        line["text"] for line in feed
        if line["to"] is None or is_admin or (user_id is not None and user_id in line["to"])
    ]


class PublicLines(list):
    """A day's public lines that also land, in order, in the full feed."""

    def __init__(self, feed: list):
        super().__init__()
        self._feed = feed

    def append(self, text: str) -> None:
        super().append(text)
        self._feed.append(entry(text))

    def extend(self, texts: Iterable[str]) -> None:
        for text in texts:
            self.append(text)

    def __iadd__(self, texts: Iterable[str]):
        self.extend(texts)
        return self
