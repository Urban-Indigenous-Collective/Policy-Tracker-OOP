"""G4: the instrument registry (data/instruments.json) replaces the old 3-law
hard-coded list — full alias/cite matching, no verb requirement, and parent chains
(law -> EO -> initiative) resolved up to depth 2."""

from instruments import InstrumentRegistry, get_instrument_registry, relationship_for_mention


def test_registry_loads_starting_set_all_confirmed():
    registry = InstrumentRegistry()
    assert len(registry) >= 20
    # Entries added since UIC last checked the list stay marked until UIC confirms them.
    assert {inst.id for inst in registry.all() if not inst.confirmed} == {"mn-2019-mmiw-task-force"}


def test_find_mentions_matches_bare_reference_no_verb():
    registry = InstrumentRegistry()
    found = registry.find_mentions("This bill's approach is consistent with Savanna's Act.")
    assert any(inst.id == "savannas-act" for inst in found)


def test_find_mentions_matches_curly_apostrophe_and_extra_whitespace():
    registry = InstrumentRegistry()
    text = "Implementing Ida’s   Law across the state."
    found = registry.find_mentions(text)
    assert any(inst.id == "ok-sb172-idas-law" for inst in found)


def test_resolve_parents_follows_chain_to_depth_two():
    registry = InstrumentRegistry()
    sjm2 = registry.get("nm-sjm2-2024")
    assert sjm2 is not None
    parents = registry.resolve_parents(sjm2, max_depth=2)
    parent_ids = {inst.id for inst in parents}
    # depth 1: the EO that created the task force SJM2 proposes reviving
    assert "nm-eo-2021-013-mmiwr-task-force" in parent_ids
    # depth 2: that EO's own parent, the original 2019 task force law
    assert "nm-hb278-2019-mmiw-task-force" in parent_ids


def test_resolve_parents_depth_one_stops_before_grandparent():
    registry = InstrumentRegistry()
    sjm2 = registry.get("nm-sjm2-2024")
    parents = registry.resolve_parents(sjm2, max_depth=1)
    parent_ids = {inst.id for inst in parents}
    assert "nm-eo-2021-013-mmiwr-task-force" in parent_ids
    assert "nm-hb278-2019-mmiw-task-force" not in parent_ids


def test_resolve_with_parents_dedupes_and_includes_mention_plus_chain():
    registry = InstrumentRegistry()
    text = "This memorial updates the work of the New Mexico EO 2021-013 task force."
    resolved = registry.resolve_with_parents(text, max_depth=2)
    ids = [inst.id for inst in resolved]
    assert ids.count("nm-eo-2021-013-mmiwr-task-force") == 1
    assert "nm-hb278-2019-mmiw-task-force" in ids


def test_eo_14053_resolves_law_to_eo_chain():
    # G4 (verified case): "no EO resolution, no chains (law -> EO -> initiative)".
    registry = InstrumentRegistry()
    eo = registry.get("eo-14053-mmip")
    parents = registry.resolve_parents(eo, max_depth=2)
    parent_ids = {inst.id for inst in parents}
    assert "savannas-act" in parent_ids
    assert "not-invisible-act-2020" in parent_ids


def test_relationship_for_mention_labels_implements_vs_references():
    text_implements = "This bill implements Ida's Law across state agencies."
    text_bare = "This proclamation is consistent with Ida's Law."
    assert relationship_for_mention(text_implements, "Ida's Law") == "implements"
    assert relationship_for_mention(text_bare, "Ida's Law") == "references"


def test_relationship_for_mention_labels_funds_and_amends():
    assert (
        relationship_for_mention("Appropriating funds to implement Ida's Law.", "Ida's Law")
        in ("implements", "funds")
    )
    assert relationship_for_mention("An Act to amend Ida's Law.", "Ida's Law") == "amends"


def test_registry_kinds_and_hb208_not_a_parent():
    registry = InstrumentRegistry()
    assert registry.get("nm-state-response-plan-2022").kind == "plan"
    assert registry.get("nm-sjm2-2024").kind == "memorial"
    assert registry.get("doj-mmip-initiative-2019").kind == "administrative"
    assert registry.get("ok-sb172-idas-law").kind == "law_or_eo"
    for inst in registry.all():
        assert not any("hb208" in p.lower() for p in inst.parents)
        assert all(alias.upper().replace(" ", "") != "HB208" for alias in inst.aliases)


def test_registry_has_reviewed_law_or_eo_parents():
    registry = InstrumentRegistry()
    assert registry.get("vawa-2005-sec-903").kind == "law_or_eo"
    found = registry.find_mentions("Not Invisible Act of 2019 (Pub. L. 116-166), §4(c)(2)(C)")
    assert any(inst.id == "not-invisible-act-2020" for inst in found)


def test_corrected_registry_text_is_what_the_drafter_is_told():
    registry = get_instrument_registry()
    savanna = registry.get("savannas-act")
    assert "Pub. L. 116-165" in savanna.cite and "25 U.S.C." in savanna.cite
    assert "regional MMIP response guidelines" in savanna.established
    assert registry.get("ca-ab1854-2020").kind == "proposed_bill"
    assert registry.get("ok-sb172-idas-law").status.startswith("Enacted")

