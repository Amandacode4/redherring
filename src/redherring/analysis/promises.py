"""Promise extraction and checking, fully deterministic.

A *promise* is a management sentence that (1) looks forward, (2) names a business metric
and (3) states a quantified target. Metric, target number and deadline are pulled out by
pattern, so every field can be traced to the quote. The client model can read the quotes
and add judgement; it never invents numbers.

Checking: for each promise we look in later transcripts for management statements about the
same metric in the past tense with a number, and compare numbers in code:
- kept: a later reported value meets the target (within a small tolerance)
- missed: a later reported value, at or after the deadline, falls short
- dropped: deadline passed and the metric is never mentioned again
- pending: deadline not reached yet
- unverified: deadline passed, metric still discussed, but no comparable reported number
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re

from pydantic import BaseModel

from redherring.models import (
    Citation,
    DocType,
    Promise,
    PromiseCheck,
    PromiseStatus,
)
from redherring.parsing.transcript import Transcript, fiscal_quarter, quarter_end

# --- vocabularies (deliberately small and explicit) -----------------------------------

METRICS: dict[str, str] = {
    "revenue": r"revenue|top[- ]?line|sales(?! team)|turnover",
    "revenue growth": (
        r"(?:revenue|top[- ]?line|sales) growth|grow(?:th)? (?:in|of) (?:revenue|sales)"
    ),
    "ebitda margin": r"ebitda margins?|operating margins?",
    "ebitda": r"\bebitda\b(?! margin)",
    "gross margin": r"gross margins?",
    "pat margin": r"pat margins?|net (?:profit )?margins?",
    "margin": r"\bmargins?\b",
    "profit": r"\bpat\b|net profit|profitab|break[- ]?even|ebitda positive|bottom[- ]?line",
    "volume": r"volumes?|deliveries|units|vehicles|registrations|scooters|cars|drones",
    "market share": r"market share",
    "capacity": r"capacity|gwh|plant|facility|production",
    "order book": r"order ?book|order inflow|orders",
    "cash flow": r"cash flow|free cash|fcf",
    "capex": r"\bcapex\b|capital expenditure",
    "debt": r"\bdebt\b|borrowings|leverage",
    "exports": r"exports?",
    "stores": r"stores|outlets|touch ?points|dealers|distribut",
}
_METRIC_RX = {k: re.compile(v, re.I) for k, v in METRICS.items()}

_FORWARD = re.compile(
    r"(?i)\b(we (?:will|shall|would|expect|aim|target|plan|intend|hope|are confident|anticipate|"
    r"should|see|guide|are guiding|are looking|look to|want to|are targeting|are aiming|"
    r"are planning|are committed)|(?:our|the) (?:guidance|target|aim|goal|plan|outlook) "
    r"(?:is|remains|would be|will be)|going forward|by (?:the )?(?:end of )?(?:fy|q[1-4]|"
    r"next|this|20\d\d)|next (?:year|quarter|fiscal|financial year|\d+ (?:months|years|quarters))|"
    r"in the coming|over the next|guidance|look(?:ing)? ahead|outlook|remain encouraged|"
    r"should (?:be able to|reach|cross|achieve)|"
    r"will (?:reach|cross|achieve|be)|expect(?:ed|ing)? to)"
)
_PAST = re.compile(
    r"(?i)\b(was|were|stood at|came in at|reported|delivered|achieved|grew|registered|"
    r"recorded|clocked|ended (?:the|at)|closed (?:the|at)|for the (?:quarter|year)|"
    r"during the (?:quarter|year)|this quarter we|in q[1-4]|in fy ?\d\d)\b"
)
_NUM = (
    r"(?P<num>\d+(?:,\d{2,3})*(?:\.\d+)?)\s*"
    r"(?P<unit>%|percent|per cent|x\b|times|crores?|cr\b|lakhs?|million|mn\b|billion|bn\b|"
    r"k\b|thousand|gwh|mw|units|vehicles|stores|bps|basis points)?"
)
_NUM_RX = re.compile(_NUM, re.I)
_DEADLINE = re.compile(
    r"(?i)\b(?:by|in|for|during|till|until|through|before|within|end of|ahead to|to)\s+"
    r"(?:the\s+)?(?:end of\s+)?(?:(?P<q>q[1-4])\s*(?:of\s+)?)?(?:fy|fiscal|financial year)\s*'?\s*"
    r"(?P<fy>\d{2,4})\b"
)
_BARE_QUARTER = re.compile(
    r"(?i)\b(?:in|for|by|our|from|during)\s+(?:the\s+)?q([1-4])\b(?!\s*(?:fy|'))"
)
_REL_DEADLINE = re.compile(
    r"(?i)\b(next (?:fiscal|financial )?year|next quarter|this (?:fiscal|financial )?year|"
    r"this quarter|(?:by )?(?:the )?end of (?:the|this) year|next (?:\d+|two|three) years?|"
    r"next (?:\d+|two|three|six|12|18|24) months|coming quarters?|"
    r"(?:the )?(?:coming|current) (?:fiscal |financial )?year|"
    r"full[- ]year|for the (?:fiscal|financial) year|(?:in )?h2|second half|"
    r"remaining (?:part of the )?year)\b"
)
# Sentences that state a scenario rather than a reported number.
_HYPOTHETICAL = re.compile(
    r"(?i)\b(means|would|could|forecast\w*|project\w*|if|assum\w*|scenario|potential(?:ly)?|"
    r"aspir\w*|target\w*|plan\w*|aim\w*|idea|intend\w*)\b"
)
# Forward-looking but not a commitment: potentials, rules of thumb, conditions.
_NOT_COMMITMENT = re.compile(
    r"(?i)\b(potential|parity|rule of thumb|beyond|have to|need to|would need|if we|"
    r"for example|for instance|in some markets|theoretical\w*|hypothetical\w*|"
    r"industry|market (?:size|will)|by 20[3-9]\d)\b"
)
_HEDGE_BLOCKLIST = re.compile(r"(?i)forward[- ]looking statements?|safe harbo")

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


class _Number(BaseModel):
    value: float
    unit: str


def _parse_number(m: re.Match[str]) -> _Number | None:
    try:
        v = float(m["num"].replace(",", ""))
    except ValueError:
        return None
    unit = (m["unit"] or "").lower()
    unit = {
        "percent": "%",
        "per cent": "%",
        "cr": "crore",
        "crores": "crore",
        "mn": "million",
        "bn": "billion",
        "times": "x",
        "lakhs": "lakh",
        "basis points": "bps",
    }.get(unit, unit)  # noqa: E501
    return _Number(value=v, unit=unit)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT.split(re.sub(r"\s+", " ", text)) if s.strip()]


_SPECIFICITY = (
    "revenue growth",
    "ebitda margin",
    "gross margin",
    "market share",
    "order book",
    "cash flow",
    "ebitda",
    "profit",
    "revenue",
    "capex",
    "debt",
    "exports",
    "capacity",
    "stores",
    "volume",
)


def find_metric(sentence: str, near: int | None = None) -> str | None:
    """Metric named in the sentence; if `near` (a char position) is given, the closest one."""
    best: tuple[int, int, str] | None = None
    for rank, name in enumerate(_SPECIFICITY):
        for m in _METRIC_RX[name].finditer(sentence):
            if near is None:
                dist = 0
            elif m.end() <= near:
                dist = near - m.end()
            else:  # named after the number: usually describes something else
                dist = 2 * (m.start() - near) + 20
            cand = (dist, rank, name)
            if best is None or cand < best:
                best = cand
    return best[2] if best else None


_RANGE = re.compile(
    r"(?P<lo>\d+(?:,\d{2,3})*(?:\.\d+)?)\s*%?\s*(?:to|-|–|—|and)\s*(?:INR|Rs\.?|₹)?\s*"
    r"(?P<hi>\d+(?:,\d{2,3})*(?:\.\d+)?)\s*(?P<unit>%|percent|crores?|cr\b|lakhs?|million|"
    r"bn\b|billion|x\b|gwh|units|vehicles|bps)",
    re.I,
)


def _target_match(sentence: str) -> tuple[_Number, int] | None:
    """First quantity with a unit (%, crore, x, units...), skipping years and FY/Q labels.
    For a range ("500 to 550 crore", "11% to 14%") the lower bound is the target."""
    rng = _RANGE.search(sentence)
    for m in _NUM_RX.finditer(sentence):
        if rng and rng.start() <= m.start() < rng.end():
            n = _parse_number(re.match(_NUM, rng["lo"] + " " + rng["unit"], re.I))
            if n:
                return n, rng.start()
        before = sentence[max(0, m.start() - 3) : m.start()].lower()
        if re.fullmatch(r"(19|20)\d\d", m["num"]) or "fy" in before or before.endswith("q"):
            continue
        n = _parse_number(m)
        if n and n.unit:
            return n, m.start()
    return None


_GROWTH_WORDS = re.compile(
    r"(?i)\b(grow\w*|grew|growth|increase\w*|rise|rose|up by|up|yoy|y-o-y|qoq|q-o-q|"
    r"year[- ]on[- ]year|month[- ]on[- ]month|"
    r"declin\w*|down by|cagr|jump\w*)\b"
)
_CEILING_WORDS = re.compile(
    r"(?i)\b(below|under|less than|at most|not more than|reduce\w*|"
    r"cut|lower|bring down|cap(?:ped)?)\b"
)


_NOT_A_PROMISE = re.compile(
    r"(?i)\b(impact|hit|non[- ]cash|one[- ]time|one[- ]off|exceptional|write[- ]?off|"
    r"provision|loss of|cost of|price|priced|discount)\b"
)


_COUNT_WORDS = re.compile(
    r"(?i)^\W*(?:\w+\s+){0,3}?(vehicles?|units?|scooters?|motorcycles?|bikes?|cars?|drones?|"
    r"pens?|pencils?|orders?|stores?|outlets?|customers?)\b"
)
_MONEY_UNITS = {"crore", "billion", "lakh", "million"}


def fix_metric_by_unit(metric: str, unit: str, sentence: str, pos: int) -> str | None:
    """Counts are volume ('3.25 lakh vehicles'); rupee amounts are never volume."""
    after = sentence[pos : pos + 60]
    m = _COUNT_WORDS.search(re.sub(r"^[\d.,\s]+(?:crores?|lakhs?|million|units?)?", "", after))
    if m and metric not in ("capacity", "stores", "order book"):
        return "stores" if m[1].lower().startswith(("store", "outlet")) else "volume"
    if metric == "volume" and unit in _MONEY_UNITS:
        return None  # a rupee amount labelled as volume: ambiguous, drop
    return metric


# Metrics whose % target is unambiguous as a level (a margin, a share, a utilisation).
_PCT_LEVEL_OK = {"ebitda margin", "gross margin", "pat margin", "margin", "market share"}
_GROWTH_NAMES = {
    "revenue": "revenue growth",
    "revenue growth": "revenue growth",
    "ebitda": "ebitda growth",
    "profit": "profit growth",
    "volume": "volume growth",
    "exports": "export growth",
    "order book": "order book growth",
}


def normalise_metric(
    metric: str, unit: str, kind: str, sentence: str = "", pos: int = 0
) -> str | None:
    """Give a % target a precise meaning, or None if it's ambiguous.

    "EBITDA of 11%" is a margin; "revenue ... 18% growth" is revenue growth; "revenue ... 2%"
    could be a share, a margin or growth, so it is rejected rather than guessed.
    """
    if unit != "%":
        return metric
    if kind == "growth":
        return _GROWTH_NAMES.get(metric, metric if metric in _PCT_LEVEL_OK else None)
    window = sentence[max(0, pos - 60) : pos + 40].lower()
    if metric == "ebitda":
        return "ebitda margin"
    if metric == "profit" and "margin" in window:
        return "pat margin"
    if metric == "capacity" and "utili" in window:
        return "capacity utilisation"
    return metric if metric in _PCT_LEVEL_OK else None


def number_kind(sentence: str, pos: int) -> str:
    """'growth' if growth language sits near the number, else 'level'."""
    window = sentence[max(0, pos - 70) : pos + 40]
    return "growth" if _GROWTH_WORDS.search(window) else "level"


def is_ceiling(sentence: str, pos: int, metric: str | None) -> bool:
    window = sentence[max(0, pos - 50) : pos]
    return metric == "debt" or bool(_CEILING_WORDS.search(window))


def _target(sentence: str) -> _Number | None:
    found = _target_match(sentence)
    return found[0] if found else None


def resolve_deadline(sentence: str, said_quarter: str) -> str | None:
    """Deadline as a fiscal label: 'FY26' or 'Q3FY26'."""
    if m := _DEADLINE.search(sentence):
        fy = int(m["fy"]) % 100
        return f"{m['q'].upper()}FY{fy:02d}" if m["q"] else f"FY{fy:02d}"
    if m := _BARE_QUARTER.search(sentence):
        # "our Q1 outlook", "in Q4": the next such quarter after the call
        q = int(m[1])
        cand = add_quarters(said_quarter, 1)
        for _ in range(4):
            if cand.startswith(f"Q{q}"):
                return cand
            cand = add_quarters(cand, 1)
    if m := _REL_DEADLINE.search(sentence):
        cur_fy = int(said_quarter[-2:])
        phrase = m[1].lower()
        if "quarter" in phrase:
            end = quarter_end(said_quarter) + dt.timedelta(days=95)
            return fiscal_quarter(end)
        if "next" in phrase and "year" in phrase and not re.search(r"\d|two|three", phrase):
            return f"FY{cur_fy + 1:02d}"
        if "coming" in phrase and "quarter" not in phrase:
            return f"FY{cur_fy + 1:02d}"
        if any(
            w in phrase
            for w in (
                "this",
                "end of",
                "full",
                "fiscal year",
                "financial year",
                "h2",
                "second half",
                "remaining",
                "coming year",
            )
        ):
            return f"FY{cur_fy:02d}"
        n = re.search(r"(\d+|two|three|six)", phrase)
        k = {"two": 2, "three": 3, "six": 6}.get(n[1]) if n else None
        k = k or (int(n[1]) if n and n[1].isdigit() else 1)
        if "month" in phrase:
            return f"FY{cur_fy + max(1, round(k / 12)):02d}"
        return f"FY{cur_fy + k:02d}"
    return None


DEFAULT_HORIZON_QUARTERS = 4  # no time frame stated: assume about a year


def add_quarters(quarter: str, n: int) -> str:
    end = quarter_end(quarter)
    return fiscal_quarter(end + dt.timedelta(days=int(91.3 * n)))


def deadline_end(deadline: str) -> dt.date:
    if deadline.startswith("Q"):
        return quarter_end(deadline)
    return dt.date(2000 + int(deadline[2:]), 3, 31)


def _promise_id(quarter: str, sentence: str) -> str:
    return quarter + "-" + hashlib.sha1(sentence.encode()).hexdigest()[:8]


def cite(company_name: str, t: Transcript, page: int | None = None) -> Citation:
    return Citation(
        source_doc=f"{company_name} {t.quarter} earnings call transcript"
        + (f" ({t.call_date.isoformat()})" if t.call_date else ""),
        doc_type=DocType.CONCALL_TRANSCRIPT,
        page=page,
        quarter=t.quarter,
        url=t.url,
    )


def extract_promises(company_name: str, transcripts: list[Transcript]) -> list[Promise]:
    out: list[Promise] = []
    seen: set[tuple[str, str, str | None]] = set()
    for t in transcripts:
        if not t.quarter:
            continue
        for turn in t.turns:
            if turn.role != "management":
                continue
            for s in sentences(turn.text):
                if len(s) > 500 or len(s) < 30 or _HEDGE_BLOCKLIST.search(s):
                    continue
                tm = _target_match(s)
                if not tm:
                    continue
                target, pos = tm
                # The forward-looking phrase must be in the same stretch as the number.
                if not any(0 <= pos - f.start() <= 140 for f in _FORWARD.finditer(s)):
                    continue
                metric = find_metric(s, near=pos)
                if not metric:
                    continue
                if _NOT_A_PROMISE.search(s[max(0, pos - 80) : pos + 20]):
                    continue
                if _NOT_COMMITMENT.search(s):
                    continue
                if re.match(r"[\d.,]+\s*(?:%|percent|per cent)\s+of\b", s[pos:], re.I):
                    continue  # "20% of margin savings": a share of something else
                metric = fix_metric_by_unit(metric, target.unit, s, pos)
                if metric is None:
                    continue
                metric = normalise_metric(metric, target.unit, number_kind(s, pos), s, pos)
                if metric is None:
                    continue  # ambiguous target (e.g. "revenue ... 2%"): not a usable promise
                deadline = resolve_deadline(s, t.quarter)
                inferred = deadline is None
                if inferred:
                    deadline = add_quarters(t.quarter, DEFAULT_HORIZON_QUARTERS)
                tgt = f"{target.value:g}{' ' + target.unit if target.unit not in ('%', '') else target.unit}"  # noqa: E501
                key = (metric, tgt, None if inferred else deadline)
                if key in seen:
                    continue  # repeated guidance: keep the first time it was said
                seen.add(key)
                out.append(
                    Promise(
                        id=_promise_id(t.quarter, s),
                        statement=s,
                        metric=metric,
                        target=tgt,
                        deadline=deadline,
                        deadline_inferred=inferred,
                        speaker=turn.speaker,
                        quarter=t.quarter,
                        citation=cite(company_name, t, turn.page),
                    )
                )
    return out


# --- checking -------------------------------------------------------------------------


class _Actual(BaseModel):
    value: float
    unit: str
    kind: str
    sentence: str
    transcript: Transcript
    page: int


_SCOPE = re.compile(
    r"(?i)\b(excluding|ex-|subsidiar\w*|segment|division|vertical|standalone|"
    r"domestic|export\w*|international|b2b|b2c|product line|\w+ business|they)\b"
)


_SEQUENTIAL = re.compile(
    r"(?i)\b(q-?o-?q|sequential\w*|quarter[- ]on[- ]quarter)\b|from\s+(?:rs\.?|inr|₹)?\s*[\d,.]+\s*"
    r"crores?\s+in\s+q[1-4]"
)


def metric_distance(sentence: str, metric: str, pos: int) -> int:
    """Characters between the nearest mention of `metric` before the number and the number."""
    best = 10**6
    for m in _metric_rx(metric).finditer(sentence):
        if m.end() <= pos:
            best = min(best, pos - m.end())
        elif m.start() - pos <= 15:  # unit-like metric right after the number ("6 GWh")
            best = 0
    if metric.endswith("growth") and best == 10**6:  # "grew 18%" style
        for m in _GROWTH_WORDS.finditer(sentence):
            if m.end() <= pos:
                best = min(best, pos - m.end())
    return best


def scope_mismatch(promise: str, actual: str) -> bool:
    """An actual about a narrower scope (a subsidiary, a segment, 'excluding X') doesn't
    settle a company-level promise, unless the promise named the same scope."""
    a = {m.lower() for m in _SCOPE.findall(actual)}
    p = {m.lower() for m in _SCOPE.findall(promise)}
    return bool(a - p)


_GENERIC_QUALIFIERS = {
    "our",
    "the",
    "total",
    "consolidated",
    "overall",
    "net",
    "gross",
    "operating",
    "company",
    "company's",
    "group",
    "a",
    "an",
    "its",
    "of",
    "in",
    "and",
    "with",
    "for",
    "quarterly",
    "annual",
    "q1",
    "q2",
    "q3",
    "q4",
}


def _unit_matches(sentence: str, unit: str) -> list[tuple[_Number, int]]:
    """Every quantity in the sentence with the given unit (ranges give their lower bound)."""
    out = []
    for m in _NUM_RX.finditer(sentence):
        before = sentence[max(0, m.start() - 3) : m.start()].lower()
        if re.fullmatch(r"(19|20)\d\d", m["num"]) or "fy" in before or before.endswith("q"):
            continue
        n = _parse_number(m)
        if n and n.unit == unit:
            out.append((n, m.start()))
    return out


def qualifier_mismatch(promise: str, actual: str, metric: str, pos: int) -> bool:
    """'Auto revenue', 'service revenue': a specific word right before the metric names a
    narrower scope than the promise, unless the promise used the same word."""
    for m in _metric_rx(metric).finditer(actual):
        if m.end() > pos:
            break
        words = re.findall(r"[A-Za-z']+", actual[max(0, m.start() - 25) : m.start()])
        if words and words[-1].lower() not in _GENERIC_QUALIFIERS:
            return words[-1].lower() not in promise.lower()
    return False


def _actuals(
    metric: str, unit: str, kind: str, transcripts: list[Transcript], promise_statement: str = ""
) -> list[_Actual]:
    """Past-tense management statements reporting `metric` as a number in the same unit.

    Filters (each documented in check_promise): no forward-looking or hypothetical wording,
    same scope as the promise, not quarter-on-quarter growth for a YoY target, and the number
    must sit close to the metric it describes.
    """
    found = []
    for t in transcripts:
        for turn in t.turns:
            if turn.role != "management":
                continue
            for s in sentences(turn.text):
                if not _PAST.search(s) or _FORWARD.search(s) or _HYPOTHETICAL.search(s):
                    continue
                if scope_mismatch(promise_statement, s):
                    continue
                if kind == "growth" and _SEQUENTIAL.search(s):
                    continue  # quarter-on-quarter growth isn't comparable to a YoY target
                for n, pos in _unit_matches(s, unit):
                    if number_kind(s, pos) != kind or metric_distance(s, metric, pos) > 80:
                        continue
                    found_metric = normalise_metric(
                        find_metric(s, near=pos) or "", n.unit, number_kind(s, pos), s, pos
                    )
                    if found_metric != metric:
                        continue
                    if qualifier_mismatch(promise_statement, s, metric, pos):
                        continue
                    found.append(
                        _Actual(
                            kind=kind,
                            value=n.value,
                            unit=n.unit,
                            sentence=s,
                            transcript=t,
                            page=turn.page,
                        )
                    )
                    break
    return found


def _metric_rx(metric: str) -> re.Pattern[str]:
    if metric in _METRIC_RX:
        return _METRIC_RX[metric]
    base = metric.replace(" growth", "").replace(" utilisation", "")
    base = {"export": "exports"}.get(base, base)
    return _METRIC_RX.get(base, re.compile(re.escape(base), re.I))


def _mentions(metric: str, transcripts: list[Transcript]) -> int:
    rx = _metric_rx(metric)
    return sum(
        1
        for t in transcripts
        for turn in t.turns
        if turn.role == "management" and rx.search(turn.text)
    )


def _split_target(target: str) -> tuple[float, str]:
    m = re.match(r"([\d.]+)\s*(.*)", target)
    return (float(m[1]), m[2].strip()) if m else (0.0, "")


def comparable(actual: float, target: float, unit: str) -> bool:
    """Is a reported number about the same thing as the target? Far-off values usually
    measure something else (a segment vs the whole company, a subsidiary's margin)."""
    if target <= 0:
        return False
    if unit == "%":
        return abs(actual - target) <= 6 or 0.55 <= actual / target <= 1.8
    return 0.55 <= actual / target <= 2.5  # beating a capacity/volume target counts


_STOCK_METRICS = {"capacity", "stores", "order book", "debt"}
_PERIOD_SUFFIXES = ("growth", "margin", "market share", "utilisation")


_TO_CRORE = {"crore": 1.0, "lakh": 0.01, "million": 0.1, "billion": 100.0}


def company_level(statement: str) -> bool:
    """Is a revenue promise about the whole company (not a segment or product)?"""
    if re.search(r"(?i)\b(consolidated|total|overall|company(?:'s)?|group)\b", statement):
        return True
    for m in re.finditer(r"(?i)\b(revenue|sales|top[- ]?line)\b", statement):
        words = re.findall(r"[A-Za-z']+", statement[max(0, m.start() - 25) : m.start()])
        if words and words[-1].lower() not in _GENERIC_QUALIFIERS:
            return False
    return True


def _official_check(p: Promise, company_name: str, official, deadline_q: str):  # noqa: ANN001, ANN202
    """Settle a company-level revenue / revenue-growth promise on official results."""
    if official is None or p.metric not in ("revenue", "revenue growth"):
        return None
    if not company_level(p.statement):
        return None
    target_v, unit = _split_target(p.target or "")
    if deadline_q.startswith("FY"):
        end, months = dt.date(2000 + int(deadline_q[2:]), 3, 31), 12
    else:
        end, months = quarter_end(deadline_q), 3
    cur = official.revenue(end, months)
    if not cur:
        return None
    value, point = cur
    cites = [p.citation, official.citation(point)]
    if p.metric == "revenue":
        if unit not in _TO_CRORE:
            return None
        target_cr = target_v * _TO_CRORE[unit]
        if not 0.55 <= value / target_cr <= 2.5:
            return None  # not comparable: probably a segment or product target
        actual, shown = value, f"₹{value:,.0f} cr"
        ok = value >= target_cr * 0.98
    else:
        prev_end = end.replace(year=end.year - 1)
        prev = official.revenue(prev_end, months)
        if not prev or unit != "%":
            return None
        actual = round(100 * (value / prev[0] - 1), 1)
        cites.append(official.citation(prev[1]))
        shown = f"{actual:g}% (₹{value:,.0f} cr vs ₹{prev[0]:,.0f} cr a year earlier)"
        ok = actual >= target_v - 0.02 * target_v
    status = PromiseStatus.KEPT if ok else PromiseStatus.MISSED
    period = "fiscal year" if months == 12 else "quarter"
    return PromiseCheck(
        promise=p,
        status=status,
        actual=shown.split(" (")[0],
        evidence=f"Target {p.target} by {deadline_q}; official consolidated results for the "
        f"{period} ended {end}: revenue {shown}.",
        citations=cites,
    )


def check_promise(
    p: Promise,
    company_name: str,
    transcripts: list[Transcript],
    today: dt.date,
    official=None,  # noqa: ANN001 - OfficialRevenue | None
) -> PromiseCheck:
    """Resolve a promise against what management later reported on calls.

    - pending: no call yet covers the deadline quarter
    - kept: a later reported number meets the target (for growth/margin/share targets, a
      number reported around the deadline; for capacity-type targets, any time up to two
      quarters after it)
    - missed: comparable numbers were reported around the deadline and none met it
    - dropped: deadline covered, and the metric is never mentioned again by management
    - unverified: deadline covered, metric still discussed, no comparable number found
    """
    target_v, unit = _split_target(p.target or "")
    deadline_q = p.deadline or add_quarters(p.quarter, DEFAULT_HORIZON_QUARTERS)
    dl_end = deadline_end(deadline_q)
    # Official results settle company-level revenue promises before anything said on calls.
    if (res := _official_check(p, company_name, official, deadline_q)) is not None:
        return res
    said_end = quarter_end(p.quarter)
    later = [t for t in transcripts if t.quarter and quarter_end(t.quarter) > said_end]
    covered = [t for t in later if quarter_end(t.quarter) >= dl_end]
    tm = _target_match(p.statement)
    pos = tm[1] if tm else 0
    kind = number_kind(p.statement, pos)
    lower_better = is_ceiling(p.statement, pos, p.metric)
    # Flows (revenue, margins, growth, volume, capex...) are judged on the deadline period;
    # stocks (capacity, stores, order book, debt) count whenever they are reached.
    period_metric = (p.metric or "") not in _STOCK_METRICS

    def meets(v: float) -> bool:
        tol = 0.02 * target_v
        return v <= target_v + tol if lower_better else v >= target_v - tol

    acts = _actuals(p.metric or "", unit, kind, later, p.statement) if p.metric and unit else []
    # A reported number far from the target is about something else (a segment vs the
    # whole company, a different period): only numbers of comparable size settle a promise.
    acts = [a for a in acts if comparable(a.value, target_v, unit)]
    if period_metric:
        # Growth/margin/share targets are judged on the deadline period itself: the quarters
        # of that fiscal year, or that one quarter.
        if deadline_q.startswith("FY"):
            # A full-year target is settled by the full year (the Q4 call), not by a good
            # or bad quarter along the way; earlier quarters only show progress.
            lo = quarter_end(f"Q4{deadline_q}")
        else:
            lo = quarter_end(add_quarters(deadline_q, -1)) + dt.timedelta(days=1)
        hi = dl_end
    else:
        # Capacity, volume, amounts: reached any time from the promise up to the call
        # that covers the quarter after the deadline.
        lo, hi = said_end + dt.timedelta(days=1), dl_end + dt.timedelta(days=92)
    window = [a for a in acts if lo <= quarter_end(a.transcript.quarter) <= hi]
    when = f"by {deadline_q}" + (
        " (no time frame stated; assumed ~4 quarters)" if p.deadline_inferred else ""
    )

    hit = next((a for a in window if meets(a.value)), None)
    if hit:
        return PromiseCheck(
            promise=p,
            status=PromiseStatus.KEPT,
            actual=f"{hit.value:g}{unit}",
            evidence=f"Target {p.target} {when}; reported in {hit.transcript.quarter}: "
            f'"{hit.sentence}"',
            citations=[p.citation, cite(company_name, hit.transcript, hit.page)],
        )
    if not covered:
        progress, cites = "", [p.citation]
        if acts:
            a = acts[-1]
            state = "on track" if meets(a.value) else "behind so far"
            progress = f" Latest reported ({a.transcript.quarter}): {a.value:g}{unit}, {state}."
            cites.append(cite(company_name, a.transcript, a.page))
        return PromiseCheck(
            promise=p,
            status=PromiseStatus.PENDING,
            actual=f"{acts[-1].value:g}{unit}" if acts else None,
            evidence=f"Target {p.target} {when}; no call covering {deadline_q} yet.{progress}",
            citations=cites,
        )
    if window:
        a = window[-1]
        return PromiseCheck(
            promise=p,
            status=PromiseStatus.MISSED,
            actual=f"{a.value:g}{unit}",
            evidence=f"Target {p.target} {when}; reported in {a.transcript.quarter}: "
            f'"{a.sentence}"',
            citations=[p.citation, cite(company_name, a.transcript, a.page)],
        )
    if p.metric and _mentions(p.metric, covered) == 0:
        return PromiseCheck(
            promise=p,
            status=PromiseStatus.DROPPED,
            citations=[p.citation],
            evidence=f"Target {p.target} {when}. Management did not mention {p.metric} in the "
            f"{len(covered)} call(s) from {covered[0].quarter} on.",
        )
    return PromiseCheck(
        promise=p,
        status=PromiseStatus.UNVERIFIED,
        citations=[p.citation],
        evidence=f"Target {p.target} {when}. {p.metric} is still discussed, but management "
        "didn't state a comparable number on later calls. Check the results filings.",
    )
