#!/usr/bin/env python3
"""Explicit owner-configured dry-run entry point. No publication or auth setup."""
import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path

from collector import collect_once

def main(argv=None):
    parser = argparse.ArgumentParser(description="Collect aggregate only from a reviewed, authorized source.")
    parser.add_argument("--reviewed-source", required=True, type=Path)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--inventory", required=True, type=Path,
                        help="Owner-controlled JSON array of complete eligible repository IDs")
    parser.add_argument("--confirm-owner-context", action="store_true",
                        help="Affirm the selected source is already authorized and independently verified")
    args = parser.parse_args(argv)
    if not args.confirm_owner_context:
        print(json.dumps({"status":"authorization_required"}))
        return 2
    try:
        if (not re.fullmatch(r"[a-f0-9]{64}", args.source_sha256) or
            args.reviewed_source.stat().st_size > 2_000_000 or args.inventory.stat().st_size > 65_536):
            raise ValueError()
        raw = args.reviewed_source.read_bytes()
        if hashlib.sha256(raw).hexdigest() != args.source_sha256:
            raise ValueError()
        inventory = json.loads(args.inventory.read_text(encoding="utf-8"))
        if not isinstance(inventory, list):
            raise ValueError()
        # Execute precisely the reviewed bytes, not a path re-read after hash check.
        # This is trusted owner-approved Python, not a sandbox for arbitrary code.
        spec = importlib.util.spec_from_file_location("reviewed_aggregate_source", args.reviewed_source)
        if spec is None:
            raise ValueError()
        module = importlib.util.module_from_spec(spec)
        # Suppress source-level diagnostics; only our fixed aggregate/status is emitted.
        with open(os.devnull, "w", encoding="utf-8") as sink:
            with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                exec(compile(raw, str(args.reviewed_source), "exec"), module.__dict__)
                result = collect_once(module, owner_authorized=True, expected_repo_ids=inventory)
    except Exception:
        print(json.dumps({"status":"source_or_inventory_unverified"}))
        return 2
    if result.get("status") != "collected_dry_run":
        print(json.dumps({"status":result["status"], **({"retry_after_seconds":result["retry_after_seconds"]}
              if "retry_after_seconds" in result else {})}))
        return 1
    print(json.dumps(result["snapshot"], sort_keys=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
