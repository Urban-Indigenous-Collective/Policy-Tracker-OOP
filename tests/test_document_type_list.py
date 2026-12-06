from analysis_schema import BillAnalysis, DocumentType


def test_one_item_list_is_read_as_that_type():
    assert BillAnalysis.normalize_document_type(["bill"]) == DocumentType.BILL
    assert BillAnalysis.normalize_document_type(["press release"]) == DocumentType.PRESS_RELEASE


def test_copied_list_of_choices_is_still_other():
    assert BillAnalysis.normalize_document_type(["bill", "resolution"]) == DocumentType.OTHER
    assert BillAnalysis.normalize_document_type([]) == DocumentType.OTHER
