"""Locate standard DRHP/RHP sections.

Heading names follow the SEBI ICDR Regulations 2018 (Schedule VI) layout that offer
documents use in practice. Wording varies by issuer and merchant banker (e.g. "Objects of
the Offer" vs "Objects of the Issue"), so each section has several patterns. If a section
is not found, callers must report it as missing rather than guess.
"""

from __future__ import annotations

from redherring.parsing.pdf import ParsedPdf, Section, split_sections

DRHP_HEADINGS: dict[str, list[str]] = {
    "risk_factors": [r"RISK FACTORS"],
    "the_offer": [r"THE (?:OFFER|ISSUE)"],
    "capital_structure": [r"CAPITAL STRUCTURE"],
    "objects_of_issue": [r"OBJECTS? OF THE (?:OFFER|ISSUE)"],
    "basis_for_price": [r"BASIS FOR (?:THE )?(?:OFFER|ISSUE) PRICE"],
    "our_business": [r"OUR BUSINESS"],
    "our_management": [r"OUR MANAGEMENT"],
    "promoters": [r"OUR PROMOTERS?(?: AND (?:THE )?PROMOTER GROUP)?"],
    "financial_information": [
        r"(?:RESTATED )?(?:CONSOLIDATED )?FINANCIAL (?:INFORMATION|STATEMENTS)",
    ],
    "related_party_transactions": [r"(?:SUMMARY OF )?RELATED PARTY TRANSACTIONS"],
    "mdna": [
        r"MANAGEMENT['’]?S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF "
        r"OPERATIONS",
        r"MANAGEMENT['’]?S DISCUSSION AND ANALYSIS.*",
    ],
    "litigation": [r"OUTSTANDING LITIGATION(?: AND (?:OTHER )?MATERIAL DEVELOPMENTS)?"],
    # Later sections, located mainly so the ones above get correct end pages.
    "government_approvals": [r"GOVERNMENT AND OTHER APPROVALS"],
    "other_regulatory_disclosures": [r"OTHER REGULATORY AND STATUTORY DISCLOSURES"],
    "offer_information": [r"TERMS OF THE (?:OFFER|ISSUE)", r"OFFER INFORMATION"],
    "articles_of_association": [r"MAIN PROVISIONS OF (?:THE )?ARTICLES OF ASSOCIATION"],
    "material_contracts": [r"MATERIAL CONTRACTS AND DOCUMENTS FOR INSPECTION"],
}


def locate_drhp_sections(pdf: ParsedPdf) -> dict[str, Section]:
    return split_sections(pdf, DRHP_HEADINGS, uppercase_only=True)


def missing_sections(found: dict[str, Section]) -> list[str]:
    return [name for name in DRHP_HEADINGS if name not in found]
