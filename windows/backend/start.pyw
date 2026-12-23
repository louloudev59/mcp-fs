"""Point d'entrée unique : start.pyw [window | background | manager | status | stop | forget-secrets]."""

import sys


def main() -> int:
    action = sys.argv[1] if len(sys.argv) > 1 else "window"
    if action == "window":
        from localmcp.window import main as run

        return run()
    if action == "background":
        from localmcp.background import main as run

        return run()
    if action == "manager":
        from localmcp.manager import main as run

        return run()
    if action in ("status", "stop"):
        from localmcp.paths import Paths
        from localmcp.session import read_session, stop_manager

        paths = Paths.from_env()
        return 0 if (stop_manager(paths) if action == "stop" else read_session(paths)) else 1
    if action == "forget-secrets":
        from localmcp.secret_store import forget_all

        forget_all()
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
