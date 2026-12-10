"""Districts of Lima Metropolitana (Provincia de Lima) and their common aliases."""

import unicodedata

LIMA_DISTRICTS: tuple[str, ...] = (
    "Ancón", "Ate", "Barranco", "Breña", "Carabayllo", "Chaclacayo", "Chorrillos",
    "Cieneguilla", "Comas", "El Agustino", "Independencia", "Jesús María", "La Molina",
    "La Victoria", "Lima", "Lince", "Los Olivos", "Lurigancho", "Lurín",
    "Magdalena del Mar", "Miraflores", "Pachacámac", "Pucusana", "Pueblo Libre",
    "Puente Piedra", "Punta Hermosa", "Punta Negra", "Rímac", "San Bartolo", "San Borja",
    "San Isidro", "San Juan de Lurigancho", "San Juan de Miraflores", "San Luis",
    "San Martín de Porres", "San Miguel", "Santa Anita", "Santa María del Mar",
    "Santa Rosa", "Santiago de Surco", "Surquillo", "Villa El Salvador",
    "Villa María del Triunfo",
)

_ALIASES: dict[str, str] = {
    "cercado de lima": "Lima",
    "cercado": "Lima",
    "surco": "Santiago de Surco",
    "chosica": "Lurigancho",
    "magdalena": "Magdalena del Mar",
    "sjl": "San Juan de Lurigancho",
    "sjm": "San Juan de Miraflores",
    "smp": "San Martín de Porres",
    "ves": "Villa El Salvador",
    "vmt": "Villa María del Triunfo",
}


def _key(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(without_accents.casefold().split())


_LOOKUP: dict[str, str] = {_key(name): name for name in LIMA_DISTRICTS}
_LOOKUP.update({_key(alias): name for alias, name in _ALIASES.items()})


def resolve_lima_district(value: str) -> str | None:
    """Return the canonical district name, ignoring case, accents and extra spaces."""
    return _LOOKUP.get(_key(value))
