"""The last few subtitles, sent along with each new one so pronouns and gender stay consistent."""

from .diff import same_text

SIZE = 4


class ContextMemory:
    def __init__(self, enabled: bool = True):
        self._enabled = enabled
        self._lines: list[tuple[int, dict]] = []
        self._count = 0

    def number(self) -> int:
        """The next line's place in the conversation, counting on across live runs."""
        self._count += 1
        return self._count

    def add(self, order: int, source: str, target: str) -> None:
        """`order` is when the line was spoken. A slow reply can arrive after a later line's."""
        if not self._enabled:
            return
        # The same subtitle read twice, or first read half-typed, is one line of dialogue.
        kept = [
            (n, line)
            for n, line in self._lines
            if n != order and not (n == order - 1 and _same(line["text"], source))
        ]
        kept.append((order, {"text": source, "arabic": target}))
        self._lines = sorted(kept, key=lambda item: item[0])[-SIZE:]

    def before(self, source: str) -> list[dict]:
        """The lines that came before `source`, oldest first."""
        lines = self.lines()
        if lines and _same(lines[-1]["text"], source):
            lines.pop()
        return lines

    def lines(self) -> list[dict]:
        return [line for _, line in self._lines]

    def enable(self, enabled: bool) -> None:
        self._enabled = enabled
        if not enabled:
            self.clear()

    def clear(self) -> None:
        self._lines.clear()


def _same(old: str, new: str) -> bool:
    return same_text(old, new) or new.startswith(old)
