"""Small rules about public contacts shared by scoring, normalization and enrichment."""

import re
from urllib.parse import urlsplit

# Links that businesses register as their "website" but are not a site of their own.
PROFILE_HOSTS = {
    "facebook.com": "facebook", "fb.com": "facebook", "instagram.com": "instagram", "tiktok.com": "tiktok",
    "youtube.com": "youtube", "linktr.ee": "linktree", "wa.me": "whatsapp", "whatsapp.com": "whatsapp",
    "twitter.com": "x", "x.com": "x", "drive.google.com": "google", "maps.google.com": "google",
    "business.google.com": "google", "plus.google.com": "google", "goo.gl": "google",
    "g.page": "google", "g.co": "google", "wa.link": "whatsapp", "walink.co": "whatsapp", "w.app": "whatsapp",
    "beacons.ai": "linktree", "atom.bio": "linktree",
}
GOOGLE_LISTING = re.compile(r"(www\.)?google\.[a-z.]+/(search|maps)")


def profile_network(url: str | None) -> str | None:
    """'facebook', 'whatsapp'... when the link is a profile or chat, None when it may be a real site."""
    if not url:
        return None
    try:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if GOOGLE_LISTING.match(host + parts.path):
        return "google"
    return next((name for known, name in PROFILE_HOSTS.items() if host == known or host.endswith("." + known)), None)


def is_social_profile(url: str | None) -> bool:
    return profile_network(url) is not None


def whatsapp_number(raw: str) -> str | None:
    """Digits for wa.me (e.g. '51987654321') when the number is a Peruvian mobile; else None."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("0051"):
        digits = digits[4:]
    elif digits.startswith("51") and len(digits) == 11:
        digits = digits[2:]
    if len(digits) == 9 and digits.startswith("9") and digits != "999999999":  # filler, not a number
        return "51" + digits
    return None
