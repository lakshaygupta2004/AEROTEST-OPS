from html.parser import HTMLParser

import pytest

from ui import app as dashboard


class PageElements(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.elements = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))


def render_page(defects, **kwargs):
    run = {
        "run_id": "RUN-20261125-173810",
        "story_id": "KEY-1",
        "report": {},
        "source_issue": {"url": "https://example.atlassian.net/browse/KEY-1"},
    }
    with dashboard.app.test_request_context():
        html, status = dashboard._render_run_defects(run["run_id"], run, defects, **kwargs)
    assert status == 200
    return html, PageElements(html)


def make_defect(approval="pending", sync="NOT_REQUESTED"):
    return {
        "defect_id": "DEF-123456789ABC",
        "summary": "Unsupported airport",
        "description": "Airport XXX is not supported. <script>alert(1)</script>",
        "stage": "Agent 4 preflight",
        "category": "Data",
        "severity": "Major",
        "evidence_classification": "REPLAY",
        "approval_status": approval,
        "status": {"pending": "PENDING_REVIEW", "approved": "ACCEPTED",
                   "rejected": "REJECTED", "ignored": "IGNORED"}[approval],
        "jira_sync_status": sync,
        "fingerprint": "123456789ABC",
        "version": 2,
        "evidence": ["runs/RUN-20261125-173810/agent4/failure.json"],
        "review_history": [],
    }


@pytest.mark.parametrize("approval", ["pending", "approved", "rejected", "ignored"])
def test_defect_cards_have_unique_labels_and_preserve_action_guards(approval):
    html, page = render_page([make_defect(approval)])
    assert len([a for tag, a in page.elements if tag == "article"]) == 1
    ids = [attrs["id"] for _, attrs in page.elements if "id" in attrs]
    assert len(ids) == len(set(ids))
    assert all(a["for"] in ids for tag, a in page.elements if tag == "label" and "for" in a)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
    assert "Evidence: REPLAY" in html
    assert not any(tag == "table" for tag, _ in page.elements)
    forms = [a for tag, a in page.elements if tag == "form" and a.get("method") == "post"]
    csrf = [a for tag, a in page.elements if tag == "input" and a.get("name") == "csrf_token"]
    assert len(forms) == len(csrf)
    if approval == "pending":
        assert sum(a.get("name") == "version" for _, a in page.elements) == 4
        assert sum(a.get("name") == "confirm_action" and "required" in a for _, a in page.elements) == 3
    elif approval == "approved":
        assert "Confirm Jira issue creation" in html
        assert "Run safe replay checks only" in html
    else:
        assert "Confirm Jira issue creation" not in html
        assert "Rerun workflow" not in html


def test_jira_link_status_error_and_form_disclosures_are_visible():
    defect = make_defect("approved", "FAILED_RETRYABLE")
    defect.update(jira_issue_key="KEY-11", jira_sync_error="Jira unavailable")
    html, page = render_page(
        [defect],
        edit_values={defect["defect_id"]: {"summary": "Unsaved edit"}},
    )
    assert "Open KEY-11" in html
    assert "Jira unavailable" in html
    assert "Your review is saved" in html
    assert 'value="Unsaved edit"' in html
    assert sum(
        tag == "details" and a.get("class") == "defect-disclosure" and "open" in a
        for tag, a in page.elements
    ) == 2
    link = next(a for tag, a in page.elements if tag == "a" and a.get("href", "").endswith("/KEY-11"))
    assert link["rel"] == "noopener noreferrer"
    assert "FAILED_RETRYABLE" in html


def test_empty_page_and_invalid_draft_remain_usable():
    html, page = render_page([], draft_values={"summary": "Preserved draft"}, error="Enter a reviewer")
    assert "No defects awaiting human review" in html
    assert "No reviewed defects yet" in html
    assert 'value="Preserved draft"' in html
    assert "Enter a reviewer" in html
    assert any(tag == "details" and "open" in a for tag, a in page.elements)
    assert any(a.get("role") == "alert" for _, a in page.elements)
