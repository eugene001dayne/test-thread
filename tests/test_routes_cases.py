import pytest
from fastapi.testclient import TestClient

from testthread import server as main

client = TestClient(main.app)

UNKNOWN = "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10"
CASE = {"name": "greet", "input": "hi", "expected_output": "hello"}


@pytest.fixture
def suite():
    return main.get_store().create_suite("demo", "http://8.8.8.8/chat")


def cases_url(suite, tail="cases"):
    return f"/suites/{suite['id']}/{tail}"


def stored(suite):
    return main.get_store().list_cases(suite["id"])


# ---- adding and listing cases

def test_adding_a_case_saves_it_with_defaults(suite):
    response = client.post(cases_url(suite), json=CASE)
    assert response.status_code == 200
    data = response.json()
    assert data["suite_id"] == suite["id"]
    assert data["match_type"] == "contains"
    assert data["source"] == "manual"
    assert stored(suite) == [data]


def test_a_case_for_an_unknown_suite_is_a_404():
    assert client.post(f"/suites/{UNKNOWN}/cases", json=CASE).status_code == 404


@pytest.mark.parametrize("match_type", ["contains", "exact", "regex", "semantic"])
def test_every_real_match_type_is_accepted(suite, match_type):
    expected = r"\d+" if match_type == "regex" else "hello"
    response = client.post(cases_url(suite), json={**CASE, "match_type": match_type, "expected_output": expected})
    assert response.status_code == 200
    assert response.json()["match_type"] == match_type


def test_a_missing_match_type_means_contains(suite):
    response = client.post(cases_url(suite), json={**CASE, "match_type": None})
    assert response.json()["match_type"] == "contains"


def test_an_unknown_match_type_is_refused_and_nothing_is_saved(suite):
    response = client.post(cases_url(suite), json={**CASE, "match_type": "banana"})
    assert response.status_code == 422
    assert stored(suite) == []


def test_an_invalid_regex_is_refused_when_saving(suite):
    body = {**CASE, "match_type": "regex", "expected_output": "([unclosed"}
    response = client.post(cases_url(suite), json=body)
    assert response.status_code == 422
    assert "regex" in response.text.lower()
    assert stored(suite) == []


def test_cases_are_listed_oldest_first(suite):
    for name in ("a", "b", "c"):
        client.post(cases_url(suite), json={**CASE, "name": name})
    assert [c["name"] for c in client.get(cases_url(suite)).json()] == ["a", "b", "c"]


def test_listing_the_cases_of_an_unknown_suite_gives_an_empty_list():
    response = client.get(f"/suites/{UNKNOWN}/cases")
    assert response.status_code == 200
    assert response.json() == []


def test_uppercase_ids_in_the_url_work_like_lowercase(suite):
    upper = f"/suites/{suite['id'].upper()}/cases"
    assert client.post(upper, json=CASE).status_code == 200
    assert len(client.get(upper).json()) == 1


# ---- CSV import

def post_csv(suite, text=None, raw=None):
    content = raw if raw is not None else text.encode("utf-8")
    return client.post(cases_url(suite, "import-csv"), content=content)


def test_a_simple_csv_is_imported(suite):
    response = post_csv(suite, "name,input,expected_output\ngreet,hi,hello\nbye,see you,goodbye\n")
    assert response.status_code == 200
    assert response.json() == {"imported": 2, "skipped": 0, "cases": ["greet", "bye"]}
    assert [c["expected_output"] for c in stored(suite)] == ["hello", "goodbye"]


def test_commas_and_line_breaks_inside_quotes_are_kept(suite):
    text = 'name,input,expected_output\ngreet,"hi, there","hello, world\nsecond line"\n'
    post_csv(suite, text)
    case = stored(suite)[0]
    assert case["input"] == "hi, there"
    assert case["expected_output"] == "hello, world\nsecond line"


def test_windows_line_endings_and_a_byte_order_mark_are_fine(suite):
    raw = "\ufeffname,input,expected_output\r\ngreet,hi,hello\r\n".encode("utf-8")
    response = post_csv(suite, raw=raw)
    assert response.json()["imported"] == 1
    assert stored(suite)[0]["name"] == "greet"


def test_optional_columns_are_used_and_match_types_are_normalised(suite):
    text = "name,input,expected_output,match_type,description\ngreet,hi,hello,EXACT,says hi\n"
    post_csv(suite, text)
    case = stored(suite)[0]
    assert case["match_type"] == "exact"
    assert case["description"] == "says hi"


def test_unusable_rows_are_skipped_and_counted(suite):
    text = (
        "name,input,expected_output,match_type\n"
        "good,hi,hello,contains\n"
        ",no name,hello,contains\n"
        "bad type,hi,hello,banana\n"
        "bad regex,hi,([unclosed,regex\n"
        "empty expected,hi,,contains\n"
    )
    response = post_csv(suite, text)
    assert response.json() == {"imported": 1, "skipped": 4, "cases": ["good"]}
    assert [c["name"] for c in stored(suite)] == ["good"]


def test_a_csv_with_only_a_header_is_refused(suite):
    assert post_csv(suite, "name,input,expected_output\n").status_code == 400


def test_a_csv_without_the_required_columns_is_refused_and_says_which(suite):
    response = post_csv(suite, "name,input\ngreet,hi\n")
    assert response.status_code == 400
    assert "expected_output" in response.json()["detail"]


def test_a_csv_for_an_unknown_suite_is_a_404():
    response = client.post(
        f"/suites/{UNKNOWN}/import-csv", content=b"name,input,expected_output\na,b,c\n"
    )
    assert response.status_code == 404
    assert main.get_store().list_suites() == []


def test_a_csv_that_is_not_utf8_is_refused(suite):
    assert post_csv(suite, raw=b"name,input,expected_output\n\xff\xfe,b,c\n").status_code == 400


def test_a_huge_csv_is_refused_before_anything_is_saved(suite):
    rows = "".join(f"n{i},in,out\n" for i in range(1001))
    response = post_csv(suite, "name,input,expected_output\n" + rows)
    assert response.status_code == 400
    assert stored(suite) == []


# ---- trajectory assertions

@pytest.fixture
def case(suite):
    return main.get_store().add_case(suite["id"], "c", "in", "out")


def assertions_url(suite, case):
    return f"/suites/{suite['id']}/cases/{case['id']}/assertions"


def test_assertions_are_saved_on_the_case(suite, case):
    body = [{"type": "tool_called", "value": "search"}, {"type": "max_steps", "value": 3}]
    response = client.post(assertions_url(suite, case), json=body)
    assert response.status_code == 200
    assert response.json() == {"case_id": case["id"], "assertions": body}
    assert stored(suite)[0]["trajectory_assertions"] == body


def test_tool_order_accepts_one_name_or_a_list(suite, case):
    body = [{"type": "tool_order", "value": ["search", "answer"]}, {"type": "tool_order", "value": "search"}]
    assert client.post(assertions_url(suite, case), json=body).status_code == 200


def test_an_unknown_case_or_the_wrong_suite_is_a_404(suite, case):
    other = main.get_store().create_suite("other", "http://8.8.8.8/b")
    body = [{"type": "tool_called", "value": "search"}]
    assert client.post(f"/suites/{suite['id']}/cases/{UNKNOWN}/assertions", json=body).status_code == 404
    assert client.post(assertions_url(other, case), json=body).status_code == 404
    assert stored(suite)[0]["trajectory_assertions"] is None


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "nonsense", "value": "x"},
        {"type": "tool_called"},
        {"type": "tool_called", "value": ""},
        {"type": "tool_called", "value": 5},
        {"type": "max_steps", "value": "abc"},
        {"type": "max_steps", "value": -1},
        {"type": "min_steps", "value": True},
        {"type": "tool_order", "value": []},
        {"type": "tool_order", "value": [1, 2]},
    ],
)
def test_bad_assertions_are_refused_and_nothing_is_saved(suite, case, bad):
    response = client.post(assertions_url(suite, case), json=[bad])
    assert response.status_code == 422
    assert stored(suite)[0]["trajectory_assertions"] is None


def test_assertions_must_be_a_list(suite, case):
    response = client.post(assertions_url(suite, case), json={"type": "tool_called", "value": "x"})
    assert response.status_code == 422