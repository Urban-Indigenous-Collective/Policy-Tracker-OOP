from llm.openai_compat import OpenAICompatProvider


def test_raw_tab_or_newline_inside_a_string_still_parses():
    # 2026-12-07: a per-question answer quoted bill text with a raw tab, which strict JSON rejects.
    content = '{"answer": "Yes", "quotes": ["SEC. 2.\tFINDINGS\nCongress finds"]}'
    parsed = OpenAICompatProvider._parse_json_content(content)
    assert parsed["answer"] == "Yes"
    assert parsed["quotes"] == ["SEC. 2.\tFINDINGS\nCongress finds"]


def test_json_wrapped_in_prose_with_a_raw_newline_still_parses():
    content = 'Here you go:\n{"answer": "No", "reasoning": "line one\nline two"}\nDone.'
    assert OpenAICompatProvider._parse_json_content(content)["reasoning"] == "line one\nline two"
