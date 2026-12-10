"""Extract public business contacts (email, phone, WhatsApp, social profiles) from website HTML."""

import re
from html import unescape
from urllib.parse import unquote, urljoin, urlsplit

from app.schemas.enrichment import WebsiteContacts

MAX_ITEMS = 5

EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}")
MAILTO_PATTERN = re.compile(r"mailto:([^\"'?>\s]+)", re.IGNORECASE)
TEL_PATTERN = re.compile(r"tel:([+\d][\d\s().-]{5,20})", re.IGNORECASE)
WHATSAPP_PATTERNS = (
    re.compile(r"wa\.me/\+?(\d{8,15})", re.IGNORECASE),
    re.compile(r"whatsapp\.com/send/?\?(?:[^\"'>]*?&(?:amp;)?)?phone=\+?(\d{8,15})", re.IGNORECASE),
    re.compile(r"whatsapp://send/?\?(?:[^\"'>]*?&(?:amp;)?)?phone=\+?(\d{8,15})", re.IGNORECASE),
)
SOCIAL_URL_PATTERN = re.compile(
    r"https?://(?:[a-z]{2,3}\.|www\.|m\.)?"
    r"(facebook\.com|instagram\.com|tiktok\.com|youtube\.com|linkedin\.com)/[^\s\"'<>)]+",
    re.IGNORECASE,
)
SOCIAL_SKIP = re.compile(
    r"/(?:sharer|share|plugins|dialog|tr|intent|embed|watch|p/|reel/|hashtag|explore|privacy|policies|legal)",
    re.IGNORECASE,
)
CONTACT_LINK_PATTERN = re.compile(r"href=[\"']([^\"'#]*contact[^\"']*)[\"']", re.IGNORECASE)

# Addresses that belong to the site builder or are placeholders, not to the business.
IGNORED_EMAIL_DOMAINS = (
    "example.com", "example.pe", "sentry.io", "wixpress.com", "sentry-next.wixpress.com",
    "domain.com", "email.com", "yourdomain.com", "tudominio.com",
)
IGNORED_EMAIL_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")


def unique_items(items, limit: int = MAX_ITEMS) -> list[str]:
    return list(dict.fromkeys(item for item in items if item))[:limit]


def _clean_email(value: str) -> str | None:
    email = unquote(value).strip().strip(".").lower()
    if not EMAIL_PATTERN.fullmatch(email):
        return None
    domain = email.rsplit("@", 1)[1]
    if domain in IGNORED_EMAIL_DOMAINS or email.endswith(IGNORED_EMAIL_SUFFIXES):
        return None
    return email


def normalize_pe_phone(raw: str) -> str | None:
    """Return a readable Peruvian number ('+51 987 654 321' / '+51 1 234 5678') or None."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("0051"):
        digits = digits[4:]
    elif digits.startswith("51") and len(digits) in (11, 10):
        digits = digits[2:]
    digits = digits.removeprefix("0")
    if len(digits) == 9 and digits.startswith("9"):
        return f"+51 {digits[:3]} {digits[3:6]} {digits[6:]}"
    if len(digits) == 8 and digits.startswith("1"):
        return f"+51 1 {digits[1:4]} {digits[4:]}"
    if 7 <= len(digits) <= 9:
        return f"+51 {digits}"
    return None


def whatsapp_number(raw: str) -> str | None:
    """Digits for wa.me (e.g. '51987654321') when the number is a Peruvian mobile; else None."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("0051"):
        digits = digits[4:]
    elif digits.startswith("51") and len(digits) == 11:
        digits = digits[2:]
    if len(digits) == 9 and digits.startswith("9"):
        return "51" + digits
    return None


def _social_key(host: str) -> str:
    return host.split(".")[-2]


def extract_contacts(html: str) -> WebsiteContacts:
    text = unescape(html or "")
    emails = [_clean_email(match) for match in MAILTO_PATTERN.findall(text)]
    emails += [_clean_email(match) for match in EMAIL_PATTERN.findall(text)]
    phones = [normalize_pe_phone(match) for match in TEL_PATTERN.findall(text)]
    whatsapp = [whatsapp_number(match) for pattern in WHATSAPP_PATTERNS for match in pattern.findall(text)]
    whatsapp += [whatsapp_number(phone) for phone in TEL_PATTERN.findall(text)]
    social: dict[str, str] = {}
    for match in SOCIAL_URL_PATTERN.finditer(text):
        url = match.group(0).rstrip(".,;")
        if SOCIAL_SKIP.search(urlsplit(url).path + "/"):
            continue
        social.setdefault(_social_key(match.group(1).lower()), url)
    return WebsiteContacts(
        emails=unique_items(emails),
        phones=unique_items(phones),
        whatsapp_numbers=unique_items(whatsapp),
        social_links=social,
    )


def merge_contacts(*items: WebsiteContacts) -> WebsiteContacts:
    social: dict[str, str] = {}
    for item in items:
        for key, url in item.social_links.items():
            social.setdefault(key, url)
    return WebsiteContacts(
        emails=unique_items(email for item in items for email in item.emails),
        phones=unique_items(phone for item in items for phone in item.phones),
        whatsapp_numbers=unique_items(number for item in items for number in item.whatsapp_numbers),
        social_links=social,
    )


def find_contact_page(html: str, base_url: str) -> str | None:
    """First same-site link whose address mentions 'contact' (contacto, contact-us, ...)."""
    base_host = (urlsplit(base_url).hostname or "").removeprefix("www.")
    for href in CONTACT_LINK_PATTERN.findall(html or ""):
        url = urljoin(base_url, unescape(href.strip()))
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and (parts.hostname or "").removeprefix("www.") == base_host:
            return url
    return None
