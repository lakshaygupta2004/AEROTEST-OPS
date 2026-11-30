import json
import hashlib

from ui import app as dashboard


def test_state_changes_require_session_bound_csrf_token():
    client = dashboard.app.test_client()
    page = client.get("/runs/new")
    assert b'name="csrf_token"' in page.data
    with client.session_transaction() as session:
        token = session["csrf_token"]
    assert client.post("/runs/new", data={"story_id": "bad"}).status_code == 400
    assert client.post("/runs/new", data={"story_id": "bad", "csrf_token": "wrong"}).status_code == 400
    assert client.post("/runs/new", data={"story_id": "bad", "csrf_token": "é"}).status_code == 400
    other = dashboard.app.test_client()
    other.get("/runs/new")
    assert other.post("/runs/new", data={"story_id": "bad", "csrf_token": token}).status_code == 400
    response = client.post("/runs/new", data={"story_id": "bad", "csrf_token": token})
    assert response.status_code == 400
    assert b'name="csrf_token"' in response.data
    assert b"Missing or invalid CSRF token" not in response.data
    assert client.post("/api/runs/RUN-20261118-151002/chat", json={}).status_code == 400


def test_live_public_search_route_does_not_require_login_popup_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    monkeypatch.setattr(dashboard, "LIVE_IRCTC_ENABLED", True)
    monkeypatch.setattr(dashboard, "LIVE_SEARCH_ENABLED", True)
    monkeypatch.setattr(dashboard, "LIVE_LOGIN_POPUP_ENABLED", False)
    invoked = []
    monkeypatch.setattr(
        dashboard, "run_live_irctc_key6", lambda selected_run, root: invoked.append(
            (selected_run, root)
        )
    )

    client = dashboard.app.test_client()
    client.get("/runs/new")
    with client.session_transaction() as session:
        token = session["csrf_token"]
    for number in range(1, 8):
        run_id = f"RUN-20261122-03150{number}"
        run_root = tmp_path / "runs" / run_id
        run_root.mkdir(parents=True)
        (run_root / "run.json").write_text(json.dumps({
            "run_id": run_id,
            "story_id": f"KEY-{number}",
            "status": "AUTOMATION_PLAN_PENDING",
            "cases": [],
        }), encoding="utf-8")
        response = client.post(
            f"/run/{run_id}/automation/live",
            data={"csrf_token": token},
        )
        assert response.status_code == 302
    assert [run_id for run_id, _ in invoked] == [
        f"RUN-20261122-03150{number}" for number in range(1, 8)
    ]


def test_case_selection_evidence_remains_replay_on_live_run(tmp_path, monkeypatch):
    run_id = "RUN-20261122-031501"
    run_root = tmp_path / "runs" / run_id
    selection_path = run_root / "agent4" / "live-case-selection.json"
    selection_path.parent.mkdir(parents=True)
    selection_path.write_text(json.dumps({
        "evidence_classification": "REPLAY",
        "status": "SELECTED",
    }), encoding="utf-8")
    locator_validation_path = run_root / "agent4" / "live-validation" / "locator-validation.json"
    locator_validation_path.parent.mkdir(parents=True)
    locator_validation_path.write_text(
        json.dumps({"evidence_classification": "LIVE", "status": "FAIL"}),
        encoding="utf-8",
    )
    (run_root / "run.json").write_text(json.dumps({
        "run_id": run_id,
        "mode": "live",
        "execution": {
            "execution_mode": "LIVE_BROWSER",
            "live_execution": True,
            "results": [],
        },
        "artifacts": {
            "live_case_selection": (
                f"runs/{run_id}/agent4/live-case-selection.json"
            ),
            "agent4_live_locator_validation": (
                f"runs/{run_id}/agent4/live-validation/locator-validation.json"
            ),
        },
    }), encoding="utf-8")
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")

    response = dashboard.app.test_client().get(
        f"/run/{run_id}/artifact/live_case_selection"
    )

    assert response.status_code == 200
    assert response.headers["X-Evidence-Classification"] == "REPLAY"
    assert response.headers["X-Evidence-SHA256"]
    locator_response = dashboard.app.test_client().get(
        f"/run/{run_id}/artifact/agent4_live_locator_validation"
    )
    assert locator_response.status_code == 200
    assert locator_response.headers["X-Evidence-Classification"] == "LIVE"
    assert locator_response.headers["X-Evidence-SHA256"] == hashlib.sha256(
        locator_validation_path.read_bytes()
    ).hexdigest()


def test_agent4_preflight_reports_are_not_labelled_as_agent5_execution(tmp_path, monkeypatch):
    run_id = "RUN-20261122-031503"
    run_root = tmp_path / "runs" / run_id
    validation_dir = run_root / "agent4" / "live-validation"
    validation_dir.mkdir(parents=True)
    (validation_dir / "pytest.html").write_text("<html>preflight</html>", encoding="utf-8")
    (validation_dir / "junit.xml").write_text("<testsuite/>", encoding="utf-8")
    run = {
        "run_id": run_id,
        "story_id": "KEY-7",
        "mode": "live",
        "status": "LIVE_AGENT4_VALIDATION_FAILED",
        "requirements": [],
        "scenarios": [],
        "cases": [],
        "automation": {
            "agent5_handoff_status": "NOT_EXECUTED",
            "locator_status": "LIVE_VALIDATION_FAILED",
        },
        "execution": {
            "execution_mode": "LIVE_BROWSER",
            "live_execution": True,
            "status": "FAILED",
            "results": [],
        },
        "report": {"status": "NOT_EXECUTED"},
        "artifacts": {
            "pytest_html": f"runs/{run_id}/agent4/live-validation/pytest.html",
            "junit_xml": f"runs/{run_id}/agent4/live-validation/junit.xml",
        },
    }
    (run_root / "run.json").write_text(json.dumps(run), encoding="utf-8")
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")

    client = dashboard.app.test_client()
    reports = client.get("/reports")
    assert reports.status_code == 200
    assert b"Agent 4 live validation" in reports.data
    assert b"Agent 4 live validation" in client.get(f"/run/{run_id}").data
    assert b"Agent 5 pytest HTML report" not in reports.data
    assert b"Agent 5 JUnit XML" not in reports.data

    evidence = dashboard._evidence_items(run)
    assert {item["agent"] for item in evidence} == {"Agent 4"}
    assert {item["type"] for item in evidence} == {
        "Agent 4 live validation · Pytest HTML report",
        "Agent 4 live validation · JUnit XML",
    }


def test_replay_execution_log_is_not_labelled_not_executed(tmp_path, monkeypatch):
    run_id = "RUN-20261122-031504"
    run_root = tmp_path / "runs" / run_id
    log_path = run_root / "execution.log"
    run_root.mkdir(parents=True)
    log_path.write_text("mode=REPLAY_BROWSER_MOCK\nstatus=PASSED\n", encoding="utf-8")
    (run_root / "run.json").write_text(json.dumps({
        "run_id": run_id,
        "story_id": "DEMO-1",
        "status": "COMPLETED_WITH_WARNINGS",
        "requirements": [],
        "scenarios": [],
        "cases": [],
        "automation": {"agent5_handoff_status": "REPLAY_EXECUTION_COMPLETED"},
        "execution": {
            "execution_mode": "REPLAY_BROWSER_MOCK",
            "live_execution": False,
            "status": "PASSED",
            "results": [],
        },
        "report": {"status": "PARTIAL"},
        "artifacts": {"execution_log": f"runs/{run_id}/execution.log"},
    }), encoding="utf-8")
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")

    response = dashboard.app.test_client().get(f"/run/{run_id}")

    assert response.status_code == 200
    assert b"Agent 5 replay execution log" in response.data
    assert b"Replay execution log \xe2\x80\x94 NOT EXECUTED" not in response.data


def test_security_headers_on_html_and_error_responses():
    client = dashboard.app.test_client()
    for path in ("/runs/new", "/missing"):
        response = client.get(path)
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert "camera=()" in response.headers["Permissions-Policy"]
        csp = response.headers["Content-Security-Policy"]
        assert "default-src 'self'" in csp
        assert "object-src 'none'" in csp
        assert "'unsafe-inline'" not in csp
    version = client.get("/api/health").get_json()["build_version"]
    assert len(version) == 12
    assert version.encode() in client.get("/runs/new").data


def test_model_status_endpoint_and_indicator(monkeypatch):
    monkeypatch.setattr(
        dashboard,
        "model_endpoint_status",
        lambda: {
            "status": "unavailable",
            "message": "The local AI proxy is unavailable. Start the proxy, then retry.",
        },
    )
    client = dashboard.app.test_client()

    status = client.get("/api/model-status")
    page = client.get("/")

    assert status.status_code == 200
    assert status.get_json()["status"] == "unavailable"
    assert b'id="model-status"' in page.data
    assert b"model_status.js" in page.data
