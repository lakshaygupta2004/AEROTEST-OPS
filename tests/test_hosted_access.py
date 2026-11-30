import hashlib
import io
import json
import shutil
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from flask import Flask
from werkzeug.security import generate_password_hash

from ui import app as dashboard
from ui.hosted_access import HostedAccess, PUBLIC_FIXTURE, PUBLIC_RUN_ID, run_isolated_replay

PRIVATE_ID = "RUN-20261130-120000"


@pytest.fixture
def workspace():
    root = Path(__file__).resolve().parents[1] / ".test-hosted" / uuid.uuid4().hex
    root.mkdir(parents=True)
    yield root
    shutil.rmtree(root)
    if not any(root.parent.iterdir()):
        root.parent.rmdir()


@pytest.fixture
def hosted(workspace, monkeypatch):
    app = dashboard.app
    access = dashboard.hosted_access
    for key, value in {
        "TESTING": True, "SECRET_KEY": "test-only-session-secret-with-at-least-32-characters",
        "AEROTEST_HOSTED_MODE": True, "AEROTEST_HOSTED_INTEGRATIONS_ENABLED": False,
        "AEROTEST_OWNER_PASSWORD_HASH": generate_password_hash("test-owner", method="pbkdf2:sha256:1000"),
        "AEROTEST_OWNER_AUTH_READY": True, "SESSION_COOKIE_SECURE": True,
    }.items():
        monkeypatch.setitem(app.config, key, value)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", workspace / "runs")
    monkeypatch.setattr(access, "login_attempts", 0)
    monkeypatch.setattr(access, "login_window", 0.0)
    private = workspace / "runs" / PRIVATE_ID
    private.mkdir(parents=True)
    (private / "run.json").write_text(json.dumps({
        "run_id": PRIVATE_ID, "story_id": "PRIVATE-1", "mode": "replay",
        "requirement_summary": "PRIVATE_METADATA_SENTINEL", "status": "COMPLETE",
        "requirements": [], "scenarios": [], "cases": [], "artifacts": {},
    }), encoding="utf-8")
    calls = []

    def runner(**kwargs):
        calls.append(kwargs)
        root = Path(kwargs["output_root"]) / "runs" / kwargs["run_id"]
        root.mkdir(parents=True)
        result = {"run_id": kwargs["run_id"], "story_id": kwargs["story_id"], "status": "COMPLETED",
                  "mode": "replay", "execution": {"live_execution": False, "execution_mode": "REPLAY_BROWSER_MOCK", "status": "PASSED"},
                  "requirements": [], "scenarios": [], "cases": [],
                  "artifacts": {"run": f"runs/{PUBLIC_RUN_ID}/run.json"}}
        (root / "run.json").write_text(json.dumps(result), encoding="utf-8")
        return result

    monkeypatch.setattr(access, "runner", runner)
    return app, access, calls


def csrf(client, path="/demo"):
    assert client.get(path).status_code == 200
    with client.session_transaction() as state:
        return state["csrf_token"]


def login(client):
    token = csrf(client, "/owner/login")
    return client.post("/owner/login", data={"csrf_token": token, "password": "test-owner"})


def generate(client):
    return client.post("/demo", data={"csrf_token": csrf(client)})


@pytest.mark.parametrize("path", ["/", "/runs", "/pipeline-runs", "/reports"])
def test_public_lists_never_include_private_replay(hosted, path):
    app, _, _ = hosted
    response = app.test_client().get(path)
    assert response.status_code == 200
    assert b"PRIVATE_METADATA_SENTINEL" not in response.data
    assert PRIVATE_ID.encode() not in response.data
    assert b"ephemeral" in response.data and b"not production sign-off" in response.data
    assert b"KEY-7" in response.data and b"remains unverified" in response.data
    assert response.headers["Cache-Control"] == "private, no-store"


@pytest.mark.parametrize("path", [
    "/issues/search?issue_key=KEY-1", "/api/jira/projects", "/api/model-status", "/api/runs/agent3-sources",
    "/runs/new", "/defects", "/automation-lab", "/execution-center", "/evidence-vault", "/traceability",
    f"/run/{PRIVATE_ID}", f"/run/{PRIVATE_ID}/artifact/run", f"/run/{PRIVATE_ID}/artifact/extent_report/view",
    f"/api/runs/{PRIVATE_ID}/status", f"/api/run/{PRIVATE_ID}", f"/api/runs/{PRIVATE_ID}",
    f"/api/run/{PRIVATE_ID}/artifacts", f"/run/{PRIVATE_ID}/browser/status", f"/run/{PRIVATE_ID}/browser/screenshot",
    f"/run/{PRIVATE_ID}/requirements", f"/run/{PRIVATE_ID}/reports", "/future-private-api",
])
def test_guest_get_denials(hosted, path):
    response = hosted[0].test_client().get(path)
    assert response.status_code in {403, 404}
    assert b"PRIVATE_METADATA_SENTINEL" not in response.data


@pytest.mark.parametrize("path", [
    "/runs/new", f"/run/{PRIVATE_ID}/resume-agent4", f"/api/runs/{PRIVATE_ID}/chat",
    f"/run/{PRIVATE_ID}/automation", f"/run/{PRIVATE_ID}/automation/live",
    f"/run/{PRIVATE_ID}/automation/prebooking", f"/run/{PRIVATE_ID}/evidence/mysql",
    f"/run/{PRIVATE_ID}/defects/draft", f"/run/{PRIVATE_ID}/defects/D-1/jira",
    f"/run/{PRIVATE_ID}/defects/D-1/approve", f"/run/{PRIVATE_ID}/defects/D-1/rerun",
    "/unknown-future-write",
])
def test_guest_privileged_posts_denied_even_with_csrf(hosted, path):
    client = hosted[0].test_client()
    assert client.post(path, data={"csrf_token": csrf(client)}).status_code == 403
    assert not hosted[2]


@pytest.mark.parametrize("field", ["story_id", "story_summary", "story_description", "source_issue", "source_mode", "use_openai", "upstream_fixture_run_id", "public_demo", "output_root", "run_id", "test_selection"])
def test_demo_rejects_source_spoofing(hosted, field):
    client = hosted[0].test_client()
    response = client.post("/demo", data={"csrf_token": csrf(client), field: "attacker supplied"})
    assert response.status_code == 400
    assert not hosted[2]


def test_demo_rejects_json_queries_missing_and_cross_session_csrf(hosted):
    client = hosted[0].test_client()
    token = csrf(client)
    assert client.post("/demo").status_code == 400
    assert client.post("/demo", json={}, headers={"X-CSRF-Token": token}).status_code == 400
    assert client.post("/demo?story_id=KEY-7", data={"csrf_token": token}).status_code == 400
    other = hosted[0].test_client()
    csrf(other)
    assert other.post("/demo", data={"csrf_token": token}).status_code == 400
    assert not hosted[2]


def test_fixed_public_run_is_persistent_reused_and_isolated(hosted):
    app, access, calls = hosted
    client = app.test_client()
    assert generate(client).status_code == 302
    assert generate(app.test_client()).status_code == 302
    assert len(calls) == 1
    args = calls[0]
    assert args["story_id"] == "DEMO-1" and args["use_openai"] is False
    assert args["source_issue"] is None and args["upstream_fixture_run_id"] is None
    assert args["output_root"] != dashboard.RUNS_ROOT.parent
    assert access.public_run()["public_demo"] is True
    assert client.get(f"/run/{PUBLIC_RUN_ID}").status_code == 200
    payload = client.get(f"/run/{PUBLIC_RUN_ID}/artifact/run").get_json()
    assert payload["public_demo_fixture"] == PUBLIC_FIXTURE
    assert client.get(f"/api/runs/{PUBLIC_RUN_ID}/status").get_json()["public_demo"] is True
    assert client.get(f"/run/{PRIVATE_ID}/artifact/run").status_code == 404
    with app.test_request_context("/"):
        assert [run["run_id"] for run in dashboard._load_runs()] == [PUBLIC_RUN_ID]
    assert (dashboard.RUNS_ROOT / PRIVATE_ID / "run.json").is_file()


def test_marker_required_and_artifact_traversal_denied(hosted):
    app, access, _ = hosted
    client = app.test_client()
    generate(client)
    path = access.public_root / "runs" / PUBLIC_RUN_ID / "run.json"
    data = json.loads(path.read_text())
    data["artifacts"]["requirements"] = str(dashboard.RUNS_ROOT / PRIVATE_ID / "run.json")
    path.write_text(json.dumps(data))
    assert client.get(f"/run/{PUBLIC_RUN_ID}/artifact/requirements").status_code == 404
    data.pop("public_demo")
    path.write_text(json.dumps(data))
    assert client.get(f"/run/{PUBLIC_RUN_ID}").status_code == 404
    assert generate(client).status_code == 503


def test_public_stage_artifacts_cannot_resolve_private_paths(hosted):
    app, access, _ = hosted
    client = app.test_client()
    generate(client)
    path = access.public_root / "runs" / PUBLIC_RUN_ID / "run.json"
    data = json.loads(path.read_text())
    for key in ("rtm", "executive_summary", "evidence_manifest"):
        data["artifacts"][key] = str(dashboard.RUNS_ROOT / PRIVATE_ID / "run.json")
    data["artifacts"]["extent_report"] = f"outputs/{PUBLIC_RUN_ID}/missing.html"
    path.write_text(json.dumps(data))
    for section in ("rtm", "reports", "evidence"):
        response = client.get(f"/run/{PUBLIC_RUN_ID}/{section}")
        assert response.status_code == 200
        assert b"PRIVATE_METADATA_SENTINEL" not in response.data
        assert b"This replay did not produce" in response.data
        assert b"/artifact/extent_report" not in response.data
        assert b"/artifact/rtm" not in response.data
    assert client.get(f"/run/{PUBLIC_RUN_ID}/artifact/extent_report/view").status_code == 404


def test_failed_generation_is_not_retried_after_new_controller(hosted, monkeypatch):
    app, access, _ = hosted
    attempts = []
    def fail(**kwargs):
        attempts.append(kwargs)
        raise RuntimeError("secret failure text must not leak")
    monkeypatch.setattr(access, "runner", fail)
    first = generate(app.test_client())
    assert first.status_code == 503 and b"secret failure" not in first.data
    assert generate(app.test_client()).status_code == 503
    assert len(attempts) == 1
    fresh = HostedAccess(Flask("fresh"), lambda: dashboard.RUNS_ROOT, fail)
    assert (fresh.public_root / "generation-claimed").is_dir()


def test_generation_serialized(hosted, monkeypatch):
    app, access, calls = hosted
    entered, release = threading.Event(), threading.Event()
    runner = access.runner
    def slow(**kwargs):
        entered.set()
        assert release.wait(10)
        return runner(**kwargs)
    monkeypatch.setattr(access, "runner", slow)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(generate, app.test_client())
        assert entered.wait(10)
        second = executor.submit(generate, app.test_client())
        release.set()
        assert first.result().status_code == second.result().status_code == 302
    assert len(calls) == 1


def test_owner_auth_logout_and_integration_gate(hosted, monkeypatch):
    app, access, calls = hosted
    client = app.test_client()
    token = csrf(client, "/owner/login")
    assert client.post("/owner/login", data={"password": "test-owner"}).status_code == 400
    bad = client.post("/owner/login", data={"csrf_token": token, "password": "wrong"})
    assert bad.status_code == 401 and b"wrong" not in bad.data
    response = login(client)
    assert response.status_code == 302
    cookie = response.headers["Set-Cookie"]
    assert all(value in cookie for value in ("Secure", "HttpOnly", "SameSite=Strict"))
    assert PRIVATE_ID.encode() in client.get("/runs").data
    with client.session_transaction() as state:
        assert "password" not in str(dict(state)) and state["csrf_token"] != token
        current = state["csrf_token"]
    assert client.get("/api/model-status").status_code == 403
    assert client.get("/api/jira/projects").status_code == 403
    assert client.post("/runs/new", data={"csrf_token": current}).status_code == 403
    assert client.post("/demo", data={"csrf_token": current}).status_code == 403
    assert not calls
    assert client.post("/owner/logout").status_code == 400
    assert client.post("/owner/logout", data={"csrf_token": current}).status_code == 302
    assert PRIVATE_ID.encode() not in client.get("/runs").data
    assert client.get(f"/run/{PRIVATE_ID}").status_code == 404


@pytest.mark.parametrize("field,value", [("AEROTEST_OWNER_AUTH_READY", False), ("AEROTEST_OWNER_PASSWORD_HASH", "invalid-hash")])
def test_owner_auth_fails_closed(hosted, monkeypatch, field, value):
    app, _, _ = hosted
    monkeypatch.setitem(app.config, field, value)
    assert login(app.test_client()).status_code in {401, 503}


def test_owner_enablement_does_not_enable_guests(hosted, monkeypatch):
    app, _, _ = hosted
    monkeypatch.setitem(app.config, "AEROTEST_HOSTED_INTEGRATIONS_ENABLED", True)
    monkeypatch.setitem(app.view_functions, "jira_projects", lambda: {"sentinel": "owner-only"})
    client = app.test_client()
    assert client.get("/api/jira/projects").status_code == 403
    login(client)
    assert client.get("/api/jira/projects").get_json() == {"sentinel": "owner-only"}


@pytest.mark.parametrize("secret,password_hash", [("", "some-hash"), ("x" * 32, ""), ("short", "some-hash")])
def test_missing_startup_credentials_disable_owner(monkeypatch, workspace, secret, password_hash):
    monkeypatch.setenv("AEROTEST_HOSTED_MODE", "true")
    monkeypatch.setenv("AEROTEST_SESSION_SECRET", secret)
    monkeypatch.setenv("AEROTEST_OWNER_PASSWORD_HASH", password_hash)
    app = Flask("startup")
    HostedAccess(app, lambda: workspace / "runs")
    assert app.config["AEROTEST_OWNER_AUTH_READY"] is False
    assert app.config["SESSION_COOKIE_SECURE"] is True


def test_default_local_boundary_is_noop(monkeypatch, workspace):
    monkeypatch.delenv("AEROTEST_HOSTED_MODE", raising=False)
    app = Flask("local")
    access = HostedAccess(app, lambda: workspace / "runs")
    app.add_url_rule("/unknown", "unknown", lambda: "local", methods=["GET", "POST"])
    assert not access.hosted
    assert app.test_client().get("/unknown").data == b"local"
    assert app.test_client().post("/unknown").data == b"local"
    assert not app.config["SESSION_COOKIE_SECURE"]
    assert app.test_client().get("/demo").status_code == 404


def test_unknown_registered_route_fails_closed(monkeypatch, workspace):
    monkeypatch.setenv("AEROTEST_HOSTED_MODE", "true")
    app = Flask("unknown")
    HostedAccess(app, lambda: workspace / "runs")
    app.add_url_rule("/future", "future", lambda: "must not run")
    assert app.test_client().get("/future").status_code == 403


def test_public_health_exposes_readiness_without_configuration(hosted, monkeypatch):
    app, _, _ = hosted
    monkeypatch.setitem(app.config, "AEROTEST_OWNER_AUTH_READY", False)
    client = app.test_client()
    health = client.get("/api/health").get_json()
    assert health == {"status": "ok", "mode": "public_synthetic_replay", "owner_configured": False, "integrations_enabled": False}
    assert b"Owner not configured" in client.get("/owner/login").data
    assert "PASSWORD" not in json.dumps(health) and "SECRET" not in json.dumps(health)


def test_worker_strips_credentials_and_has_bounded_timeout(workspace, monkeypatch):
    import ui.hosted_access as module
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-be-inherited")
    monkeypatch.setenv("AEROTEST_OWNER_PASSWORD_HASH", "must-not-be-inherited")
    monkeypatch.setenv("MYSQL_PASSWORD", "must-not-be-inherited")
    monkeypatch.setenv("PYTHONPATH", "must-not-be-inherited")
    monkeypatch.setenv("PYTEST_ADDOPTS", "must-not-be-inherited")
    path = workspace / "runs" / PUBLIC_RUN_ID / "run.json"
    path.parent.mkdir(parents=True)
    path.write_text("{}")
    observed = []
    def invoke(args, **kwargs):
        observed.append((args, kwargs))
    monkeypatch.setattr(module.subprocess, "run", invoke)
    run_isolated_replay(output_root=workspace)
    args, kwargs = observed[0]
    assert args[1:3] == ["-m", "ui.hosted_replay"]
    assert kwargs["timeout"] == 240 and kwargs["check"] is True
    assert "must-not-be-inherited" not in str(kwargs["env"])
    assert kwargs["env"]["PYTHON_DOTENV_DISABLED"] == "1"
    assert kwargs["env"]["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] == "1"


def test_owner_cannot_mutate_public_evidence(hosted, monkeypatch):
    app, _, _ = hosted
    client = app.test_client()
    generate(client)
    login(client)
    monkeypatch.setitem(app.config, "AEROTEST_HOSTED_INTEGRATIONS_ENABLED", True)
    with client.session_transaction() as state:
        token = state["csrf_token"]
    assert client.post(f"/run/{PUBLIC_RUN_ID}/defects/draft", data={"csrf_token": token}).status_code == 403


def test_real_fixed_replay_is_offline_and_uses_isolated_database(hosted, monkeypatch):
    app, access, _ = hosted
    monkeypatch.setattr(access, "runner", run_isolated_replay)
    client = app.test_client()
    response = generate(client)
    assert response.status_code == 302, response.data.decode()
    result = access.public_run()
    assert result and result["public_demo"] is True
    assert result["execution"]["live_execution"] is False
    assert result["execution"]["execution_mode"] == "REPLAY_BROWSER_MOCK"
    assert result["execution"]["status"] == "PASSED"
    assert result["execution"]["results"]
    assert (access.public_root / "public-artifacts.sqlite3").is_file()
    assert "test-owner" not in json.dumps(result)
    private_path = dashboard.RUNS_ROOT / PRIVATE_ID / "run.json"
    private_before = private_path.read_bytes()
    public_path = access.public_root / "runs" / PUBLIC_RUN_ID / "run.json"
    public_before = public_path.read_bytes()

    class Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.hrefs = set()

        def handle_starttag(self, tag, attrs):
            if tag == "a":
                href = dict(attrs).get("href", "")
                if href.startswith(f"/run/{PUBLIC_RUN_ID}"):
                    self.hrefs.add(href)

    links = Links()
    for section in ("", "requirements", "scenarios", "test-cases", "automation", "execution", "reports", "rtm", "evidence"):
        page = client.get(f"/run/{PUBLIC_RUN_ID}" + (f"/{section}" if section else ""))
        assert page.status_code == 200, (section, page.status_code)
        assert b"PRIVATE_METADATA_SENTINEL" not in page.data
        assert b'aria-label="Public replay stages"' in page.data
        links.feed(page.data.decode())
        assert client.get(f"/run/{PRIVATE_ID}/{section}").status_code == 404
        if section in {"requirements", "scenarios", "test-cases"}:
            field = "cases" if section == "test-cases" else section
            for record in result[field]:
                assert record["id"].encode() in page.data
        if section == "execution":
            assert b"REPLAY_BROWSER_MOCK" in page.data and b"PASSED" in page.data
        if section == "rtm":
            assert b"mapping_coverage" in page.data
    assert len(links.hrefs) > 30
    for href in sorted(links.hrefs):
        response = client.get(href)
        assert response.status_code == 200, href
        assert b"PRIVATE_METADATA_SENTINEL" not in response.data
        if "/artifact/" in href:
            key = href.split("/artifact/", 1)[1].split("/", 1)[0]
            assert response.headers["X-Evidence-Classification"] == "REPLAY"
            assert response.headers["X-Evidence-SHA256"] == hashlib.sha256(response.data).hexdigest()
            suffix = Path(result["artifacts"][key]).suffix.lower()
            if suffix in {".zip", ".xlsx"}:
                with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
                    assert archive.testzip() is None and archive.namelist()
                    if suffix == ".xlsx":
                        assert "xl/workbook.xml" in archive.namelist()
            elif suffix == ".json":
                assert json.loads(response.data) is not None
            elif suffix == ".xml":
                ET.fromstring(response.data)
            elif suffix == ".html":
                assert b"<html" in response.data.lower()
            if href.endswith("/view"):
                assert "form-action 'none'" in response.headers["Content-Security-Policy"]
            else:
                assert response.headers["Content-Disposition"].startswith("attachment;")
    assert client.get(f"/run/{PUBLIC_RUN_ID}/automation/script").status_code == 200
    assert client.get(f"/run/{PUBLIC_RUN_ID}/artifact/agent4_project").status_code == 404
    assert client.get(f"/api/run/{PRIVATE_ID}").status_code == 404
    assert private_path.read_bytes() == private_before
    assert public_path.read_bytes() == public_before
    login(client)
    for section in ("requirements", "scenarios", "test-cases", "automation", "execution", "reports", "rtm", "evidence"):
        assert client.get(f"/run/{PUBLIC_RUN_ID}/{section}").status_code == 200
