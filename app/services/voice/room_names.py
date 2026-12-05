"""Put back meeting room names that speech recognition writes as ordinary words.

Azure Speech and Whisper do not know the office names: "Ketchup" comes out as
"кетчерп", "Boiling Room" as "builin rom", "Cabină 1" as "cabină unu". The
phrase list does not change this, so the text is corrected after recognition.

Each word, or pair of words for "Boiling Room", is compared with the room
names in a spelling that ignores letter case, diacritics and the alphabet:
Cyrillic is written in Latin letters, and letters that sound the same are
written the same. A close match is replaced with the office name.

To leave ordinary words alone:
- a name said exactly ("chili") is written as the name only when the speech
  is about rooms or booking, or when the reply is the name alone: "I like
  chili" stays as it is;
- a near (not exact) match is replaced only when the speech is about rooms
  or booking, and, for a common word like "chilly", only next to a word like
  "room";
- a real word that is close to a name ("booking room", "billing room") is
  never taken for it.
"""

import re
import unicodedata
from difflib import SequenceMatcher

# The names as they are in the database (alembic migration 723df0b503fb).
# This is the one list of office names for speech: the Azure phrase list and
# the Whisper prompt are built from it.
ROOM_NAMES = ["Chili", "Ketchup", "Boiling Room"]
CABIN_NAMES = ["Cabină 1", "Cabină 2"]
# A seat label, so the recognizers write labels like it the same way
SEAT_LABEL_EXAMPLE = "7-A03"
OFFICE_NAMES = [*ROOM_NAMES, *CABIN_NAMES, SEAT_LABEL_EXAMPLE]

# A long name may lose more letters than a short one and still be the name
LONG_NAME_LETTERS = 6
LONG_NAME_SIMILARITY = 0.72
SHORT_NAME_SIMILARITY = 0.85
# Each word of a two-word name must also be like its own word
WORD_SIMILARITY = 0.65

CYRILLIC_TO_LATIN = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "j", "з": "z", "и": "i", "й": "i", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "",
    "ы": "i", "ь": "", "э": "e", "ю": "iu", "я": "ia",
}  # fmt: skip

# Same sound, different letters: written one way before comparing
SAME_SOUND = [("tch", "ch"), ("ck", "k"), ("ph", "f"), ("oo", "u"), ("ou", "u"),
              ("y", "i"), ("w", "v")]  # fmt: skip

# Words of the three languages that come close to a room name: they are
# replaced only next to a word like "room" ("chilly meeting room")
COMMON_WORDS = {"chill", "chilly", "chile", "child", "checkup", "catchup", "sketch"}
# Real words that come close to a part of a name, in any alphabet: they are
# never taken for the name ("booking room" is not "Boiling Room"). Compared by
# sound, so "букинг" is "booking" too.
NOT_NAMES = {"booking", "billing", "building", "bowing", "rolling", "spoiling",
             "cooling", "toiling", "coiling", "boiler", "boiled", "chilling"}  # fmt: skip

# Beginnings of words that show the speech is about rooms or booking
ROOM_WORDS = ("room", "meeting", "sala", "sali", "salii", "переговор", "комнат",
              "зал")  # fmt: skip
BOOKING_WORDS = (*ROOM_WORDS, "book", "reserv", "rezerv", "бронир", "заброн",
                 "бронь", "cabin", "кабин", "ocup", "bronez")  # fmt: skip

WORD = re.compile(r"[^\W_]+(?:[-'][^\W_]+)*")
SPLIT_SALA = re.compile(
    r"\bsa\s+la\s+(?=(?:" + "|".join([*ROOM_NAMES, *CABIN_NAMES]) + r")\b)",
    re.UNICODE,
)

# "cabină unu", "кабина номер один", "cabin two": the number may be said as a word.
# "одна" and "una" are left out: "нужна кабина одна" is "one cabin", not cabin 1.
CABIN_NUMBERS = {
    "1": "1", "unu": "1", "one": "1", "один": "1",
    "первая": "1", "первую": "1", "2": "2", "doi": "2", "doua": "2",
    # romanian.py puts the diacritics back ("doua" -> "două") before this
    "două": "2",
    "two": "2", "два": "2", "две": "2", "вторая": "2", "вторую": "2",
}  # fmt: skip
CABIN = re.compile(
    r"\b(?:cabin[aăe]?|кабин[аеуы]?)"
    r"(?:\s+(?:номер|nr\.?|numărul|numarul|number))?"
    r"\s+(" + "|".join(sorted(CABIN_NUMBERS, key=len, reverse=True)) + r")\b"
    # "cabin two hours", "cabina doua ore": a count of hours or people, not a number
    r"(?!\s+(?:hours?|people|persons?|ore|oameni|persoane|час\w*|человек\w*))",
    re.IGNORECASE | re.UNICODE,
)


def _plain(text: str) -> str:
    """Lower case without diacritics: "Cabină" and "cabina" are the same."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def sound_key(text: str) -> str:
    """How a word sounds, in Latin letters only."""
    plain = _plain(text)
    latin = "".join(CYRILLIC_TO_LATIN.get(ch, ch) for ch in plain)
    latin = "".join(ch for ch in latin if "a" <= ch <= "z")
    for letters, sound in SAME_SOUND:
        latin = latin.replace(letters, sound)
    return re.sub(r"(.)\1+", r"\1", latin)


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, sound_key(a), sound_key(b)).ratio()


def _is_room_word(word: str) -> bool:
    return _plain(word).startswith(ROOM_WORDS)


def _about_rooms(words: list[str]) -> bool:
    return any(_plain(word).startswith(BOOKING_WORDS) for word in words)


NOT_NAME_SOUNDS = {sound_key(word) for word in NOT_NAMES}


def _fix_cabins(text: str) -> str:
    return CABIN.sub(lambda m: f"Cabină {CABIN_NUMBERS[_plain(m.group(1))]}", text)


def _match(
    words: list[re.Match[str]], start: int, name: str, about_rooms: bool
) -> bool:
    """The words from start on, as many as in the name, are the name said."""
    parts = name.split()
    window = words[start : start + len(parts)]
    if len(window) < len(parts):
        return False
    said = [m.group() for m in window]
    whole = "".join(said)
    if any(sound_key(word) in NOT_NAME_SOUNDS for word in said):
        return False
    if len(parts) == 1 and _plain(whole) in COMMON_WORDS:
        before = words[start - 1].group() if start > 0 else ""
        after = words[start + 1].group() if start + 1 < len(words) else ""
        if not (_is_room_word(before) or _is_room_word(after)):
            return False
    if sound_key(whole) == sound_key(name):
        # The name alone is a reply to "which room?"; in other speech the
        # word may be meant as it is ("I like chili")
        return about_rooms or len(words) == len(parts)
    if not about_rooms:
        return False

    letters = len(sound_key(name))
    needed = (
        LONG_NAME_SIMILARITY if letters >= LONG_NAME_LETTERS else SHORT_NAME_SIMILARITY
    )
    if _similarity(whole, name) < needed:
        return False
    # Each word of a two-word name must be like its own word: "boiling water"
    # is close to "Boiling Room" as a whole, but "water" is not "room"
    return all(
        _similarity(word, part) >= WORD_SIMILARITY
        for word, part in zip(said, parts, strict=True)
    )


def fix_room_names(text: str) -> str:
    """Write the meeting room names in the text as they are in the office."""
    text = _fix_cabins(text)
    words = list(WORD.finditer(text))
    about_rooms = _about_rooms([m.group() for m in words])

    pieces: list[str] = []
    position = 0
    index = 0
    while index < len(words):
        # The longest name first: "Boiling Room" before a one-word name
        for name in sorted(ROOM_NAMES, key=lambda n: len(n.split()), reverse=True):
            count = len(name.split())
            if _match(words, index, name, about_rooms):
                first, last = words[index], words[index + count - 1]
                pieces.append(text[position : first.start()])
                pieces.append(name)
                position = last.end()
                index += count
                break
        else:
            index += 1
    pieces.append(text[position:])
    # Romanian "sala" (the room) split in two before the name: "sa la Boiling Room"
    return SPLIT_SALA.sub("sala ", "".join(pieces))
