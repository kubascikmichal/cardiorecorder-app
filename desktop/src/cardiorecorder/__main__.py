"""Single entry point for all roles of the (frozen) executable.

cardiorecorder                    UI (default); starts the engine itself
cardiorecorder --role=engine      headless engine (started by the UI, not by users)
cardiorecorder --demo             UI with a simulated headset, to try the app without hardware
cardiorecorder --role=selfcheck   headless runtime check, JSON report
"""

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cardiorecorder")
    parser.add_argument("--role", choices=["ui", "engine", "selfcheck"], default="ui")
    parser.add_argument("--lang", help="UI language code (en, sk, de, es)")
    parser.add_argument("--demo", action="store_true", help="simulated headset")
    parser.add_argument("--engine-endpoint", help=argparse.SUPPRESS)
    parser.add_argument("--smoke-seconds", type=float, help=argparse.SUPPRESS)
    parser.add_argument("--out", type=Path, help="selfcheck: also write the JSON report here")
    args = parser.parse_args(argv)

    if args.role == "engine":
        from cardiorecorder.processes import engine_main

        if not args.engine_endpoint:
            parser.error("--engine-endpoint is required for --role=engine")
        return engine_main.run(args.engine_endpoint, args.demo)
    if args.role == "selfcheck":
        from cardiorecorder.processes import selfcheck

        return selfcheck.run(args.out)

    from cardiorecorder.processes import ui_main

    return ui_main.run(args.lang, args.demo, args.smoke_seconds)


if __name__ == "__main__":
    sys.exit(main())
