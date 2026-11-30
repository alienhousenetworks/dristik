"""Check that the specialist pool loads and every dependency points at a registered agent."""
import os
import sys

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.agents.runtime.registry import SPECIALIST_AGENTS_V3, specialist_count


def main() -> int:
    if specialist_count() != len(SPECIALIST_AGENTS_V3) or specialist_count() < 1:
        print("specialist registry is empty")
        return 1
    dangling = sorted(
        f"{aid} -> {dep}"
        for aid, defn in SPECIALIST_AGENTS_V3.items()
        for dep in (defn.dependencies or [])
        if dep not in SPECIALIST_AGENTS_V3
    )
    if dangling:
        print("specialists depend on unregistered agents:", ", ".join(dangling))
        return 1
    print(f"specialists={specialist_count()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
