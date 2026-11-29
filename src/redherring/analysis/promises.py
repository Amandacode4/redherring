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
    "order book": r"order ?book|order inflow",
    "orders": r"\borders\b|bookings",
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
    r"(?:the\s+)?(?:current\s+|coming\s+)?(?:whole\s+|full\s+|entire\s+)?(?:year\s+of\s+)?"
    r"(?:end of\s+)?(?:(?:financial|fiscal)\s+year\s+(?=fy))?"
    r"(?:(?P<q>q[1-4])\s*(?:of\s+)?)?(?:fy|fiscal|financial year)\s*'?\s*"
    r"(?P<fy>\d{2,4})\b"
)
_BARE_QUARTER = re.compile(
    r"(?i)(?:\b(?:in|for|by|our|from|during)\s+(?:the\s+)?q([1-4])\b(?!\s*(?:fy|'))"
    r"|\bq([1-4])\s+onwards\b)"
)
_BARE_FY = re.compile(r"(?i)(?<!q[1-4]\s)(?<!q[1-4])\bfy\s*'?\s*(\d{2})\b(?!\s*-)")
_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    )
}
_MONTH_DEADLINE = re.compile(
    r"(?i)\b(?:by|till|until|before|by the end of|end of)\s+(?P<mon>january|february|march|"
    r"april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|"
    r"aug|sept?|oct|nov|dec)\b\.?(?:\s*'?(?P<yr>20\d\d|\d\d)\b)?"
)
_REL_DEADLINE = re.compile(
    r"(?i)\b(next (?:fiscal|financial )?year|next quarter|this (?:fiscal|financial )?year|"
    r"this quarter|(?:by )?(?:the )?end of (?:the|this) year|next (?:\d+|two|three) years?|"
    r"next (?:\d+|two|three|six|12|18|24) months|coming quarters?|"
    r"(?:the )?(?:coming|current) (?:fiscal |financial )?year|"
    r"full[- ]year|for the (?:fiscal|financial) year|(?:in )?h2|second half|"
    r"remaining (?:part of the )?year|second half|first half)\b"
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
    r"industry|market (?:size|will)|by 20[3-9]\d|whether|waiting for|final decision|"
    r"once we|subject to approval|tariffs?|dut(?:y|ies))\b"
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


_SPECIFICITY_EXTRA = ("orders",)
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
    "orders",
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


def number_kind(sentence: str, pos: int, unit: str = "%") -> str:
    """'growth' if growth language sits near a percentage, else 'level' (a GWh, ₹ or unit
    count is always a level, even in "scaling up to 5.9 GWh")."""
    if unit not in ("%", "bps"):
        return "level"
    window = sentence[max(0, pos - 70) : pos + 40]
    return "growth" if _GROWTH_WORDS.search(window) else "level"


def is_ceiling(sentence: str, pos: int, metric: str | None) -> bool:
    window = sentence[max(0, pos - 50) : pos]
    return metric == "debt" or bool(_CEILING_WORDS.search(window))


# --- quantities: every number with a unit, normalised --------------------------------

_COUNT_NOUN = (
    r"deliveries|units?|vehicles?|scooters?|motorcycles?|bikes?|cars?|orders?|"
    r"registrations?|products?|drones?|pens?|pencils?|customers?|stores?|outlets?"
)
_QTY = re.compile(
    r"(?i)(?P<lo>\d+(?:,\d{2,3})*(?:\.\d+)?)\s*(?P<lomul>k|lakh|lakhs|thousand)?"
    r"(?:(?:\s*%\s*(?:to|-|–|—)\s*(?=[\d.,]+\s*%)|\s*(?:to|-|–|—)\s*(?:INR|Rs\.?|₹)?\s*)"
    r"(?P<hi>\d+(?:,\d{2,3})*(?:\.\d+)?))?"
    r"\s*(?P<unit>%|percent|per cent|x\b|times|crores?|cr\b|lakhs?|million|mn\b|billion|bn\b|"
    r"k\b|thousand|gwh|mw\b|bps|basis points)?"
    r"(?P<count>\s*(?:[A-Za-z-]+\s+){0,2}?(?:" + _COUNT_NOUN + r")\b)?"
)
_MONEY = {"crore", "lakh", "million", "billion"}
_MULT = {"k": 1e3, "thousand": 1e3, "lakh": 1e5, "lakhs": 1e5, "million": 1e6, "crore": 1e7}
# Words right after a number that say it measures something else ("11% BOM cost reduction").
_DESCRIBES_OTHER = re.compile(
    r"(?i)^\s*(?:(?:%|percent|per cent)\s+of\b|(?:%|percent)?\s*(?:bom|cost|reduction|discount|"
    r"savings?|points?|off\b|of (?:the|our|its|their|cost|bom)|share of|contribution|duty|"
    r"tax|gst|interest|yield|rate\b|warranty|stake|dilution|incentive|pli\b))"
)


_LABEL_BEFORE = re.compile(
    r"(?i)\b(?:gen(?:eration)?|version|phase|series|model|v|mk|s|cell)\s*-?\s*$"
)
_THRESHOLD = re.compile(r"(?i)\bat\s+(?:that|this)\s*(?:~|about|around)?\s*$")


class Quantity(BaseModel):
    value: float
    unit: str  # "%", "crore", "units", "gwh", "x", "bps", "million", ...
    pos: int
    end: int
    count_noun: str | None = None


def quantities(sentence: str) -> list[Quantity]:
    """Every quantity with a unit, normalised: ranges give their lower bound; counts
    ("65,000 deliveries", "3.25 lakh vehicle sales", "44K units") become units; years,
    quarter/FY labels and numbers describing something else are skipped."""
    out = []
    for m in _QTY.finditer(sentence):
        raw = m["lo"]
        before = sentence[max(0, m.start() - 4) : m.start()].lower()
        if re.fullmatch(r"(19|20)\d\d", raw.replace(",", "")) and not m["unit"]:
            continue
        if (
            "fy" in before
            or before.rstrip().endswith("q")
            or re.search(r"\bfrom\s*$", before + " ")
        ):
            continue  # "Q1 FY27", "from 5 GWh onwards"
        if re.match(r"(?i)\s*(?:gwh)?\s*onwards", sentence[m.end() :]):
            continue
        if _DESCRIBES_OTHER.match(sentence[m.start() + len(raw) :]):
            continue
        if _LABEL_BEFORE.search(sentence[max(0, m.start() - 12) : m.start()]):
            continue  # "Gen 3 products", "phase 2": a name, not a quantity
        if re.match(r"(?i)\s*(?:bharat\s+)?cells?\b", sentence[m.start() + len(raw) :]):
            continue  # "4680 cells": a cell format
        if _THRESHOLD.search(sentence[max(0, m.start() - 12) : m.start()]) or re.match(
            r"(?i)[\d,.]*\s*(?:k|lakh|thousand)?\s*(?:units?\s+)?level\b",
            sentence[m.start() + len(raw) :].lstrip(),
        ):
            continue  # "breakeven at that 50,000 unit level": a threshold, not a target
        try:
            v = float(raw.replace(",", ""))
        except ValueError:
            continue
        unit = (m["unit"] or "").lower().strip()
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
        }.get(unit, unit)
        mul = (m["lomul"] or "").lower()
        if m["count"]:
            # a count: apply lakh / thousand / k multipliers, unit = units
            factor = _MULT.get(mul or unit, 1.0) if (mul or unit) in _MULT or not unit else None
            if factor is None and unit not in ("", "k", "thousand", "lakh", "million"):
                continue
            v *= factor or 1.0
            if v < 10:
                continue  # "1 product", "3 models": not a volume target
            noun = re.findall(r"[A-Za-z]+", m["count"])[-1].lower()
            prev = out[-1] if out else None
            if (
                prev is not None
                and prev.unit in ("units", "million", "lakh", "thousand")
                and re.fullmatch(r"(?i)\s*(?:to|-|–|—|and|or)\s*", sentence[prev.end : m.start()])
            ):
                # "3 million to 3.25 million pens": one range, keep the lower bound
                if prev.unit == "units":
                    continue
                out.pop()
                v, pos0 = prev.value * _MULT.get(prev.unit, 1.0), prev.pos
            else:
                pos0 = m.start()
            if re.match(r"(?i)\s*(?:per|a|each)\s+(?:day|month|annum|year)\b", sentence[m.end() :]):
                noun = "capacity"  # "3 million pens per day": a production rate
            out.append(Quantity(value=v, unit="units", pos=pos0, end=m.end(), count_noun=noun))
            continue
        if not unit or unit == "k":
            continue
        prev = out[-1] if out else None
        if (
            prev is not None
            and prev.unit == unit
            and re.fullmatch(
                r"(?i)\s*(?:or|/|,|to|-|–|—|and)?\s*(?:INR|Rs\.?|₹)?\s*",
                sentence[prev.end : m.start()],
            )
        ):
            continue  # "30% 35%", "INR 200 crores to INR 225 crores": one range, lower bound
        out.append(Quantity(value=v, unit=unit, pos=m.start(), end=m.end()))
    return out


# Which units fit which metric; anything else is a misreading and is dropped.
_UNIT_FITS = {
    "revenue": _MONEY,
    "capex": _MONEY,
    "cash flow": _MONEY,
    "ebitda": _MONEY,
    "profit": _MONEY,
    "debt": _MONEY,
    "order book": _MONEY | {"units"},
    "exports": _MONEY,
    "volume": {"units", "million", "lakh"},
    "orders": {"units"},
    "stores": {"units"},
    "capacity": {"gwh", "mw", "units", "million", "lakh"},
}


def unit_fits(metric: str, unit: str) -> bool:
    if metric.endswith(("growth", "margin", "share", "utilisation")) or metric == "margin":
        return unit in ("%", "bps")
    return unit in _UNIT_FITS.get(metric, {unit})


def metric_for(sentence: str, q: Quantity) -> str | None:
    """The metric a quantity measures: implied by its unit/noun, else the nearest metric
    named before it (within ~80 characters), never one named far away."""
    if q.unit == "units" and q.count_noun:
        noun = q.count_noun
        if noun == "capacity":
            return "capacity"
        if noun.startswith("order"):
            return "orders"
        if noun.startswith(("store", "outlet")):
            return "stores"
        back = sentence[max(0, q.pos - 60) : q.pos]
        if re.search(r"(?i)capacity", back):
            return "capacity"
        if noun in ("units", "unit") and re.search(r"(?i)\borders?\b|bookings", back):
            return "orders"
        return "volume"
    if q.unit in ("gwh", "mw"):
        return "capacity"
    m = find_metric(sentence, near=q.pos)
    if not m or metric_distance(sentence, m, q.pos) > 80:
        return None
    return m


def _target(sentence: str) -> _Number | None:
    found = _target_match(sentence)
    return found[0] if found else None


def resolve_deadline(sentence: str, said_quarter: str) -> str | None:
    """Deadline as a fiscal label: 'FY26' or 'Q3FY26'."""
    if m := _DEADLINE.search(sentence):
        fy = int(m["fy"]) % 100
        return f"{m['q'].upper()}FY{fy:02d}" if m["q"] else f"FY{fy:02d}"
    said_fy = int(said_quarter[-2:])
    for m in _BARE_FY.finditer(sentence):
        fy = int(m[1]) % 100
        if fy >= said_fy:
            return f"FY{fy:02d}"  # "our FY26 sales growth range": that fiscal year
    if m := _MONTH_DEADLINE.search(sentence):
        # "by March", "by September 2026": the first such month-end after the period
        mon = _MONTHS[m["mon"][:3].lower()]
        ref = quarter_end(said_quarter)
        year = ref.year if mon > ref.month else ref.year + 1
        if m["yr"]:
            year = int(m["yr"][-2:]) + 2000
        return fiscal_quarter(dt.date(year, mon, 28))
    if m := _BARE_QUARTER.search(sentence):
        # "our Q1 outlook", "in Q4", "Q4 onwards": the next such quarter after the call
        q = int(m[1] or m[2])
        cand = add_quarters(said_quarter, 1)
        for _ in range(4):
            if cand.startswith(f"Q{q}"):
                return cand
            cand = add_quarters(cand, 1)
    if m := _REL_DEADLINE.search(sentence):
        cur_fy = int(said_quarter[-2:])
        phrase = m[1].lower()
        if "quarter" in phrase:
            # the call is held in the quarter after the one it reports: "this quarter" is
            # the quarter after `said_quarter`, "next quarter" the one after that
            return add_quarters(said_quarter, 2 if "next" in phrase else 1)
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
    """'Q3FY26' + 1 -> 'Q4FY26' (integer arithmetic: day counts skip quarters)."""
    m = re.fullmatch(r"Q([1-4])FY(\d{2})", quarter)
    if not m:
        return fiscal_quarter(quarter_end(quarter) + dt.timedelta(days=int(91.3 * n)))
    i = int(m[2]) * 4 + int(m[1]) - 1 + n
    return f"Q{i % 4 + 1}FY{i // 4:02d}"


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


def _fmt_target(q: Quantity) -> str:
    if q.unit == "%":
        return f"{q.value:g}%"
    return f"{q.value:g} {q.unit}"


_PRODUCT_LEVEL = re.compile(r"(?i)\b(launch\w*|product|model|variant|segment|vertical)\b")


_COMPANY_WORDS = re.compile(r"(?i)\b(consolidated|company|overall|total|group)\b")
_SEGMENT_CUE = re.compile(
    r"\b(BESS|(?i:battery energy storage|energy storage)|"
    r"(?:[A-Z][A-Za-z]+|(?i:cell|export|international|defen[cs]e|civil|storage)) "
    r"(?i:segment|business|vertical|division)|"
    r"(?:our|the) [A-Z][A-Za-z0-9]+ product)\b"
)
_SCOPED_METRICS = {"revenue", "volume", "orders", "revenue growth", "volume growth"}


def scope_of(sentence: str, previous: str, question: str, metric: str) -> str | None:
    """The segment or product a revenue/volume target is about, when the sentence itself,
    the one before it, or the analyst's question names one ("On BESS, ...", "the BESS
    business", "our Shakti product"). A sentence that says "consolidated"/"company" is
    company level. Unsure: this reads context, so it can miss a scope; it never widens one."""
    if metric not in _SCOPED_METRICS or _COMPANY_WORDS.search(sentence):
        return None
    for text in (sentence, previous, question):
        m = _SEGMENT_CUE.search(text)
        if m:
            cue = re.sub(r"^(?:our|the) ", "", m[1])
            return re.sub(r"(?i) (segment|business|vertical|division)$", "", cue)
    return None


def extract_promises(company_name: str, transcripts: list[Transcript]) -> list[Promise]:
    """One promise per (metric, quantity) in a forward-looking management sentence.

    Each must pass: a forward-looking phrase before the number; a metric implied by the
    unit/noun or named within ~80 characters before it; a unit that fits the metric
    (₹ for revenue/capex/cash, % for margins/share/growth, units for volume/orders, GWh
    for capacity); not a non-commitment ("potential", "waiting for the final decision")
    or a one-off impact. The original sentence is kept on every promise."""
    out: list[Promise] = []
    seen: dict[tuple[str, str, str], int] = {}  # (quarter, metric, target) -> index
    for t in transcripts:
        if not t.quarter:
            continue
        question = ""
        for turn in t.turns:
            if turn.role != "management":
                question = turn.text if turn.role == "analyst" else question
                continue
            sents = sentences(turn.text)
            for k, s in enumerate(sents):
                if len(s) > 500 or len(s) < 30 or _HEDGE_BLOCKLIST.search(s):
                    continue
                if _NOT_COMMITMENT.search(s):
                    continue
                for q in quantities(s):
                    pos = q.pos
                    if not any(0 <= pos - f.start() <= 140 for f in _FORWARD.finditer(s)):
                        continue
                    if _NOT_A_PROMISE.search(s[max(0, pos - 80) : pos + 20]):
                        continue
                    metric = metric_for(s, q)
                    if metric is None:
                        continue
                    metric = normalise_metric(metric, q.unit, number_kind(s, pos, q.unit), s, pos)
                    if metric is None or not unit_fits(metric, q.unit):
                        continue  # e.g. "capacity: 1,200 crore" or "revenue: 2%"
                    scope = scope_of(s, sents[k - 1] if k else "", question, metric)
                    deadline = resolve_deadline(s, t.quarter)
                    inferred = deadline is None
                    if inferred:
                        deadline = add_quarters(t.quarter, DEFAULT_HORIZON_QUARTERS)
                    tgt = _fmt_target(q)
                    if scope and any(
                        p.scope == scope and p.metric == metric and p.deadline == deadline
                        for p in out
                    ):
                        continue  # "7,000-8,000" then "6,000-7,000" units: one product target
                    key = (t.quarter, metric, tgt)
                    if key in seen:
                        # same target said twice on one call: keep the explicit deadline
                        prev = out[seen[key]]
                        if prev.deadline_inferred and not inferred:
                            out[seen[key]] = prev.model_copy(
                                update={
                                    "deadline": deadline,
                                    "deadline_inferred": False,
                                    "statement": s,
                                }
                            )
                        continue
                    if any(
                        p.metric == metric
                        and p.target == tgt
                        and (p.deadline == deadline or inferred)
                        for p in out
                    ):
                        # repeated guidance on a later call: keep the first. A repeat with
                        # no time frame of its own restates the earlier promise.
                        continue
                    seen[key] = len(out)
                    out.append(
                        Promise(
                            id=_promise_id(t.quarter, s + metric),
                            statement=s,
                            metric=metric,
                            target=tgt,
                            deadline=deadline,
                            deadline_inferred=inferred,
                            scope=scope,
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
    """An actual about a narrower scope (a subsidiary, a segment, 'excluding X', a named
    entity's figures like "Uniclan's revenues") doesn't settle a company-level promise,
    unless the promise named the same scope."""
    a = {m.lower() for m in _SCOPE.findall(actual)}
    p = {m.lower() for m in _SCOPE.findall(promise)}
    names = set(re.findall(r"\b([A-Z][A-Za-z]+)'s\b", actual)) - {"Company", "Group", "India"}
    return bool(a - p) or any(n.lower() not in promise.lower() for n in names)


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


def _unit_matches(sentence: str, unit: str) -> list[tuple[Quantity, int]]:
    """Every quantity in the sentence with the given unit (ranges give their lower bound)."""
    return [(q, q.pos) for q in quantities(sentence) if q.unit == unit]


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
                    if number_kind(s, pos, n.unit) != kind:
                        continue
                    if n.unit != "units" and metric_distance(s, metric, pos) > 80:
                        continue
                    found_metric = normalise_metric(
                        metric_for(s, n) or "", n.unit, number_kind(s, pos, n.unit), s, pos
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
        words = re.findall(r"[A-Za-z0-9']+", statement[max(0, m.start() - 25) : m.start()])
        w = words[-1].lower() if words else ""
        if w and w not in _GENERIC_QUALIFIERS and not re.fullmatch(r"fy\d{2,4}|q[1-4]", w):
            return False
    return True


def _official_check(p: Promise, company_name: str, official, deadline_q: str):  # noqa: ANN001, ANN202
    """Settle a company-level revenue / revenue-growth promise on official results."""
    if official is None or p.metric not in ("revenue", "revenue growth"):
        return None
    if p.scope or not company_level(p.statement):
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
        tv, av = target_cr, value
    else:
        prev_end = end.replace(year=end.year - 1)
        prev = official.revenue(prev_end, months)
        if not prev or unit != "%":
            return None
        actual = round(100 * (value / prev[0] - 1), 1)
        cites.append(official.citation(prev[1]))
        shown = f"{actual:g}% (₹{value:,.0f} cr vs ₹{prev[0]:,.0f} cr a year earlier)"
        ok = actual >= target_v - 0.02 * target_v
        tv, av = target_v, actual
    status = PromiseStatus.KEPT if ok else PromiseStatus.MISSED
    period = "fiscal year" if months == 12 else "quarter"
    return PromiseCheck(
        promise=p,
        status=status,
        actual=shown.split(" (")[0],
        target_value=tv,
        actual_value=av,
        evidence=f"Target {p.target} by {deadline_q}; official consolidated results for the "
        f"{period} ended {end}: revenue {shown}.",
        citations=cites,
    )


_QUARTER_WORDS = re.compile(r"(?i)\bquarter\b|\bq[1-4]\b")
_YEAR_WORDS = re.compile(
    r"(?i)full[- ]year|for the (?:whole )?year|annual|(?:financial|fiscal) year|year[- ]end|"
    r"12 months|for (?:the )?fy\s*'?\d\d\b"
)


def quarter_only(sentence: str) -> bool:
    """Does a reported number describe one quarter (not the full year)?"""
    return bool(_QUARTER_WORDS.search(sentence)) and not _YEAR_WORDS.search(sentence)


def check_promise(
    p: Promise,
    company_name: str,
    transcripts: list[Transcript],
    today: dt.date,
    official=None,  # noqa: ANN001 - OfficialRevenue | None
    kpis=None,  # noqa: ANN001 - PresentationKpis | None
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
    # Then the KPI tables in investor presentations (deliveries, orders, gross margin %).
    if (res := _kpi_check(p, kpis, deadline_q)) is not None:
        return res
    said_end = quarter_end(p.quarter)
    later = [t for t in transcripts if t.quarter and quarter_end(t.quarter) > said_end]
    covered = [t for t in later if quarter_end(t.quarter) >= dl_end]
    pos = next((q.pos for q in quantities(p.statement) if _fmt_target(q) == p.target), 0)
    kind = number_kind(p.statement, pos, unit)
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
    if p.scope:  # a segment target is only settled by a figure about that segment
        acts = [a for a in acts if p.scope.lower() in a.sentence.lower()]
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
    if period_metric and deadline_q.startswith("FY"):
        # a full-year target needs a full-year number, not one quarter's
        window = [a for a in window if not quarter_only(a.sentence)]
    when = f"by {deadline_q}" + (
        " (no time frame stated; assumed ~4 quarters)" if p.deadline_inferred else ""
    )

    hit = next((a for a in window if meets(a.value)), None)
    if hit:
        return PromiseCheck(
            promise=p,
            status=PromiseStatus.KEPT,
            actual=f"{hit.value:g}{unit}",
            target_value=target_v,
            actual_value=hit.value,
            lower_is_better=lower_better,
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
            target_value=target_v,
            actual_value=a.value,
            lower_is_better=lower_better,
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
        evidence=f"Target {p.target} {when}. Not settled: "
        + "; ".join(
            unverified_reasons(p, deadline_q, official, kpis, covered)
            + [
                f"a comparable figure was reported only outside the deadline window "
                f'({a.transcript.quarter}: "{a.sentence}")'
                for a in acts[-1:]
            ]
        )
        + ".",
    )


# --- investor presentations -------------------------------------------------------------

# promise metric -> presentation KPI row
_KPI_FOR = {
    "volume": "deliveries",
    "orders": "orders",
    "gross margin": "gross margin",
    "ebitda margin": "ebitda margin",
    "pat margin": "pat margin",
    "revenue": "revenue",
}
_KPI_UNIT = {"deliveries": "units", "orders": "units", "revenue": "crore"}  # margins: %
_KPI_NAME = {"gross margin": "consolidated gross margin", "ebitda margin": "consolidated "
             "EBITDA margin", "pat margin": "consolidated PAT margin",
             "revenue": "consolidated revenue"}  # fmt: skip
_KPI_FLOWS = {"deliveries", "orders", "revenue"}
_H2 = re.compile(r"(?i)\b(second half|h2)\b")


def product_level(statement: str, pos: int, metric: str | None = None) -> bool:
    """A target for one product / launch / segment, not the whole company ("Q4, which is
    when it launches, we should do about ₹100 crore", "auto segment capex")."""
    before = statement[max(0, pos - 120) : pos]
    return (
        bool(_PRODUCT_LEVEL.search(before))
        or bool(_FOR_A_SEGMENT.search(statement))
        or (metric in ("revenue", "revenue growth") and not company_level(statement))
    )


_FOR_A_SEGMENT = re.compile(r"(?i)\bfor (?:the|our) \w+ (?:segment|business|division)\b")


def kpi_value(kpis, metric: str, deadline_q: str, statement: str):  # noqa: ANN001, ANN201
    """(value, points, period label) of a presentation KPI for the deadline period: one
    quarter; a fiscal year (its FY column, else the sum of four quarters for flows); or the
    second half (Q3 + Q4) when the promise says so. None if any piece is missing."""
    if deadline_q.startswith("FY"):
        if metric in _KPI_FLOWS and _H2.search(statement):
            qs = [kpis.get(metric, f"Q{i}{deadline_q}") for i in (3, 4)]
            if all(qs):
                return sum(q.value for q in qs), qs, f"second half of {deadline_q} (Q3 + Q4)"
            return None
        if fy := kpis.get(metric, deadline_q):
            return fy.value, [fy], deadline_q
        if metric in _KPI_FLOWS:
            qs = [kpis.get(metric, f"Q{i}{deadline_q}") for i in range(1, 5)]
            if all(qs):
                return sum(q.value for q in qs), qs, f"{deadline_q} (sum of four quarters)"
        return None
    q = kpis.get(metric, deadline_q)
    return (q.value, [q], deadline_q) if q else None


def kpi_same_measure(value: float, target: float, unit: str) -> bool:
    """Is a company-wide KPI the measure a target was about? Company tables are the whole
    company, so a big shortfall is a real miss; only a value far *above* the target (2.5x,
    or 6+ points for %) suggests the target was for one product or segment."""
    if target <= 0:
        return False
    if unit == "%":
        return value - target <= 6 or value / target <= 1.8
    return value / target <= 2.5


def _kpi_check(p: Promise, kpis, deadline_q: str):  # noqa: ANN001, ANN202
    if kpis is None or p.scope or (p.metric or "") not in _KPI_FOR:
        return None
    target_v, unit = _split_target(p.target or "")
    kpi = _KPI_FOR[p.metric]
    if unit != _KPI_UNIT.get(kpi, "%"):
        return None
    pos = next((q.pos for q in quantities(p.statement) if _fmt_target(q) == p.target), 0)
    if product_level(p.statement, pos, p.metric):
        return None
    found = kpi_value(kpis, kpi, deadline_q, p.statement)
    if not found:
        return None
    value, pts, label = found
    if not kpi_same_measure(value, target_v, unit):
        return None  # far above the target: probably a target for one product
    lower_better = is_ceiling(p.statement, pos, p.metric)
    tol = 0.02 * target_v
    ok = value <= target_v + tol if lower_better else value >= target_v - tol
    shown = (
        f"{value:g}%"
        if unit == "%"
        else (f"₹{value:,.0f} cr" if unit == "crore" else f"{value:,.0f} units")
    )
    name = _KPI_NAME.get(kpi, kpi)
    filed = max((x.filed for x in pts if x.filed), default=None)
    src = f"investor presentation{f' filed {filed}' if filed else ''}"
    return PromiseCheck(
        promise=p,
        status=PromiseStatus.KEPT if ok else PromiseStatus.MISSED,
        actual=shown,
        target_value=target_v,
        actual_value=value,
        lower_is_better=lower_better,
        evidence=f"Target {p.target} by {deadline_q}; the company's {src} reports {name} of "
        f"{shown} for {label}"
        + (" (vehicle deliveries used as the volume measure)" if kpi == "deliveries" else "")
        + ".",
        citations=[p.citation] + [type(kpis).citation(x) for x in pts],
    )


def unverified_reasons(p: Promise, deadline_q: str, official, kpis, covered) -> list[str]:  # noqa: ANN001
    """Why a promise couldn't be settled, naming every source checked."""
    metric = p.metric or "this metric"
    pos = next((q.pos for q in quantities(p.statement) if _fmt_target(q) == p.target), 0)
    out = []
    if p.scope:
        out.append(f"the target is for {p.scope} (named in the question or the sentences "
                   "around it), which results and presentation tables don't report "
                   "separately")  # fmt: skip
    elif product_level(p.statement, pos, p.metric):
        out.append("the target is for one product or segment, and filings report "
                   "company-level figures only")  # fmt: skip
    if p.metric == "capex":
        out.append("official results: capex isn't in the quarterly results format, and the "
                   "half-yearly cash-flow statement isn't parsed yet")  # fmt: skip
    if p.metric in ("capacity", "capacity utilisation"):
        out.append("official results: capacity isn't reported in results filings")
    if p.metric in ("revenue", "revenue growth"):
        out.append("official results: " + ("not readable" if official is None else
                   f"no comparable consolidated figure for {deadline_q}"))  # fmt: skip
    kpi = _KPI_FOR.get(p.metric or "")
    if kpis is None:
        out.append("investor presentations: none readable")
    elif kpi is None or kpi not in kpis.metrics():
        out.append(f"investor presentations ({kpis.filings} read): no {metric} figure in "
                   "their key-metrics tables")  # fmt: skip
    elif found := kpi_value(kpis, kpi, deadline_q, p.statement):
        value, pts, label = found
        target_v, unit = _split_target(p.target or "")
        if not kpi_same_measure(value, target_v, unit):
            out.append(f"investor presentations report company {kpi} of {value:,.6g} for "
                       f"{label}, too far from the target to be the same measure (probably "
                       "a target for one product or segment)")  # fmt: skip
        else:
            out.append(f"investor presentations: {kpi} for {label} is {value:,.6g}, but the "
                       "target's unit or scope doesn't match")  # fmt: skip
    else:
        out.append(f"investor presentations ({kpis.filings} read): no {kpi} figure for "
                   f"{deadline_q}")  # fmt: skip
    if p.metric == "market share":
        out.append("market share is settled only when a later call states it for the same "
                   "market; none did")  # fmt: skip
    else:
        out.append(f"later calls ({len(covered)} from {covered[0].quarter} on): no reported "
                   f"{metric} number of comparable size and scope" if covered else
                   "later calls: none yet")  # fmt: skip
    return out
