import re
import requests

from app.utils.distance import haversine_distance


NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"
PHOTON_SEARCH_URL = "https://photon.komoot.io/api/"
HEADERS = {
    "User-Agent": "MediRescue-Healthcare-App/1.0"
}
REQUEST_TIMEOUT = 6

# Geographic bounding box covering India (minLon, minLat, maxLon, maxLat)
INDIA_BBOX = (68.0, 6.5, 97.5, 37.5)
INDIA_PHOTON_BBOX = "68.0,6.5,97.5,37.5"

_PINCODE_RE = re.compile(r"\b([1-9][0-9]{5})\b")

# Common Indian address noise words that strict geocoders often fail to match
_NOISE_WORDS_RE = re.compile(
    r"\b("
    r"house\s*no\.?\s*[\w/-]+|"
    r"flat\s*no\.?\s*[\w/-]+|"
    r"plot\s*no\.?\s*[\w/-]+|"
    r"door\s*no\.?\s*[\w/-]+|"
    r"ward\s*no\.?\s*[\w/-]+|"
    r"h\.?no\.?\s*[\w/-]+|"
    r"society|soc\.?|apartment|apt\.?|apts\.?|residency|"
    r"enclave|complex|building|bldg\.?|tower|floor|block|"
    r"near|opp\.?|opposite|behind|beside|next\s+to|adjacent\s+to"
    r")\b",
    re.IGNORECASE,
)

# Common Indian address abbreviations -> expanded form for better matches
_ABBREVIATIONS = [
    (re.compile(r"\bwb\b", re.IGNORECASE), "West Bengal"),
    (re.compile(r"\bmh\b", re.IGNORECASE), "Maharashtra"),
    (re.compile(r"\bup\b", re.IGNORECASE), "Uttar Pradesh"),
    (re.compile(r"\btn\b", re.IGNORECASE), "Tamil Nadu"),
    (re.compile(r"\bka\b", re.IGNORECASE), "Karnataka"),
    (re.compile(r"\bgj\b", re.IGNORECASE), "Gujarat"),
    (re.compile(r"\brj\b", re.IGNORECASE), "Rajasthan"),
    (re.compile(r"\bjh\b", re.IGNORECASE), "Jharkhand"),
    (re.compile(r"\bbr\b", re.IGNORECASE), "Bihar"),
    (re.compile(r"\bhosp\.?\b", re.IGNORECASE), "Hospital"),
    (re.compile(r"\bstn\.?\b", re.IGNORECASE), "Station"),
    (re.compile(r"\bmkt\.?\b", re.IGNORECASE), "Market"),
    (re.compile(r"\bngr\.?\b", re.IGNORECASE), "Nagar"),
    (re.compile(r"\bsec\.?\b", re.IGNORECASE), "Sector"),
    (re.compile(r"(?<!\d)\brd\.?\b", re.IGNORECASE), "Road"),
    (re.compile(r"\bcol\.?\b", re.IGNORECASE), "Colony"),
    (re.compile(r"\bln\.?\b", re.IGNORECASE), "Lane"),
]

# Feature specificity ranking (higher = more precise)
_PRECISION_SCORES = {
    "house": 100,
    "building": 95,
    "hospital": 95,
    "clinic": 92,
    "doctors": 90,
    "pharmacy": 88,
    "amenity": 85,
    "bus_stop": 85,
    "station": 85,
    "railway": 85,
    "road": 80,
    "street": 80,
    "residential": 78,
    "neighbourhood": 75,
    "neighborhood": 75,
    "quarter": 72,
    "hamlet": 70,
    "suburb": 68,
    "locality": 68,
    "postcode": 65,
    "village": 55,
    "town": 42,
    "city": 35,
    "municipality": 35,
    "county": 25,
    "district": 22,
    "state_district": 20,
    "state": 10,
    "country": 1,
}


def is_in_india(latitude, longitude):
    """Return True if coordinates fall within India's bounding box."""
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        return False
    min_lon, min_lat, max_lon, max_lat = INDIA_BBOX
    return min_lat <= lat <= max_lat and min_lon <= lon <= max_lon


def _expand_abbreviations(query):
    expanded = query
    for pattern, replacement in _ABBREVIATIONS:
        expanded = pattern.sub(replacement, expanded)
    return re.sub(r"\s{2,}", " ", expanded).strip()


def _clean_query(query):
    """Strip noisy residential prefixes/suffixes while keeping place names intact."""
    cleaned = _expand_abbreviations(query)
    cleaned = _NOISE_WORDS_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s*,\s*", ", ", cleaned)
    cleaned = re.sub(r"(,\s*){2,}", ", ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip(" ,")


def _extract_tokens(text):
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(tok) >= 2 and tok != "india"
    }


def _build_viewbox(bias_lat, bias_lon, delta=0.25):
    """Create a tight Nominatim viewbox string around the given coordinate."""
    if bias_lat is None or bias_lon is None:
        return None
    if not is_in_india(bias_lat, bias_lon):
        return None
    left = bias_lon - delta
    top = bias_lat + delta
    right = bias_lon + delta
    bottom = bias_lat - delta
    return f"{left},{top},{right},{bottom}"


def _precision_label(feature_type, approximate):
    if approximate:
        return "Closest area"
    score = _PRECISION_SCORES.get((feature_type or "").lower(), 40)
    if score >= 85:
        return "Exact place"
    if score >= 68:
        return "Street / Area"
    if score >= 60:
        return "PIN code"
    return "City / Town"


def _score_result(item, query_tokens, bias_lat, bias_lon):
    """Rank candidate matches by token overlap, feature specificity, and proximity."""
    display_tokens = _extract_tokens(item["display_name"])
    overlap_ratio = (
        len(query_tokens & display_tokens) / max(len(query_tokens), 1)
        if query_tokens
        else 0.0
    )
    specificity = _PRECISION_SCORES.get((item.get("feature_type") or "").lower(), 40)
    approx_penalty = -45 if item.get("approximate") else 0

    proximity_bonus = 0.0
    if bias_lat is not None and bias_lon is not None and is_in_india(bias_lat, bias_lon):
        dist_km = haversine_distance(bias_lat, bias_lon, item["lat"], item["lon"])
        # Smoothly reward local matches within ~50 km
        proximity_bonus = max(0.0, 20.0 - (dist_km / 2.5))

    return (overlap_ratio * 80.0) + (specificity * 0.5) + proximity_bonus + approx_penalty


def _dedupe_and_rank(items, query, limit, bias_lat=None, bias_lon=None):
    query_tokens = _extract_tokens(_expand_abbreviations(query))
    best_by_key = {}
    for item in items:
        key = (round(item["lat"], 4), round(item["lon"], 4))
        score = _score_result(item, query_tokens, bias_lat, bias_lon)
        item["_score"] = score
        existing = best_by_key.get(key)
        if not existing or score > existing["_score"]:
            best_by_key[key] = item

    ranked = sorted(best_by_key.values(), key=lambda x: x["_score"], reverse=True)
    cleaned_results = []
    for item in ranked[:limit]:
        out = {
            "display_name": item["display_name"],
            "lat": item["lat"],
            "lon": item["lon"],
            "approximate": item.get("approximate", False),
            "matched_query": item.get("matched_query", query),
            "precision": _precision_label(item.get("feature_type"), item.get("approximate", False)),
        }
        cleaned_results.append(out)
    return cleaned_results


def _search_nominatim(query, limit=5, bias_lat=None, bias_lon=None, approximate=False, matched_query=None):
    params = {
        "q": query,
        "format": "json",
        "countrycodes": "in",
        "accept-language": "en",
        "limit": limit,
        "addressdetails": 1,
        "dedupe": 1,
    }
    viewbox = _build_viewbox(bias_lat, bias_lon)
    if viewbox:
        params["viewbox"] = viewbox
        params["bounded"] = 0

    try:
        response = requests.get(
            NOMINATIM_SEARCH_URL,
            params=params,
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()

        results = []
        for item in payload:
            try:
                lat = float(item["lat"])
                lon = float(item["lon"])
            except (KeyError, TypeError, ValueError):
                continue

            if not is_in_india(lat, lon):
                continue

            address = item.get("address") or {}
            country_code = str(address.get("country_code", "")).lower()
            if country_code and country_code != "in":
                continue

            feature_type = item.get("addresstype") or item.get("type") or item.get("class") or ""
            results.append(
                {
                    "display_name": item.get("display_name", query),
                    "lat": round(lat, 6),
                    "lon": round(lon, 6),
                    "approximate": approximate,
                    "matched_query": matched_query or query,
                    "feature_type": feature_type,
                }
            )
        return results
    except Exception:
        return []


def _format_photon_name(properties, fallback):
    parts = []
    for key in ("name", "street", "district", "locality", "suburb", "city", "county", "state", "postcode", "country"):
        val = properties.get(key)
        if val and str(val) not in parts:
            parts.append(str(val))
    return ", ".join(parts) if parts else fallback


def _search_photon(query, limit=5, bias_lat=None, bias_lon=None, approximate=False, matched_query=None):
    # Fetch extra results so we still have enough after filtering strictly to India
    params = {
        "q": query,
        "limit": max(limit * 3, 10),
        "lang": "en",
        "bbox": INDIA_PHOTON_BBOX,
    }
    if bias_lat is not None and bias_lon is not None and is_in_india(bias_lat, bias_lon):
        params["lat"] = bias_lat
        params["lon"] = bias_lon

    try:
        response = requests.get(
            PHOTON_SEARCH_URL,
            params=params,
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
        features = payload.get("features", [])

        results = []
        for feat in features:
            geom = feat.get("geometry") or {}
            coords = geom.get("coordinates") or []
            if len(coords) < 2:
                continue
            try:
                lon = float(coords[0])
                lat = float(coords[1])
            except (TypeError, ValueError):
                continue

            if not is_in_india(lat, lon):
                continue

            props = feat.get("properties") or {}
            country_code = str(props.get("countrycode", "")).upper()
            country_name = str(props.get("country", "")).lower()
            if country_code:
                if country_code != "IN":
                    continue
            elif country_name and country_name != "india":
                continue

            feature_type = props.get("osm_value") or props.get("type") or ""
            results.append(
                {
                    "display_name": _format_photon_name(props, query),
                    "lat": round(lat, 6),
                    "lon": round(lon, 6),
                    "approximate": approximate,
                    "matched_query": matched_query or query,
                    "feature_type": feature_type,
                }
            )
            if len(results) >= limit:
                break
        return results
    except Exception:
        return []


def geocode_location(query, limit=5, bias_lat=None, bias_lon=None):
    """
    Search strictly inside India for full street addresses, housing societies,
    hospitals, landmarks, PIN codes, and cities. Combines Nominatim + Photon
    and ranks matches by query overlap, feature precision, and proximity.
    """

    query = (query or "").strip()
    if len(query) < 2:
        return []

    expanded_query = _expand_abbreviations(query)

    # 1. Combine exact results from BOTH Nominatim (countrycodes=in) and Photon (IN-filtered)
    candidates = []
    candidates.extend(
        _search_nominatim(expanded_query, limit=limit, bias_lat=bias_lat, bias_lon=bias_lon, approximate=False)
    )
    candidates.extend(
        _search_photon(expanded_query, limit=limit, bias_lat=bias_lat, bias_lon=bias_lon, approximate=False)
    )
    if candidates:
        return _dedupe_and_rank(candidates, expanded_query, limit, bias_lat, bias_lon)

    # 2. Cleaned query (removes noise words like "society", "apartment", "near", etc.)
    cleaned = _clean_query(query)
    if cleaned and cleaned.lower() != expanded_query.lower() and len(cleaned) >= 3:
        candidates.extend(
            _search_nominatim(
                cleaned, limit=limit, bias_lat=bias_lat, bias_lon=bias_lon, approximate=False, matched_query=cleaned
            )
        )
        candidates.extend(
            _search_photon(
                cleaned, limit=limit, bias_lat=bias_lat, bias_lon=bias_lon, approximate=False, matched_query=cleaned
            )
        )
        if candidates:
            return _dedupe_and_rank(candidates, cleaned, limit, bias_lat, bias_lon)

    # 3. Progressive comma fallback: e.g. "narayani vihar society, gopalpur, asansol"
    #    -> "gopalpur, asansol" -> "asansol"
    raw_parts = [_expand_abbreviations(p.strip()) for p in query.split(",") if p.strip()]
    for start_idx in range(1, len(raw_parts)):
        sub_query = ", ".join(raw_parts[start_idx:])
        if len(sub_query) < 3:
            continue

        candidates.extend(
            _search_nominatim(
                sub_query,
                limit=limit,
                bias_lat=bias_lat,
                bias_lon=bias_lon,
                approximate=True,
                matched_query=sub_query,
            )
        )
        candidates.extend(
            _search_photon(
                sub_query,
                limit=limit,
                bias_lat=bias_lat,
                bias_lon=bias_lon,
                approximate=True,
                matched_query=sub_query,
            )
        )
        if candidates:
            return _dedupe_and_rank(candidates, sub_query, limit, bias_lat, bias_lon)

    # 4. Indian 6-digit PIN code fallback if present in address
    pin_match = _PINCODE_RE.search(query)
    if pin_match:
        pin = pin_match.group(1)
        candidates.extend(
            _search_nominatim(
                pin,
                limit=limit,
                bias_lat=bias_lat,
                bias_lon=bias_lon,
                approximate=True,
                matched_query=f"PIN {pin}",
            )
        )
        if candidates:
            return _dedupe_and_rank(candidates, pin, limit, bias_lat, bias_lon)

    # 5. Last-resort fallback for single-line space-separated addresses without commas
    if len(raw_parts) == 1:
        words = cleaned.split()
        if len(words) > 2:
            tail_query = " ".join(words[-2:])
            candidates.extend(
                _search_nominatim(
                    tail_query,
                    limit=limit,
                    bias_lat=bias_lat,
                    bias_lon=bias_lon,
                    approximate=True,
                    matched_query=tail_query,
                )
            )
            candidates.extend(
                _search_photon(
                    tail_query,
                    limit=limit,
                    bias_lat=bias_lat,
                    bias_lon=bias_lon,
                    approximate=True,
                    matched_query=tail_query,
                )
            )
            if candidates:
                return _dedupe_and_rank(candidates, tail_query, limit, bias_lat, bias_lon)

    return []


def geocode_best(query, bias_lat=None, bias_lon=None):
    """Return the top Indian geocoding match for a location string, or None."""
    results = geocode_location(query, limit=1, bias_lat=bias_lat, bias_lon=bias_lon)
    return results[0] if results else None


def reverse_geocode(latitude, longitude):
    """Resolve Indian latitude/longitude coordinates into a precise readable address."""

    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        return None

    if not is_in_india(lat, lon):
        return None

    try:
        response = requests.get(
            NOMINATIM_REVERSE_URL,
            params={
                "lat": lat,
                "lon": lon,
                "format": "json",
                "accept-language": "en",
                "addressdetails": 1,
                "zoom": 18,
            },
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        item = response.json()

        address = item.get("address") or {}
        country_code = str(address.get("country_code", "")).lower()
        if country_code and country_code != "in":
            return None

        display_name = item.get("display_name")
        if not display_name:
            return None

        return {
            "display_name": display_name,
            "lat": round(lat, 6),
            "lon": round(lon, 6),
        }

    except Exception:
        return None
