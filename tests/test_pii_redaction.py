# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Local PII redaction (impulse_evals.pii) used by dataset import."""

import pytest

from impulse_evals.pii import PiiRedactor, find_pii, redact_pii


def _kinds(text):
    return [match.kind for match in find_pii(text)]


@pytest.mark.parametrize(
    "text",
    [
        "Call me on +1 (415) 555-0132 please",
        "my number is 98765 43210",
        "it's 415.555.0132",
        "my number is four one five, five five five, zero one three two",
        "it's 415 ... uh ... 555 ... 0132",
        "nine eight seven six five [pause] four three two one zero",
        "double five, five, triple three, two one zero nine",
    ],
)
def test_phone_numbers_in_many_spoken_and_written_forms(text):
    redacted = redact_pii(text)
    assert "[PHONE_1]" in redacted, redacted
    assert not any(char.isdigit() for char in redacted.replace("[PHONE_1]", ""))


def test_placeholders_are_consistent_within_a_call():
    redactor = PiiRedactor()
    first = redactor.redact("my number is 415 555 0132 and my email is Jane.Doe@example.com")
    second = redactor.redact("so that's four one five five five five zero one three two, right? jane dot doe at example dot com")
    third = redactor.redact("and my other number is 212 555 0199")
    assert first == "my number is [PHONE_1] and my email is [EMAIL_1]"
    assert second == "so that's [PHONE_1], right? [EMAIL_1]"
    assert third == "and my other number is [PHONE_2]"
    assert redactor.counts["PHONE"] == 3 and redactor.counts["EMAIL"] == 2


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("card number 4111 1111 1111 1111", "CARD"),
        ("it is 4111-1111-1111-1111", "CARD"),
        ("my account number is 12345678", "ACCOUNT"),
        ("IBAN GB82 WEST 1234 5698 7654 32", "ACCOUNT"),
        ("the code is 4 8 2 9", "OTP"),
        ("my OTP is 482913", "OTP"),
        ("SSN 123-45-6789", "SSN"),
        ("my social security number is 123 45 6789", "SSN"),
        ("aadhaar 2345 6789 0123", "AADHAAR"),
        ("PAN is ABCDE1234F", "PAN"),
        ("I live at 221B Baker Street, Apt 4", "ADDRESS"),
        ("ship it to 1600 Amphitheatre Parkway", "ADDRESS"),
        ("send to 42 Elm St", "ADDRESS"),
        ("email me at someone+tag@mail.example.org", "EMAIL"),
    ],
)
def test_each_pii_type(text, kind):
    assert kind in _kinds(text), (text, _kinds(text))


@pytest.mark.parametrize(
    "text",
    [
        "I want to change my delivery date to 2026-12-01",
        "the appointment is at 10:30 am on 12/05/2026",
        "it costs $1,250.00 or 1,250,000 rupees",
        "my order number is 1234567",
        "booking reference 99887766",
        "I have 2 questions about the street lights",
        "that's 25 percent off",
        "the 21st of March",
        "I need one ticket for two people",
    ],
)
def test_dates_amounts_and_transaction_ids_are_kept(text):
    assert redact_pii(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "I placed an order, call me at 415 555 0132",
        "The caller's next recorded line: 415 555 0132",
        "my booking is fine, my mobile is 98765 43210",
    ],
)
def test_transaction_words_only_keep_the_number_right_after_them(text):
    assert "[PHONE_1]" in redact_pii(text)


def test_placeholders_and_redacted_markers_are_not_redacted_again():
    text = "my number is [PHONE_1] and the key [REDACTED]"
    assert redact_pii(text) == text


def test_secret_redaction_runs_first():
    calls = []

    def secret(text):
        calls.append(text)
        return text.replace("sk-test-1234567890", "[REDACTED]")

    redacted = PiiRedactor(secret_redact=secret).redact("key sk-test-1234567890 and phone 415 555 0132")
    assert calls == ["key sk-test-1234567890 and phone 415 555 0132"]
    assert redacted == "key [REDACTED] and phone [PHONE_1]"


def test_redact_value_walks_nested_structures():
    redactor = PiiRedactor()
    value = {"phone": "415 555 0132", "items": [{"email": "a.b@example.com"}, 3, None]}
    assert redactor.redact_value(value) == {"phone": "[PHONE_1]", "items": [{"email": "[EMAIL_1]"}, 3, None]}


@pytest.mark.parametrize(
    "text",
    [
        "my card is 4,111,111,111,111,111",     # speech-to-text numerals with thousands commas
        "call 4,155,550,132",
        "mon numéro est 06.12.34.56.78",         # a French phone number, not a date
        "booking ref is 123456, 415 555 0132",   # the phone after a transaction ID
    ],
)
def test_review_findings_are_redacted(text):
    redacted = redact_pii(text)
    for raw in ("4,111", "4,155", "34.56.78", "415 555"):
        assert raw not in redacted, redacted


def test_numbers_and_keys_in_structured_values():
    redactor = PiiRedactor()
    value = {"phone": 4155550132, "count": 3, "ok": True, "415 555 0132": "key holds a number"}
    assert redactor.redact_value(value) == {"phone": "[PHONE_1]", "count": 3, "ok": True, "[PHONE_1]": "key holds a number"}


def test_reserve_existing_never_reuses_a_placeholder():
    redactor = PiiRedactor()
    redactor.reserve_existing("already [PHONE_1] and [PHONE_3]")
    assert redactor.redact("new 212 555 0199") == "new [PHONE_4]"


def test_type_selection():
    assert PiiRedactor(types=["EMAIL"]).redact("a@b.co 415 555 0132") == "[EMAIL_1] 415 555 0132"
