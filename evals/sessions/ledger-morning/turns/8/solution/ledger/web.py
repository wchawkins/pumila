"""A small JSON API over the ledger, as a WSGI app.

    GET  /                         a page listing this month's expenses
    GET  /api/expenses[?month=&tag=]  all expenses (or one month's, or one tag's), oldest first
    POST /api/expenses             add one: {"date", "amount" (cents), "category", "note", "tags"}
    GET  /api/expenses.csv         all expenses as CSV
    GET  /api/report?month=        monthly totals, amounts in cents
"""
from __future__ import annotations

import csv
import datetime as dt
import html
import io
import json
from urllib.parse import parse_qs

from .dates import month_of, parse_date, parse_month
from .money import format_amount
from .reports import monthly_summary
from .store import Store


class BadRequest(Exception):
    pass


def _send(start_response, status: str, body: bytes, content_type: str) -> list[bytes]:
    start_response(status, [("Content-Type", content_type), ("Content-Length", str(len(body)))])
    return [body]


def _json(start_response, status: str, data) -> list[bytes]:
    return _send(start_response, status, json.dumps(data).encode(), "application/json")


def _error(start_response, status: str, message: str) -> list[bytes]:
    return _json(start_response, status, {"error": message})


def _read_json(environ) -> dict:
    try:
        size = int(environ.get("CONTENT_LENGTH") or 0)
        data = json.loads(environ["wsgi.input"].read(size) or b"null")
    except (ValueError, json.JSONDecodeError):
        raise BadRequest("the body must be JSON") from None
    if not isinstance(data, dict):
        raise BadRequest("the body must be a JSON object")
    return data


def _page(store: Store, symbol: str) -> bytes:
    month = month_of(dt.date.today())
    rows = "".join(
        f"<tr><td>{e.date}</td><td>{html.escape(format_amount(e.amount, symbol))}</td>"
        f"<td>{html.escape(e.category)}</td><td>{html.escape(e.note)}"
        f"{html.escape(' [' + ', '.join(e.tags) + ']') if e.tags else ''}</td></tr>"
        for e in store.in_month(month))
    return (f"<!doctype html><title>ledger</title><h1>Expenses for {month}</h1>"
            f"<table>{rows or '<tr><td>None yet.</td></tr>'}</table>").encode()


def make_app(store: Store, symbol: str = "$"):
    def app(environ, start_response):
        method = environ.get("REQUEST_METHOD", "GET")
        path = environ.get("PATH_INFO", "/")
        query = parse_qs(environ.get("QUERY_STRING", ""))
        month = query.get("month", [""])[0]
        try:
            if path == "/" and method == "GET":
                return _send(start_response, "200 OK", _page(store, symbol), "text/html; charset=utf-8")
            if path == "/api/expenses":
                if method == "GET":
                    if month:
                        parse_month(month)
                    expenses = store.in_month(month) if month else store.all()
                    tag = query.get("tag", [""])[0].strip().lower()
                    if tag:
                        expenses = [e for e in expenses if tag in e.tags]
                    return _json(start_response, "200 OK", [e.to_dict() for e in expenses])
                if method == "POST":
                    body = _read_json(environ)
                    tags = body.get("tags", [])
                    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
                        raise BadRequest('"tags" must be a list of strings')
                    try:
                        amount = int(body.get("amount", 0))
                        e = store.add(parse_date(str(body.get("date", ""))), amount, str(body.get("category", "")),
                                      str(body.get("note", "")), tags)
                    except (TypeError, ValueError) as err:
                        raise BadRequest(str(err)) from None
                    return _json(start_response, "201 Created", e.to_dict())
                return _error(start_response, "405 Method Not Allowed", "use GET or POST")
            if path == "/api/expenses.csv" and method == "GET":
                out = io.StringIO()
                writer = csv.writer(out, lineterminator="\n")
                writer.writerow(["id", "date", "amount", "category", "note", "tags"])
                for e in store.all():
                    writer.writerow([e.id, e.date.isoformat(), "%d.%02d" % divmod(e.amount, 100), e.category,
                                     e.note, ";".join(e.tags)])
                return _send(start_response, "200 OK", out.getvalue().encode(), "text/csv; charset=utf-8")
            if path == "/api/report" and method == "GET":
                if not month:
                    raise BadRequest("add ?month=YYYY-MM")
                try:
                    parse_month(month)
                except ValueError as err:
                    raise BadRequest(str(err)) from None
                return _json(start_response, "200 OK", monthly_summary(store.all(), month))
            return _error(start_response, "404 Not Found", f"no route for {method} {path}")
        except BadRequest as err:
            return _error(start_response, "400 Bad Request", str(err))
        except ValueError as err:
            return _error(start_response, "400 Bad Request", str(err))
    return app
