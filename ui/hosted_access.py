"""Opt-in hosted boundary; public evidence is minted only from the fixed fixture."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path
from threading import Lock

from flask import abort, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash

PUBLIC_RUN_ID = "RUN-20000101-000000"
PUBLIC_FIXTURE = "synthetic-offline-v1"
READ_ONLY = frozenset({
    "index", "pipeline_runs", "reports", "automation_lab", "execution_center",
    "evidence_vault", "global_traceability", "run_detail", "requirements_view",
    "scenarios_view", "test_cases_view", "automation_view", "automation_script",
    "execution_view", "run_reports_view", "rtm_view", "evidence_view",
    "browser_status", "browser_screenshot", "download_artifact", "view_artifact",
    "run_status", "health", "new_run", "agent3_sources",
})
PUBLIC_SECTIONS = {
    "requirements_view": ("Requirements", "requirements"),
    "scenarios_view": ("Scenarios", "scenarios"),
    "test_cases_view": ("Test cases", "cases"),
    "automation_view": ("Automation", "automation"),
    "execution_view": ("Execution", "execution"),
    "run_reports_view": ("Reports", "executive_summary"),
    "rtm_view": ("RTM", "rtm"),
    "evidence_view": ("Evidence", "evidence_manifest"),
}
PUBLIC_ARTIFACTS = frozenset({
    "run", "requirements", "scenarios", "test_cases", "executive_summary", "rtm",
    "agent_workbook", "rtm_excel", "extent_report", "report_pack", "pytest_html",
    "junit_xml", "execution_log", "requirements_markdown", "scenarios_markdown",
    "test_cases_markdown", "source_snapshot", "automation_script", "automation_intake",
    "agent4_decision", "agent4_exclusions", "agent4_executable_zip", "agent4_handoff",
    "agent4_plan", "agent4_plan_zip", "agent5_artifact_mcp_reference",
    "agent5_execution_report", "agent6_execution_report", "agent6_rtm", "automation_log",
    "change_impact", "console_output", "evidence_manifest", "execution_summary",
})
PUBLIC_READ = frozenset({"run_detail", "run_status", "download_artifact", "view_artifact",
                         "automation_script_view", *PUBLIC_SECTIONS})
STATIC_FILES = frozenset({"style.css", "navigation.js", "form_progress.js"})


def enabled(name: str) -> bool:
    return os.getenv(name, "false").strip().lower() in {"1", "true", "yes", "on", "enabled"}


def fixed_replay_arguments(root):
    return dict(
        story_id="DEMO-1", run_id=PUBLIC_RUN_ID, output_root=root,
        story_summary="Synthetic flight search validation demonstration",
        story_description="Built-in synthetic offline fixture; no real customer or Jira data.",
        acceptance_criteria=["Results show the selected origin and destination airports."],
        business_rules=["Source and destination cannot be the same"], dependencies=[],
        test_data={"DEMO-1-AC-001": {"source": "BOM", "destination": "DEL", "steps": [
            {"action": "Search the supplied synthetic route", "expected_observation": "The replay results show BOM and DEL"},
        ]}}, use_openai=False,
        source_issue=None, upstream_fixture_run_id=None, migration_from=None,
    )


def run_isolated_replay(**kwargs):
    root = Path(kwargs["output_root"]).resolve()
    project = Path(__file__).resolve().parents[1]
    # Do not inherit Jira/OpenAI/MySQL credentials, Python injection flags, proxy
    # settings or pytest plugins. The worker also disables .env loading.
    environment = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR", "PATH", "COMSPEC", "PATHEXT", "LANG") if key in os.environ}
    environment.update(PYTHON_DOTENV_DISABLED="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                       PYTEST_PLUGINS="pytest_html.plugin,pytest_metadata.plugin",
                       PYTHONDONTWRITEBYTECODE="1", TMP=str(root), TEMP=str(root), TMPDIR=str(root))
    subprocess.run([sys.executable, "-m", "ui.hosted_replay", str(root)], cwd=project,
                   env=environment, check=True, timeout=240, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    return json.loads((root / "runs" / PUBLIC_RUN_ID / "run.json").read_text(encoding="utf-8"))


class HostedAccess:
    def __init__(self, app, runs_root, runner=None):
        self.app = app
        self.runs_root = runs_root
        self.runner = runner or run_isolated_replay
        self.lock = Lock()
        self.login_lock = Lock()
        self.login_attempts = 0
        self.login_window = 0.0
        app.config["AEROTEST_HOSTED_MODE"] = enabled("AEROTEST_HOSTED_MODE")
        app.config["AEROTEST_HOSTED_INTEGRATIONS_ENABLED"] = enabled("AEROTEST_HOSTED_INTEGRATIONS_ENABLED")
        app.config["AEROTEST_OWNER_PASSWORD_HASH"] = os.getenv("AEROTEST_OWNER_PASSWORD_HASH", "")
        secret = os.getenv("AEROTEST_SESSION_SECRET", "")
        app.config["AEROTEST_OWNER_AUTH_READY"] = bool(secret and len(secret) >= 32 and app.config["AEROTEST_OWNER_PASSWORD_HASH"])
        if self.hosted:
            app.config.update(SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True,
                              SESSION_COOKIE_SAMESITE="Strict", PERMANENT_SESSION_LIFETIME=timedelta(hours=1),
                              MAX_CONTENT_LENGTH=64 * 1024)
        app.before_request(self.boundary)
        app.after_request(self.no_cache)
        app.context_processor(self.context)
        app.add_url_rule("/owner/login", "owner_login", self.login, methods=["GET", "POST"])
        app.add_url_rule("/owner/logout", "owner_logout", self.logout, methods=["POST"])
        app.add_url_rule("/demo", "public_demo", self.demo, methods=["GET", "POST"])

    @property
    def hosted(self):
        return self.app.config["AEROTEST_HOSTED_MODE"]

    @property
    def owner(self):
        password_hash = self.app.config["AEROTEST_OWNER_PASSWORD_HASH"]
        fingerprint = hashlib.sha256(password_hash.encode()).hexdigest()
        return (self.app.config["AEROTEST_OWNER_AUTH_READY"]
                and session.get("owner_identity") == fingerprint
                and time.time() < session.get("owner_expires", 0))

    @property
    def public_root(self):
        # No prior owner histories, Jira baselines, caches or publication directories
        # are visible to the deterministic runner.
        return self.runs_root().parent / ".hosted_public"

    def public_run(self):
        path = self.public_root / "runs" / PUBLIC_RUN_ID / "run.json"
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if (not isinstance(run, dict) or run.get("public_demo") is not True
                or run.get("public_demo_fixture") != PUBLIC_FIXTURE
                or run.get("run_id") != PUBLIC_RUN_ID or run.get("story_id") != "DEMO-1"
                or run.get("source_issue") or (run.get("execution") or {}).get("live_execution")):
            return None
        return run

    def visible_runs(self, runs):
        if not self.hosted or self.owner:
            return runs
        public = self.public_run()
        return [public] if public else []

    def context(self):
        return {"hosted_mode": self.hosted, "hosted_owner": self.owner if self.hosted else False,
                "hosted_owner_configured": self.app.config["AEROTEST_OWNER_AUTH_READY"],
                "hosted_integrations": self.app.config["AEROTEST_HOSTED_INTEGRATIONS_ENABLED"]}

    @staticmethod
    def csrf():
        expected = session.get("csrf_token")
        supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
        if (not isinstance(expected, str) or not isinstance(supplied, str)
                or not supplied.isascii() or not secrets.compare_digest(expected, supplied)):
            abort(400, description="Missing or invalid CSRF token.")

    def boundary(self):
        if not self.hosted:
            return None
        endpoint = request.endpoint
        if request.method not in {"GET", "HEAD", "POST"}:
            abort(403)
        if request.method == "POST":
            self.csrf()
        if endpoint in {"owner_login", "owner_logout", "public_demo"}:
            return None
        if endpoint == "static":
            if self.owner or (request.view_args or {}).get("filename") in STATIC_FILES:
                return None
            abort(404)
        run_id = (request.view_args or {}).get("run_id")
        if run_id == PUBLIC_RUN_ID and request.method == "POST":
            abort(403, description="Public synthetic evidence is immutable.")
        if run_id == PUBLIC_RUN_ID and endpoint in PUBLIC_READ:
            if request.method not in {"GET", "HEAD"}:
                abort(403)
            return self.public_read(endpoint)
        if self.owner:
            if (not self.app.config["AEROTEST_HOSTED_INTEGRATIONS_ENABLED"]
                    and (request.method == "POST" or endpoint not in READ_ONLY)):
                abort(403, description="Hosted integrations and privileged changes are disabled by deployment policy.")
            return None
        if request.method not in {"GET", "HEAD"}:
            abort(403, description="Owner login required.")
        if endpoint in {"index", "pipeline_runs", "reports"}:
            return self.public_listing()
        if endpoint == "health":
            return jsonify({"status": "ok", "mode": "public_synthetic_replay",
                            "owner_configured": self.app.config["AEROTEST_OWNER_AUTH_READY"],
                            "integrations_enabled": self.app.config["AEROTEST_HOSTED_INTEGRATIONS_ENABLED"]})
        # A closed allowlist protects future endpoints as well as today's routes.
        abort(404 if run_id or endpoint is None else 403)

    def no_cache(self, response):
        if self.hosted:
            response.headers["Cache-Control"] = "private, no-store"
            response.headers["Vary"] = "Cookie"
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    def login(self):
        if not self.hosted:
            abort(404)
        error = None
        if request.method == "POST":
            if set(request.form) - {"csrf_token", "password"} or request.is_json:
                abort(400)
            if not self.app.config["AEROTEST_OWNER_AUTH_READY"]:
                abort(503, description="Owner access is not configured.")
            with self.login_lock:
                if time.monotonic() - self.login_window >= 60:
                    self.login_window, self.login_attempts = time.monotonic(), 0
                if self.login_attempts >= 10:
                    abort(429)
                self.login_attempts += 1
            try:
                valid = check_password_hash(self.app.config["AEROTEST_OWNER_PASSWORD_HASH"], request.form.get("password", ""))
            except (ValueError, TypeError):
                valid = False
            if valid:
                session.clear()
                session.permanent = True
                session["owner_identity"] = hashlib.sha256(self.app.config["AEROTEST_OWNER_PASSWORD_HASH"].encode()).hexdigest()
                session["owner_expires"] = time.time() + 3600
                session["csrf_token"] = secrets.token_urlsafe(32)
                return redirect(url_for("index"))
            error = "Invalid owner credentials."
        return render_template("hosted_login.html", title="Owner login", error=error), 401 if error else 200

    def logout(self):
        if not self.hosted:
            abort(404)
        session.clear()
        return redirect(url_for("public_demo"))

    def public_listing(self):
        return self.render_public(self.public_run())

    def public_artifact_path(self, run, key):
        if key not in PUBLIC_ARTIFACTS:
            return None
        relative = (run.get("artifacts") or {}).get(key)
        if not isinstance(relative, str) or not relative:
            return None
        root = self.public_root.resolve()
        path = (root / relative).resolve()
        if (not any(path.is_relative_to(root / kind / PUBLIC_RUN_ID) for kind in ("runs", "outputs"))
                or not path.is_file()):
            return None
        return path

    def render_public(self, run, endpoint=None):
        artifacts = []
        if run:
            for key in sorted(PUBLIC_ARTIFACTS):
                path = self.public_artifact_path(run, key)
                if path is not None:
                    artifacts.append({"key": key, "label": key.replace("_", " "), "size": path.stat().st_size})
        context = {"public_run": run, "public_sections": PUBLIC_SECTIONS,
                   "public_artifacts": artifacts}
        if endpoint not in PUBLIC_SECTIONS:
            return render_template("hosted_demo.html", title="Public synthetic replay", **context)
        title, field = PUBLIC_SECTIONS[endpoint]
        if endpoint in {"run_reports_view", "rtm_view", "evidence_view"}:
            path = self.public_artifact_path(run, field)
            try:
                data = json.loads(path.read_text(encoding="utf-8")) if path else None
            except (OSError, ValueError):
                data = None
        else:
            data = run.get(field)
        records = data if isinstance(data, list) else []
        if isinstance(data, dict):
            records = data.get("rows", []) if endpoint == "rtm_view" else data.get("results", [])
        return render_template("hosted_run.html", title=title, section_data=data,
                               records=records, **context)

    def demo(self):
        if not self.hosted:
            abort(404)
        if request.method == "GET":
            return self.public_listing()
        # Never forward request data to the runner, including query/JSON inputs.
        if request.args or request.is_json or request.files or set(request.form) != {"csrf_token"} or len(request.form.getlist("csrf_token")) != 1:
            abort(400, description="The public demo accepts only its fixed built-in fixture.")
        if self.owner:
            abort(403, description="Owner runs are private. Sign out to use the public fixture.")
        with self.lock:
            if self.public_run():
                return redirect(url_for("run_detail", run_id=PUBLIC_RUN_ID))
            root = self.public_root
            root.mkdir(parents=True, exist_ok=True)
            # Exclusive durable claim bounds generation to ONE attempt per data volume,
            # including failures/restarts and multiple WSGI workers. Never auto-retry.
            try:
                (root / "generation-claimed").mkdir()
            except FileExistsError:
                abort(503, description="The single public generation is pending or unavailable. No additional job was started.")
            try:
                result = self.runner(**fixed_replay_arguments(root))
                if result.get("source_issue") or (result.get("execution") or {}).get("live_execution"):
                    raise ValueError("Invalid public execution")
                result.update(public_demo=True, public_demo_fixture=PUBLIC_FIXTURE)
                path = root / "runs" / PUBLIC_RUN_ID / "run.json"
                pending = path.with_suffix(".public-pending")
                pending.write_text(json.dumps(result, indent=2), encoding="utf-8")
                pending.replace(path)
            except Exception:
                # Do not expose integration exceptions, configuration or credentials.
                abort(503, description="Public replay is unavailable; its generation limit remains in place.")
        return redirect(url_for("run_detail", run_id=PUBLIC_RUN_ID))

    def public_read(self, endpoint):
        run = self.public_run()
        if not run:
            abort(404)
        if endpoint == "run_status":
            return jsonify({key: run.get(key) for key in ("run_id", "story_id", "status", "mode", "public_demo")})
        if endpoint == "run_detail" or endpoint in PUBLIC_SECTIONS:
            return self.render_public(run, endpoint)
        key = "automation_script" if endpoint == "automation_script_view" else (request.view_args or {}).get("artifact_key")
        if endpoint == "view_artifact" and key not in {"extent_report", "pytest_html"}:
            abort(404)
        path = self.public_artifact_path(run, key)
        if path is None:
            abort(404)
        response = send_file(path, as_attachment=endpoint != "view_artifact", max_age=0)
        response.headers["X-Evidence-Classification"] = "REPLAY"
        response.headers["X-Evidence-SHA256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        return response
