"""One bounded, credential-free offline worker for the public built-in fixture."""
from __future__ import annotations

import os
import socket
import sys
from pathlib import Path


def main():
    root = Path(sys.argv[1]).resolve()
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    for name in ("JIRA", "OPENAI", "IRCTC", "SEARCH", "LOGIN_POPUP", "BOOKING", "PAYMENT", "CANCELLATION", "REFUND"):
        os.environ[f"AEROTEST_LIVE_{name}_ENABLED"] = "false"
    os.environ["AEROTEST_JIRA_STATUS_SYNCHRONIZATION_ENABLED"] = "false"

    def offline_only(*_args, **_kwargs):
        raise RuntimeError("Network access is disabled in the public replay worker.")

    socket.create_connection = offline_only
    socket.socket.connect = offline_only
    socket.socket.connect_ex = offline_only
    socket.socket.sendto = offline_only
    # Older python-dotenv versions need this explicit override as well.
    import dotenv
    dotenv.load_dotenv = lambda *_args, **_kwargs: False
    from agent_platform.mcp_servers import artifact_mcp_server
    artifact_mcp_server.DB_PATH = root / "public-artifacts.sqlite3"
    artifact_mcp_server.RUNS_ROOT = root / "runs"
    from run_local_demo import run_replay
    from ui.hosted_access import fixed_replay_arguments
    run_replay(**fixed_replay_arguments(root))


if __name__ == "__main__":
    main()
