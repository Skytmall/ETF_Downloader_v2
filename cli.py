import argparse
import json
from dataclasses import asdict

from core.config import TaskConfig
from core.calendar import sessions, lookback
from core.paths import initialize
from core.version import VERSION

def main():
    initialize()

    parser = argparse.ArgumentParser(
        description="ETF Downloader"
    )

    parser.add_argument(
        "--version",
        action="version",
        version=VERSION
    )

    sub = parser.add_subparsers(
        dest="command", required=True
    )

    create = sub.add_parser("create-config")
    create.add_argument("path")
    create.add_argument("--codes", nargs="+", required=True)
    create.add_argument("--start", required=True)
    create.add_argument("--end", required=True)
    create.add_argument(
        "--mode",
        choices=["missing", "rebuild", "test", "compare"],
        default="test"
    )
    create.add_argument("--cooldown", type=float, default=3)
    create.add_argument("--auto-start", action="store_true")

    show = sub.add_parser("show-config")
    show.add_argument("path")

    cal = sub.add_parser("calendar")
    cal.add_argument("--start", required=True)
    cal.add_argument("--end", required=True)

    back = sub.add_parser("lookback")
    back.add_argument("--end", required=True)
    back.add_argument("--count", type=int, required=True)

    args = parser.parse_args()

    if args.command == "create-config":
        config = TaskConfig(
            etf_codes=args.codes,
            start_date=args.start,
            end_date=args.end,
            download_mode=args.mode,
            cooldown=args.cooldown,
            auto_start=args.auto_start
        )
        config.save(args.path)
        print("Config saved:", args.path)

    elif args.command == "show-config":
        config = TaskConfig.load(args.path)
        print(json.dumps(
            asdict(config),
            ensure_ascii=False,
            indent=4
        ))

    elif args.command == "calendar":
        days = sessions(args.start, args.end)
        for day in days:
            print(day)
        print("Trading days:", len(days))

    elif args.command == "lookback":
        days = lookback(args.end, args.count)
        print("Start:", days[0])
        print("End:", days[-1])
        print("Trading days:", len(days))

if __name__ == "__main__":
    main()
