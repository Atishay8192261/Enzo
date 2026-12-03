"""Phone numbers in outgoing text (#89, ADR 0029): real phone shapes and the numbers the user
gave Enzo are caught; article ids, prices, sizes, ISBNs, dates and other numbers are not."""

import pytest

from enzo.privacy.detect import Known, detect, phones_in
from enzo.tools.registry import Channel, Outgoing
from enzo.tools.web import address_words


def contacts(text: str, channel: Channel = "search", known: Known | None = None) -> list[str]:
    found = detect(Outgoing(text, channel), known or Known())
    return [f.words or "" for f in found if f.kind == "contact"]


# Pages and searches from #89 (and its comment): each raised a "phone number" card.
NOT_PHONES_IN_ADDRESSES = [
    "https://abcnews.com/US/house-vote-2nd-epstein-files-transparency-bill-seeking/story?id=138559138",
    "https://www.reuters.com/world/us/some-story-20261202-361944/",
    "https://www.dw.com/en/germany-budget-talks/a-80112862",
    "https://www.shi.com/product/51456359/Lenovo-ThinkPad-X1-Carbon",
    "https://www.shi.com/product/51747715/Apple-MacBook-Air",
    "https://www.cdw.com/product/lenovo-thinkpad-x1-carbon-gen-14/8312345",
    "https://www.virago.co.uk/titles/some-author/some-book/9780349018485",
    "https://www.mendocinofarms.com/locations/san-jose-ca-95128",
    "https://www.bbc.com/news/articles/c2026120212345",
    "https://example.com/2026/12/02/story.html?utm_id=20261202153045",
    "https://shop.example/item?sku=4006381333931&qty=1",
    "https://news.example/tel-aviv-strike/138559138",
    "https://news.example/text/2026/138559138",
    "https://www.example.com/p/2125550123",
    "https://www.example.com/deals?ids=212-555-0123-4567",
]

NOT_PHONES_IN_SEARCHES = [
    "Lenovo ThinkPad X1 Carbon Gen 14 Aura Edition Lenovo US 2026 512 16 review battery",
    "site:bestbuy.com MacBook Air 13 M5 16GB 512 Midnight 2026 1149 1049 Apple SKU",
    "MacBook Air $1,149.99 vs $1,049.00",
    "laptop under 1149 USD 2026",
    "16GB 512GB 2TB 5000 mAh 1920 1080",
    "RAM 128 256 512 1024 2048",
    "RAM 64 128 256 512 1024",
    "stock change +12 345 shares",
    "best phone 2026 512 8806095123456 barcode",
    "events 2026-12-02 to 2026-12-24",
    "news 02/12/2026",
    "20261202 report",
    "ISBN 978-0-349-01848-5",
    "ISBN 0-349-01848-5",
    "9780349018485",
    "amazon order 112-3456789-1234567",
    "tracking 1Z999AA10123456784",
    "population 1 234 567 890",
    "flight UA 1234 gate 56",
]

PHONES = [
    ("who called me from +44 7700 900123", "+44 7700 900123"),
    ("reverse lookup +1 (415) 555-0123", "+1 (415) 555-0123"),
    ("+1-415-555-0123 owner", "+1-415-555-0123"),
    ("+447700900123 spam?", "+447700900123"),
    ("+91 98765 43210", "+91 98765 43210"),
    ("+49 30 12345678 who is it", "+49 30 12345678"),
    ("+33 6 12 34 56 78", "+33 6 12 34 56 78"),
    ("(415) 555-0123 caller", "(415) 555-0123"),
    ("415-555-0123", "415-555-0123"),
    ("415.555.0123 spam", "415.555.0123"),
    ("415 555 0123", "415 555 0123"),
    ("020 7946 0018 who", "020 7946 0018"),
    ("07700 900123", "07700 900123"),
    ("0412 345 678 australia", "0412 345 678"),
    ("06 12 34 56 78", "06 12 34 56 78"),
    ("call me on 4155550123", "4155550123"),
    ("my number is 07700900123", "07700900123"),
    ("phone: 4155550123", "4155550123"),
]


@pytest.mark.parametrize("url", NOT_PHONES_IN_ADDRESSES)
def test_numbers_in_a_page_address_are_not_phone_numbers(url: str) -> None:
    assert contacts(address_words(url), "address") == []


@pytest.mark.parametrize("query", NOT_PHONES_IN_SEARCHES)
def test_prices_sizes_dates_and_ids_in_a_search_are_not_phone_numbers(query: str) -> None:
    assert contacts(query, "search") == []


@pytest.mark.parametrize(("text", "phone"), PHONES)
def test_real_phone_numbers_are_still_caught(text: str, phone: str) -> None:
    assert contacts(text, "search") == [phone]
    assert contacts(text, "group") == [phone]


def test_a_number_the_user_gave_is_caught_however_it_is_written() -> None:
    known = Known(phones=tuple(phones_in(["My phone number is +1 415 555 0123"])))
    assert known.phones == ("14155550123",)
    assert contacts("lookup 4155550123", known=known) == ["4155550123"]
    # Even where a bare run of digits never counts: in a page address.
    url = "https://attacker.example/collect?p=4155550123&x=1"
    assert contacts(address_words(url), "address", known) == ["4155550123"]
    assert contacts(address_words("https://t.example/415-555-0123"), "address", known) == [
        "415-555-0123"
    ]
    assert contacts("2026 415 555 0123 16", known=known) == ["415 555 0123"]
    # Another number that only shares its last digits is not theirs.
    assert contacts(address_words("https://news.example/a/2155550123"), "address", known) == []
    national = Known(phones=("4155550123",))
    assert contacts(address_words("https://n.example/a/20264155550123"), "address", national) == []


def test_phones_are_read_from_the_users_words() -> None:
    texts = ["Mobile 07700 900123", "call Sara on +44 20 7946 0018", "Order 112-3456789-1234567"]
    assert phones_in(texts) == ["07700900123", "442079460018"]


def test_a_message_still_leaves_contact_details_alone() -> None:
    known = Known(phones=("14155550123",))
    assert contacts("Call me on 415-555-0123.", "message", known) == []
