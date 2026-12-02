# S3: human label only — the part someone actually chooses. The operative cache-busting
# value is ``bill_analyzer.PROMPT_VERSION``, which appends a hash of every prompt string
# and schema so an edited prompt busts the cache even if nobody remembers to bump this.
PROMPT_VERSION_LABEL = "v4-uic-rubrics"

# UIC's rule for "Gender Inclusive Language?" (confirmed 2026-12-01). One wording, used
# by the drafter and by the independent re-check so they cannot drift apart.
GENDER_RUBRIC = (
    "Gender-inclusive language asks one thing: does the document still use only the older "
    "women-only framing (MMIW, MMIWG, women and girls), or has it expanded past it? Yes "
    "when it uses an expanded framing: Missing and Murdered Indigenous Persons or People "
    "(MMIP), Missing and Murdered Indigenous Relatives (MMIR), Women and Relatives "
    "(MMIWR), or explicit Two-Spirit or LGBTQ inclusion. No when the framing is "
    "women-only. Somewhat when it is mainly women-only and broadens only in part."
)

# UIC's rules for the other four questions (confirmed 2026-12-01).
CENTERING_RUBRIC = (
    "Centering Indigenous voices asks whether Indigenous people have a say: consulting or "
    "cooperating with Tribes, Tribal governments, Tribal members or leaders, urban Indian "
    "organizations, survivors, or survivors' relatives. Yes when the document requires "
    "consulting, cooperating with, or seating them. Somewhat when that is only optional, "
    "urged or requested, or when the only Indigenous involvement is an Indigenous "
    "legislator as sponsor. No when Indigenous people are only the subject."
)
SURVIVOR_RUBRIC = (
    "Survivor / relative input asks whether survivors or their relatives are included, not "
    "whether the document serves them. Yes when it requires survivors or relatives to be "
    "members of, consulted by or heard by the body or program. Somewhat when inclusion is "
    "optional, urged or indirect, for example a seat for an organization that serves "
    "survivors when survivors or relatives themselves are not required. No when it only "
    "serves or supports survivors without including them."
)
MECHANISMS_RUBRIC = (
    "Mechanisms for evaluation is Yes when the document requires reporting (including a "
    "required report to a legislature or agency), oversight, audit, data tracking for "
    "review, or evaluation. A new unit, tool or program with no reporting or oversight is No."
)
PREVENTION_RUBRIC = (
    "Prevention efforts is Yes when the document requires or funds training, education, "
    "outreach or intervention aimed at stopping people going missing or being murdered. "
    "Awareness days, proclamations, statements and urging others to act are not prevention."
)
PARENT_RULE = (
    "When the document implements, funds, extends or amends an enacted parent law or order "
    "that the Related context describes, read the document and that parent together and "
    "answer for the combined picture, based on how this document furthers the parent; say "
    "in each explanation whether the answer rests on this document or on the parent. "
    "Gender-inclusive language is judged only on the wording the document itself uses."
)
EVAL_RUBRICS = " ".join(
    (CENTERING_RUBRIC, SURVIVOR_RUBRIC, MECHANISMS_RUBRIC, PREVENTION_RUBRIC, PARENT_RULE)
)

ALLOWED_CATEGORIES = [
    "Taskforce",
    "Day of Recognition",
    "US Law Enforcement",
    "Tribal Law Enforcement",
    "Data Collection",
    "MMIP Relatives",
]
