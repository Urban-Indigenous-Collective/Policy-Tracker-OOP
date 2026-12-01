# S3: human label only — the part someone actually chooses. The operative cache-busting
# value is ``bill_analyzer.PROMPT_VERSION``, which appends a hash of every prompt string
# and schema so an edited prompt busts the cache even if nobody remembers to bump this.
PROMPT_VERSION_LABEL = "v2-mmiwr-gender-inclusive"

ALLOWED_CATEGORIES = [
    "Taskforce",
    "Day of Recognition",
    "US Law Enforcement",
    "Tribal Law Enforcement",
    "Data Collection",
    "MMIP Relatives",
]
