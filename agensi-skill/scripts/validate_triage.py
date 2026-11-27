#!/usr/bin/env python3
"""Validate triage decisions and track processed message IDs (standard library only).

Commands:
  validate FILE [--state S]          check decisions; with --state, reject processed IDs
  filter   --state S ID...           print the IDs not processed yet, one per line
  record   FILE --state S [--id ID]  validate, then mark decisions as processed
  mark     --state S ID --reason R   mark a deliberately skipped message as processed

FILE is one JSON object or an array of them ("-" reads stdin).
Exit codes: 0 ok, 1 invalid decision or duplicate, 2 usage, file or state error.
"""

import argparse
import contextlib
import json
import math
import os
import sys
import tempfile
from datetime import datetime, timezone

THRESHOLD = 0.85
ROUTES = {
    "IA_COTATION": "devis@",
    "IA_LITIGE": "litiges@",
    "IA_FACTURE": "compta@",
    "IA_SPAM": "ARCHIVE",
    "IA_A_VERIFIER": "humain@",
}
DRAFT_CATEGORIES = {"IA_COTATION", "IA_LITIGE"}
GATES = {
    "pdf_empty",
    "pdf_scanned",
    "pdf_unreadable",
    "content_too_long",
    "attachment_unavailable",
    "suspected_injection",
}
ACTIONS = {"apply_label", "create_draft"}
REQUIRED = {
    "message_id", "category", "model_category", "confidence",
    "route_to", "urgent", "justification", "mode", "actions",
}
OPTIONAL = {"thread_id", "gate"}


class StateError(Exception):
    """The tracking file or its lock cannot be used safely."""


def is_message_id(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 998
        and value.isprintable()
        and value == value.strip()
    )


def check_decision(item):
    """Return the list of problems found in one decision."""
    if not isinstance(item, dict):
        return ["decision must be a JSON object"]

    errors = []
    missing = sorted(REQUIRED - set(item))
    unknown = sorted(set(item) - REQUIRED - OPTIONAL)
    if missing:
        errors.append("missing fields: " + ", ".join(missing))
    if unknown:
        errors.append("unknown fields: " + ", ".join(unknown))
    if missing:
        return errors

    if not is_message_id(item["message_id"]):
        errors.append("message_id must be a non-empty printable string")
    thread_id = item.get("thread_id")
    if thread_id is not None and not is_message_id(thread_id):
        errors.append("thread_id must be null or a non-empty printable string")

    category = item["category"]
    model_category = item["model_category"]
    for name, value in (("category", category), ("model_category", model_category)):
        if not isinstance(value, str) or value not in ROUTES:
            errors.append("%s must be one of: %s" % (name, ", ".join(ROUTES)))

    confidence = item["confidence"]
    confidence_ok = (
        isinstance(confidence, (int, float))
        and not isinstance(confidence, bool)
        and 0 <= confidence <= 1
        and math.isfinite(confidence)
    )
    if not confidence_ok:
        errors.append("confidence must be a number from 0 to 1")

    if not isinstance(item["urgent"], bool):
        errors.append("urgent must be true or false")
    justification = item["justification"]
    if not isinstance(justification, str) or not justification.strip():
        errors.append("justification must be a non-empty string")
    if item["mode"] != "shadow":
        errors.append('mode must be "shadow"')

    actions = item["actions"]
    if not isinstance(actions, list) or not all(isinstance(a, str) for a in actions):
        errors.append("actions must be an array of strings")
        actions = []
    forbidden = sorted(set(actions) - ACTIONS)
    if forbidden:
        errors.append("actions not allowed in Shadow Mode: " + ", ".join(forbidden))
    if len(actions) != len(set(actions)):
        errors.append("actions must not repeat")

    gate = item.get("gate")
    if gate is not None and (not isinstance(gate, str) or gate not in GATES):
        errors.append("gate must be null or one of: " + ", ".join(sorted(GATES)))

    if errors:
        return errors

    # Cross-field routing rules; types are known to be valid here.
    if item["route_to"] != ROUTES[category]:
        errors.append("route_to for %s must be %s" % (category, ROUTES[category]))
    if confidence < THRESHOLD and category != "IA_A_VERIFIER":
        errors.append("confidence below %.2f requires IA_A_VERIFIER" % THRESHOLD)
    if category != "IA_A_VERIFIER" and category != model_category:
        errors.append("category may differ from model_category only as IA_A_VERIFIER")
    if gate is not None:
        if category != "IA_A_VERIFIER" or model_category != "IA_A_VERIFIER":
            errors.append("a gated message must be IA_A_VERIFIER in both category fields")
        if confidence != 0:
            errors.append("a gated message must have confidence 0.0")
        if item["urgent"]:
            errors.append("a gated message must have urgent false")
    if item["urgent"] and model_category != "IA_LITIGE":
        errors.append("urgent is only valid when model_category is IA_LITIGE")
    if "create_draft" in actions and category not in DRAFT_CATEGORIES:
        errors.append("create_draft is only allowed for IA_COTATION and IA_LITIGE")
    return errors


def load_decisions(path):
    try:
        if path == "-":
            data = json.load(sys.stdin)
        else:
            with open(path, "r", encoding="utf-8-sig") as handle:
                data = json.load(handle)
    except (OSError, ValueError, RecursionError) as exc:
        raise StateError("cannot read decisions: %s" % exc)
    items = data if isinstance(data, list) else [data]
    if not items:
        raise StateError("no decisions found")
    return items


def load_state(path):
    """Load processed IDs. A damaged file is an error, never treated as empty."""
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            state = json.load(handle)
    except FileNotFoundError:
        return {"version": 1, "processed": {}}
    except (OSError, ValueError, RecursionError) as exc:
        raise StateError("cannot read state file %s: %s" % (path, exc))
    if (
        not isinstance(state, dict)
        or state.get("version") != 1
        or not isinstance(state.get("processed"), dict)
    ):
        raise StateError("unrecognised state file: %s" % path)
    return state


def save_state(path, state):
    """Replace the state file atomically."""
    directory = os.path.dirname(os.path.abspath(path))
    descriptor, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


@contextlib.contextmanager
def locked(path):
    """Exclusive lock file, so two writers cannot overwrite each other."""
    lock = path + ".lock"
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise StateError(
            "state is locked (%s). If no other run is active, delete this file." % lock
        )
    try:
        yield
    finally:
        os.close(descriptor)
        os.remove(lock)


def validate_batch(items, processed):
    problems = []
    seen = set()
    for index, item in enumerate(items):
        errors = check_decision(item)
        message_id = item.get("message_id") if isinstance(item, dict) else None
        if is_message_id(message_id):
            if message_id in seen:
                errors.append("duplicate message_id in this file")
            if message_id in processed:
                errors.append("message_id already processed")
            seen.add(message_id)
        problems.extend("decision %d: %s" % (index, error) for error in errors)
    return problems


def report(problems):
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def command_validate(args):
    items = load_decisions(args.file)
    processed = load_state(args.state)["processed"] if args.state else {}
    problems = validate_batch(items, processed)
    if problems:
        return report(problems)
    print("OK: %d valid decision(s)" % len(items))
    return 0


def command_filter(args):
    if not all(is_message_id(i) for i in args.ids):
        raise StateError("invalid message ID")
    processed = load_state(args.state)["processed"]
    for message_id in dict.fromkeys(args.ids):
        if message_id not in processed:
            print(message_id)
    return 0


def command_record(args):
    items = load_decisions(args.file)
    if args.id is not None:
        items = [
            i for i in items
            if isinstance(i, dict) and i.get("message_id") == args.id
        ]
        if not items:
            raise StateError("no decision with that message_id in the file")
    with locked(args.state):
        state = load_state(args.state)
        problems = validate_batch(items, state["processed"])
        if problems:
            return report(problems)
        for item in items:
            state["processed"][item["message_id"]] = {
                "thread_id": item.get("thread_id"),
                "category": item["category"],
                "processed_at": timestamp(),
            }
        save_state(args.state, state)
    print("OK: recorded %d message(s)" % len(items))
    return 0


def command_mark(args):
    if not is_message_id(args.id):
        raise StateError("invalid message ID")
    with locked(args.state):
        state = load_state(args.state)
        if args.id in state["processed"]:
            return report(["message_id already processed"])
        state["processed"][args.id] = {
            "skipped": args.reason,
            "processed_at": timestamp(),
        }
        save_state(args.state, state)
    print("OK: marked as skipped")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    validate = commands.add_parser("validate", help="check decisions")
    validate.add_argument("file")
    validate.add_argument("--state")
    validate.set_defaults(run=command_validate)

    filtering = commands.add_parser("filter", help="list unprocessed IDs")
    filtering.add_argument("--state", required=True)
    filtering.add_argument("ids", nargs="+")
    filtering.set_defaults(run=command_filter)

    record = commands.add_parser("record", help="mark decisions as processed")
    record.add_argument("file")
    record.add_argument("--state", required=True)
    record.add_argument("--id")
    record.set_defaults(run=command_record)

    mark = commands.add_parser("mark", help="mark a skipped message")
    mark.add_argument("id")
    mark.add_argument("--state", required=True)
    mark.add_argument("--reason", required=True)
    mark.set_defaults(run=command_mark)

    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (StateError, OSError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
