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
    r"(?i)\b(?:by|in|for|during|till|until|through|before|within|end of)\s+"
    r"(?:the\s+)?(?:end of\s+)?(?:(?P<q>q[1-4])\s*(?:of\s+)?)?(?:fy|fiscal|financial year)\s*'?\s*"
    r"(?P<fy>\d{2,4})\b"
)
_REL_DEADLINE = re.compile(
    r"(?i)\b(next (?:fiscal|financial )?year|next quarter|this (?:fiscal|financial )?year|"
    r"this quarter|(?:by )?(?:the )?end of (?:the|this) year|next (?:\d+|two|three) years?|"
    r"next (?:\d+|two|three|six|12|18|24) months|coming quarters?|"
    r"(?:the )?(?:coming|current) (?:fiscal |financial )?year|"
    r"full[- ]year|for the (?:fiscal|financial) year|(?:in )?h2|second half|"
    r"remaining (?:part of the )?year)\b"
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


def normalise_metric(metric: str, unit: str, kind: str) -> str:
    """'EBITDA of 11%' is a margin; 'profit ... 10%' is a PAT margin (unless it's growth)."""
    if unit == "%" and kind == "level":
        return {"ebitda": "ebitda margin", "profit": "pat margin"}.get(metric, metric)
    if unit == "%" and kind == "growth" and metric == "revenue":
        return "revenue growth"
    return metric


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
                metric = normalise_metric(metric, target.unit, number_kind(s, pos))
                deadline = resolve_deadline(s, t.quarter)
                tgt = f"{target.value:g}{' ' + target.unit if target.unit not in ('%', '') else target.unit}"  # noqa: E501
                key = (metric, tgt, deadline)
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


def _actuals(metric: str, unit: str, kind: str, transcripts: list[Transcript]) -> list[_Actual]:
    """Past-tense management statements about `metric` with a number in the same unit."""
    found = []
    for t in transcripts:
        for turn in t.turns:
            if turn.role != "management":
                continue
            for s in sentences(turn.text):
                tm = _target_match(s)
                if not tm or not _PAST.search(s) or _FORWARD.search(s):
                    continue
                n, pos = tm
                actual_metric = normalise_metric(
                    find_metric(s, near=pos) or "", n.unit, number_kind(s, pos)
                )
                if actual_metric != metric:
                    continue
                if n.unit == unit and number_kind(s, pos) == kind:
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
    return found


def _mentions(metric: str, transcripts: list[Transcript]) -> int:
    rx = _METRIC_RX[metric]
    return sum(
        1
        for t in transcripts
        for turn in t.turns
        if turn.role == "management" and rx.search(turn.text)
    )


def _split_target(target: str) -> tuple[float, str]:
    m = re.match(r"([\d.]+)\s*(.*)", target)
    return (float(m[1]), m[2].strip()) if m else (0.0, "")


def check_promise(
    p: Promise, company_name: str, transcripts: list[Transcript], today: dt.date
) -> PromiseCheck:
    later = [
        t for t in transcripts if t.quarter and quarter_end(t.quarter) > quarter_end(p.quarter)
    ]
    target_v, unit = _split_target(p.target or "")
    deadline = deadline_end(p.deadline) if p.deadline else None
    last_seen = max((quarter_end(t.quarter) for t in transcripts if t.quarter), default=None)

    # Reported values after the promise, in the same unit
    tm = _target_match(p.statement)
    pos = tm[1] if tm else 0
    kind = number_kind(p.statement, pos)
    acts = _actuals(p.metric or "", unit, kind, later) if p.metric and unit else []
    after_deadline = [a for a in acts if deadline and quarter_end(a.transcript.quarter) >= deadline]
    # Lower-is-better metrics: debt and capex targets are ceilings, the rest are floors.
    lower_better = is_ceiling(p.statement, pos, p.metric)

    def meets(v: float) -> bool:
        tol = 0.02 * target_v
        return v <= target_v + tol if lower_better else v >= target_v - tol

    # Only numbers reported at/after the deadline settle a dated promise; earlier ones are
    # progress notes. Undated promises can be settled by any later reported number.
    settling = acts if deadline is None else after_deadline
    if settling and any(meets(a.value) for a in settling):
        a = next(a for a in settling if meets(a.value))
        return PromiseCheck(
            promise=p,
            status=PromiseStatus.KEPT,
            actual=f"{a.value:g}{unit}",
            evidence=f'Target {p.target}; later reported: "{a.sentence}"',
            citations=[p.citation, cite(company_name, a.transcript, a.page)],
        )
    if after_deadline:
        a = after_deadline[-1]
        return PromiseCheck(
            promise=p,
            status=PromiseStatus.MISSED,
            actual=f"{a.value:g}{unit}",
            evidence=f"Target {p.target} by {p.deadline}; reported after the deadline: "
            f'"{a.sentence}"',
            citations=[p.citation, cite(company_name, a.transcript, a.page)],
        )
    if deadline is None or deadline > today or (last_seen and deadline > last_seen):
        when = f"by {p.deadline}" if p.deadline else "(no deadline stated)"
        progress = ""
        cites = [p.citation]
        if acts:
            a = acts[-1]
            ok = "on track" if meets(a.value) else "behind so far"
            progress = f" Latest reported ({a.transcript.quarter}): {a.value:g}{unit}, {ok}."
            cites.append(cite(company_name, a.transcript, a.page))
        return PromiseCheck(
            promise=p,
            status=PromiseStatus.PENDING,
            actual=f"{acts[-1].value:g}{unit}" if acts else None,
            evidence=f"Target {p.target} {when}; no call after the deadline yet.{progress}",
            citations=cites,
        )
    after = [t for t in later if quarter_end(t.quarter) >= deadline]
    if p.metric and _mentions(p.metric, after) == 0:
        return PromiseCheck(
            promise=p,
            status=PromiseStatus.DROPPED,
            citations=[p.citation],
            evidence=f"Deadline {p.deadline} has passed and management did not "
            f"mention {p.metric} in the {len(after)} later call(s).",
        )
    return PromiseCheck(
        promise=p,
        status=PromiseStatus.UNVERIFIED,
        citations=[p.citation],
        evidence=f"Deadline {p.deadline} has passed; {p.metric} is still "
        "discussed but no comparable reported number was found. Check the "
        "results filings.",
    )
