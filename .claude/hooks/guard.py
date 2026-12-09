"""Block direct editor writes to operator-owned inputs in a research checkout."""
import json
import os
import sys
from pathlib import Path


def allowed(root, filename):
    root = root.resolve()
    path = (root / filename).resolve()
    if not path.is_relative_to(root):
        return False
    parts = path.relative_to(root).parts
    if not parts or parts[0] in {".git", ".claude", "risk", "data", "registry"}:
        return False
    if parts[:2] == ("research", "plans") or parts == ("CLAUDE.md",):
        return False
    return not any(p == ".env" or p.startswith(".env.") or p.endswith((".pem", ".key")) for p in parts)


if __name__ == "__main__":
    try:
        args = json.load(sys.stdin)["tool_input"]
        path = args.get("file_path") or args.get("notebook_path")
        if path and allowed(Path(os.environ["CLAUDE_PROJECT_DIR"]), path):
            sys.exit(0)
    except (KeyError, OSError, TypeError, ValueError, RuntimeError):
        pass
    print("Write requires operator review", file=sys.stderr)
    sys.exit(2)
