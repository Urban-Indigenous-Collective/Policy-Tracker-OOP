"""Word-for-word repost detection (UIC, 2026-12-09)."""

from discovery.release_copies import is_copy, normalize_title, shared_share

NATIONAL = " ".join(
    f"Sentence number {i} of the national release explains a Justice Department effort in some detail here."
    for i in range(1, 21)
)


def test_dateline_only_repost_is_a_copy():
    repost = "LAS VEGAS – The Justice Department joins its partners across the country today. " + NATIONAL
    assert shared_share(repost, NATIONAL) == 1.0 and is_copy(repost, [NATIONAL])


def test_district_version_with_local_content_is_kept():
    local = " ".join(
        f"Local paragraph {i} describes the district's own work with the Seminole Tribe of Florida in detail."
        for i in range(1, 9)
    )
    district = "MIAMI – The Justice Department joins its partners today. " + " ".join(NATIONAL.split(". ")[:12]) + ". " + local
    assert not is_copy(district, [NATIONAL])


def test_short_texts_are_never_called_copies():
    assert not is_copy("Too short. Only a line or two.", ["Too short. Only a line or two."])


def test_title_normalization_ignores_case_and_punctuation():
    assert normalize_title("U.S. Attorney's Office Releases Report") == normalize_title("u s attorney s office releases report")
