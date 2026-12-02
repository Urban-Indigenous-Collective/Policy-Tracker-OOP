# S3: human label only — the part someone actually chooses. The operative cache-busting
# value is ``bill_analyzer.PROMPT_VERSION``, which appends a hash of every prompt string
# and schema so an edited prompt busts the cache even if nobody remembers to bump this.
PROMPT_VERSION_LABEL = "v5-uic-rubrics-categories"

# UIC's rule for "Gender Inclusive Language?" (confirmed 2026-12-01). One wording, used
# by the drafter and by the independent re-check so they cannot drift apart.
GENDER_RUBRIC = (
    "Gender-inclusive language asks one thing: does the document still use only the older "
    "women-only framing (MMIW, MMIWG, women and girls), or has it expanded past it? Yes "
    "when it uses an expanded framing: Missing and Murdered Indigenous Persons or People "
    "(MMIP), Missing and Murdered Indigenous Relatives (MMIR), Women and Relatives "
    "(MMIWR), or explicit Two-Spirit or LGBTQ inclusion. No when the framing is "
    "women-only. Somewhat when it uses MMIW or women-only language but its text or "
    "content extends past women (for example, one line that names the LGBTQ community)."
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
CATEGORY_RUBRIC = (
    "Categories (choose every one that applies). Taskforce: creates, continues, funds or "
    "follows the recommendations of a task force, commission, advisory group or dedicated "
    "office. Day of Recognition: designates or observes an awareness day, week or month, "
    "or is a proclamation. Data Collection: requires collecting, tracking, sharing or "
    "publicly reporting case data or statistics. MMIP Relatives: addresses the kin network "
    "and extended kin of survivors and victims (families and relatives), not survivors "
    "themselves, by giving them a role, notification, support, services or input; the "
    "word 'Relatives' in a title is not enough. Tribal Law Enforcement: the police forces "
    "and courts of sovereign Tribal nations on their own lands, including forces a Tribe "
    "runs under contract. US Law Enforcement: law enforcement outside Tribal nations, "
    "which is federal (FBI, U.S. Attorneys, DOJ, and BIA police, who answer to the federal "
    "government), state and local; a bare reference to 'law enforcement' with no Tribal "
    "mention counts here. Apply both when the document requires them to coordinate."
)
SUMMARY_RULE = (
    "Describe what the document does in neutral present tense; do not say whether it "
    "passed or failed, because status is tracked in its own field and changes over time."
)
EVAL_RUBRICS = " ".join(
    (CENTERING_RUBRIC, SURVIVOR_RUBRIC, MECHANISMS_RUBRIC, PREVENTION_RUBRIC, PARENT_RULE, CATEGORY_RUBRIC, SUMMARY_RULE)
)

ALLOWED_CATEGORIES = [
    "Taskforce",
    "Day of Recognition",
    "US Law Enforcement",
    "Tribal Law Enforcement",
    "Data Collection",
    "MMIP Relatives",
]
