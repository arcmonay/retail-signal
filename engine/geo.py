import math
import unicodedata

# Municipalities used when a row has a city but no coordinates.
# This filters locations the user or a feed already named. It is not a store list
# and it does not imply stock.
GREATER_MONTREAL = {
    "montreal",
    "montréal",
    "laval",
    "longueuil",
    "brossard",
    "terrebonne",
    "repentigny",
    "saint-lambert",
    "st-lambert",
    "boucherville",
    "dollard-des-ormeaux",
    "pointe-claire",
    "dorval",
    "lasalle",
    "la salle",
    "westmount",
    "verdun",
    "saint-laurent",
    "st-laurent",
    "anjou",
    "saint-leonard",
    "saint-léonard",
    "st-leonard",
    "montreal-nord",
    "montréal-nord",
    "chateauguay",
    "châteauguay",
    "candiac",
    "sainte-julie",
    "ste-julie",
    "varennes",
    "blainville",
    "boisbriand",
    "mirabel",
    "deux-montagnes",
    "rosemere",
    "rosemère",
    "kirkland",
    "beaconsfield",
    "lachine",
    "saint-hubert",
    "st-hubert",
    "greenfield park",
    "cote-saint-luc",
    "côte-saint-luc",
    "mount royal",
    "mont-royal",
    "pierrefonds",
    "roxboro",
    "sainte-catherine",
    "delson",
    "saint-constant",
    "sainte-therese",
    "sainte-thérèse",
    "bois-des-filion",
    "lorraine",
    "mascouche",
}


def fold(value: str | None) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKD", value.strip().lower())
    return "".join(char for char in text if not unicodedata.combining(char))


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def in_area(
    *,
    lat: float | None,
    lng: float | None,
    city: str | None,
    center_lat: float,
    center_lng: float,
    radius_km: float,
) -> bool | None:
    """True, False, or None when the row has no location to test."""
    if lat is not None and lng is not None:
        return haversine_km(center_lat, center_lng, lat, lng) <= radius_km
    folded = fold(city)
    if not folded:
        return None
    return folded in {fold(name) for name in GREATER_MONTREAL}
