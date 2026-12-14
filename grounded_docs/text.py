"""Text normalisation shared by indexing, search and the local provider."""

import re

WORD = re.compile(r"[a-z0-9]+(?:[.,:][0-9]+)*")
# A sentence ends at punctuation, an empty line, or the start of a list item or table
# row. A single line break does not count, because many files wrap their lines, and
# neither does the dot after the number of a list item.
SENTENCE_END = re.compile(
    r"""(?<=[.!?;]) (?<!\n\d\.) (?<!\n\d\d\.) \s+ (?=[A-Z0-9])
    | \n\s*\n
    | \n (?=\s*(?:[-*+|]|\d+[.)])\s)""",
    re.VERBOSE,
)

COMMON_WORDS = """
a about after all also am an and any are as at be been before by can could deep did do does during
far for from get go had has have how i if in into is it its just long many may me much must my need
no not of often on or our out shall should so some than that the their them there they this those
through to too up us was we were what when where which who whom whose why will with would you your
"""
STOPWORDS = frozenset(COMMON_WORDS.split())


def stem(word: str) -> str:
    """Remove common English endings, so that "calls" and "calling" meet at "call"."""
    if len(word) <= 3 or not word.isalpha():
        return word
    for ending, replacement in (("ies", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""), ("s", "")):
        root = word.removesuffix(ending)
        if root != word and len(root) >= 3 and not (ending == "s" and root.endswith("s")):
            word = root + replacement
            break
    if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "lsz":
        word = word[:-1]
    return word.removesuffix("e") if len(word) > 3 else word


def terms(text: str) -> list[str]:
    """The meaningful words of a text, stemmed, in order."""
    return [stem(word) for word in WORD.findall(text.lower()) if word not in STOPWORDS]


def sentences(text: str) -> list[str]:
    parts = (" ".join(part.split()) for part in SENTENCE_END.split("\n" + text))
    return [part for part in parts if part]
