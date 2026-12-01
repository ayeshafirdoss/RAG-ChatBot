"""Split caller IDs into E.164 country code + national number for vendor APIs."""

from __future__ import annotations

import logging
import os
from typing import Optional, Tuple

try:
    import phonenumbers
    from phonenumbers import NumberParseException
except ImportError:  # pragma: no cover - runtime guard for missing dependency
    phonenumbers = None  # type: ignore[assignment]
    NumberParseException = Exception  # type: ignore[assignment,misc]

logger = logging.getLogger(__name__)

_DEFAULT_REGION = (os.getenv("DEFAULT_PHONE_REGION") or "").strip().upper()

# Longest-match country prefixes used when phonenumbers is missing/unavailable.
# Values are (min_national_digits, max_national_digits). Prefer 3-digit CCs first
# via sorted(..., reverse=True) in _prefix_split.
_COUNTRY_PREFIXES: Tuple[Tuple[str, int, int], ...] = (
    # --- 3-digit (Africa / Middle East / Europe / Asia) ---
    ("353", 7, 11),  # Ireland
    ("351", 9, 9),   # Portugal
    ("352", 8, 11),  # Luxembourg
    ("354", 7, 9),   # Iceland
    ("355", 8, 10),  # Albania
    ("356", 8, 8),   # Malta
    ("357", 8, 8),   # Cyprus
    ("358", 6, 12),  # Finland
    ("359", 8, 10),  # Bulgaria
    ("370", 8, 8),   # Lithuania
    ("371", 8, 8),   # Latvia
    ("372", 7, 8),   # Estonia
    ("373", 8, 8),   # Moldova
    ("374", 8, 8),   # Armenia
    ("375", 9, 10),  # Belarus
    ("376", 6, 9),   # Andorra
    ("377", 8, 9),   # Monaco
    ("378", 6, 10),  # San Marino
    ("380", 9, 9),   # Ukraine
    ("381", 8, 10),  # Serbia
    ("382", 8, 8),   # Montenegro
    ("383", 8, 9),   # Kosovo
    ("385", 8, 9),   # Croatia
    ("386", 8, 8),   # Slovenia
    ("387", 8, 8),   # Bosnia
    ("389", 8, 8),   # North Macedonia
    ("420", 9, 9),   # Czechia
    ("421", 9, 9),   # Slovakia
    ("423", 7, 9),   # Liechtenstein
    # West / Central / East / Southern Africa (incl. samples 27 / 234 / 238)
    ("212", 8, 10),  # Morocco
    ("213", 8, 10),  # Algeria
    ("216", 8, 8),   # Tunisia
    ("218", 8, 10),  # Libya
    ("220", 7, 7),   # Gambia
    ("221", 9, 9),   # Senegal
    ("222", 8, 8),   # Mauritania
    ("223", 8, 8),   # Mali
    ("224", 8, 9),   # Guinea
    ("225", 8, 10),  # Côte d'Ivoire
    ("226", 8, 8),   # Burkina Faso
    ("227", 8, 8),   # Niger
    ("228", 8, 8),   # Togo
    ("229", 8, 8),   # Benin
    ("230", 7, 8),   # Mauritius
    ("231", 7, 9),   # Liberia
    ("232", 8, 8),   # Sierra Leone
    ("233", 9, 9),   # Ghana
    ("234", 7, 14),  # Nigeria (allow long/trunk-0 padded inbound)
    ("235", 8, 8),   # Chad
    ("236", 8, 8),   # Central African Republic
    ("237", 8, 9),   # Cameroon
    ("238", 7, 7),   # Cape Verde  (e.g. 2389972603)
    ("239", 7, 7),   # São Tomé and Príncipe
    ("240", 9, 9),   # Equatorial Guinea
    ("241", 7, 8),   # Gabon
    ("242", 9, 9),   # Congo-Brazzaville
    ("243", 9, 9),   # DR Congo
    ("244", 9, 9),   # Angola
    ("245", 7, 9),   # Guinea-Bissau
    ("246", 7, 7),   # British Indian Ocean
    ("248", 7, 7),   # Seychelles
    ("249", 9, 9),   # Sudan
    ("250", 9, 9),   # Rwanda
    ("251", 9, 9),   # Ethiopia
    ("252", 7, 10),  # Somalia
    ("253", 8, 8),   # Djibouti
    ("254", 9, 9),   # Kenya
    ("255", 9, 9),   # Tanzania
    ("256", 9, 9),   # Uganda
    ("257", 8, 8),   # Burundi
    ("258", 8, 9),   # Mozambique
    ("260", 9, 9),   # Zambia
    ("261", 9, 9),   # Madagascar
    ("262", 9, 9),   # Réunion / Mayotte
    ("263", 9, 9),   # Zimbabwe
    ("264", 9, 9),   # Namibia
    ("265", 7, 9),   # Malawi
    ("266", 8, 8),   # Lesotho
    ("267", 7, 8),   # Botswana
    ("268", 8, 8),   # Eswatini
    ("269", 7, 7),   # Comoros
    ("290", 4, 7),   # Saint Helena
    ("291", 7, 7),   # Eritrea
    ("297", 7, 7),   # Aruba
    ("298", 6, 6),   # Faroe Islands
    ("299", 6, 6),   # Greenland
    # Middle East / Gulf
    ("961", 7, 8),   # Lebanon
    ("962", 8, 9),   # Jordan
    ("963", 8, 10),  # Syria
    ("964", 8, 10),  # Iraq
    ("965", 8, 8),   # Kuwait
    ("966", 8, 10),  # Saudi Arabia
    ("967", 8, 9),   # Yemen
    ("968", 8, 8),   # Oman
    ("970", 8, 9),   # Palestine
    ("971", 8, 10),  # UAE
    ("972", 8, 10),  # Israel
    ("973", 8, 8),   # Bahrain
    ("974", 8, 10),  # Qatar
    ("975", 7, 8),   # Bhutan
    ("976", 8, 8),   # Mongolia
    ("977", 8, 10),  # Nepal
    ("992", 9, 9),   # Tajikistan
    ("993", 8, 8),   # Turkmenistan
    ("994", 9, 9),   # Azerbaijan
    ("995", 8, 9),   # Georgia
    ("996", 9, 9),   # Kyrgyzstan
    ("998", 9, 9),   # Uzbekistan
    # South / East Asia
    ("880", 8, 11),  # Bangladesh
    ("852", 8, 8),   # Hong Kong
    ("853", 8, 8),   # Macau
    ("855", 8, 9),   # Cambodia
    ("856", 8, 10),  # Laos
    ("886", 8, 10),  # Taiwan
    # --- 2-digit ---
    ("20", 8, 11),   # Egypt
    ("27", 9, 9),    # South Africa  (e.g. 27732521366)
    ("30", 10, 10),  # Greece
    ("31", 9, 9),    # Netherlands
    ("32", 8, 9),    # Belgium
    ("33", 9, 9),    # France
    ("34", 9, 9),    # Spain
    ("36", 8, 9),    # Hungary
    ("39", 8, 12),   # Italy
    ("40", 9, 9),    # Romania
    ("41", 9, 9),    # Switzerland
    ("43", 7, 13),   # Austria
    ("44", 9, 11),   # UK
    ("45", 8, 8),    # Denmark
    ("46", 7, 11),   # Sweden
    ("47", 8, 8),    # Norway
    ("48", 9, 9),    # Poland
    ("49", 7, 13),   # Germany
    ("51", 8, 9),    # Peru
    ("52", 10, 11),  # Mexico
    ("53", 6, 10),   # Cuba
    ("54", 10, 12),  # Argentina
    ("55", 10, 11),  # Brazil
    ("56", 8, 9),    # Chile
    ("57", 10, 10),  # Colombia
    ("58", 10, 10),  # Venezuela
    ("60", 8, 10),   # Malaysia
    ("61", 8, 10),   # Australia
    ("62", 8, 12),   # Indonesia
    ("63", 8, 11),   # Philippines
    ("64", 8, 11),   # New Zealand
    ("65", 8, 8),    # Singapore
    ("66", 8, 10),   # Thailand
    ("81", 8, 11),   # Japan
    ("82", 8, 11),   # South Korea
    ("84", 8, 11),   # Vietnam
    ("86", 8, 12),   # China
    ("90", 10, 10),  # Turkey
    ("91", 8, 12),   # India
    ("92", 8, 11),   # Pakistan
    ("93", 8, 9),    # Afghanistan
    ("94", 8, 10),   # Sri Lanka
    ("95", 7, 10),   # Myanmar
    ("98", 10, 10),  # Iran
    # --- 1-digit ---
    ("7", 10, 10),   # Russia / Kazakhstan
    ("1", 10, 10),   # NANP (US/Canada/Caribbean)
)


def _digits_only(value: Optional[str]) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def _default_region() -> Optional[str]:
    return _DEFAULT_REGION or None


def _region_default_cc(region: Optional[str]) -> str:
    mapping = {
        "NG": "234",
        "IN": "91",
        "GB": "44",
        "UK": "44",
        "IE": "353",
        "AU": "61",
        "US": "1",
        "CA": "1",
    }
    return mapping.get((region or "").strip().upper(), "")


def _prefix_split(digits: str) -> Tuple[str, str]:
    """Longest-prefix country split for digit-only numbers."""
    if not digits:
        return "", ""
    for cc, min_n, max_n in sorted(_COUNTRY_PREFIXES, key=lambda x: len(x[0]), reverse=True):
        if not digits.startswith(cc):
            continue
        national = digits[len(cc):]
        # Trunk 0 after CC (e.g. 2340… Nigeria, 270… South Africa).
        if national.startswith("0") and len(national) > 1:
            national = national[1:]
        if min_n <= len(national) <= max_n:
            return cc, national
    return "", ""


def _local_split(digits: str, region: Optional[str]) -> Tuple[str, str]:
    """Split bare/local numbers using the DID/default region."""
    cc = _region_default_cc(region)
    if not cc or not digits:
        return "", ""
    national = digits[1:] if digits.startswith("0") and len(digits) > 1 else digits
    # Local NSN should not already begin with the country code.
    if national.startswith(cc) and len(national) > len(cc):
        return cc, national[len(cc):]
    if 7 <= len(national) <= 12:
        return cc, national
    return "", ""


def split_caller_identity(
    number: Optional[str],
    *,
    default_region: Optional[str] = None,
) -> Tuple[str, str]:
    """
    Parse E.164 (or local-with-default-region) into (country_code, national_number).

    Examples:
      917013334716   -> ("91", "7013334716")
      14155551234    -> ("1", "4155551234")
      9779812345678  -> ("977", "9812345678")
      7013334716 + default_region IN -> ("91", "7013334716")
      8163265742 + default_region NG -> ("234", "8163265742")
        (not Japan 81 / 63265742)
    """
    raw = str(number or "").strip()
    digits = _digits_only(raw)
    if not digits:
        return "", ""

    region = (default_region or _default_region() or "").strip().upper() or None
    has_plus = raw.startswith("+")

    if phonenumbers is not None:

        def _from_parsed(parsed, *, source: str) -> Tuple[str, str]:
            cc = str(parsed.country_code)
            national = str(parsed.national_number)
            logger.debug(
                "E.164 parsed %s raw=%r country=%s national=%s",
                source,
                raw,
                cc,
                national,
            )
            return cc, national

        # Bare national digits (no leading '+'): prefer a *valid* parse in
        # default_region first so NG 816… is not read as Japan 81. Do NOT
        # accept merely "possible" locals yet — CV/ZA/TR numbers are often
        # "possible" as NG and would steal the real international match.
        possible_local: Optional[Tuple[str, str]] = None
        if region and not has_plus:
            local_candidates = [digits]
            if digits.startswith("0") and len(digits) > 1:
                local_candidates.append(digits[1:])
            for candidate in local_candidates:
                try:
                    parsed = phonenumbers.parse(candidate, region)
                except NumberParseException:
                    continue
                if phonenumbers.is_valid_number(parsed):
                    return _from_parsed(parsed, source=f"local-valid region={region}")
                if possible_local is None and phonenumbers.is_possible_number(parsed):
                    possible_local = _from_parsed(
                        parsed, source=f"local-possible region={region}"
                    )

        international = raw if has_plus else f"+{digits}"
        try:
            parsed = phonenumbers.parse(international, None)
            # Bare digits forced to "+..." often match wrong country as merely
            # "possible" (e.g. NG mobile 816... → JP 81). Require valid, or
            # accept possible only when the caller already provided '+'.
            if phonenumbers.is_valid_number(parsed) or (
                has_plus and phonenumbers.is_possible_number(parsed)
            ):
                return _from_parsed(parsed, source="international")
        except NumberParseException:
            pass

        # Only after international failed: keep a merely-possible local guess.
        if possible_local is not None:
            return possible_local

    # Fallback without phonenumbers (or when lib validation rejected the number).
    region_cc = _region_default_cc(region)
    cc, national = _prefix_split(digits)
    if cc:
        accept_prefix = False
        if has_plus:
            accept_prefix = True
        elif cc == region_cc and digits.startswith(cc):
            # Already-prefixed home CC (234816… / 2340…).
            accept_prefix = True
        elif cc != region_cc and (len(digits) >= 11 or len(cc) >= 3):
            # Foreign CC. Require len>=11 (e.g. ZA 27…) or a 3-digit CC
            # (e.g. CV 238…) so bare NG mobiles like 816… are not Japan 81.
            accept_prefix = True
        if accept_prefix:
            logger.debug(
                "Prefix parsed raw=%r country=%s national=%s",
                raw,
                cc,
                national,
            )
            return cc, national

    # Bare/local numbers only (never for +E.164).
    if region and not has_plus and (digits.startswith("0") or len(digits) <= 11):
        cc, national = _local_split(digits, region)
        if cc:
            logger.debug(
                "Local-region parsed raw=%r region=%s country=%s national=%s",
                raw,
                region,
                cc,
                national,
            )
            return cc, national

    # Last chance: longest country prefix on remaining digits.
    cc, national = _prefix_split(digits)
    if cc:
        return cc, national

    logger.warning(
        "Could not parse caller ID as E.164 raw=%r digits=%r default_region=%r",
        raw,
        digits,
        region,
    )
    return "", ""


def _strip_leading_country_code(digits: str, country_code: Optional[str]) -> str:
    """Strip a known country code prefix without phonenumbers."""
    cc = _digits_only(country_code)
    if cc and digits.startswith(cc) and len(digits) > len(cc):
        return digits[len(cc):]
    # India (91) and Nigeria (234) both use a leading trunk 0 on local numbers.
    if cc in {"91", "234"} and digits.startswith("0") and len(digits) > 1:
        return digits[1:]
    return digits


def detect_country_code(
    number: Optional[str],
    *,
    default_region: Optional[str] = None,
) -> str:
    country_code, _ = split_caller_identity(number, default_region=default_region)
    return country_code


def strip_country_code_from_number(
    number: Optional[str],
    country_code: Optional[str] = None,
    *,
    default_region: Optional[str] = None,
) -> str:
    parsed_cc, parsed_national = split_caller_identity(
        number,
        default_region=default_region,
    )
    cc = _digits_only(country_code) or parsed_cc
    digits = _digits_only(number)

    # If caller forced a country (e.g. DID 1001 → 234) but parse picked another
    # CC, re-split with a region hint for that country when possible.
    if parsed_national and parsed_cc:
        if not cc or parsed_cc == cc:
            return parsed_national
        region_hint = {
            "234": "NG",
            "91": "IN",
        }.get(cc)
        if region_hint:
            _, national = split_caller_identity(number, default_region=region_hint)
            if national:
                return national
        return parsed_national
    if cc and digits.startswith(cc) and len(digits) > len(cc):
        return digits[len(cc) :]
    if cc in {"91", "234"} and digits.startswith("0") and len(digits) > 1:
        return digits[1:]
    return _strip_leading_country_code(digits, cc) or digits
