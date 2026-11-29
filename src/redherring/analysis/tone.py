"""Cautious-language index across concalls. Deterministic, lexicon-based.

Score = weighted cautious phrases per 1,000 words of *management* speech (moderator and
analysts excluded; safe-harbour disclaimers removed). Forward-looking uncertainty weighs
more than mentions of problems:

- weight 2, withheld commitment or stated uncertainty: "difficult to predict", "visibility
  is limited", "subject to", "too early to say", "not giving any timeline", "will not
  share a number".
- weight 1, modal uncertainty about the business: "we could", "demand may", "it might"
  (not "people on this call might").
- weight 0.5, softeners: "hopefully", "to some extent", "depending on", "we remain
  cautious". Not counted in a sentence that reports an achievement or improvement.
- weight 0.5, problem words ("challenge", "pressures", "delays", "headwinds"), counted only
  in forward-looking sentences, and not when the sentence reports an achievement ("despite
  a challenging environment, we sustained margin"), describes the past ("we had a capacity
  challenge") or says the problem is resolved ("now behind us").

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
    r"(?:can't|cannot) predict",
    r"(?:limited|low|no) visibility",
    r"visibility (?:is|remains) (?:limited|low|poor|unclear)",
    r"uncertain(?:ty|ties)?",
    r"subject to",
    r"too early to (?:say|tell|comment|call)",
    r"not in a position to",
    r"(?:can't|cannot|won't|will not|don't|do not|not) (?:give|giving|provide|providing|share|"
    r"sharing) (?:any |a )?(?:guidance|outlook|number|timeline)",
    r"wait and watch",
    r"we(?:'ll| will) have to see",
    r"remains? to be seen",
]
SOFT = [
    r"hopefully",
    r"to some extent",
    r"depend(?:s|ing|ent)? (?:up)?on",
    r"(?:we|we're|we are|remain|remaining|stay|staying) (?:a bit |somewhat |slightly )?cautious",
    r"temporar\w*",
    r"volatil\w*",
]
PROBLEM_WORDS = [
    r"challeng\w*",
    r"headwinds?",
    r"soft(?:ness|er)",
    r"subdued",
    r"muted",
    r"delay\w*",
    r"postpone\w*",
    r"deferr?(?:ed|al)",
    r"pressures?",
    r"slowdown",
    r"sluggish",
    r"weak(?:ness|er)",
]
RESOLVED = re.compile(
    r"(?i)\b(behind us|resolved|overcome|addressed|fixed|no longer|turned the corner|"
    r"past us|eased|easing|largely over|in the past)\b"
)
ACHIEVED = re.compile(
    r"(?i)\b(despite|sustained|sustain|improv\w*|achiev\w*|grew|grown|delivered|record|"
    r"expanded|increased|reached|beat|held up|strong(?:er)?)\b"
)
PAST = re.compile(r"(?i)\b(had|was|were|faced|used to|last (?:quarter|year)|previously)\b")
PAST_ABILITY = re.compile(
    r"(?i)\b(earlier|was|were|had|started|during (?:the|this) quarter|last (?:quarter|year)|"
    r"historically|in the quarter)\b"
)
FORWARD = re.compile(
    r"(?i)\b(will|would|going forward|next (?:quarter|year|few)|coming|expect\w*|outlook|"
    r"guidance|may|might|could|should|ahead)\b"
)
MODAL = re.compile(
    r"(?i)\b(?:we|it|there|demand|margins?|growth|volumes?|revenues?|sales|costs?|"
    r"prices?|the market|the business)\s+(?:also\s+|still\s+)?(could|may|might)\b"
)
STRONG_RX = re.compile(r"(?i)\b(?:" + "|".join(STRONG) + r")\b")
SOFT_RX = re.compile(r"(?i)\b(?:" + "|".join(SOFT) + r")\b")
PROBLEM_RX = re.compile(r"(?i)\b(?:" + "|".join(PROBLEM_WORDS) + r")\b")
MODERATE_RX = re.compile(r"(?i)\b(?:" + "|".join(SOFT + PROBLEM_WORDS) + r")\b")
PROBLEM = PROBLEM_RX
_DISCLAIMER = re.compile(
    r"(?i)forward[-\s]*looking|safe[-\s]*harbo|non[-\s]*gaap|actual results may|"
    r"risks and uncertainties"
)

# Kept for callers that import the old name.
HEDGE_RX = MODERATE_RX


def sentence_score(s: str) -> float:
    """Weighted cautious-language hits in one sentence (weights in the module docstring)."""
    strong = len(STRONG_RX.findall(s))
    found = MODAL.findall(s)
    if PAST_ABILITY.search(s):  # "earlier we could get", "we could minimize ... this quarter"
        found = [m for m in found if m.lower() != "could"]
    modals = len(found)
    achieved = bool(ACHIEVED.search(s))
    soft = 0 if achieved else len(SOFT_RX.findall(s))
    forward = bool(FORWARD.search(s))
    past_only = bool(PAST.search(s)) and not forward
    problems = 0
    if forward and not (achieved or past_only or RESOLVED.search(s)):
        problems = len(PROBLEM_RX.findall(s))
    return 2.0 * strong + 1.0 * modals + 0.5 * soft + 0.5 * problems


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
    """Compare the average of the first two quarters with the average of the last two, and
    say so, naming the quarters, so the headline can be recomputed from the bars."""
    if len(quarters) < 4:
        return None
    first = sum(q.hedging_score for q in quarters[:2]) / 2
    last = sum(q.hedging_score for q in quarters[-2:]) / 2
    a = f"{quarters[0].quarter}–{quarters[1].quarter}"
    b = f"{quarters[-2].quarter}–{quarters[-1].quarter}"
    pair = f"from {first:.2f} ({a} average) to {last:.2f} ({b} average) per 1,000 words"
    if first == 0:
        return f"Cautious-language index rose {pair}."
    ratio = last / first
    if ratio >= 1.5:
        return f"Cautious-language index rose {pair}."
    if ratio <= 0.67:
        return f"Cautious-language index fell {pair}."
    return f"Cautious-language index roughly steady: {pair}."
