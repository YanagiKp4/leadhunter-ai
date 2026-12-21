"""Tell independent businesses apart from chains, franchises and big companies.

Chains (banks, supermarkets, fast food franchises, fuel stations...) already have marketing
teams and websites, so they are poor prospects for a freelance web seller. Signals used:

1. Brand tags of the source (OpenStreetMap ``brand``/``brand:wikidata``, Overture ``brand``).
2. A list of chains and big companies that operate in Peru, matched on the name, brand or operator.
3. Categories that are almost always corporate (banks, ATMs, fuel stations, supermarkets...).
4. The same name at several places in one search (branches).
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

# Categories (OSM shop/amenity values) that are almost never an independent small business.
CORPORATE_CATEGORIES = frozenset({
    "bank", "atm", "bureau_de_change", "money_transfer", "payment_centre", "fuel", "charging_station",
    "supermarket", "department_store", "mall", "wholesale", "car", "telecommunication", "mobile_phone_operator",
    "post_office", "cinema", "casino",
})

# Chains, franchises and large companies in Peru (normalized: lowercase, no accents, no punctuation).
KNOWN_CHAINS = frozenset({
    # banks, cajas, financieras, payments
    "bcp", "banco de credito", "agente bcp", "interbank", "agente interbank", "bbva", "agente bbva",
    "scotiabank", "agente scotiabank", "banco de la nacion", "agente banco de la nacion", "banbif",
    "banco pichincha", "banco falabella", "banco ripley", "mibanco", "caja huancayo", "caja arequipa",
    "caja piura", "caja cusco", "caja trujillo", "caja sullana", "caja ica", "caja municipal",
    "compartamos", "financiera confianza", "financiera oh", "kasnet", "western union", "moneygram",
    "pagoefectivo", "globokas", "full carga",
    # supermarkets, convenience, department stores, home improvement
    "plaza vea", "tottus", "metro", "wong", "vivanda", "makro", "mass", "tambo", "tambo+", "oxxo",
    "listo", "repshop", "mimarket", "precio uno", "ripley", "saga falabella", "falabella", "oechsle",
    "paris", "sodimac", "promart", "cassinelli", "hiraoka", "curacao", "efe", "la curacao",
    "coolbox", "tai loy", "topitop", "bata", "platanitos", "payless", "real plaza",
    "mega plaza", "open plaza", "jockey plaza", "plaza norte", "minka",
    # fuel
    "primax", "repsol", "pecsa", "petroperu", "petro peru", "shell", "mobil", "puma energy", "energigas",
    "petrocentro", "herco",
    # pharmacies, labs, clinics, insurers
    "inkafarma", "mifarma", "boticas y salud", "boticas peru", "arcangel", "botica arcangel",
    "fasa", "farmacias universal", "hogar y salud", "suiza lab", "laboratorio roe", "blufstein",
    "clinica internacional", "clinica ricardo palma", "clinica san pablo", "clinica delgado",
    "sanna", "auna", "oncosalud", "pacifico seguros", "rimac seguros", "la positiva", "mapfre", "essalud",
    # fast food, restaurants, coffee chains
    "kfc", "mcdonalds", "mc donalds", "burger king", "bembos", "pizza hut", "papa johns", "dominos",
    "little caesars", "starbucks", "popeyes", "norkys", "rokys", "pardos chicken", "china wok",
    "subway", "dunkin", "juan valdez", "tanta", "la lucha", "madam tusan", "chilis",
    "fridays", "tgi fridays", "papachos", "chinawok",
    "dennys", "carls jr", "la baguette", "don belisario", "punto azul", "segundo muelle",
    "embarcadero 41", "cinnabon", "krispy kreme", "pinkberry", "helados d onofrio", "d onofrio",
    "la rosa nautica", "pasquale", "buffalo wings",
    # telecom, couriers, cinemas, gyms, other big chains
    "claro", "movistar", "entel", "bitel", "serpost", "olva", "olva courier", "dhl",
    "cineplanet", "cinemark", "cinepolis", "uvk", "smart fit", "bodytech", "sportlife", "gold s gym",
    "marathon", "adidas", "nike", "puma store", "samsung", "lg", "huawei", "xiaomi", "apple",
    "la casa del alfajor", "starbucks coffee", "kfc peru", "renzo costa",
})

# Short or common words that are only treated as a chain when the name starts with them.
STARTS_ONLY = frozenset({
    "metro", "mass", "listo", "paris", "efe", "claro", "lg", "apple", "nike", "minka", "fasa", "shell",
    "mobil", "marathon", "wong", "tambo", "tanta", "olva", "bata", "estilos",
})

REPEATED_NAME_EXCLUDE = 3  # same name at 3+ places in one search: branches of a chain
REPEATED_NAME_PENALIZE = 2
CHAIN_SCORE_PENALTY = 40


@dataclass(frozen=True, slots=True)
class ChainVerdict:
    is_chain: bool
    reason: str | None = None


def normalize_name(value: object) -> str:
    if not isinstance(value, str):
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    plain = "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()
    plain = plain.replace("'", "").replace("’", "")
    return " ".join(re.sub(r"[^a-z0-9+]+", " ", plain).split())


def _matches_chain(text: str) -> str | None:
    if not text:
        return None
    padded = f" {text} "
    for chain in KNOWN_CHAINS:
        if text == chain or text.startswith(chain + " "):
            return chain
        if chain not in STARTS_ONLY and len(chain) >= 4 and f" {chain} " in padded:
            return chain
    return None


def name_counts(records: Iterable[Mapping[str, object]]) -> Counter:
    return Counter(normalize_name(record.get("name")) for record in records if record.get("name"))


def classify(record: Mapping[str, object], counts: Counter | None = None) -> ChainVerdict:
    """Decide whether a discovery record looks like a chain, franchise or big company."""
    category = str(record.get("category") or "").lower()
    if category in CORPORATE_CATEGORIES:
        return ChainVerdict(True, f"Rubro corporativo ({category}): suele ser una empresa grande o cadena.")
    if record.get("brand_wikidata"):
        return ChainVerdict(True, "La fuente la identifica como parte de una marca registrada (cadena).")
    for field in ("brand", "name", "operator"):
        chain = _matches_chain(normalize_name(record.get(field)))
        if chain:
            return ChainVerdict(True, f"Coincide con una cadena o empresa grande conocida ({chain}).")
    if record.get("brand"):
        return ChainVerdict(True, "La fuente le asigna una marca (brand): probablemente es una cadena.")
    repeated = (counts or Counter()).get(normalize_name(record.get("name")), 0)
    if repeated >= REPEATED_NAME_EXCLUDE:
        return ChainVerdict(True, f"El mismo nombre aparece en {repeated} locales: parece una cadena.")
    return ChainVerdict(False)


def possible_branches(record: Mapping[str, object], counts: Counter) -> int:
    """How many places share this name when it is 2 (not enough to call it a chain)."""
    repeated = counts.get(normalize_name(record.get("name")), 0)
    return repeated if REPEATED_NAME_PENALIZE <= repeated < REPEATED_NAME_EXCLUDE else 0
