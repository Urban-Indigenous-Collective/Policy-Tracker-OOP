# S3: human label only — the part someone actually chooses. The operative cache-busting
# value is ``bill_analyzer.PROMPT_VERSION``, which appends a hash of every prompt string
# and schema so an edited prompt busts the cache even if nobody remembers to bump this.
PROMPT_VERSION_LABEL = "v12-narrowed-rulings"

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

# UIC's rules for the other questions (confirmed 2026-12-01; centering, survivor input and
# Indigenous representation refined 2026-12-05, including grant programs and alert
# systems).
CENTERING_RUBRIC = (
    "Centering Indigenous voices asks whether Indigenous people have a say: consulting or "
    "cooperating with Tribes, Tribal governments, Tribal police or law enforcement, Tribal "
    "members or leaders, urban Indian organizations, survivors, or survivors' relatives, "
    "whether or not the person doing "
    "the consulting is Indigenous. Yes when the document requires consulting, cooperating "
    "with, or seating them, including a required consultation with an Indian affairs "
    "commission or council or with a task force that seats Tribal representatives, and "
    "including when a press release or program page states that doing so is an official's "
    "or office's job. Somewhat when that is only optional, urged, requested or possible "
    "but not guaranteed (a resolution that only calls upon someone to consult or "
    "collaborate is a request), or when the only Indigenous involvement is an Indigenous "
    "legislator as sponsor, or when the only required voice is a broader group that merely "
    "includes Indigenous people (for example directly impacted individuals on a task "
    "force on Black, Indigenous and people of color). No when Indigenous people are only the subject, including when "
    "a document only describes them. Whether an Indigenous voice is guaranteed a seat is "
    "answered separately, under Indigenous representation. Community organizations that "
    "serve Indigenous populations count like urban Indian organizations, and a duty to act "
    "on a Tribal police agency's request counts as required cooperation. A cosponsor counts "
    "like a sponsor, and only the Indigenous sponsor line you are given identifies an "
    "Indigenous legislator, never your own knowledge. In a resolution or an awareness-day "
    "document judge the resolving clauses: a whereas that says consultation is necessary, "
    "or that describes someone else's consultation, is background and does not count. A "
    "required consultation with a state office devoted to missing and murdered Indigenous "
    "relatives is Somewhat when its governing law only lets it coordinate with Tribes. That "
    "exception covers only such a missing and murdered office; a required consultation or "
    "partnership with an Indian affairs commission or council is still Yes."
)
SURVIVOR_RUBRIC = (
    "Survivor / relative input asks whether people who have lived it, survivors and "
    "relatives, have a say, not whether the document serves them. Yes when it requires "
    "survivors, relatives or directly impacted individuals to be members of, consulted by "
    "or heard by the body or program. Somewhat when their input is indirect or not "
    "guaranteed: a required seat or consultation for an organization that serves or "
    "advocates for victims or families, optional or urged inclusion, or outreach to "
    "communities in order to learn from their experience, or an official's stated "
    "commitment to rethink or change how the office works with survivors or next of kin "
    "(general sympathy or promises of support do not count). A staff role that only helps "
    "families, such as a required advocate or case navigator inside a unit, is a service "
    "and not input. When the document reports a meeting or event, count who it, or a "
    "verified official account of the same event in the Related context, says attended. "
    "No when survivors and relatives "
    "are only served, mourned or mentioned, or when only governments, agencies or law "
    "enforcement are consulted. Directly impacted individuals required as members count as "
    "Yes even on a task force that also covers other groups, and they need not be "
    "Indigenous. A survivor listed as one optional choice among several seats, or seats for "
    "people who represent or work with victims or their families, is Somewhat. A training "
    "curriculum for investigators on working with or interviewing family members is "
    "Somewhat. A whereas that cites someone else's summit, commission or vigil is "
    "background and is No unless the document's own clauses use it, and so is solidarity "
    "with families. When the document funds, continues or amends a body or office, its "
    "governing law's required survivor or family seats count as Yes and its optional "
    "coordination with survivors counts as Somewhat. That applies only when this document "
    "funds, continues or amends the body itself: a document that only requires consulting a "
    "body that seats survivors or families, or that responds to such a body's "
    "recommendations, is Somewhat."
)
REPRESENTATION_RUBRIC = (
    "Indigenous representation asks one thing: does an Indigenous voice have a seat? Yes "
    "when the document gives at least one member, seat or role to a Tribe, Tribal "
    "government, Tribal member, Indigenous person, or an Indigenous, Native, Tribal or "
    "urban Indian organization, or requires that a position be filled by someone closely "
    "connected to a Tribe or Indigenous community; a representative of such a Tribe or "
    "organization counts even when the text does not say that person must be Indigenous. "
    "Seats listed for a body count even when a resolution only requests that the body be "
    "convened, when a membership list is qualified by 'to the extent practicable', and when "
    "seats are capped ('no more than'). Yes also when a resolution calls upon Tribes "
    "themselves to take direct part in an effort, or a page records that Tribes were asked "
    "to, even if no body is created. A grant program counts as Yes when every eligible "
    "grant recipient is, or must partner with, a Tribe or Tribal organization. An alert or "
    "missing-person response system counts as Yes when it gives Tribal police or a named "
    "Tribe a guaranteed way to use it, even if they may choose not to. For a report of a "
    "meeting, event or training, including a march and including a brief mention, Tribal or "
    "Indigenous participants or organizers it records count. Judge a staff position by what "
    "the document or its parent requires, prefers or states about who holds it; never infer "
    "a person's identity from outside knowledge, and experience working with Tribal "
    "communities is not by itself a connection to one. Somewhat when Indigenous inclusion "
    "is possible but the wording does not guarantee it: members need only represent a "
    "broader group that includes Indigenous people (for example 'communities experiencing "
    "this crisis' on a task force on Black, Indigenous and people of color), an Indigenous "
    "seat is only one optional choice, Indigenous applicants are only preferred, or an "
    "Indian affairs commission or Indigenous organization only helps choose who fills a "
    "position. No when Tribes are only consulted or coordinated with from outside (for "
    "example by a liaison or coordinator who need not be Indigenous), when Indigenous "
    "organizations are only listed as places to get help, when the only Indigenous "
    "involvement is a sponsor, or when Indigenous people are only the subject."
)
MECHANISMS_RUBRIC = (
    "Mechanisms for evaluation is Yes when the document requires reporting (including a "
    "required report to a legislature or agency), oversight, audit, data tracking for "
    "review, or evaluation. A resolution is nonbinding by nature, so its request for a "
    "report counts, including a report on a study it only asks be considered. A new unit, "
    "tool or program with no reporting or oversight is No. It is judged on what the "
    "document itself requires or changes: a parent law's reporting counts only when the "
    "document changes or extends that reporting (for example a new report deadline); "
    "otherwise answer No and note the parent's reporting in the explanation. A document "
    "that expressly continues a body or its work also extends that body's reporting; "
    "funding alone does not. A promised public publication coming out of the effort the "
    "document reports (for example best practices from a roundtable) counts. Citing an "
    "existing report does not count, but name it in the explanation."
)
PREVENTION_RUBRIC = (
    "Prevention efforts is Yes when the document requires or funds training, education, "
    "outreach or intervention aimed at stopping people going missing or being murdered, or "
    "charges a task force or other body with preventing, reducing or ending that violence. "
    "A resolution is nonbinding by nature, so it also counts when it asks for a specific "
    "action that its own text shows would prevent further harm, such as declaring a state "
    "of emergency, or reauthorizing a law whose violence prevention programs it describes. "
    "Awareness days, proclamations, statements and general calls to care or raise awareness "
    "are not prevention on their own. A study or body whose stated aim is to understand the "
    "causes of the violence, or to improve data and laws to eliminate harm, counts; when "
    "that prevention aim is only clearly implied, say so in the explanation. A bill that "
    "continues or funds a task force charged with prevention counts. A response tool on its "
    "own, such as an alert system, a hotline, or a way to report a missing person, is not "
    "prevention, and neither is ongoing communication with Tribes. That exception covers "
    "only the tool itself: training, education or outreach that the document requires or "
    "funds still counts as prevention, including training for law enforcement, "
    "investigators, prosecutors or victim advocates on handling these cases. An "
    "awareness-day resolution that also asks for a study or action of the kind above counts."
)
PARENT_RULE = (
    "When the document implements, funds, extends or amends an enacted parent law or order "
    "that the Related context describes, read the document and that parent together and "
    "answer for the combined picture, based on how this document furthers the parent; say "
    "in each explanation whether the answer rests on this document or on the parent. A "
    "parent's seats and consultation or input, required or optional (centering, Indigenous "
    "representation, survivor input), count only when the document continues, funds, "
    "extends or amends the body or program that carries them; a document that only cites "
    "the parent, reports under it, follows its recommendation or describes related work is "
    "judged on its own text for those three. Gender-inclusive language is judged only on "
    "the wording the document itself uses. Mechanisms for evaluation is judged on what the "
    "document itself requires or changes, as its own rubric says."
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
    (CENTERING_RUBRIC, SURVIVOR_RUBRIC, REPRESENTATION_RUBRIC, MECHANISMS_RUBRIC, PREVENTION_RUBRIC, PARENT_RULE, CATEGORY_RUBRIC, SUMMARY_RULE)
)

ALLOWED_CATEGORIES = [
    "Taskforce",
    "Day of Recognition",
    "US Law Enforcement",
    "Tribal Law Enforcement",
    "Data Collection",
    "MMIP Relatives",
]
