"""Chatsift step 4: hide names, phone numbers and emails before text goes to an AI service."""
import re

from chat_parser import Message

# 10-digit numbers (optionally with +91 / spaces / dashes), not part of a longer word or a date.
PHONE_RE = re.compile(r"(?<![\w/])(?:\+?\d{1,3}[\s-]?)?(?:\d[\s-]?){9}\d(?![\w/])")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


class Anonymizer:
    """Replaces each sender with 'Person N', and can put the real names back."""

    def __init__(self, messages: list[Message]):
        self._alias: dict[str, str] = {}   # real name (lowercase) -> "Person N"
        self._real: dict[str, str] = {}    # "Person N" -> real name

        senders: list[str] = []
        for m in messages:
            if m.sender and m.sender not in senders:
                senders.append(m.sender)

        for i, name in enumerate(senders, start=1):
            alias = f"Person {i}"
            self._alias[name.lower()] = alias
            self._real[alias] = name

        # Also catch first names ("Rahul" for "Rahul Sharma"), but only when they point to one sender.
        owners: dict[str, set[str]] = {}
        for name in senders:
            first = name.split()[0]
            if first.isalpha() and len(first) >= 3:
                owners.setdefault(first.lower(), set()).add(name)
        for first, names in owners.items():
            if len(names) == 1 and first not in self._alias:
                (only,) = names
                self._alias[first] = self._alias[only.lower()]

        if self._alias:
            longest_first = sorted(self._alias, key=len, reverse=True)
            self._name_re = re.compile(
                r"(?<!\w)(" + "|".join(re.escape(n) for n in longest_first) + r")(?!\w)",
                re.IGNORECASE,
            )
        else:
            self._name_re = None

    def anonymize(self, text: str) -> str:
        text = EMAIL_RE.sub("[EMAIL]", text)
        if self._name_re:
            text = self._name_re.sub(lambda m: self._alias[m.group(1).lower()], text)
        return PHONE_RE.sub("[PHONE]", text)

    def restore(self, text: str) -> str:
        """Turn 'Person 2' back into the real name (used on the AI's answer)."""
        return re.sub(r"Person \d+", lambda m: self._real.get(m.group(0), m.group(0)), text)