"""The command line: python -m ledger <command>."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import sys

from .config import load_settings
from .dates import month_of, parse_date, parse_month
from .importer import CsvError, read_csv
from .models import clean_tags
from .money import AmountError, format_amount, parse_amount
from .reports import format_summary, monthly_summary
from .store import Store


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ledger", description="Track everyday expenses.")
    sub = p.add_subparsers(dest="command", required=True)
    a = sub.add_parser("add", help="add an expense")
    a.add_argument("date", help="YYYY-MM-DD")
    a.add_argument("amount", help="e.g. 12.50")
    a.add_argument("category")
    a.add_argument("note", nargs="?", default="")
    a.add_argument("--tag", action="append", default=[], dest="tags", help="a tag; repeat for more")
    ed = sub.add_parser("edit", help="change an expense")
    ed.add_argument("id", type=int)
    ed.add_argument("--date", help="YYYY-MM-DD")
    ed.add_argument("--amount", help="e.g. 12.50")
    ed.add_argument("--category")
    ed.add_argument("--note")
    ed.add_argument("--add-tag", action="append", default=[], dest="add_tags", help="repeat for more")
    ed.add_argument("--remove-tag", action="append", default=[], dest="remove_tags", help="repeat for more")
    ls = sub.add_parser("list", help="list expenses")
    ls.add_argument("--month", help="YYYY-MM")
    ls.add_argument("--tag", help="only expenses with this tag")
    r = sub.add_parser("report", help="totals for a month")
    r.add_argument("month", help="YYYY-MM")
    i = sub.add_parser("import", help="import a CSV file")
    i.add_argument("file")
    e = sub.add_parser("export", help="write expenses as CSV to stdout")
    e.add_argument("--month", help="YYYY-MM")
    s = sub.add_parser("serve", help="serve the web API on 127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = load_settings()
    store = Store(settings.data_file)
    sym = settings.currency
    try:
        if args.command == "add":
            e = store.add(parse_date(args.date), parse_amount(args.amount), args.category, args.note, args.tags)
            print(f"Added #{e.id}: {e.date} {format_amount(e.amount, sym)} {e.category}")
        elif args.command == "edit":
            tags = None
            if args.add_tags or args.remove_tags:
                current = store.get(args.id)
                if current is None:
                    raise ValueError(f"no expense #{args.id}")
                gone = set(clean_tags(args.remove_tags))
                tags = [t for t in clean_tags(current.tags + args.add_tags) if t not in gone]
            day = parse_date(args.date) if args.date else None
            if day and day > dt.date.today():
                raise ValueError(f"dates can't be in the future: {day}")
            e = store.update(args.id, date=day,
                             amount=parse_amount(args.amount) if args.amount else None,
                             category=args.category, note=args.note, tags=tags)
            print(f"Updated #{e.id}: {e.date} {format_amount(e.amount, sym)} {e.category}")
        elif args.command == "list":
            expenses = store.in_month(args.month) if args.month else store.all()
            if args.tag:
                expenses = [e for e in expenses if args.tag.strip().lower() in e.tags]
            if not expenses:
                print("No expenses.")
            for e in expenses:
                note = f"  {e.note}" if e.note else ""
                tags = f" [{', '.join(e.tags)}]" if e.tags else ""
                print(f"#{e.id:<4} {e.date}  {format_amount(e.amount, sym):>10}  {e.category:<9}{note}{tags}")
        elif args.command == "report":
            parse_month(args.month)
            print(format_summary(monthly_summary(store.all(), args.month), sym))
        elif args.command == "import":
            with open(args.file, encoding="utf-8") as f:
                added = store.add_many(read_csv(f.read()))
            months = sorted({month_of(e.date) for e in added})
            print(f"Imported {len(added)} expense{'s' if len(added) != 1 else ''}"
                  + (f" ({', '.join(months)})" if months else ""))
        elif args.command == "export":
            expenses = store.in_month(args.month) if args.month else store.all()
            out = io.StringIO()
            writer = csv.writer(out, lineterminator="\n")
            writer.writerow(["id", "date", "amount", "category", "note", "tags"])
            for e in expenses:
                writer.writerow([e.id, e.date.isoformat(), "%d.%02d" % divmod(e.amount, 100), e.category, e.note,
                                 ";".join(e.tags)])
            sys.stdout.write(out.getvalue())
        elif args.command == "serve":
            from wsgiref.simple_server import make_server

            from .web import make_app
            with make_server("127.0.0.1", args.port, make_app(store, sym)) as server:
                print(f"Serving on http://127.0.0.1:{args.port}")
                server.serve_forever()
    except (ValueError, AmountError, CsvError, OSError) as e:
        print(f"ledger: {e}", file=sys.stderr)
        return 1
    return 0
