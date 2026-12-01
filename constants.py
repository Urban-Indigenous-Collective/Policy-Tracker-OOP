# S3: human label only — the part someone actually chooses. The operative cache-busting
# value is ``bill_analyzer.PROMPT_VERSION``, which appends a hash of every prompt string
# and schema so an edited prompt busts the cache even if nobody remembers to bump this.
PROMPT_VERSION_LABEL = "v3-expanded-gender-framing"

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

ALLOWED_CATEGORIES = [
    "Taskforce",
    "Day of Recognition",
    "US Law Enforcement",
    "Tribal Law Enforcement",
    "Data Collection",
    "MMIP Relatives",
]
