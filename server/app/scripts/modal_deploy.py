#!/usr/bin/env python3
from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

def run(cmd: list[str]) -> int:
    logger.info("$ %s", " ".join(cmd))
    return subprocess.call(cmd)

def main() -> int:
    parser = argparse.ArgumentParser(description="Deploy Modal apps for EM backend")
    parser.add_argument("--env", dest="env", default=None, help="Modal environment name (e.g., main, staging)")
    parser.add_argument("--dry-run", action="store_true", help="Print commands without executing")
    args = parser.parse_args()

    scripts_dir = Path(__file__).resolve().parent
    app_dir = scripts_dir.parent
    workers_dir = app_dir / "modals" / "workers"
    services_dir = app_dir / "modals" / "services"

    code = 0

    # Deploy workers
    for name in ("label_conversations.py", "redact_conversation.py", "memory_ingest.py", "summarize_conversation.py"):
        p = workers_dir / name
        if not p.exists():
            logger.warning("[skip] %s not found", p)
            continue
        cmd = ["modal", "deploy"]
        if args.env:
            cmd += ["--env", args.env]
        cmd.append(str(p))
        if args.dry_run:
            logger.info("$ %s", " ".join(cmd))
            continue
        rc = run(cmd)
        code = code or rc

    # Deploy services
    for name in ("db_gateway.py",):
        p = services_dir / name
        if not p.exists():
            logger.warning("[skip] %s not found", p)
            continue
        cmd = ["modal", "deploy"]
        if args.env:
            cmd += ["--env", args.env]
        cmd.append(str(p))
        if args.dry_run:
            logger.info("$ %s", " ".join(cmd))
            continue
        rc = run(cmd)
        code = code or rc

    return code


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sys.exit(main())
