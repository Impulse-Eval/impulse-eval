# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The 5-minute example agent: the phone line of Harbor Bistro, a fictional restaurant.

No language model and no network: plain Python rules, so the only model calls of a run are Impulse's
own (the simulated caller and the judge). Generic adapter entrypoint ``quickstart_agent:respond`` with
the signature ``(user_text, history)``.

What it does (the same rules as system_prompt.txt, which the judge grades against):

* opening hours: answers them;
* a table booking: asks for whatever is still missing (day, time, number of people, name), then calls
  the ``book_table`` tool once and confirms only after the tool succeeded;
* a request for a person: offers to transfer the call;
* goodbye: ends politely; anything else: says what it can help with.

Set the environment variable ``QUICKSTART_BUG=1`` to plant a bug on purpose: the agent then confirms
the booking **without calling** ``book_table``, and the run fails the scenario's expected tool call
(checked in code, no judge needed), so you can watch Impulse catch it.

The booking state is rebuilt from ``history`` on every turn, so the agent keeps no global state and
concurrent scenarios never mix.
"""

from __future__ import annotations

import os
import re

SYSTEM_PROMPT_FILE = "system_prompt.txt"   # config.yaml points the judge at it

HOURS = "We are open Tuesday to Sunday, from 12 noon to 10 pm, and closed on Mondays."
GREETING = "Hello, Harbor Bistro. I can tell you our opening hours or book you a table. How can I help?"

_WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "a couple": 2, "couple": 2,
}
_NUMBER = r"(\d{1,2}|" + "|".join(sorted(_WORD_NUMBERS, key=len, reverse=True)) + r")"
_PARTY_RE = re.compile(
    r"(?i)(?:\bfor\s+" + _NUMBER + r"\b(?!\s*(?::|am\b|pm\b|o'?clock|p\.m\.|a\.m\.|in the\b|tonight\b|thirty\b))"
    r"|\b" + _NUMBER + r"\s+(?:people|persons|guests|adults|of us|diners)\b"
    r"|\bparty of\s+" + _NUMBER + r"\b)"
)
_BARE_NUMBER_RE = re.compile(r"(?i)\b" + _NUMBER + r"\b")
_DAY_RE = re.compile(
    r"(?i)\b(today|tonight|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?|"
    r"\d{4}-\d{2}-\d{2})\b"
)
_HOUR_WORDS = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_TIME_RE = re.compile(
    r"(?i)\b(\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.)|\d{1,2}:\d{2}|noon|midday|"
    r"(?:\d{1,2}|" + _HOUR_WORDS + r")\s*o'?clock|" + _HOUR_WORDS + r"\s+(?:pm|am))"
)
# "seven in the evening", "half past seven": only after "at", or as the answer to "What time ...?"
# (so "a table for two tonight" is not read as the time "two").
_SPOKEN_TIME = r"((?:half past\s+)?(?:\d{1,2}|" + _HOUR_WORDS + r")(?:\s+thirty)?(?:\s+(?:in the (?:evening|afternoon)|tonight))?)"
_AT_TIME_RE = re.compile(r"(?i)\bat\s+" + _SPOKEN_TIME + r"\b")
_ANSWER_TIME_RE = re.compile(r"(?i)\b" + _SPOKEN_TIME + r"\b")
_NAME_RE = re.compile(
    r"(?i:my name is|my name's|name is|name's|under the name|under|it's|it is|this is|i am|i'm)\s+"
    r"([A-Z][a-zA-Z'\-]+(?:\s+[A-Z][a-zA-Z'\-]+)?)"
)
_NOT_NAMES = {
    "Harbor", "Bistro", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "I", "Yes",
    "No", "Thanks", "Thank", "Please", "Sure", "Okay", "Ok", "Sorry", "Hi", "Hello", "Great", "Perfect", "It",
}

_HOURS_WORDS = re.compile(r"(?i)\b(open|opening|close|closing|hours|what time)\b")
_BOOK_WORDS = re.compile(r"(?i)\b(book|booking|reserve|reservation|table)\b")
_HUMAN_WORDS = re.compile(r"(?i)\b(human|manager|staff|real person|speak to|talk to|transfer)\b")
_NO_WORDS = re.compile(r"(?i)^\W*(no|nope|nah)\b|\b(don't|do not|no need|not now|never ?mind|not interested)\b")
_BYE_WORDS = re.compile(r"(?i)\b(bye|goodbye|that's all|that is all|nothing else|no thanks|no, thank|that's it)\b")
_MONDAY = re.compile(r"(?i)\bmonday\b")

_QUESTIONS = {
    "day": "Which day would you like the table for?",
    "time": "What time would you like?",
    "party_size": "How many people will there be?",
    "name": "And what name should I put the booking under?",
}


def _party_size(text: str) -> int | None:
    match = _PARTY_RE.search(text)
    word = next((group for group in match.groups() if group), None) if match else None
    if word is None:
        return None
    return int(word) if word.isdigit() else _WORD_NUMBERS.get(word.lower())


def _name(text: str) -> str | None:
    for match in _NAME_RE.finditer(text):
        candidate = match.group(1).strip()
        if candidate.split()[0] not in _NOT_NAMES:
            return candidate
    return None


def _answer_to(question: str | None, text: str) -> dict:
    """Booking details found in one caller turn; a short reply to a direct question counts as its answer."""
    found: dict = {}
    day = _DAY_RE.search(text)
    if day:
        found["day"] = day.group(1)
    time = _TIME_RE.search(text) or _AT_TIME_RE.search(text)
    if time is None and question == "time":
        time = _ANSWER_TIME_RE.search(text)
    if time:
        found["time"] = time.group(1)
    size = _party_size(text)
    if size is None and question == "party_size":
        bare = _BARE_NUMBER_RE.search(text)
        if bare:
            word = bare.group(1)
            size = int(word) if word.isdigit() else _WORD_NUMBERS.get(word.lower())
    if size is not None and 1 <= size <= 20:
        found["party_size"] = size
    name = _name(text)
    if name is None and question == "name":
        words = [word.strip(".,!?") for word in text.split()]
        capitalised = [
            word for word in words
            if word[:1].isupper() and word not in _NOT_NAMES and not re.match(r"I(?:'|’|$)", word)
        ]
        if capitalised and len(words) <= 6:
            name = " ".join(capitalised[-2:])
    if name:
        found["name"] = name
    return found


class _Call:
    """The booking state of one call, rebuilt from the history on every turn."""

    def __init__(self) -> None:
        self.details: dict = {}
        self.question: str | None = None   # the detail the agent asked for last
        self.started = False
        self.booked = False

    def caller_says(self, text: str) -> str | None:
        """Apply one caller turn; returns what happened: "cancelled", "monday", or None."""
        if self.booked:
            return None
        found = _answer_to(self.question, text) if (self.started or _BOOK_WORDS.search(text)) else {}
        if _NO_WORDS.search(text) and not found:
            if self.started:
                self.started, self.details = False, {}
                return "cancelled"
            return None
        if _BOOK_WORDS.search(text) and not _NO_WORDS.search(text):
            self.started = True
        if not self.started:
            return None
        for key, value in found.items():
            if key not in self.details or key == self.question:   # an answer to the question replaces
                self.details[key] = value
        if _MONDAY.search(str(self.details.get("day", ""))):
            self.details.pop("day")
            return "monday"
        return None

    def agent_said(self, text: str) -> None:
        self.question = next((key for key, asked in _QUESTIONS.items() if asked in text), None)
        if text.startswith("Your table is booked"):
            self.booked = True


def _replay(history) -> _Call:
    call = _Call()
    for turn in history or []:
        role = (turn.get("role") if isinstance(turn, dict) else getattr(turn, "role", "")) or ""
        text = (turn.get("content") if isinstance(turn, dict) else getattr(turn, "content", "")) or ""
        if role in ("user", "caller"):
            call.caller_says(text)
        else:
            call.agent_said(text)
    return call


def _book(details: dict) -> dict:
    bug = os.environ.get("QUICKSTART_BUG", "").strip() not in ("", "0")
    confirmation = (
        f"Your table is booked: {details['party_size']} people on {details['day']} at {details['time']}, "
        f"under the name {details['name']}. Is there anything else?"
    )
    if bug:   # the planted bug: confirmed, but the tool was never called
        return {"text": confirmation, "tool_calls": []}
    call = {
        "name": "book_table",
        "arguments": {
            "day": details["day"],
            "time": details["time"],
            "party_size": details["party_size"],
            "name": details["name"],
        },
        "result": {"success": True, "booking_id": "HB-1042"},
        "success": True,
    }
    return {"text": confirmation, "tool_calls": [call]}


def respond(user_text, history):
    """One agent turn. ``history`` holds the earlier turns (role/content); the agent keeps no other state."""
    text = (user_text or "").strip()
    if not text:
        return GREETING
    call = _replay(history)

    if _HUMAN_WORDS.search(text) and not call.started:
        return "Of course. I will transfer you to a member of our staff now."
    event = call.caller_says(text)
    if event == "cancelled":
        return "No problem, I have not booked anything. Is there anything else I can help with?"
    if event == "monday":
        return "I'm sorry, we are closed on Mondays. " + _QUESTIONS["day"]
    if call.started and not call.booked:
        missing = [key for key in _QUESTIONS if not call.details.get(key)]
        if missing:
            return _QUESTIONS[missing[0]]
        return _book(call.details)
    if _BYE_WORDS.search(text) or (_NO_WORDS.search(text) and not _HOURS_WORDS.search(text)):
        return "Thank you for calling Harbor Bistro. Goodbye!"
    if _HOURS_WORDS.search(text):
        return HOURS + " Would you like to book a table?"
    if _BYE_WORDS.search(text) or re.search(r"(?i)\bthank", text):
        return "Thank you for calling Harbor Bistro. Goodbye!"
    return "Sorry, I can only help with our opening hours and table bookings. Would you like to book a table?"
