from testthread import server as main


def test_invalid_regex_fails_the_case_with_a_clear_reason_instead_of_crashing():
    result = main.evaluate_match("anything", "([unclosed", "regex")
    assert result["passed"] is False
    assert result["method"] == "regex"
    assert "invalid" in result["reason"].lower()
    assert "([unclosed" in result["reason"]


def test_a_valid_regex_still_works():
    assert main.evaluate_match("order 12345", r"\d{5}", "regex")["passed"] is True
    assert main.evaluate_match("order none", r"\d{5}", "regex")["passed"] is False