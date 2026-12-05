import re

NEGATIVE_PATTERNS = {
    "ru": {
        "near_window": [
            r"\bне хочу\b[^.!?;,\n]{0,60}\b(?:у|возле|около)\s+(?:самого\s+|большого\s+)?(?:окна|окошка)\b",
            r"\bне хочу\b[^.!?;,\n]{0,60}\bрядом с (?:окном|окнами|окошком)\b",
            r"\bне\s+(?:у|возле|около)\s+(?:самого\s+)?(?:окна|окошка)\b",
            r"\bподальше от окна\b",
        ],
        "quiet": [
            r"\bне хочу\b[^.!?;,\n]{0,60}\b(?:тихое(?:\s+рабочее)?\s+место|тихую зону|тихий стол|спокойное место)\b",
        ],
        "two_monitors": [
            r"\b(?:не хочу|не нужны|не нужно)\b[^.!?;,\n]{0,60}\b(?:два|двумя|2)\s+(?:монитор(?:а|ами)|экран(?:а|ами)|диспле(?:я|ями))\b",
            r"\b(?:не хочу|не нужны|не нужно)\b[^.!?;,\n]{0,60}\b(?:пару|пара|парой)\s+мониторов\b",
        ],
        "docking_station": [
            r"\b(?:не хочу|не нужна|не нужен|не нужно)\b[^.!?;,\n]{0,60}\b(?:док[- ]?станци(?:я|и|ю|ей)|док для ноутбука)\b",
        ],
    },
    "ro": {
        "near_window": [
            r"\bnu vreau\b[^.!?;,\n]{0,60}\b(?:l[âîai]ng[ăa]|aproape de|la)\s+(?:(?:o|un)\s+)?(?:geam|fereastr[ăa])\b",
            r"\bnu\s+(?:l[âîai]ng[ăa]|aproape de|la)\s+(?:(?:o|un)\s+)?(?:geam|fereastr[ăa])\b",
            r"\b(?:departe|mai departe|cat mai departe) de\s+(?:\w+\s+)?(?:geam|fereastr|ferestr)\w*",
        ],
        "quiet": [
            r"\bnu vreau\b[^.!?;,\n]{0,60}\b(?:loc|birou|zon[ăa])\s+lini[șşs]tit[ăa]?\b",
        ],
        "two_monitors": [
            r"\bnu (?:vreau|am nevoie de)\b[^.!?;,\n]{0,60}\b(?:dou[ăa]|2)\s+(?:monitoare|ecrane|display-uri)\b",
        ],
        "docking_station": [
            r"\bnu (?:vreau|am nevoie de)\b[^.!?;,\n]{0,60}\b(?:sta[țţt]ie de andocare|docking station|dock pentru laptop)\b",
        ],
    },
    "en": {
        "near_window": [
            r"\b(?:don't|don’t|do not)\s+(?:want|need)\b[^.!?;,\n]{0,60}\b(?:near|by|close to|next to|beside)\s+(?:the\s+|a\s+)?windows?\b",
            r"\b(?:don't|don’t|do not)\s+(?:want|need)\b[^.!?;,\n]{0,60}\bwindow\s+(?:seat|desk)\b",
            r"\bnot\s+(?:near|by|close to|next to|beside)\s+(?:the\s+|a\s+)?windows?\b",
            r"\baway from\s+(?:the\s+|a\s+)?windows?\b",
        ],
        "quiet": [
            r"\b(?:don't|don’t|do not)\s+(?:want|need)\b[^.!?;,\n]{0,60}\bquiet\s+(?:place|desk|area|zone|workspace)\b",
        ],
        "two_monitors": [
            r"\b(?:don't|don’t|do not)\s+(?:want|need)\b[^.!?;,\n]{0,60}\b(?:two|2|dual)\s+(?:monitors|screens|displays?)\b",
        ],
        "docking_station": [
            r"\b(?:don't|don’t|do not)\s+(?:want|need)\b[^.!?;,\n]{0,60}\b(?:a\s+)?(?:docking station|laptop dock|usb[- ]c dock)\b",
        ],
    },
}


OPTIONAL_PATTERNS = {
    "ru": {
        "quiet": [
            r"\bне обязательно\b[^.!?;,\n]{0,40}\bтихое место\b",
        ],
    },
    "ro": {
        "quiet": [
            r"\bnu neap[ăa]rat\b[^.!?;,\n]{0,40}\bloc lini[șşs]tit\b",
        ],
    },
    "en": {
        "quiet": [
            r"\bnot necessarily\s+(?:a\s+)?quiet\s+(?:place|desk|area)\b",
        ],
    },
}


# General negation rules built from keyword stems. They cover word forms and
# phrasings the exact patterns above miss ("nu-mi trebuie două monitoare",
# "без док-станции", "окно не нужно"). Text is normalized by
# parser.normalize(), so Romanian is written without diacritics.
KEYWORDS = {
    "ru": {
        "near_window": r"\b(?:окн|окон|окош|светл|(?:дневн|естественн)\w*\s+свет)\w*",
        "quiet": r"\b(?:тих|тишин|спокойн|уедин)\w*",
        "two_monitors": r"\b(?:монитор|экран|диспле)\w*",
        "docking_station": r"\b(?:док(?:-|\s)?станци|подключ\w*\s+ноутбук)\w*",
    },
    "ro": {
        "near_window": r"\b(?:fereastr|ferestr|geam|luminos|vedere|lumin\w*\s+natural)\w*",
        "quiet": r"\b(?:linist|calm|retras|izolat)\w*",
        "two_monitors": r"\b(?:monitoar|monitor|ecran|display)\w*",
        "docking_station": r"(?:\bstati\w*\s+(?:de\s+)?(?:andocare|docking)|\bdock(?:ing)?)\b",
    },
    "en": {
        "near_window": r"\b(?:windows?|daylight|natural light|a view)\b",
        "quiet": r"\b(?:quiet|quieter|calm|peaceful|silent|secluded|low[- ]noise)\b",
        "two_monitors": r"\b(?:monitors?|screens?|displays?)\b",
        "docking_station": (
            r"\b(?:dock(?:ing)?|docs?\s+station|(?:plug in|connect|hook up) my laptop)\b"
        ),
    },
}

# A negation in front of the keyword, in the same clause.
NEGATION_BEFORE = {
    "ru": (
        r"не хочу|не нужн\w*|не нужен|не надо|не требуется|чтобы не было"
        r"|не должно быть|ненавижу|не люблю|только не|ни в коем случае"
        r"|лучше не|не хотелось бы|нежелательно|не желательно"
        r"|не могу|не смогу|не стоит|никаких|никакого|никакой"
    ),
    "ro": (
        r"nu vreau|nu-mi trebuie|nu imi trebuie|nu am nevoie|n-am nevoie|nu doresc"
        r"|sa nu fie|nu fie|sa nu aiba"
        r"|nu-i nevoie de|nu e nevoie de|nu este nevoie de|n-am nevoie"
        r"|evit\w*|in afara de|cu exceptia|exceptand|oriunde dar nu"
        r"|urasc|nu-mi place|nu imi place|nicidecum|in niciun caz"
        r"|prefer sa nu|as prefera sa nu|mai bine nu"
        r"|nu pot|nu stau|nicio|niciun"
    ),
    "en": (
        r"don't want|do not want|don't need|do not need|no need for|no need to|rather not"
        r"|dont want|dont need|doesn't need(?! to be)|doesnt need(?! to be)"
        r"|won't need|wont need|will not need|won't want|wont want"
        r"|except|other than|anything but|avoid\w*|not interested in"
        r"|can't|cant|cannot|can not"
        r"|not(?!\s+(?:sure|certain|only|just|bad|too|far|so|very|really|that"
        r"|necessar\w*|important|required|mandatory|a must|picky))"
        r"|never|hate|dislike|prefer not"
        r"|isn't|is not|shouldn't be|should not be"
    ),
}

# Short negations that must stand right before the keyword: "без окна".
# "без шума" is not a rejection: noise is not a keyword of any preference.
NEGATION_NEXT_TO = {
    "ru": r"без",
    "ro": r"fara",
    "en": r"without|no",
}

# Words allowed between a short negation and the keyword: an article or the
# number of monitors ("fara doua monitoare", "без двух мониторов").
NEXT_TO_FILLERS = {
    "ru": r"двух|2|второго|дополнительного",
    "ro": r"o|un|doua|2|al|doilea|alt|inca",
    "en": r"a|an|the|two|2|dual|extra|second|additional",
}

# A bare "не" / "nu" turns the next keyword around: "не тихое место",
# "не в тихой зоне", "nu într-o zonă liniștită". Only a preposition or the
# noun of the place may stand in between, so "не только тихое" and
# "не очень тихое" are not read as a rejection. English "not" is already
# in NEGATION_BEFORE.
BARE_NOT = {
    "ru": (r"не", r"в|во|на|у|около|возле|рядом|с|со"),
    "ro": (r"nu", r"o|un|intr-o|in|la|langa|loc|zona|birou"),
}

# A negation after the keyword at the end of the clause: "окно не нужно".
NEGATION_AFTER = {
    "ru": r"не нужн\w*|не нужен|не надо|не хочу|не требуется|(?<!или )нет",
    "ro": r"nu-mi trebuie|nu imi trebuie|nu trebuie|nu e nevoie|nu este nevoie|(?<!sau )nu",
    "en": r"not needed|isn't needed|is not needed|not required|(?<!or )no",
}

OPTIONAL_BEFORE = {
    "ru": r"не обязательн\w*|не важн\w*|неважн\w*|без разницы|не очень|не особо|не слишком",
    "ro": (
        r"nu prea|nu foarte|nu chiar"
        r"|nu neaparat|nu conteaza|nu e obligatoriu|nu este obligatoriu"
        r"|nu-i nevoie sa fie|nu e nevoie sa fie|nu este nevoie sa fie|nu trebuie sa fie"
        r"|nu-i obligatoriu|nu ma intereseaza|mi-e indiferent|imi e indiferent"
    ),
    "en": (
        r"not necessarily|doesn't matter|does not matter|don't care about"
        r"|dont care about|doesnt matter|doesn't need to be|doesnt need to be"
        r"|does not need to be|doesn't have to be|doesnt have to be"
        r"|does not have to be|don't mind|dont mind|either way"
        r"|not very|not too|not so|not really"
    ),
}

# If unsure, say nothing. A bare "не" / "nu" one or two words before a keyword
# ("не сиди у окна", "nu prea stau la geam") is a negation the lists above do
# not know: the wish is dropped rather than read as "wanted". The agent still
# reads the whole text. "не только" / "nu doar" ("not only") is a wish.
UNSURE_NOT = {
    "ru": r"\bне\s+(?!только\b|лишь\b|просто\b)(?:[^\W\d_]+\s+){1,2}?",
    "ro": r"\bnu\s+(?!doar\b|numai\b)(?:[^\W\d_]+\s+){1,2}?",
}

# "не могу без окна", "nu pot fără geam", "I can't work without a dock":
# two negations make a wish, so neither of them is a refusal
CANNOT_WITHOUT = {
    "ru": r"\b(?:не могу|не смогу|не обойдусь|не обойтись)\s+(?:[^\W\d_]+\s+){0,2}?без\s+",
    "ro": r"\b(?:nu pot|nu ma descurc)\s+(?:[^\W\d_]+\s+){0,2}?fara\s+",
    "en": r"\b(?:can't|cant|cannot|can not)\s+(?:[^\W\d_]+\s+){0,2}?without\s+",
}

OPTIONAL_AFTER = {
    # "тихо или нет", "liniștit sau nu", "quiet or not": either will do
    "ru": r"не обязательн\w*|не важн\w*|неважн\w*|без разницы|или нет",
    "ro": (
        r"nu conteaza|nu e obligatoriu|nu este obligatoriu|nu e important\w*"
        r"|mi-e indiferent|imi e indiferent|sau nu"
    ),
    "en": (
        r"doesn't matter|does not matter|doesnt matter|is optional|not important"
        r"|either way|is not important|isn't important|or not"
    ),
}

# Words that start a new thought inside one clause: "не хочу шумное, а тихое".
CONTRAST_WORDS = {
    "ru": r"но|а|лучше|зато",
    "ro": r"dar|ci|mai bine",
    "en": r"but|rather|instead",
}


def _gap(contrast: str, length: int) -> str:
    """Up to `length` characters of one clause that contain no contrast word."""
    return rf"(?:(?!\b(?:{contrast})\b)[^.!?;,\n]){{0,{length}}}?"


def _before(markers: str, keyword: str, contrast: str) -> str:
    return rf"\b(?:{markers})\b{_gap(contrast, 60)}{keyword}"


def _stop_at_contrast(
    patterns: dict[str, dict[str, list[str]]],
) -> dict[str, dict[str, list[str]]]:
    """Keep the exact patterns above inside one part of a sentence too.

    "I don't need a dock but I want a window seat" rejects only the dock.
    """
    result = {}
    for language, attributes in patterns.items():
        contrast = CONTRAST_WORDS[language]
        result[language] = {
            attribute: [
                pattern.replace(r"[^.!?;,\n]{0,60}", _gap(contrast, 60)).replace(
                    r"[^.!?;,\n]{0,40}", _gap(contrast, 40)
                )
                for pattern in attribute_patterns
            ]
            for attribute, attribute_patterns in attributes.items()
        }
    return result


def _next_to(markers: str, fillers: str, keyword: str) -> str:
    # Only an article or a number may stand in between:
    # "без шума тихое место" is not a rejection.
    return (
        rf"\b(?:{markers})\s+(?:(?:{fillers})\s+){{0,2}}{keyword}"
        r"(?!\s+(?:preferences?|matter|problem|issue))"
    )


def _after(keyword: str, markers: str) -> str:
    return rf"{keyword}(?:\s+[^\s.!?;,]+){{0,2}}\s+(?:{markers})(?=\s*(?:$|[.!?;,\n]))"


def general_patterns(
    language: str,
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Build negative and optional patterns for every keyword of the language."""
    negative: dict[str, list[str]] = {}
    optional: dict[str, list[str]] = {}
    contrast = CONTRAST_WORDS[language]

    for attribute, keyword in KEYWORDS[language].items():
        negative[attribute] = [
            _before(NEGATION_BEFORE[language], keyword, contrast),
            _next_to(NEGATION_NEXT_TO[language], NEXT_TO_FILLERS[language], keyword),
            _after(keyword, NEGATION_AFTER[language]),
        ]
        if language in BARE_NOT:
            marker, fillers = BARE_NOT[language]
            negative[attribute].append(_next_to(marker, fillers, keyword))
        optional[attribute] = [
            _before(OPTIONAL_BEFORE[language], keyword, contrast),
            _after(keyword, OPTIONAL_AFTER[language]),
        ]
        if language in UNSURE_NOT:
            optional[attribute].append(UNSURE_NOT[language] + keyword)

    return negative, optional


GENERAL_PATTERNS = {language: general_patterns(language) for language in KEYWORDS}
WISHED_PATTERNS = {
    language: {
        attribute: CANNOT_WITHOUT[language]
        + rf"(?:(?:{NEXT_TO_FILLERS[language]})\s+){{0,2}}{keyword}"
        for attribute, keyword in KEYWORDS[language].items()
    }
    for language in KEYWORDS
}
NEGATIVE_PATTERNS = _stop_at_contrast(NEGATIVE_PATTERNS)
OPTIONAL_PATTERNS = _stop_at_contrast(OPTIONAL_PATTERNS)


def detect_negative_preferences(
    normalized_text: str,
    language: str,
) -> dict[str, bool | None]:
    """Detect explicitly rejected and optional seat preferences.

    Args:
        normalized_text: Text normalized by parser.normalize().
        language: One of "ru", "ro", or "en".

    Returns:
        Mapping of preference names to:
        - False: explicitly rejected preference.
        - None: optional preference, not a strict requirement.
        - True: a wish said with two negations ("не могу без окна").
    """
    result: dict[str, bool | None] = {}
    general_negative, general_optional = GENERAL_PATTERNS.get(language, ({}, {}))

    for source in (OPTIONAL_PATTERNS.get(language, {}), general_optional):
        for attribute, patterns in source.items():
            if any(re.search(pattern, normalized_text) for pattern in patterns):
                result[attribute] = None

    # A rejection is stronger than "optional": it is applied last.
    for source in (NEGATIVE_PATTERNS.get(language, {}), general_negative):
        for attribute, patterns in source.items():
            if any(re.search(pattern, normalized_text) for pattern in patterns):
                result[attribute] = False

    # "не могу без окна": a wish said with two negations
    for attribute, pattern in WISHED_PATTERNS.get(language, {}).items():
        if re.search(pattern, normalized_text):
            result[attribute] = True

    return result
