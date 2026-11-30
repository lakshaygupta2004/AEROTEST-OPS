"""Single-instance ephemeral hosted runtime; never imported by the local app."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import time


def gunicorn_command(port: str) -> list[str]:
    if not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise ValueError("PORT must be a valid TCP port")
    return [sys.executable, "-m", "gunicorn", "ui.app:app", "--bind", f"0.0.0.0:{port}",
            "--workers", "1", "--threads", "2", "--worker-class", "gthread", "--timeout", "420",
            "--graceful-timeout", "30", "--access-logfile", "-", "--error-logfile", "-"]


def stop(process: subprocess.Popen | None) -> None:
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def start_local_database(root: Path) -> subprocess.Popen:
    directory = Path("/tmp/aerotest-mysql")
    directory.mkdir(mode=0o700, exist_ok=True)
    data = directory / "data"
    credentials_path = directory / "credentials.json"
    if credentials_path.exists():
        credentials = json.loads(credentials_path.read_text(encoding="utf-8"))
    else:
        credentials = {"owner": secrets.token_hex(24), "application": secrets.token_hex(24)}
        credentials_path.write_text(json.dumps(credentials), encoding="utf-8")
        credentials_path.chmod(0o600)
    if not all(isinstance(value, str) and len(value) == 48 and all(c in "0123456789abcdef" for c in value)
               for value in (credentials.get("owner"), credentials.get("application"))):
        raise ValueError("Invalid local database bootstrap configuration")
    fresh = not (data / "mysql").exists()
    if fresh:
        subprocess.run(["mariadb-install-db", f"--datadir={data}",
                        "--auth-root-authentication-method=normal", "--skip-test-db"],
                       check=True, capture_output=True, text=True, timeout=90)
    socket = directory / "server.sock"
    with (directory / "server.log").open("ab") as log:
        process = subprocess.Popen([
            "mariadbd", f"--datadir={data}", f"--socket={socket}",
            f"--pid-file={directory / 'server.pid'}", "--bind-address=127.0.0.1", "--port=3306",
            "--skip-name-resolve", "--performance-schema=OFF", "--innodb-buffer-pool-size=32M",
            "--innodb-log-buffer-size=4M", "--key-buffer-size=8M", "--aria-pagecache-buffer-size=8M",
            "--max-connections=8", "--table-open-cache=128", "--tmp-table-size=8M",
            "--max-heap-table-size=8M",
        ], stdout=log, stderr=subprocess.STDOUT)
    client = ["mariadb", "--protocol=socket", f"--socket={socket}", "--user=root", "--batch"]
    environment = {**os.environ}
    environment.pop("MYSQL_PWD", None)
    if not fresh:
        environment["MYSQL_PWD"] = credentials["owner"]
    try:
        ready = False
        for _ in range(45):
            if process.poll() is not None:
                break
            probe = subprocess.run(client, input="SELECT 1;", env=environment,
                                   capture_output=True, text=True, timeout=5)
            if probe.returncode == 0:
                ready = True
                break
            time.sleep(1)
        if not ready:
            raise RuntimeError("Local database startup did not become ready")
        sql = (
            "CREATE DATABASE IF NOT EXISTS irctc_flight;"
            "CREATE USER IF NOT EXISTS 'aerotest'@'127.0.0.1' IDENTIFIED BY '" + credentials["application"] + "';"
            "GRANT CREATE, SELECT, INSERT ON irctc_flight.* TO 'aerotest'@'127.0.0.1';"
            "ALTER USER 'root'@'localhost' IDENTIFIED BY '" + credentials["owner"] + "';"
            "FLUSH PRIVILEGES;"
        )
        subprocess.run(client, input=sql, env=environment, capture_output=True,
                       text=True, check=True, timeout=15)
        os.environ["MYSQL_PASSWORD"] = credentials["application"]
        sample = root / "java-automation/src/test/resources/config.properties.example"
        config = sample.read_text(encoding="utf-8").replace("localhost", "127.0.0.1")
        target = sample.with_name("config.properties")
        target.write_text(config, encoding="utf-8")
        target.chmod(0o600)
        return process
    except Exception:
        stop(process)
        raise


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    os.chdir(root)
    for relative in ("runs", "outputs", "evidence", "logs", "agent_platform/data"):
        (root / relative).mkdir(parents=True, exist_ok=True)
    database = None
    application = None
    os.environ["AEROTEST_LOCAL_DB_READY"] = "false"
    if os.environ.get("AEROTEST_LOCAL_DB_ENABLED", "false").lower() == "true":
        try:
            database = start_local_database(root)
            os.environ["AEROTEST_LOCAL_DB_READY"] = "true"
            print("Ephemeral local MariaDB evidence store initialized; no evidence records inserted.", flush=True)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            print("Local evidence database unavailable; replay remains available. Persistence is not claimed.", flush=True)
    def shutdown(_signal, _frame):
        stop(application)
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    try:
        print("Starting single-worker hosted application. Free-host data is ephemeral.", flush=True)
        application = subprocess.Popen(gunicorn_command(os.environ.get("PORT", "10000")))
        return application.wait()
    finally:
        stop(application)
        stop(database)


if __name__ == "__main__":
    raise SystemExit(main())
