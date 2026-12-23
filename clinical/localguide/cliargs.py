"""One way for every entry point to answer being run wrongly.

These scripts are the end of long pipelines, and the people who run them are usually coming back to a
command they ran weeks ago. Answering a missing argument with an IndexError traceback tells them nothing
about what the script wanted. Answering with the command line it expects does.
"""

from __future__ import annotations

import sys
from pathlib import Path


def paths(usage: str, least: int, most: int | None = None, argv: list[str] | None = None) -> list[Path]:
    """The path arguments this script was given, or a usage message and a non-zero exit.

    `usage` is the whole command line as it should be typed. The convention here is the shell's: asking for
    help succeeds, being run wrongly fails with status 2, and the usage goes to standard error so that a
    pipeline does not swallow it.
    """
    args = (argv if argv is not None else sys.argv)[1:]
    if args and args[0] in ("-h", "--help", "help"):
        print(usage)
        raise SystemExit(0)
    if len(args) < least or (most is not None and len(args) > most):
        want = f"{least}" if most == least else (f"{least} or more" if most is None else f"{least} to {most}")
        noun = "argument" if want == "1" else "arguments"
        print(f"{usage}\n\nexpected {want} {noun}, got {len(args)}", file=sys.stderr)
        raise SystemExit(2)
    return [Path(a) for a in args]
