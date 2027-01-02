# CLI parsing.

from .errors import UsageError
from .gitio import staged_paths

# ---------------------------------------------------------------------------
# CLI


def parse_cli(argv):
    """Return (mode, paths).

    mode is one of "full", "staged", or "file-paths".
    """
    mode = "full"
    paths = []
    precommit = None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--staged":
            mode = "staged"
        elif arg == "--pre-commit":
            precommit = list(argv[i + 1 :])
            i = len(argv)
            continue
        elif arg == "--":
            paths.extend(argv[i + 1 :])
            break
        elif arg.startswith("-") and arg != "-":
            raise UsageError(f"unknown option: {arg}")
        else:
            paths.append(arg)
        i += 1
    if precommit is not None:
        staged = set(staged_paths())
        mode = "staged" if (precommit and all(p in staged for p in precommit)) else "full"
    elif mode == "full" and paths:
        mode = "file-paths"
    return mode, paths
