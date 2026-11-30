"""Offline verification tests. No test connects to a database or creates a table."""
import base64
import hashlib
import shutil
import subprocess
import uuid
from pathlib import Path
from unittest.mock import Mock

import pytest

from agent_platform.services import mysql_evidence_verification as evidence


@pytest.fixture
def case(monkeypatch):
    # Keep all test files in this project, never in the system temporary folder.
    root = Path(__file__).resolve().parent / (".mysql_evidence_test_" + uuid.uuid4().hex)
    image = root / "runs" / "RUN-KEY6-TEST" / "browser" / "results.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"offline screenshot fixture")
    request = {
        "run_id": "RUN-KEY6-TEST", "dataset": "KEY6-positive", "browser": "edge",
        "status": "PASS", "screenshot_path": str(image), "authorized": True,
        "reviewer": "test-reviewer",
    }
    monkeypatch.setattr(evidence.shutil, "which", lambda _: "java")
    monkeypatch.setattr(evidence, "_driver", lambda: root / "fake-driver.jar")
    runner = Mock(side_effect=AssertionError("Unexpected JDBC process invocation"))
    monkeypatch.setattr(evidence.subprocess, "run", runner)
    try:
        yield root, request, runner, image
    finally:
        shutil.rmtree(root)


def _successful_reply(*args, **kwargs):
    lines = kwargs["input"].splitlines()[1:]
    return subprocess.CompletedProcess(args[0], 0, "\n".join([
        "PASS\tINSERTED", *lines, evidence._encode("2026-11-27 13:00:00.000000"),
    ]) + "\n", "")


@pytest.mark.parametrize("authorized", [False, None, "true", 1])
def test_requires_literal_authorization(case, authorized):
    root, request, runner, _ = case
    request["authorized"] = authorized
    assert evidence.verify_mysql_evidence(root, **request)["status"] == "BLOCKED"
    runner.assert_not_called()


@pytest.mark.parametrize("run_id", ["../escape", "a/b", "a\\b", "", "a" * 101, None, "a\n"])
def test_rejects_unsafe_run_ids(case, run_id):
    root, request, runner, _ = case
    request["run_id"] = run_id
    assert evidence.verify_mysql_evidence(root, **request)["status"] == "BLOCKED"
    runner.assert_not_called()


@pytest.mark.parametrize("field,value", [
    ("dataset", ""), ("dataset", "x" * 256), ("dataset", "a\x00b"),
    ("browser", "x" * 31), ("reviewer", " "), ("reviewer", None),
    ("status", "unknown"), ("status", None),
])
def test_rejects_invalid_fields(case, field, value):
    root, request, runner, _ = case
    request[field] = value
    assert evidence.verify_mysql_evidence(root, **request)["status"] == "BLOCKED"
    runner.assert_not_called()


@pytest.mark.parametrize("kind", ["missing", "outside", "other_run", "directory", "empty"])
def test_requires_actual_screenshot_inside_its_run(case, kind):
    root, request, runner, image = case
    if kind == "missing":
        image.unlink()
    elif kind == "outside":
        image = root / "outside.png"
        image.write_bytes(b"outside")
    elif kind == "other_run":
        image = root / "runs" / "OTHER" / "result.png"
        image.parent.mkdir(parents=True)
        image.write_bytes(b"other run")
    elif kind == "directory":
        image = image.parent
    elif kind == "empty":
        image.write_bytes(b"")
    request["screenshot_path"] = str(image)
    assert evidence.verify_mysql_evidence(root, **request)["status"] == "BLOCKED"
    runner.assert_not_called()


def test_rejects_screenshot_symlink_escape(case):
    root, request, runner, image = case
    outside = root / "outside.png"
    outside.write_bytes(b"outside")
    image.unlink()
    try:
        image.symlink_to(outside)
    except OSError:
        pytest.skip("Symlink creation is not permitted on this machine")
    assert evidence.verify_mysql_evidence(root, **request)["status"] == "BLOCKED"
    runner.assert_not_called()


def test_pass_requires_exact_independent_readback(case):
    root, request, runner, image = case
    runner.side_effect = _successful_reply
    request["screenshot_path"] = str(image.relative_to(root))
    result = evidence.verify_mysql_evidence(root, **request)
    assert result["status"] == "PASS"
    assert result["disposition"] == "INSERTED"
    assert result["record"]["dataset"] == request["dataset"]
    assert result["record"]["screenshot_sha256"] == hashlib.sha256(image.read_bytes()).hexdigest()
    assert result["record"]["execution_id"] == request["run_id"]
    command, = runner.call_args.args
    assert command[0] == "java"
    assert command[-1].endswith("MysqlEvidenceVerification.java")
    assert request["dataset"] not in command
    assert runner.call_args.kwargs["capture_output"] is True
    assert runner.call_args.kwargs["timeout"] == 45


@pytest.mark.parametrize("field", evidence._FIELDS)
def test_every_field_is_compared(case, field):
    root, request, runner, _ = case
    def reply(*args, **kwargs):
        response = _successful_reply(*args, **kwargs)
        lines = response.stdout.splitlines()
        lines[1 + evidence._FIELDS.index(field)] = evidence._encode("different")
        response.stdout = "\n".join(lines)
        return response
    runner.side_effect = reply
    assert evidence.verify_mysql_evidence(root, **request)["status"] == "FAILED"


def test_screenshot_mutation_during_verification_fails(case):
    root, request, runner, image = case
    def reply(*args, **kwargs):
        image.write_bytes(b"changed after insert")
        return _successful_reply(*args, **kwargs)
    runner.side_effect = reply
    assert evidence.verify_mysql_evidence(root, **request)["status"] == "FAILED"


def test_idempotent_retry_does_not_overwrite_differing_record(case):
    root, request, runner, _ = case
    stored = {}
    def reply(*args, **kwargs):
        values = kwargs["input"].splitlines()[1:]
        key = values[0]
        if key not in stored:
            stored[key] = values
            return _successful_reply(*args, **kwargs)
        if values != stored[key]:
            return subprocess.CompletedProcess(args[0], 0, "ERROR\tCONFLICT\n", "")
        response = _successful_reply(*args, **kwargs)
        response.stdout = response.stdout.replace("PASS\tINSERTED", "PASS\tEXISTING")
        return response
    runner.side_effect = reply
    first = evidence.verify_mysql_evidence(root, **request)
    second = evidence.verify_mysql_evidence(root, **request)
    assert first["status"] == second["status"] == "PASS"
    assert first["verification_id"] == second["verification_id"]
    assert second["disposition"] == "EXISTING"
    request["browser"] = "chrome"
    third = evidence.verify_mysql_evidence(root, **request)
    assert third["status"] == "FAILED"
    assert third["verification_id"] == first["verification_id"]
    assert len(stored) == 1
    assert base64.b64decode(next(iter(stored.values()))[4]).decode() == "edge"


def test_dataset_identity_is_distinct_and_sql_like_values_are_payload_only(case):
    root, request, runner, _ = case
    runner.side_effect = _successful_reply
    first = evidence.verify_mysql_evidence(root, **request)
    request["dataset"] = "dataset'); DROP TABLE unrelated; --"
    second = evidence.verify_mysql_evidence(root, **request)
    assert second["status"] == "PASS"
    assert first["verification_id"] != second["verification_id"]
    assert request["dataset"] not in " ".join(runner.call_args.args[0])
    assert request["dataset"] not in runner.call_args.kwargs["input"]


@pytest.mark.parametrize("code,expected", [
    ("CONFIGURATION", "BLOCKED"), ("NONLOCAL", "BLOCKED"),
    ("AUTHENTICATION", "BLOCKED"), ("SCHEMA", "BLOCKED"),
    ("DATABASE", "FAILED"), ("CONFLICT", "FAILED"), ("secret-value", "FAILED"),
])
def test_errors_are_sanitized(case, code, expected):
    root, request, runner, _ = case
    runner.side_effect = None
    runner.return_value = subprocess.CompletedProcess([], 0, f"ERROR\t{code}\n", "jdbc:mysql://secret-value")
    result = evidence.verify_mysql_evidence(root, **request)
    assert result["status"] == expected
    assert "secret-value" not in str(result)
    assert "jdbc:" not in str(result)


@pytest.mark.parametrize("error", [OSError("secret-value"), subprocess.TimeoutExpired("secret-value", 45)])
def test_process_errors_are_sanitized(case, error):
    root, request, runner, _ = case
    runner.side_effect = error
    result = evidence.verify_mysql_evidence(root, **request)
    assert result["status"] == "FAILED"
    assert "secret-value" not in str(result)


@pytest.mark.parametrize("output", ["", "secret-value", "PASS\tINSERTED\n!bad-base64", "PASS\tEXISTING\n"])
def test_bad_protocol_never_passes_or_leaks(case, output):
    root, request, runner, _ = case
    runner.side_effect = None
    runner.return_value = subprocess.CompletedProcess([], 0, output, "secret-value")
    result = evidence.verify_mysql_evidence(root, **request)
    assert result["status"] == "FAILED"
    assert "secret-value" not in str(result)


def test_missing_driver_blocks_without_download(case, monkeypatch):
    root, request, runner, _ = case
    monkeypatch.setattr(evidence, "_driver", lambda: None)
    assert evidence.verify_mysql_evidence(root, **request)["status"] == "BLOCKED"
    runner.assert_not_called()


def test_java_sql_is_fixed_parameterized_and_never_overwrites():
    source = Path(evidence.__file__).with_name("MysqlEvidenceVerification.java").read_text(encoding="utf-8")
    assert 'static final String TABLE = "aerotest_evidence_verification";' in source
    assert '"CREATE TABLE IF NOT EXISTS " + TABLE' in source
    assert '"INSERT INTO " + TABLE' in source
    assert 'VALUES (?,?,?,?,?,?,?,?,?)' in source
    assert 'WHERE verification_id = ?' in source
    assert 'statement.setString(i + 1, expected[i])' in source
    assert 'statement.setString(1, expected[0])' in source
    for unsafe in ("ON DUPLICATE KEY", "REPLACE INTO", "INSERT IGNORE", "UPDATE ", "DELETE ", "DROP ", "ALTER ", "CREATE DATABASE"):
        assert unsafe not in source
    assert source.count("DriverManager.getConnection(url, props)") == 3
    assert 'if (error.getErrorCode() != 1062) throw error' in source
    assert 'Arrays.equals(expected, actual)' in source
    assert 'connection.setReadOnly(true)' in source
    assert 'props.setProperty("createDatabaseIfNotExist", "false")' in source
    assert 'props.setProperty("allowMultiQueries", "false")' in source
    assert 'props.setProperty("allowLoadLocalInfile", "false")' in source
    assert 'host.contains(":") ? "[::1]" : "127.0.0.1"' in source
    assert '"flight_search_data"' not in source
    assert '"test_execution"' not in source


def test_java_helper_with_in_memory_mock_driver_only():
    """Execute real helper control flow with no MySQL driver or network access."""
    java, javac = shutil.which("java"), shutil.which("javac")
    if not java or not javac:
        pytest.skip("Installed JDK required for offline Java mock-driver test")
    root = Path(__file__).resolve().parent / (".mysql_evidence_test_" + uuid.uuid4().hex)
    root.mkdir()
    helper = Path(evidence.__file__).with_name("MysqlEvidenceVerification.java")
    harness = root / "EvidenceHarness.java"
    config = root / "java-automation" / "src" / "test" / "resources" / "config.properties"
    config.parent.mkdir(parents=True)
    config.write_text("database.url=jdbc:mysql://127.0.0.1:3306/offline\ndatabase.user=offline\ndatabase.password=offline\n", encoding="utf-8")
    harness.write_text(r'''
import java.lang.reflect.*;
import java.nio.file.*;
import java.sql.*;
import java.util.*;

class EvidenceHarness {
    static String[] stored;
    static int connections, closed, readonly, reads, inserts;
    interface Invoke { Object apply(Method method, Object[] args) throws Throwable; }
    static <T> T proxy(Class<T> type, Invoke call) {
        return type.cast(Proxy.newProxyInstance(type.getClassLoader(), new Class<?>[]{type},
            (p, m, a) -> call.apply(m, a)));
    }
    static Object unused(Method m) {
        if (m.getReturnType() == boolean.class) return false;
        if (m.getReturnType() == int.class) return 0;
        return null;
    }
    static PreparedStatement statement(String sql) {
        if (!sql.equals(MysqlEvidenceVerification.INSERT) && !sql.equals(MysqlEvidenceVerification.SELECT)) throw new AssertionError();
        String[] params = new String[9];
        return proxy(PreparedStatement.class, (m, a) -> {
            if (m.getName().equals("setString")) { params[(int)a[0] - 1] = (String)a[1]; return null; }
            if (m.getName().equals("executeUpdate")) {
                if (!sql.equals(MysqlEvidenceVerification.INSERT)) throw new AssertionError();
                if (stored != null) throw new SQLException("synthetic duplicate", "23000", 1062);
                stored = params.clone(); inserts++; return 1;
            }
            if (m.getName().equals("executeQuery")) {
                if (!sql.equals(MysqlEvidenceVerification.SELECT) || !Objects.equals(params[0], stored[0])) throw new AssertionError();
                reads++;
                int[] row = {0};
                return proxy(ResultSet.class, (rm, ra) -> {
                    if (rm.getName().equals("next")) return row[0]++ == 0;
                    if (rm.getName().equals("getString")) {
                        int index = (int)ra[0];
                        return index == 10 ? "2026-11-27 13:00:00.000000" : stored[index - 1];
                    }
                    return unused(rm);
                });
            }
            return unused(m);
        });
    }
    public static void main(String[] args) throws Exception {
        Driver driver = proxy(Driver.class, (m, a) -> {
            if (m.getName().equals("connect")) {
                if (!a[0].equals("jdbc:mysql://127.0.0.1:3306/offline")) throw new AssertionError();
                Properties p = (Properties)a[1];
                if (!"false".equals(p.getProperty("createDatabaseIfNotExist"))) throw new AssertionError();
                connections++;
                return proxy(Connection.class, (cm, ca) -> {
                    if (cm.getName().equals("close")) { closed++; return null; }
                    if (cm.getName().equals("setReadOnly")) { if (!Boolean.TRUE.equals(ca[0])) throw new AssertionError(); readonly++; return null; }
                    if (cm.getName().equals("prepareStatement")) return statement((String)ca[0]);
                    if (cm.getName().equals("createStatement")) return proxy(Statement.class, (sm, sa) -> {
                        if (sm.getName().equals("execute") && !sa[0].equals(MysqlEvidenceVerification.CREATE)) throw new AssertionError();
                        return unused(sm);
                    });
                    return unused(cm);
                });
            }
            return unused(m);
        });
        DriverManager.registerDriver(driver);
        Path root = Path.of(args[0]);
        String[] expected = {"fixed-id", "RUN-1", "RUN-1", "dataset", "edge", "PASS", "runs/RUN-1/image.png", "hash", "reviewer"};
        MysqlEvidenceVerification.verify(root, expected);
        MysqlEvidenceVerification.verify(root, expected);
        expected[4] = "chrome";
        MysqlEvidenceVerification.verify(root, expected);
        if (!stored[4].equals("edge") || inserts != 1 || reads != 3 || connections != 9 || closed != 9 || readonly != 3) throw new AssertionError();
        Path config = root.resolve(Path.of("java-automation", "src", "test", "resources", "config.properties"));
        Files.writeString(config, "database.url=jdbc:mysql://remote.invalid:3306/offline\ndatabase.user=offline\n");
        MysqlEvidenceVerification.verify(root, expected);
        if (connections != 9) throw new AssertionError();
        DriverManager.deregisterDriver(driver);
        System.out.println("MOCK_DRIVER_OK");
    }
}
''', encoding="utf-8")
    try:
        compiled = subprocess.run([javac, "-d", str(root), str(helper), str(harness)], capture_output=True, text=True, timeout=45)
        assert compiled.returncode == 0, compiled.stderr
        result = subprocess.run([java, "-cp", str(root), "EvidenceHarness", str(root)], capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stderr
        assert result.stdout.count("PASS\tINSERTED") == 1
        assert result.stdout.count("PASS\tEXISTING") == 1
        assert result.stdout.count("ERROR\tCONFLICT") == 1
        assert result.stdout.count("ERROR\tNONLOCAL") == 1
        assert "MOCK_DRIVER_OK" in result.stdout
    finally:
        shutil.rmtree(root)
