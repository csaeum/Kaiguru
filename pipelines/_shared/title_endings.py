"""
Erkennt und entfernt abgebrochene Enden bei einzeiligen Texten wie dem Meta-Titel (Issue #436).

Gemeinsam fuer Agent 3 (kuerzen) und Agent 4 (pruefen), damit beide dieselbe Regel nutzen. Beispiel
aus einem echten Entwurf: "ALCANTARA® Pannel Meterware – Gewebefrei für präzise" -- an einer
Wortgrenze gekuerzt, aber mitten in der Wendung "für präzise <Substantiv>".
"""

import re

# Woerter, nach denen ein Satzteil weitergehen muss. Bewusst enger als eine Stoppwortliste:
# "alle", "mehr", "nicht" koennen einen Titel sauber beenden ("Stahlpflege für alle").
DANGLING_WORDS = frozenset(
    {
        "der", "die", "das", "des", "dem", "den", "ein", "eine", "einer", "eines", "einem", "einen",
        "und", "oder", "sowie", "sondern", "als", "wie", "wenn", "weil", "dass",
        "mit", "von", "vom", "zu", "zum", "zur", "für", "fur", "bei", "beim", "nach", "vor", "über",
        "ueber", "unter", "durch", "aus", "um", "an", "am", "auf", "im", "in", "ohne", "gegen",
        "dein", "deine", "deiner", "deinen", "deinem", "unser", "unsere", "ihr", "ihre",
    }
)  # fmt: skip

# Trennzeichen, die am Ende nie stehen sollen.
TRAILING_SEPARATORS = " -–—|,:;&/·•"

# Praepositionen und Begleiter, die ein Substantiv verlangen. Bewusst ohne "und"/"wie" ("reinigen und
# pflegen"), "zu" ("leicht zu pflegen") und "der/die/das" ("Stahl, das begeistert").
NOUN_OPENERS = frozenset(
    {
        "ein", "eine", "einer", "eines", "einem", "einen",
        "mit", "von", "vom", "zum", "zur", "für", "fur", "bei", "beim", "nach", "vor", "über",
        "ueber", "unter", "durch", "aus", "um", "an", "am", "auf", "im", "in", "ohne", "gegen",
        "dein", "deine", "deiner", "deinen", "deinem", "unser", "unsere", "ihr", "ihre",
    }
)  # fmt: skip

# Kleingeschriebene Woerter, die nach einem dieser Woerter einen Titel sauber beenden.
COMPLETE_ENDINGS = frozenset(
    {
        "alle", "allen", "jeden", "uns", "euch", "dich", "dir", "mich", "mir", "unterwegs", "zuhause",
        "innen", "außen", "oben", "unten", "heute", "morgen", "jetzt", "hier", "immer", "mehr", "neu",
    }
)  # fmt: skip

_WORD_EDGE = re.compile(r"^[\W_]+|[\W_]+$")


def _bare(word: str) -> str:
    return _WORD_EDGE.sub("", word).lower()


def ends_open_phrase(text: str) -> bool:
    """True, wenn ein deutscher Text mitten in der Wendung endet ("für präzise"): vorletztes Wort
    verlangt ein Substantiv, letztes Wort ist komplett kleingeschrieben. Nur fuer deutsche Texte,
    die Regel beruht auf der Grossschreibung der Substantive."""
    words = (text or "").strip().split()
    if len(words) < 2 or _bare(words[-2]) not in NOUN_OPENERS:
        return False
    # Mixed case such as "iPhone" counts as a name, not as an unfinished phrase.
    last = _WORD_EDGE.sub("", words[-1])
    return last[:1].isalpha() and last.islower() and last not in COMPLETE_ENDINGS


def ends_dangling(text: str) -> bool:
    """True, wenn der Text auf ein Trennzeichen oder ein Funktionswort endet."""
    text = (text or "").strip()
    if not text:
        return False
    if text[-1] in TRAILING_SEPARATORS:
        return True
    return _bare(text.split()[-1]) in DANGLING_WORDS


def trim_dangling(text: str) -> str:
    """Schneidet ein abgebrochenes Ende ab: Trennzeichen sowie ein Funktionswort samt dem einen
    Wort dahinter ("für präzise"). Bleibt dabei nichts uebrig, kommt der Text unveraendert zurueck."""
    original = (text or "").strip()
    words = original.split()
    # A function word in the last two positions means the phrase it opens is unfinished.
    for index in (len(words) - 2, len(words) - 1):
        if index > 0 and _bare(words[index]) in DANGLING_WORDS:
            words = words[:index]
            break
    result = " ".join(words).rstrip(TRAILING_SEPARATORS)
    # Cutting must never empty or gut the text; fall back to the plain separator strip.
    if len(result) < len(original) // 2:
        return original.rstrip(TRAILING_SEPARATORS)
    return result
