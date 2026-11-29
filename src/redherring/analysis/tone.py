"""Cautious-language index across concalls. Deterministic, lexicon-based.

Score = weighted cautious phrases per 1,000 words of *management* speech (moderator and
analysts excluded; safe-harbour disclaimers removed).

- Strong hedges (weight 2) express uncertainty or withheld commitment: "difficult to
  predict", "visibility is limited", "subject to", "too early to say".
- Moderate signals (weight 1) name problems or soften: "challenging", "headwinds",
  "softness", "delays", "cautious", "depending on" (often just explanatory). Modal
  verbs ("could", "may", "might") count only when the
  subject is the business ("we could", "demand may"), not "people on this call might".
- A sentence that says a problem is resolved ("behind us", "resolved", "overcome", "no
  longer") doesn't count its problem words: "the service challenges are now behind us" is
  confident, not cautious.

It's a keyword method: read the example sentences before drawing conclusions.
"""

from __future__ import annotations

import re

from redherring.analysis.promises import cite, sentences
from redherring.models import QuarterTone
from redherring.parsing.transcript import Transcript

STRONG = [
    r"difficult to (?:predict|say|comment|estimate|forecast|give (?:a|any) guidance)",
    r"hard to (?:say|predict|tell)",
    r"(?:limited|low|no) visibility",
    r"visibility (?:is|remains) (?:limited|low|poor|unclear)",
    r"uncertain(?:ty|ties)?",
    r"subject to",
    r"too early to (?:say|tell|comment|call)",
    r"not in a position to",
    r"(?:can't|cannot|won't|will not|don't|do not|not) (?:give|giving|provide|share) (?:any |a )?"
    r"(?:guidance|outlook|number|timeline)",
    r"wait and watch",
    r"we(?:'ll| will) have to see",
    r"remains? to be seen",
]
MODERATE = [
    r"challeng\w*",
    r"headwinds?",
    r"soft(?:ness|er)",
    r"subdued",
    r"muted",
    r"delay\w*",
    r"postpone\w*",
    r"deferr?(?:ed|al)",
    r"pressures?",
    r"cautious\w*",
    r"volatil\w*",
    r"slowdown",
    r"sluggish",
    r"weak(?:ness|er)",
    r"temporar\w*",
    r"hopefully",
    r"to some extent",
    r"depend(?:s|ing|ent)? (?:up)?on",  # often explanatory, so only a moderate signal
]
# Words that describe problems; cancelled when the same sentence says they're resolved.
PROBLEM = re.compile(
    r"(?i)\b(challeng\w*|headwinds?|pressures?|delay\w*|weak(?:ness|er)|soft(?:ness|er)|"
    r"slowdown|issues?)\b"
)
RESOLVED = re.compile(
    r"(?i)\b(behind us|resolved|overcome|addressed|fixed|no longer|turned the corner|"
    r"past us|eased|easing|largely over|in the past)\b"
)
MODAL = re.compile(
    r"(?i)\b(?:we|it|there|demand|margins?|growth|volumes?|revenues?|sales|costs?|"
    r"prices?|the market|the business)\s+(?:also\s+|still\s+)?(could|may|might)\b"
)
STRONG_RX = re.compile(r"(?i)\b(?:" + "|".join(STRONG) + r")\b")
MODERATE_RX = re.compile(r"(?i)\b(?:" + "|".join(MODERATE) + r")\b")
_DISCLAIMER = re.compile(
    r"(?i)forward[-\s]*looking|safe[-\s]*harbo|non[-\s]*gaap|actual results may|"
    r"risks and uncertainties"
)

# Kept for callers that import the old name.
HEDGE_RX = MODERATE_RX


def sentence_score(s: str) -> float:
    """Weighted cautious-language hits in one sentence."""
    strong = len(STRONG_RX.findall(s))
    moderate = MODERATE_RX.findall(s)
    if RESOLVED.search(s):
        moderate = [w for w in moderate if not PROBLEM.fullmatch(w)]
    modals = len(MODAL.findall(s))
    return 2.0 * strong + len(moderate) + 0.5 * modals


def hedge_score(t: Transcript) -> tuple[float, list[str], int]:
    """(weighted cautious phrases per 1,000 management words, examples, word count)."""
    sents = [s for turn in t.turns if turn.role == "management" for s in sentences(turn.text)]
    sents = [s for s in sents if not _DISCLAIMER.search(s)]
    words = sum(len(s.split()) for s in sents)
    if words == 0:
        return 0.0, [], 0
    scored = [(sentence_score(s), s) for s in sents]
    total = sum(sc for sc, _ in scored)
    # Examples: the sentences that produced the score, strongest first. Every quarter with
    # a score above zero shows at least one, even if its matches are only weak signals.
    ranked = sorted((x for x in scored if x[0] > 0), key=lambda x: -x[0])
    examples = [s if len(s) <= 300 else s[:297] + "..." for _, s in ranked[:3]]
    return round(1000 * total / words, 2), examples, words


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
    """Plain wording: compare the average of the first two and last two quarters."""
    if len(quarters) < 4:
        return None
    first = sum(q.hedging_score for q in quarters[:2]) / 2
    last = sum(q.hedging_score for q in quarters[-2:]) / 2
    span = f"{quarters[0].quarter}–{quarters[-1].quarter}"
    if first == 0:
        return f"Cautious-language index rose from 0 to {last:.1f} per 1,000 words ({span})."
    ratio = last / first
    if ratio >= 1.5:
        verb = "rose"
    elif ratio <= 0.67:
        verb = "fell"
    else:
        return (
            f"Cautious-language index roughly steady ({first:.1f} → {last:.1f} per 1,000 words, "
            f"{span})."
        )
    return (
        f"Cautious-language index {verb} from {first:.1f} to {last:.1f} per 1,000 words ({span})."
    )
