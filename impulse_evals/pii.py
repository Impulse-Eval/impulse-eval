# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Local PII redaction for imported call data (production datasets).

``PiiRedactor`` replaces personal data in free text with typed placeholders such as ``[PHONE_1]`` or
``[EMAIL_2]``. One redactor is used per call, so the same value always gets the same placeholder
within that call and the conversation still makes sense ("my number is [PHONE_1]" ... "so that is
[PHONE_1]?"). Everything runs locally: no network, no model.

It composes with the existing secret redaction instead of duplicating it: a ``secret_redact``
callable (for example the CLI's key redactor built on ``config.redact``, which replaces known API
keys with ``[REDACTED]``) runs first, then the PII patterns.

Detected types (placeholder prefix in brackets):

- ``EMAIL``: written addresses, and spoken ones ("john dot smith at example dot com").
- ``PHONE``: numbers of 7 to 15 digits, written with any grouping (``+1 (415) 555-0132``,
  ``98765 43210``), spoken digit by digit ("four one five, five five five ..."), with pauses or
  fillers between groups ("415 ... uh ... 555 0132"), and with "double" / "triple" ("double five").
- ``CARD``: 13 to 19 digits that pass the Luhn check, or 12 to 19 digits after a card word.
- ``ACCOUNT``: IBANs, numbers after an account / bank / routing / sort-code word, and any other
  number longer than 15 digits.
- ``OTP``: 3 to 8 digits after a one-time-code word (OTP, verification code, PIN, passcode ...).
- ``SSN``: ``123-45-6789`` style numbers, or 9 digits after "social security" / "SSN".
- ``AADHAAR``: 12 digits grouped 4-4-4, or 12 digits after "Aadhaar" / "UID" (an option for Indian
  data; the pattern is specific enough to be on by default).
- ``PAN``: Indian PAN card numbers (five letters, four digits, one letter).
- ``ADDRESS``: street addresses where detectable ("221 Baker Street", "1600 Amphitheatre Parkway,
  Suite 200").

Not redacted (by design, documented in docs/production-datasets.md): personal names (not reliably
detectable with patterns), dates, times, money amounts, and numbers after an order / booking /
reference / ticket / tracking / confirmation / invoice / case / flight word (these identify a
transaction, not a person, and spoken-ID tests need them). Numbers split across two turns are not
joined. Audio is never redacted.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Optional

__all__ = [
    "PII_TYPES",
    "PLACEHOLDER_RE",
    "PiiMatch",
    "PiiRedactor",
    "find_pii",
    "redact_pii",
]

PII_TYPES = ("EMAIL", "PHONE", "CARD", "ACCOUNT", "OTP", "SSN", "AADHAAR", "PAN", "ADDRESS")

# Placeholders this module writes, and the secret placeholder of config.redact: never redacted again.
PLACEHOLDER_RE = re.compile(r"\[(?:[A-Z]+_\d+|REDACTED)\]")

# ------------------------------------------------------------------------------------------------
# Patterns
# ------------------------------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Za-z0-9][\w.+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
_TLDS = r"(?:com|net|org|edu|gov|io|co|in|uk|us|de|fr|es|mx|ca|au|info|biz|me|ai)"
_SPOKEN_EMAIL_RE = re.compile(
    r"\b([A-Za-z0-9]+(?:\s+(?:dot|underscore|dash|hyphen)\s+[A-Za-z0-9]+)*)\s+at\s+"
    r"([A-Za-z0-9]+(?:\s+dot\s+[A-Za-z0-9]+)*\s+dot\s+" + _TLDS + r")\b",
    re.IGNORECASE,
)
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?\b")
_PAN_RE = re.compile(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")

_STRONG_STREET = (
    r"(?:street|avenue|road|boulevard|lane|drive|highway|parkway|crescent|terrace|marg|nagar)"
)
_WEAK_STREET = r"(?:St|Ave|Rd|Blvd|Ln|Dr|Ct|Way|Pl|Court|Place|Close|Square|Sq|Hwy|Pkwy)"
_UNIT = r"(?:,?\s*(?:apt|apartment|suite|unit|flat|floor)\.?\s*#?\s*[A-Za-z0-9-]+)?"
_ADDRESS_STRONG_RE = re.compile(
    r"\b\d{1,5}[A-Za-z]?\s+(?:[A-Za-z][\w'-]*\s+){1,4}" + _STRONG_STREET + r"\b\.?" + _UNIT,
    re.IGNORECASE,
)
_NOT_STREET_WORDS = frozenset(
    "the a an about for on in to of my your our with and or is are was were at from this that more "
    "times days minutes hours weeks months years questions things people items".split()
)
_ADDRESS_WEAK_RE = re.compile(
    r"\b\d{1,5}[A-Za-z]?\s+(?:[A-Z][\w'-]*\s+){1,4}" + _WEAK_STREET + r"\b\.?" + _UNIT,
)

# Spans that look numeric but are not personal data: dates, times, money, comma-grouped amounts,
# percentages, ordinals.
_PROTECTED_RES = (
    re.compile(r"\b\d{4}-\d{1,2}-\d{1,2}(?:[T ]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?\b"),
    # Not when more digit groups follow: 06.12.34.56.78 is a phone number, not a date.
    re.compile(r"(?<![\d/.-])\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b(?![/.\-]?\d)"),
    re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\s*(?:[ap]\.?m\.?)?", re.IGNORECASE),
    re.compile(r"[$€£₹¥]\s?\d[\d,]*(?:\.\d+)?"),
    re.compile(r"\b\d[\d,]*(?:\.\d+)?\s?(?:%|percent|dollars|euros|pounds|rupees|usd|eur|gbp|inr)\b", re.IGNORECASE),
    # Amounts such as 1,250,000 (at most three groups); 4,155,550,132 (speech-to-text numerals) is not one.
    re.compile(r"(?<![\d,])\d{1,3}(?:,\d{3}){1,2}(?:\.\d+)?\b(?![,\d])"),
    re.compile(r"\b\d+(?:st|nd|rd|th)\b", re.IGNORECASE),
)

_DIGIT_WORDS = {
    "zero": "0", "oh": "0", "o": "0", "nought": "0",
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9",
}
_ZERO_ONLY_IN_RUN = {"oh", "o"}          # "oh" / "o" are digits only inside a run of digits
_REPEATERS = {"double": 2, "triple": 3}
_FILLERS = {"uh", "um", "umm", "er", "erm", "ah", "hmm", "mm"}
_PAUSE_TOKENS = {"[pause]", "(pause)", "<pause>"}

_TOKEN_RE = re.compile(r"\[pause\]|\(pause\)|<pause>|\d+|[A-Za-z]+|\s+|.", re.IGNORECASE | re.DOTALL)
_SEPARATOR_CHARS = set(" \t\r\n,.-–—()/:;…_")

_CONTEXT_CHARS = 48
_RUN_BREAK_RE = re.compile(r"[,;…]|\.\.\.|\[pause\]|<pause>|\(pause\)", re.IGNORECASE)
_OTP_WORDS = re.compile(
    r"\b(?:otp|one[- ]time|verification|security code|passcode|pass code|pin|auth(?:entication)? code|code is|the code)\b",
    re.IGNORECASE,
)
_ACCOUNT_WORDS = re.compile(
    r"\b(?:account|acct|a/c|iban|routing|sort code|bank|ifsc|swift|member (?:id|number)|customer (?:id|number))\b",
    re.IGNORECASE,
)
_CARD_WORDS = re.compile(r"\b(?:card|visa|mastercard|amex|american express|credit|debit|cvv)\b", re.IGNORECASE)
_SSN_WORDS = re.compile(r"\b(?:social security|ssn)\b", re.IGNORECASE)
_AADHAAR_WORDS = re.compile(r"\b(?:aadhaar|aadhar|uid|uidai)\b", re.IGNORECASE)
# A transaction ID right before the number ("order number is 1234567", "booking ref: 998877").
_KEEP_WORDS = re.compile(
    r"\b(?:order|booking|reservation|reference|ref|ticket|tracking|confirmation|invoice|case|flight)"
    r"(?:\s+(?:number|no\.?|id|code))?\s*(?:#|:)?\s*(?:is\s*)?(?:#|:)?\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PiiMatch:
    """One detected value: ``[start, end)`` in the text, its type, and its normalised form (the key
    that makes placeholders consistent within a call). ``kind`` is None for a protected span."""

    start: int
    end: int
    kind: Optional[str]
    normalized: str = ""


# ------------------------------------------------------------------------------------------------
# Detection
# ------------------------------------------------------------------------------------------------


def _digits(text: str) -> str:
    return "".join(char for char in text if char.isdigit())


def _luhn(number: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(number)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _overlaps(start: int, end: int, taken: list[PiiMatch]) -> bool:
    return any(start < match.end and match.start < end for match in taken)


def _add(taken: list[PiiMatch], match: PiiMatch) -> None:
    if not _overlaps(match.start, match.end, taken):
        taken.append(match)


def _spoken_email(match: re.Match[str]) -> str:
    local = re.sub(r"\s+dot\s+", ".", match.group(1), flags=re.IGNORECASE)
    local = re.sub(r"\s+underscore\s+", "_", local, flags=re.IGNORECASE)
    local = re.sub(r"\s+(?:dash|hyphen)\s+", "-", local, flags=re.IGNORECASE)
    domain = re.sub(r"\s+dot\s+", ".", match.group(2), flags=re.IGNORECASE)
    return f"{local}@{domain}".lower()


def _pattern_matches(text: str) -> list[PiiMatch]:
    """Placeholders and protected spans first, then the patterns that are not plain digit runs."""
    taken: list[PiiMatch] = []
    for match in PLACEHOLDER_RE.finditer(text):
        _add(taken, PiiMatch(match.start(), match.end(), None))
    for match in _EMAIL_RE.finditer(text):
        _add(taken, PiiMatch(match.start(), match.end(), "EMAIL", match.group(0).lower()))
    for match in _SPOKEN_EMAIL_RE.finditer(text):
        _add(taken, PiiMatch(match.start(), match.end(), "EMAIL", _spoken_email(match)))
    for match in _IBAN_RE.finditer(text):
        compact = match.group(0).replace(" ", "")
        if len(compact) >= 15:
            _add(taken, PiiMatch(match.start(), match.end(), "ACCOUNT", compact.upper()))
    for match in _PAN_RE.finditer(text):
        _add(taken, PiiMatch(match.start(), match.end(), "PAN", match.group(0).upper()))
    for match in _SSN_RE.finditer(text):
        _add(taken, PiiMatch(match.start(), match.end(), "SSN", _digits(match.group(0))))
    for regex in (_ADDRESS_STRONG_RE, _ADDRESS_WEAK_RE):
        for match in regex.finditer(text):
            words = {word.lower() for word in match.group(0).split()[1:-1]}
            if words & _NOT_STREET_WORDS:   # "2 questions about the street" is no address
                continue
            _add(taken, PiiMatch(match.start(), match.end(), "ADDRESS", " ".join(match.group(0).lower().split())))
    for regex in _PROTECTED_RES:
        for match in regex.finditer(text):
            _add(taken, PiiMatch(match.start(), match.end(), None))
    return taken


@dataclass
class _Token:
    text: str
    start: int
    end: int

    @property
    def lower(self) -> str:
        return self.text.lower()


def _token_digit(token: _Token, in_run: bool) -> Optional[str]:
    """The digits a token stands for (None when it is not a digit token)."""
    if token.text.isdigit():
        return token.text
    word = token.lower
    if word in _DIGIT_WORDS and (in_run or word not in _ZERO_ONLY_IN_RUN):
        return _DIGIT_WORDS[word]
    return None


def _is_separator(token: _Token) -> bool:
    return (
        all(char in _SEPARATOR_CHARS for char in token.text)
        or token.lower in _FILLERS
        or token.lower in _PAUSE_TOKENS
    )


def _digit_runs(text: str, taken: list[PiiMatch]) -> list[tuple[int, int, str]]:
    """Runs of digits (numerals and spoken digit words) joined only by separators, pauses and
    fillers: ``(start, end, digits)``. A taken span ends a run."""
    tokens = [_Token(m.group(0), m.start(), m.end()) for m in _TOKEN_RE.finditer(text)]
    runs: list[tuple[int, int, str]] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if _overlaps(token.start, token.end, taken):
            index += 1
            continue
        first = _token_digit(token, in_run=False)
        repeat = _REPEATERS.get(token.lower)
        if first is None and repeat is None:
            index += 1
            continue
        # A run starts here.
        start = token.start
        end = token.start
        digits = ""
        pending_repeat = 1
        cursor = index
        last_digit_index = index - 1
        while cursor < len(tokens):
            current = tokens[cursor]
            if _overlaps(current.start, current.end, taken):
                break
            value = _token_digit(current, in_run=bool(digits))
            if value is not None:
                digits += value * pending_repeat if len(value) == 1 else value
                pending_repeat = 1
                end = current.end
                last_digit_index = cursor
            elif current.lower in _REPEATERS:
                pending_repeat = _REPEATERS[current.lower]
            elif not _is_separator(current):
                break
            cursor += 1
        if digits:
            # "+" right before the run belongs to a phone number.
            if start > 0 and text[start - 1] == "+":
                start -= 1
            runs.append((start, end, digits))
            index = last_digit_index + 1
        else:
            index += 1
    return runs


def _context(text: str, start: int) -> str:
    return text[max(0, start - _CONTEXT_CHARS):start]


def _grouped_444(text: str) -> bool:
    return re.fullmatch(r"\d{4}[ -]\d{4}[ -]\d{4}", text.strip()) is not None


def _classify_run(text: str, start: int, end: int, digits: str) -> Optional[str]:
    """The PII type of one digit run, or None when it stays as it is."""
    count = len(digits)
    before = _context(text, start)
    near = before[-24:]   # the last few words
    if _KEEP_WORDS.search(before):
        return None
    if _OTP_WORDS.search(near) and 3 <= count <= 8:
        return "OTP"
    if _SSN_WORDS.search(before) and count == 9:
        return "SSN"
    if _AADHAAR_WORDS.search(before) and count == 12:
        return "AADHAAR"
    if (13 <= count <= 19 and _luhn(digits)) or (_CARD_WORDS.search(near) and 12 <= count <= 19):
        return "CARD"
    if _ACCOUNT_WORDS.search(before) and count >= 4:
        return "ACCOUNT"
    if count == 12 and _grouped_444(text[start:end]):
        return "AADHAAR"
    if 7 <= count <= 15:
        return "PHONE"
    if count > 15:
        return "ACCOUNT"
    return None


def find_pii(text: str) -> list[PiiMatch]:
    """Every PII value detected in ``text``, in text order (protected spans left out)."""
    if not text:
        return []
    taken = _pattern_matches(text)
    pending = list(_digit_runs(text, taken))
    while pending:
        start, end, digits = pending.pop(0)
        if _KEEP_WORDS.search(_context(text, start)):
            # A transaction ID is kept, but only up to the first comma / pause: "booking ref is
            # 123456, 415 555 0132" must not keep the phone number that follows.
            cut = _RUN_BREAK_RE.search(text, start, end)
            if cut is not None:
                offset = cut.end()
                pending[:0] = [(offset + s, offset + e, d) for s, e, d in _digit_runs(text[offset:end], [])]
            continue
        kind = _classify_run(text, start, end, digits)
        if kind is not None:
            _add(taken, PiiMatch(start, end, kind, digits))
    return sorted((match for match in taken if match.kind is not None), key=lambda match: match.start)


# ------------------------------------------------------------------------------------------------
# Redaction
# ------------------------------------------------------------------------------------------------


class PiiRedactor:
    """Redacts one call (or any unit whose placeholders must stay consistent).

    ``secret_redact`` (optional) runs first on every text: the existing key redaction
    (``config.redact`` through the CLI's redactor), so a known API key becomes ``[REDACTED]`` and is
    never seen as a number. ``counts`` holds the replacements made per PII type.
    """

    def __init__(
        self,
        *,
        secret_redact: Optional[Callable[[str], str]] = None,
        types: Iterable[str] = PII_TYPES,
    ) -> None:
        self.secret_redact = secret_redact
        self.types = frozenset(types)
        self.counts: Counter[str] = Counter()
        self._placeholders: dict[tuple[str, str], str] = {}
        self._next: Counter[str] = Counter()

    def _placeholder(self, kind: str, normalized: str) -> str:
        key = (kind, normalized)
        if key not in self._placeholders:
            self._next[kind] += 1
            self._placeholders[key] = f"[{kind}_{self._next[kind]}]"
        return self._placeholders[key]

    def redact(self, text: str) -> str:
        """``text`` with secrets, then PII, replaced."""
        if not isinstance(text, str) or not text:
            return text
        if self.secret_redact is not None:
            text = self.secret_redact(text)
        parts: list[str] = []
        cursor = 0
        for match in find_pii(text):
            if match.kind not in self.types:
                continue
            parts.append(text[cursor:match.start])
            parts.append(self._placeholder(match.kind, match.normalized))
            self.counts[match.kind] += 1
            cursor = match.end
        parts.append(text[cursor:])
        return "".join(parts)

    def redact_value(self, value: Any) -> Any:
        """``value`` with every string inside it (mapping keys, values and list items at any depth)
        redacted. A number that is personal data (``{"phone": 4155550132}``) becomes its placeholder
        string; other numbers, booleans and None are kept."""
        if isinstance(value, str):
            return self.redact(value)
        if isinstance(value, Mapping):
            return {
                (self.redact(key) if isinstance(key, str) else key): self.redact_value(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [self.redact_value(item) for item in value]
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            text = str(value)
            redacted = self.redact(text)
            return redacted if redacted != text else value
        return value

    def reserve_existing(self, text: str) -> None:
        """Number new placeholders after the ones already in ``text`` (so a second pass over
        redacted text never reuses ``[PHONE_1]`` for a different value)."""
        for match in re.finditer(r"\[([A-Z]+)_(\d+)\]", text or ""):
            kind, number = match.group(1), int(match.group(2))
            if number > self._next[kind]:
                self._next[kind] = number


def redact_pii(text: str, secret_redact: Optional[Callable[[str], str]] = None) -> str:
    """One-off redaction of ``text`` (placeholders numbered within this text only)."""
    return PiiRedactor(secret_redact=secret_redact).redact(text)
