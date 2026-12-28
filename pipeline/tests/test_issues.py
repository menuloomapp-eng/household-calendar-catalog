import json
from pathlib import Path

import pytest
import responses

from pipeline.issues import MissingToken, RestGitHub, parse_source

FORM_BODY = """### Calendar link

https://example.org/school.ics

### Anything else?

_No response_
"""


def test_parse_issue_form_body():
    assert parse_source(FORM_BODY) == "https://example.org/school.ics"


def test_parse_bare_url_and_markdown():
    assert parse_source("Please add <https://example.org/a.ics>.") == "https://example.org/a.ics"
    assert parse_source("[cal](webcal://example.org/b.ics)") == "webcal://example.org/b.ics"


def test_parse_prefers_form_section():
    body = "See https://other.example/x\n\n### Calendar link\n\nhttps://example.org/c.ics\n"
    assert parse_source(body) == "https://example.org/c.ics"


@pytest.mark.parametrize(
    "link",
    [
        "https://example.org/cal(1).ics",
        "https://example.org/it's.ics",
        "https://example.org/cal_",
        "https://example.org/a.ics.",
    ],
)
def test_form_field_link_is_taken_whole(link):
    # The app computes its source id from exactly this text (FR-SRC-05), so
    # brackets, quotes and trailing punctuation must not be cut off.
    body = f"### Calendar link\n\n{link}\n\n### Anything else?\n\n_No response_\n"
    assert parse_source(body) == link


def test_form_field_with_words_still_finds_the_link():
    body = "### Calendar link\n\nplease add https://example.org/d.ics.\n"
    assert parse_source(body) == "https://example.org/d.ics"


@pytest.mark.parametrize("body", [None, "", "### Calendar link\n\n_No response_\n", "just words"])
def test_parse_nothing(body):
    assert parse_source(body) is None


def test_token_only_from_environment(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    Path("GITHUB_TOKEN").write_text("from-a-file")  # must be ignored
    with pytest.raises(MissingToken):
        RestGitHub.from_env()
    assert RestGitHub.from_env(require_token=False).has_token is False
    monkeypatch.setenv("GITHUB_TOKEN", "secret-token-value")
    client = RestGitHub.from_env()
    assert client.has_token
    assert "secret-token-value" not in repr(client)


def test_no_module_reads_a_token_file():
    source_dir = Path(__file__).resolve().parents[1] / "pipeline"
    for path in source_dir.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "GITHUB_TOKEN" in text and path.name != "refresh.py":
            assert path.name == "issues.py", path
            assert 'os.environ.get("GITHUB_TOKEN"' in text


@responses.activate
def test_rest_client_calls(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t0ken")
    monkeypatch.setenv("HEARTH_CATALOG_REPO", "owner/catalog")
    base = "https://api.github.com/repos/owner/catalog"
    responses.get(
        f"{base}/issues",
        json=[
            {"number": 3, "title": "Calendar request: x", "body": FORM_BODY, "labels": [{"name": "calendar-request"}]},
            {"number": 4, "title": "a PR", "body": "", "labels": [], "pull_request": {}},
        ],
    )
    responses.post(f"{base}/issues/3/comments", json={"id": 1})
    responses.patch(f"{base}/issues/3", json={"number": 3})
    responses.post(f"{base}/issues/3/labels", json=[])
    gh = RestGitHub.from_env()
    issues = gh.list_open_issues("calendar-request")
    assert [i.number for i in issues] == [3]
    gh.close(3, "done")
    gh.add_label(3, "import-failed")
    assert responses.calls[0].request.headers["Authorization"] == "Bearer t0ken"
    assert "labels=calendar-request" in responses.calls[0].request.url
    assert json.loads(responses.calls[2].request.body) == {"state": "closed", "state_reason": "completed"}


@responses.activate
def test_rest_errors_do_not_include_token(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t0ken")
    responses.get(
        "https://api.github.com/repos/menuloomapp-eng/household-calendar-catalog/issues/9",
        status=401,
        json={"message": "Bad credentials"},
    )
    with pytest.raises(Exception) as info:
        RestGitHub.from_env().get_issue(9)
    assert "t0ken" not in str(info.value)
    assert "401" in str(info.value)


NOTE_TEXT = "Submitted anyway: the app could not find a calendar at this link."
NOTE_BODY = f"""### Calendar link

https://example.org/school

### Note from the app

{NOTE_TEXT}
"""


def test_parse_note_field():
    from pipeline.issues import is_submitted_anyway, parse_note

    assert parse_note(NOTE_BODY) == NOTE_TEXT
    assert is_submitted_anyway(NOTE_BODY)
    assert parse_source(NOTE_BODY) == "https://example.org/school"


@pytest.mark.parametrize(
    "body",
    [None, "", FORM_BODY, "### Calendar link\n\nhttps://example.org/a\n\n### Note from the app\n\n_No response_\n"],
)
def test_no_note(body):
    from pipeline.issues import is_submitted_anyway, parse_note

    assert parse_note(body) is None
    assert not is_submitted_anyway(body)


def test_note_link_is_never_taken_as_the_source():
    body = "### Calendar link\n\n_No response_\n\n### Note from the app\n\nSubmitted anyway https://evil.example/x\n"
    assert parse_source(body) is None


def test_other_note_text_is_not_submitted_anyway():
    from pipeline.issues import is_submitted_anyway

    assert not is_submitted_anyway("### Calendar link\n\nhttps://e.org/a\n\n### Note from the app\n\nHello\n")
