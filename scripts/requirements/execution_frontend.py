"""Run an existing frontend suite with JUnit and local case identities."""

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.requirements.execution_evidence import (
    report_fingerprint,
    source_fingerprint,
)


def _run(suite, junit, execution):
    env = os.environ.copy()
    if suite == "node":
        command = [
            "node",
            "--test",
            "--test-reporter=junit",
            f"--test-reporter-destination={junit}",
            "--test-reporter=./scripts/execution-node.mjs",
            f"--test-reporter-destination={execution}",
            "tests/frontend/*.test.mjs",
        ]
    else:
        env.update(
            PLAYWRIGHT_JUNIT_OUTPUT_FILE=str(junit),
            PLAYWRIGHT_JSON_OUTPUT_FILE=str(execution),
        )
        command = ["npx", "--no-install", "playwright", "test", "--reporter=junit,json"]
    return subprocess.run(command, env=env, check=False).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=["node", "browser"])
    parser.add_argument("junit", type=Path)
    parser.add_argument("execution", type=Path)
    args = parser.parse_args()
    junit = args.junit.absolute()
    execution = args.execution.absolute()
    receipt = execution.with_name(execution.name + ".receipt.json")
    outputs = (junit, execution, receipt)
    for path in outputs:
        if path.exists() or path.is_symlink():
            parser.error(f"Output already exists: {path}. Choose a fresh output path.")
    if len({path.resolve() for path in outputs}) != 3:
        parser.error("Use separate output paths")
    for path in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)

    source = source_fingerprint()
    # Reporters may overwrite their own paths. Restrict them to a private
    # temporary directory and publish exclusively to fresh caller paths.
    with TemporaryDirectory(prefix="bm-frontend-evidence-") as directory:
        staged_junit = Path(directory) / "junit.xml"
        staged_execution = Path(directory) / "execution.json"
        status = _run(args.suite, staged_junit, staged_execution)
        for staged, target in ((staged_junit, junit), (staged_execution, execution)):
            if staged.exists():
                with staged.open("rb") as reader, target.open("xb") as writer:
                    shutil.copyfileobj(reader, writer)
        if status:
            return status
    if source != source_fingerprint():
        raise ValueError("Sources changed during frontend execution")
    stamp = {
        "source_sha256": source,
        "junit_sha256": report_fingerprint(junit),
        "execution_sha256": report_fingerprint(execution),
    }
    with receipt.open("x", encoding="utf-8") as file:
        json.dump(stamp, file)
        file.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
