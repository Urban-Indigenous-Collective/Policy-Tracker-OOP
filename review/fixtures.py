"""Dev and test fixture: the four real bills from the design files (HR136, AJR17, HB25-1036,
S. 336), with only the passages the designs quote. Used when REVIEW_WAVE_SOURCE=fixture."""

from __future__ import annotations

from typing import Any

from review.waves import focus_quote

HR136 = """HOUSE OF REPRESENTATIVES · THIRTIETH LEGISLATURE, 2020 · STATE OF HAWAII

House Resolution

REQUESTING THE HAWAII STATE COMMISSION ON THE STATUS OF WOMEN TO CONVENE A TASK FORCE TO CONDUCT A STUDY ON MISSING AND MURDERED NATIVE HAWAIIAN WOMEN AND GIRLS.

WHEREAS, the State should be listening to Native Hawaiians and identifying ways to increase reporting on missing and murdered Native Hawaiian women and girls; and

BE IT RESOLVED by the House of Representatives of the Thirtieth Legislature of the State of Hawaii, Regular Session of 2020, that the Hawaii State Commission on the Status of Women is requested to convene a task force to conduct a study on missing and murdered Native Hawaiian women and girls; and

BE IT FURTHER RESOLVED that the task force is requested to comprise the following members:

(1) One representative from Papa Ola Lokahi;"""

AJR17 = """CALIFORNIA LEGISLATURE — 2019–2020 REGULAR SESSION

Assembly Joint Resolution No. 17

Relative to missing and murdered Native American women and girls.

The measure would also request that the Attorney General of the State of California begin the collection of data as it relates to missing and murdered Native American women and girls.

Resolved, … request the President and the Congress of the United States to enact legislation that would strengthen the communication between federal, state, local, and tribal officials …

Resolved, … require the United States Department of Justice, United States Department of the Interior, and United States Department of Health and Human Services to seek recommendations from tribes in enhancing the safety of Native American women and girls …

Resolved, … request that the Attorney General of the State of California begin the collection of data as it relates to missing and murdered Native American women and girls …"""

HB25_1036 = """HOUSE BILL 25-1036

A bill for an act concerning the creation of a missing and murdered Indigenous relatives license plate.

(a) "Advisory board" means the community volunteer advisory board established pursuant to …

(2)(a) There is established the missing and murdered Indigenous relatives license plate.

(b)(I) The department shall use a design developed by an interested person with ties to Colorado, but the design must conform to department standards and be approved by the department.

(II) The office shall collaborate with the advisory board to select a design submitted by an interested person."""

S336 = """116th CONGRESS · 1st Session

S. 336

IN THE SENATE OF THE UNITED STATES

A BILL

To direct the Comptroller General of the United States to submit a report on the response of law enforcement agencies to reports of missing or murdered Indians.

Be it enacted by the Senate and House of Representatives of the United States of America in Congress assembled,

SECTION 1. SHORT TITLE. This Act may be cited as the "Studying the Missing and Murdered Indian Crisis Act of 2019".

SEC. 2. DEFINITIONS. In this Act:"""

_BILLS = {
    "recFixtureHR136": {
        "billId": "HR136",
        "place": "HAWAII · 2020 · HOUSE RESOLUTION",
        "title": "Requesting the Hawaii State Commission on the Status of Women to convene a task force to conduct a study on missing and murdered Native Hawaiian women and girls…",
        "link": "https://data.capitol.hawaii.gov/sessions/session2020/Bills/HR136_.pdf",
        "docMeta": "As introduced · 2020",
        "text": HR136,
    },
    "recFixtureAJR17": {
        "billId": "AJR17",
        "place": "CALIFORNIA · 2019–2020 · RESOLUTION",
        "title": "Missing and murdered Native American women and girls.",
        "link": "https://legiscan.com/CA/bill/AJR17/2019",
        "docMeta": "As introduced · April 11, 2019",
        "text": AJR17,
    },
    "recFixtureHB251036": {
        "billId": "HB25-1036",
        "place": "COLORADO · 2025 · BILL",
        "title": "Missing Murdered Indigenous Relative License Plate",
        "link": "https://leg.colorado.gov/bills/HB25-1036",
        "docMeta": "As introduced · 2025",
        "text": HB25_1036,
        "related": {
            "title": "Who sits on the advisory board?",
            "why": "This bill hands the design decision to the board but doesn’t say who is on it. The law that created the board does:",
            "fact": "Tribal councils appoint members of the board.",
            "source": "SB22-150, the law that created the board",
        },
    },
    "recFixtureS336": {
        "billId": "S. 336",
        "place": "UNITED STATES · 116TH CONGRESS · BILL",
        "title": "Studying the Missing and Murdered Indian Crisis Act of 2019",
        "link": "https://legiscan.com/US/bill/SB336/2019",
        "docMeta": "Introduced in Senate · February 5, 2019",
        "text": S336,
    },
}

# (record, wave, draft, quotes)
_FLAGS = [
    ("recFixtureHR136", "indigenous_representation", "Yes", ["One representative from Papa Ola Lokahi", "should be listening to Native Hawaiians"]),
    ("recFixtureAJR17", "indigenous_representation", "No", ["seek recommendations from tribes", "strengthen the communication between federal, state, local, and tribal officials"]),
    ("recFixtureHB251036", "indigenous_representation", "Yes", ["collaborate with the advisory board", "the community volunteer advisory board"]),
    ("recFixtureS336", "indigenous_representation", "No", ["submit a report"]),
    ("recFixtureHR136", "prevention_efforts", "Yes", ["conduct a study"]),
    ("recFixtureS336", "prevention_efforts", "Yes", ["submit a report"]),
]


def fixture_items() -> list[dict[str, Any]]:
    out = []
    for rid, wave, draft, quotes in _FLAGS:
        bill = _BILLS[rid]
        out.append(
            {
                "itemId": f"{rid}:{wave}",
                "recordId": rid,
                "wave": wave,
                "billId": bill["billId"],
                "place": bill["place"],
                "title": bill["title"],
                "draft": draft,
                "link": bill["link"],
                "docMeta": bill["docMeta"],
                "quotes": [focus_quote(q, bill["text"]) for q in quotes],
                "text": bill["text"],
                "related": bill.get("related"),
            }
        )
    return out
