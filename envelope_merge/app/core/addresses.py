#!/usr/bin/env python3
"""Turn raw one-line addresses into the a1..a7 lines that merge_envelopes.py reads.

usage: clean_addresses.py raw.csv [-o addresses_clean.csv]
         [--name-cols "FirstName,LastName"] [--address-col Address]
         [--country-col NAME_OR_INDEX] [--omit-country FR ...] [--debug]
Columns are found automatically for FirstName/LastName/Address/CountryCode (or the older
First Name/Last Name/Location layout).

Parsing is done by libpostal (pip install postal). Everything else is static tables below.
Rows that need a human look get a reason in the `review` column and are listed at the end.
"""
import csv, io, re, sys

# ISO country codes mapped to French postal country names
COUNTRIES_FR = {
    "GB": "ROYAUME-UNI", "US": "ÉTATS-UNIS", "FR": "FRANCE", "DE": "ALLEMAGNE",
    "ES": "ESPAGNE", "IT": "ITALIE", "BE": "BELGIQUE", "CH": "SUISSE",
    "NL": "PAYS-BAS", "IE": "IRLANDE", "PT": "PORTUGAL", "CA": "CANADA",
    "AU": "AUSTRALIE", "AT": "AUTRICHE", "LU": "LUXEMBOURG", "SE": "SUÈDE",
    "NO": "NORVÈGE", "DK": "DANEMARK", "PL": "POLOGNE", "GR": "GRÈCE", "JP": "JAPON",
}

# other spellings seen in source data (lower case, separated by |) -> ISO code.
# The ISO code itself and the French name are added automatically.
ALIASES = {
    "GB": "uk|u.k.|great britain|united kingdom|england|scotland|wales|northern ireland",
    "US": "usa|u.s.|u.s.a.|united states|united states of america|america",
    "FR": "france", "DE": "ger|germany|deutschland", "ES": "spain|españa",
    "IT": "italy|italia", "BE": "belgium|belgië", "CH": "switzerland|schweiz",
    "NL": "netherlands|the netherlands|holland|nederland", "IE": "ireland|eire",
    "PT": "portugal", "CA": "can|canada", "AU": "aus|australia", "AT": "austria|österreich",
    "LU": "luxembourg", "SE": "sweden|sverige", "NO": "norway|norge", "DK": "denmark|danmark",
    "PL": "poland|polska", "GR": "greece", "JP": "japan",
}
NAME_TO_CODE = {}
for _code, _fr in COUNTRIES_FR.items():
    for _n in [_code.lower(), _fr.lower()] + ALIASES.get(_code, "").split("|"):
        if _n:
            NAME_TO_CODE[_n] = _code

# --- layouts -------------------------------------------------------------------------------
CITY_STATE_POST = {"US", "CA", "AU"}            # "City ST postcode"
POST_CITY = {"DE", "AT", "CH", "FR", "ES", "IT", "NL", "BE", "LU", "PT", "SE", "NO", "DK", "PL", "GR"}
UK_STYLE = {"GB", "IE"}                         # locality / town / county / postcode on own lines
# JP is handled like CITY_STATE_POST and always flagged for review

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
CA_PROVINCES = {
    "AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba", "NB": "New Brunswick",
    "NL": "Newfoundland and Labrador", "NS": "Nova Scotia", "NT": "Northwest Territories",
    "NU": "Nunavut", "ON": "Ontario", "PE": "Prince Edward Island", "QC": "Quebec",
    "SK": "Saskatchewan", "YT": "Yukon",
}
AU_STATES = {
    "ACT": "Australian Capital Territory", "NSW": "New South Wales", "NT": "Northern Territory",
    "QLD": "Queensland", "SA": "South Australia", "TAS": "Tasmania", "VIC": "Victoria",
    "WA": "Western Australia",
}
REGIONS = {"US": US_STATES, "CA": CA_PROVINCES, "AU": AU_STATES}
NOT_A_COUNTY = {"england", "scotland", "wales", "northern ireland", "uk", "united kingdom", "great britain"}

STREET_LABELS = {"house_number", "road", "unit", "level", "staircase", "entrance", "near"}
HANDLED = STREET_LABELS | {"po_box", "suburb", "city_district", "city", "island", "state",
                           "state_district", "country_region", "postcode", "country", "house"}


# --- helpers -------------------------------------------------------------------------------
def resolve_country(text):
    t = re.sub(r"\s+", " ", (text or "").strip().strip(".").lower())
    return NAME_TO_CODE.get(t) or NAME_TO_CODE.get(t.replace(".", ""))


STREET_ABBR = {"st", "st.", "dr", "dr.", "rd", "rd.", "ave", "ave.", "ln", "ct", "blvd", "pl", "str", "str."}


def smart_title(s):
    s = re.sub(r"\s+", " ", s).strip()
    if (s.isupper() and len(s) > 3) or s.islower():
        s = s.title()
        s = re.sub(r"\bPo Box\b", "PO Box", s)
        s = re.sub(r"\b(Ne|Nw|Se|Sw)\b", lambda m: m.group(1).upper(), s)
        s = re.sub(r"(\d)(St|Nd|Rd|Th)\b", lambda m: m.group(1) + m.group(2).lower(), s)
    return s


def restore_case(original, comps):
    """libpostal lower-cases its output; find each component in the original text again."""
    low, pos, out = original.lower(), 0, []
    for value, label in comps:
        i = low.find(value, pos)
        if i < 0:
            i = low.find(value)
        if i >= 0:
            text, pos = original[i:i + len(value)], i + len(value)
        else:
            text = value
        text = re.sub(r"\s+", " ", text).strip()
        if label not in ("house_number", "unit", "postcode"):
            text = smart_title(text)
        if label == "road":
            text = " ".join(w.capitalize() if w in STREET_ABBR else w for w in text.split())
        out.append((label, text))
    return out


def fix_postcode(code, pc):
    pc = pc.upper().strip()
    patterns = {"GB": r"([A-Z0-9]{2,4})\s*(\d[A-Z]{2})", "CA": r"([A-Z]\d[A-Z])\s*(\d[A-Z]\d)",
                "NL": r"(\d{4})\s*([A-Z]{2})"}
    if code in patterns:
        m = re.fullmatch(patterns[code], pc)
        if m:
            return f"{m[1]} {m[2]}"
    return pc


def region_abbr(code, value):
    table = REGIONS.get(code)
    if not table or not value:
        return None
    v = value.strip(". ").lower()
    for abbr, name in table.items():
        if v == abbr.lower() or v == name.lower() or (abbr == "QC" and v == "québec"):
            return abbr
    return None


def split_trailing_region(code, city):
    """'Pahrump Nevada' -> ('Pahrump', 'NV') when the comma was missing."""
    table = REGIONS.get(code, {})
    low = city.lower()
    for abbr, name in sorted(table.items(), key=lambda kv: -len(kv[1])):
        if low.endswith(" " + name.lower()):
            return city[: -len(name)].strip(" ,"), abbr
    return city, None


POSTCODE_PATTERNS = {   # distinctive formats: found by regex before libpostal sees the text
    "GB": (r"\b([A-Z]{1,2}\d[A-Z\d]?)\s*(\d)\s*([A-Z]{2})\b", lambda m: f"{m[1].upper()} {m[2]}{m[3].upper()}"),
    "CA": (r"\b([A-Z]\d[A-Z])\s*(\d[A-Z]\d)\b", lambda m: f"{m[1].upper()} {m[2].upper()}"),
    "NL": (r"\b(\d{4})\s*([A-Z]{2})\b", lambda m: f"{m[1]} {m[2].upper()}"),
}
STREET_TYPES = {"st", "street", "rd", "road", "ave", "avenue", "ln", "lane", "dr", "drive", "cl",
                "close", "ct", "court", "pl", "place", "cres", "crescent", "ter", "terrace"}
BUILDING = re.compile(r"\b(house|cottage|cottages|farm|lodge|court|hall|manor|barn|villa|mill|"
                      r"rectory|chambers|building|apartments?|flats?|annexe)\b", re.I)


def extract_postcode(code, text):
    spec = POSTCODE_PATTERNS.get(code)
    found = list(re.finditer(spec[0], text, re.I)) if spec else []
    if not found:
        return "", text
    m = found[-1]
    rest = re.sub(r"\s+", " ", text[:m.start()] + " " + text[m.end():])
    return spec[1](m), re.sub(r"\s+,", ",", rest).strip(" ,")


def split_chunks(raw):
    """Double spaces separate components, but 'Church  St' is one street: re-join street types."""
    chunks = [c.strip() for c in re.split(r"\s{2,}", raw) if c.strip()]
    merged = []
    for c in chunks:
        if merged and c.lower().rstrip(".") in STREET_TYPES:
            merged[-1] += " " + c
        else:
            merged.append(c)
    return merged


def parse(text, code):
    from postal.parser import parse_address     # libpostal
    kw = {"country": code.lower()} if code else {}
    return parse_address(text, **kw)


# --- one address ---------------------------------------------------------------------------
def build(name, raw, country_hint, omit_country, debug=False, layout="builtin"):
    review = []
    code = resolve_country(country_hint)

    raw = raw.strip()
    if name and raw.lower().startswith(name.lower()):            # "Christine Morgan Breitestraße 26 ..."
        raw = raw[len(name):].lstrip(" ,;-")
    raw = ", ".join(split_chunks(raw))                           # double spaces were the separators
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if parts and resolve_country(parts[-1]) and (len(parts) > 1):   # trailing country in the text
        code = code or resolve_country(parts[-1])
        parts = parts[:-1]
    if parts and not resolve_country(parts[-1]):                 # country glued on: "... V9B 0R9 Canada"
        low = parts[-1].lower()
        for nm in sorted(NAME_TO_CODE, key=len, reverse=True):
            if len(nm) > 3 and low.endswith(" " + nm):
                code = code or NAME_TO_CODE[nm]
                parts[-1] = parts[-1][: -len(nm)].strip(" ,")
                break
    text = ", ".join(parts)
    postcode_pre, text = extract_postcode(code, text)

    comps = restore_case(text, parse(text, code))
    if debug:
        print("   ", text, "->", comps, file=sys.stderr)

    if not code:
        for label, value in comps:
            if label == "country" and resolve_country(value):
                code = resolve_country(value)
    if not code:
        review.append("country not recognised")

    street, venue, pobox, locality, city, region, postcode = [], [], [], [], "", "", ""
    hn, rd, extra = [], [], []
    for label, value in comps:
        if label in STREET_LABELS:
            street.append(value)
            {"house_number": hn, "road": rd}.get(label, extra).append(value)
        elif label == "house":
            venue.append(value)
            if not BUILDING.search(value):
                review.append(f"check '{value}' (building name or note?)")
        elif label == "po_box":
            pobox.append(value)
        elif label in ("suburb", "city_district"):
            locality.append(value)
        elif label in ("city", "island"):
            city = f"{city} {value}".strip()
        elif label in ("state", "state_district", "country_region"):
            region = region or value
        elif label == "postcode":
            postcode = postcode_pre or value
        elif label not in HANDLED:
            review.append(f"unparsed {label}: {value}")

    if code in REGIONS:
        if not region and city:
            city, found = split_trailing_region(code, city)
            region = found or ""
        abbr = region_abbr(code, region)
        if abbr:
            region = abbr
        elif region:
            review.append(f"unknown region '{region}'")
        else:
            review.append("no state/province")
    if code in UK_STYLE and region.lower() in NOT_A_COUNTY:
        region = ""
    if not city and locality:
        city = locality.pop()
    elif locality and code not in UK_STYLE:
        review.append("dropped locality: " + ", ".join(locality)); locality = []
    if not city:
        review.append("no city")
    postcode = postcode_pre or postcode
    if not postcode:
        review.append("no postcode")
    else:
        postcode = fix_postcode(code, postcode)
    if not street and not pobox:
        review.append("no street")
    if sum(1 for l, _ in comps if l == "road") > 1:
        review.append("several street names")

    oc_done = False
    if layout == "opencage" and code in COUNTRIES_FR:
        from . import oc_layout
        parts = {"house": " ".join(venue + pobox), "house_number": " ".join(hn),
                 "road": " ".join(rd + extra), "suburb": " ".join(locality), "city": city,
                 "postcode": postcode, "country": "" if code in omit_country else COUNTRIES_FR[code]}
        parts["state_code" if code in REGIONS else "county" if code in UK_STYLE else "state"] = region
        lines, oc_done = oc_layout.format_address(code, parts), True
    else:
        lines = venue + ([" ".join(street)] if street else []) + pobox
        if code in CITY_STATE_POST or code == "JP":
            lines.append(" ".join(x for x in (city, region, postcode) if x))
        elif code in POST_CITY:
            lines.append(" ".join(x for x in (postcode, city) if x))
        elif code in UK_STYLE:
            lines += locality + [city] + ([region] if region else []) + ([postcode] if postcode else [])
        else:                                        # unknown layout: generic, flagged
            lines.append(" ".join(x for x in (postcode, city, region) if x))
            if code:
                review.append("no layout rule for this country")
        if code == "JP":
            review.append("JP layout unverified")

    if oc_done or code in omit_country:
        pass
    elif code:
        lines.append(COUNTRIES_FR[code])
    else:
        lines.append((country_hint or "").upper())

    if re.search(r"[()]", name):
        review.append("name contains brackets")
    full = [name] + [l for l in lines if l]
    if len(full) > 7:
        review.append(f"{len(full)} lines (max 7)")
    return full[:7] + [""] * (7 - len(full[:7])), "; ".join(dict.fromkeys(review)), code or ""




# --- csv ----------------------------------------------------------------------------------
def clean_csv_text(text, omit_country=(), layout="builtin"):
    """Raw CSV text (FirstName,LastName,Address,CountryCode or the older Location layout) -> rows."""
    f = io.StringIO(text)
    sample = f.readline(); f.seek(0)
    delim = max(";,\t", key=sample.count)
    rows = list(csv.reader(f, delimiter=delim))
    header, rows = rows[0], [r for r in rows[1:] if any(c.strip() for c in r)]
    clean = [h.strip() for h in header]

    def pick(*candidates):
        for c in candidates:
            if c in clean:
                return clean.index(c)
        return None
    name_idx = [pick("FirstName", "First Name"), pick("LastName", "Last Name")]
    addr_idx = pick("Address", "Location")
    ctry_idx = pick("CountryCode", "Country Code", "Country")
    if None in name_idx or addr_idx is None:
        raise ValueError(f"Could not find name/address columns in header: {clean}")
    out = []
    for n, r in enumerate(rows, 1):
        r = r + [""] * (len(header) - len(r))
        name = " ".join(r[i].strip() for i in name_idx if r[i].strip())
        lines, review, iso = build(name, r[addr_idx], r[ctry_idx] if ctry_idx is not None else "",
                                   set(omit_country), False, layout)
        out.append({"n": n, "lines": [l for l in lines if l], "country": iso, "review": review,
                    "source": r[addr_idx].strip()})
    return out, {"name": [clean[i] for i in name_idx], "address": clean[addr_idx],
                 "country": clean[ctry_idx] if ctry_idx is not None else None}
