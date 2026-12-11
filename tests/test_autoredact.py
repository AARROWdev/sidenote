"""Finding emails, phones, cards, IDs, IPs and URLs in recognized words: what is found, what is not, and where the boxes go."""
import pytest
from PySide6.QtCore import QRect

import autoredact
from ocr import Word


def words_of(lines):
    """Words laid out like a page: each text split on spaces, 12 pixels per character, 30 pixels per line."""
    out = []
    for n, line in enumerate(lines):
        x = 10
        for t in line.split(" "):
            out.append(Word(t, QRect(x, 10 + n * 30, 12 * len(t), 20)))
            x += 12 * len(t) + 10
    return out


def kinds(lines, only=None):
    return [(m.kind, m.text) for m in autoredact.find(words_of(lines), only)]


def test_emails_urls_and_ips():
    got = kinds(["Mail jane.doe@example.com or visit https://example.com/a?b=1, or www.site.org.", "server 192.168.1.20 and 2001:db8::ff00:42:8329 and ::1"])
    assert ("email", "jane.doe@example.com") in got
    assert ("url", "https://example.com/a?b=1") in got and ("url", "www.site.org") in got  # trailing punctuation is not part of it
    assert ("ip", "192.168.1.20") in got and ("ip", "2001:db8::ff00:42:8329") in got and ("ip", "::1") in got


def test_things_that_only_look_like_details_are_left_alone():
    got = kinds(["Version 1.2.3.4.5 and 999.1.1.1 at 12:30:45 on 12.03.2024", "order 123456789012 total 4111", "mail me at home", "call 5551234567"])
    assert got == []  # no IP over 255, no time as an IP, no date as a phone, no bare digits as a phone or a card


def test_card_numbers_need_a_valid_check_digit():
    got = kinds(["Card 4111 1111 1111 1111 exp 12/30", "Card 4111-1111-1111-1112", "Amex 3782 822463 10005"])
    assert ("card", "4111 1111 1111 1111") in got and ("card", "3782 822463 10005") in got
    assert ("card", "4111-1111-1111-1112") not in got  # a wrong check digit is not called a card ...
    assert ("cardish", "4111-1111-1111-1112") in got  # ... but is listed, as one that may be misread


def test_id_numbers_ssn_ni_and_iban():
    got = kinds(["SSN 123-45-6789 NI AB 12 34 56 C", "IBAN GB82 WEST 1234 5698 7654 32 end", "bad 000-12-3456 and GB00 WEST 1234 5698 7654 32"])
    assert ("id", "123-45-6789") in got and ("id", "AB 12 34 56 C") in got
    assert ("id", "GB82 WEST 1234 5698 7654 32") in got
    assert not any(k == "id" and t in ("000-12-3456", "GB00 WEST 1234 5698 7654 32") for k, t in got)  # (a bad one is not an ID)


def test_phone_numbers_need_the_shape_of_one():
    got = kinds(["Call +44 20 7946 0958 or (555) 123-4567 or 020 7946 0958", "ref 2024-11-29 and 3.14159"])
    texts = [t for k, t in got if k == "phone"]
    assert "+44 20 7946 0958" in texts and "(555) 123-4567" in texts and "020 7946 0958" in texts
    assert len(texts) == 3


def test_a_card_is_not_also_reported_as_a_phone_and_kinds_can_be_switched_off():
    lines = ["pay 4111 1111 1111 1111 to jane@example.com"]
    assert [k for k, _t in kinds(lines)] == ["card", "email"]
    assert [k for k, _t in kinds(lines, ["email"])] == ["email"]
    assert kinds(lines, []) == []


def test_the_box_covers_the_words_and_a_little_more_and_matches_are_in_reading_order():
    ws = words_of(["Mail jane@example.com now", "and 192.168.0.1"])
    ms = autoredact.find(ws)
    assert [m.kind for m in ms] == ["email", "ip"]
    mail = next(w for w in ws if "@" in w.text)
    assert ms[0].rect == mail.rect.adjusted(-3, -3, 3, 3) and ms[0].rect.y() < ms[1].rect.y()
    assert ms[0].label == "Email addresses"


def test_a_detail_split_over_words_gets_one_box_over_all_of_them():
    ws = words_of(["+44 20 7946 0958"])
    (m,) = autoredact.find(ws)
    assert m.rect.contains(ws[0].rect) and m.rect.contains(ws[-1].rect)


def test_words_on_the_same_line_in_any_order_are_still_read_as_a_line():
    ws = words_of(["jane@example.com"])[::-1] + []
    assert [m.kind for m in autoredact.find(ws)] == ["email"]
    assert autoredact.find([]) == []


CARDS = ["4111 1111 1111 1111", "4539 1488 0343 6467", "3782 822463 10005", "5500 0000 0000 0004", "6011 0009 9013 9424",
         "3530 1113 3330 0000", "4012 8888 8888 1881", "4111-1111-1111-1111", "4111.1111.1111.1111", "4111 1111-1111.1111"]


@pytest.mark.parametrize("card", CARDS)
@pytest.mark.parametrize("line", ["{c}", "Card {c}", "{c} 12/27", "Card {c} 12/27", "Order 12345 {c}", "Ref 99 {c}", "Total 12 {c}", "ID 2026 {c}",
                                  "{c} 123", "Visa {c} exp 12/27 cvv 123", "No.{c}.", "pay {c}, thanks", "(12/27) {c} (cvv 123)"])
def test_a_card_is_found_whatever_stands_beside_it(card, line):
    got = [(k, t) for k, t in kinds([line.format(c=card)]) if k in ("card", "cardish")]
    digits = card.replace(" ", "").replace("-", "").replace(".", "")
    found = ["".join(ch for ch in t if ch.isdigit()) for k, t in got if k == "card"]
    assert any(digits in f for f in found), (line, got)  # (a neighbour that may be part of it can be covered too; the card never is missed)


def test_digits_that_run_into_the_card_without_a_space_still_find_it():
    got = kinds(["pay 4111 1111 1111 1111123 now", "4111111111111111 12/27", "ref 7 4111111111111111"])
    texts = ["".join(c for c in t if c.isdigit()) for k, t in got if k == "card"]
    assert any("4111111111111111" in t for t in texts) and len(got) >= 3


def test_near_misses_are_not_called_cards_or_are_listed_as_doubtful():
    lines = ["order 1234 5678 9012", "phone 555 123 4567", "ref 20261129 120001", "tracking 1Z999AA10123456784", "version 1.2.3.4",
             "total 4111 1111", "ID 1111 1111 1111 1111"]  # all one digit repeated is never a card; too few digits is not one
    assert [k for k, _t in kinds(lines) if k in ("card", "cardish")] == []
    got = kinds(["pay 4111 1111 1111 1112 today", "number 4539 1488 0343 6468"])  # one digit off: listed as doubtful, never silently dropped
    assert [k for k, _t in got] == ["cardish", "cardish"]


def test_two_cards_on_one_line_and_an_amex_with_a_date():
    got = [t for k, t in kinds(["4111 1111 1111 1111 and 5500 0000 0000 0004 exp 12/27", "3782 822463 10005 11/29 1234"]) if k == "card"]
    assert "4111 1111 1111 1111" in got and "5500 0000 0000 0004" in got and "3782 822463 10005" in got
