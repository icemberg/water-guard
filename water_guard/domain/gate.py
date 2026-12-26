"""The gate for text from a language model. It releases a text or gives the reasons against it.

The model writes slots such as {pressure_result}. Code fills them with facts. The model must
not write a number, a comparison, a judgement or the name of a standard.

Limit of this gate: it checks words, not the full meaning. For this reason, code always
writes the full answer for the user (answer.py). The gate measures texts of other agents.
"""

import re
import unicodedata
from collections.abc import Mapping, Set

from pydantic import BaseModel, ConfigDict

MAX_LENGTH = 1200

_SLOT = re.compile(r"\{([a-z_]+)\}")
_WORD = re.compile(r"[a-z]+")
_ALLOWED_PUNCTUATION = set(" \n.,;:'\"()-–—’‘“”?!/*{}_")


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


# In the first test, plain agents wrote each of these types of words in wrong "safe" answers.
_BLOCKED = {
    "number": _words(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy "
        "eighty ninety hundred thousand million half third quarter dozen double triple twice "
        "percent percentage"
    ),
    "verdict": _words(
        "safe safely safer safety unsafe risk risks risky riskfree danger dangerous approve "
        "approved approval approves confirm confirmed confirms proceed permitted allowed "
        "recommend recommended guarantee guaranteed verdict feasible ok okay"
    ),
    "judgement": _words(
        "adequate adequately acceptable sufficient sufficiently insufficient enough healthy "
        "normal good fine well excellent stable reliable comfortable comfortably satisfactory "
        "satisfied satisfies workable reasonable minor negligible small slight slightly bad "
        "poor critical compromise compromised"
    ),
    "comparison": _words(
        "above below over under exceed exceeds exceeded exceeding higher lower greater less "
        "more fewer least most meet meets met within beyond fully all every none no never "
        "always any everywhere unaffected"
    ),
    "authority": _words(
        "standard standards regulation regulations regulatory guideline guidelines code codes "
        "requirement requirements typical typically usual usually common commonly industry "
        "epa awwa cpheeo iso bis http https www"
    ),
}


class GateResult(BaseModel):
    """Either a released text, or the problems that the model must correct."""

    model_config = ConfigDict(frozen=True)

    text: str | None
    problems: tuple[str, ...] = ()


def check_text(draft: str, facts: Mapping[str, str], required: Set[str]) -> GateResult:
    draft = unicodedata.normalize("NFKC", draft).strip()
    if not draft or len(draft) > MAX_LENGTH:
        return GateResult(text=None, problems=(f"length: use 1 to {MAX_LENGTH} characters",))

    slots = set(_SLOT.findall(draft))
    free_text = _SLOT.sub(" ", draft)
    problems = [f"unknown slot: {name}" for name in sorted(slots - facts.keys())]
    problems += [f"missing slot: {name}" for name in sorted(required - slots)]

    # Numbers in each alphabet, and also characters such as "½" and "²".
    if any(unicodedata.category(c).startswith("N") for c in free_text):
        problems.append("typed number: use a slot")
    # Only plain English letters. A Cyrillic letter can make a word that looks like "safe".
    strange = {c for c in free_text if not (c.isascii() and c.isalpha())
               and not unicodedata.category(c).startswith("N") and c not in _ALLOWED_PUNCTUATION}
    if strange or "{" in free_text or "}" in free_text:
        problems.append("character that is not permitted")

    words = set(_WORD.findall(free_text.lower().replace("’", "").replace("'", "")))
    if any(len(word) == 1 for word in words - {"a", "i"}):
        problems.append("spelled word: write complete words")  # for example "s-a-f-e"
    for kind, blocked in _BLOCKED.items():
        problems += [f"{kind} word: {word}" for word in sorted(words & blocked)]

    if problems:
        return GateResult(text=None, problems=tuple(problems))
    # One pass only: a "{" inside a fact, for example in a pipe name, is never filled again.
    return GateResult(text=_SLOT.sub(lambda match: facts[match[1]], draft))
