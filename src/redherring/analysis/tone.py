"""Hedging-language drift across concalls. Deterministic lexicon counting.

Score = hedging phrases per 1,000 words of *management* speech (moderator and analysts
excluded; forward-looking-statement disclaimers removed). A rising score means
management is qualifying its statements more. It's a signal to read, not a verdict.
"""

from __future__ import annotations

import re

from redherring.analysis.promises import cite, sentences
from redherring.models import QuarterTone
from redherring.parsing.transcript import Transcript

HEDGES = [
    r"challeng\w*",
    r"headwinds?",
    r"uncertain\w*",
    r"difficult to (?:predict|say|comment|"
    r"give|estimate)",
    r"hard to (?:say|predict)",
    r"hopefully",
    r"to some extent",
    r"subject to",
    r"depend(?:s|ing)? on",
    r"temporar\w*",
    r"one[- ]off",
    r"transient",
    r"soft(?:ness|er)",
    r"subdued",
    r"muted",
    r"delay\w*",
    r"postpone\w*",
    r"deferr?ed",
    r"pressure\w*",
    r"cautious\w*",
    r"wait and watch",
    r"not in a position to",
    r"(?:not|won't|don't|do not) (?:give|giving|provide|providing) (?:any )?guidance",
    r"lumpy",
    r"volatil\w*",
    r"slowdown",
    r"sluggish",
    r"weak(?:ness|er)?",
    r"tough",
    r"we(?:'ll| will) have to see",
    r"let(?:'s| us) see",
    r"too early to",
    r"(?:may|might|could) (?:not|take)",
    r"some time",
]
HEDGE_RX = re.compile(r"(?i)\b(?:" + "|".join(HEDGES) + r")\b")
_DISCLAIMER = re.compile(r"(?i)forward[- ]looking|safe harbo|non[- ]gaap|actual results may")


def hedge_score(t: Transcript) -> tuple[float, list[str], int]:
    """(hedges per 1,000 management words, example sentences, management word count)."""
    sents = [s for turn in t.turns if turn.role == "management" for s in sentences(turn.text)]
    sents = [s for s in sents if not _DISCLAIMER.search(s)]
    words = sum(len(s.split()) for s in sents)
    if words == 0:
        return 0.0, [], 0
    scored = [(len(HEDGE_RX.findall(s)), s) for s in sents]
    hits = sum(n for n, _ in scored)
    examples = [s for n, s in sorted(scored, key=lambda x: -x[0]) if n >= 1 and len(s) < 300][:3]
    return round(1000 * hits / words, 2), examples, words


def tone_by_quarter(company_name: str, transcripts: list[Transcript]) -> list[QuarterTone]:
    out = []
    for t in transcripts:
        score, examples, words = hedge_score(t)
        if words < 300:
            continue  # too little management speech to score
        out.append(
            QuarterTone(
                quarter=t.quarter or "?",
                hedging_score=score,
                example_phrases=examples,
                citation=cite(company_name, t),
            )
        )
    return out


def trend_summary(quarters: list[QuarterTone]) -> str | None:
    if len(quarters) < 4:
        return None
    first = sum(q.hedging_score for q in quarters[:2]) / 2
    last = sum(q.hedging_score for q in quarters[-2:]) / 2
    span = f"{quarters[0].quarter}→{quarters[-1].quarter}"
    if first == 0:
        return f"Hedging went from none to {last:.1f} per 1,000 words ({span})."
    ratio = last / first
    if ratio >= 1.3:
        return f"Hedging up {ratio:.1f}x ({first:.1f} → {last:.1f} per 1,000 words, {span})."
    if ratio <= 0.77:
        return f"Hedging down {1 / ratio:.1f}x ({first:.1f} → {last:.1f} per 1,000 words, {span})."
    return f"Hedging roughly flat ({first:.1f} → {last:.1f} per 1,000 words, {span})."
