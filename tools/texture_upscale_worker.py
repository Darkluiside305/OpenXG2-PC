#!/usr/bin/env python3
"""Resumable unattended worker for OpenXG2 texture upscale plans."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import traceback
from pathlib import Path
from typing import Any

from texture_upscale_core import (
    UNATTENDED_PLAN_SCHEMA,
    LocalNcnnUpscaler,
    application_root,
    default_settings,
    load_worklist,
    run_queue,
    validate_settings,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--plan", type=Path, help="Unattended plan JSON created by the Studio")
    source.add_argument("--resume-latest", action="store_true", help="Resume the newest unfinished unattended run")
    return parser.parse_args()


def latest_unfinished_plan() -> Path:
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    runs_root = local_app_data / "OpenXG2" / "texture_upscale_studio" / "runs"
    candidates: list[Path] = []
    for plan_path in runs_root.glob("run_*/unattended-plan.json"):
        manifest_path = plan_path.parent / "upscale-run.json"
        status = ""
        if manifest_path.is_file():
            try:
                status = str(json.loads(manifest_path.read_text(encoding="utf-8-sig")).get("status", ""))
            except (OSError, ValueError):
                status = ""
        if status != "completed":
            candidates.append(plan_path)
    if not candidates:
        raise FileNotFoundError(f"no unfinished unattended texture run was found below {runs_root}")
    return max(candidates, key=lambda path: path.stat().st_mtime)


def load_plan(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as stream:
        plan = json.load(stream)
    if not isinstance(plan, dict) or plan.get("schema") != UNATTENDED_PLAN_SCHEMA:
        raise ValueError(f"unsupported unattended plan: {path}")
    for key in ("worklist", "extractRoot", "outputDirectory", "settings", "includedIds"):
        if key not in plan:
            raise ValueError(f"unattended plan is missing {key}: {path}")
    if not isinstance(plan["includedIds"], list) or not plan["includedIds"]:
        raise ValueError("the unattended plan does not include any textures")
    if not isinstance(plan["settings"], dict):
        raise ValueError("the unattended plan settings are not valid")
    return plan


def rebase_missing_backend(settings: dict[str, Any]) -> None:
    backend = settings.get("backend", {})
    executable = Path(str(backend.get("executable", "")))
    model_directory = Path(str(backend.get("modelDirectory", "")))
    bundled = default_settings(application_root())["backend"]
    if not executable.is_file() or not model_directory.is_dir():
        backend["executable"] = bundled["executable"]
        backend["modelDirectory"] = bundled["modelDirectory"]
    pytorch_python = Path(str(backend.get("pytorchPython", "")))
    pytorch_models = Path(str(backend.get("pytorchModelDirectory", "")))
    if not pytorch_python.is_file():
        backend["pytorchPython"] = bundled["pytorchPython"]
    if not pytorch_models.is_dir():
        backend["pytorchModelDirectory"] = bundled["pytorchModelDirectory"]


def main() -> int:
    args = parse_args()
    plan_path = (latest_unfinished_plan() if args.resume_latest else args.plan).resolve()
    plan = load_plan(plan_path)
    output_directory = Path(str(plan["outputDirectory"])).resolve()
    output_directory.mkdir(parents=True, exist_ok=True)
    log_path = output_directory / "upscale-worker.log"

    def log(message: str) -> None:
        line = str(message).rstrip()
        print(line, flush=True)
        with log_path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(line + "\n")

    try:
        root = application_root()
        profiles_path = root / "texture_upscale_profiles.json"
        if not profiles_path.is_file():
            raise FileNotFoundError(f"texture profile data was not found: {profiles_path}")

        settings = plan["settings"]
        rebase_missing_backend(settings)
        validate_settings(settings)
        worklist_path = Path(str(plan["worklist"])).resolve()
        extract_root = Path(str(plan.get("extractRoot", ""))).resolve()
        loaded = load_worklist(worklist_path, profiles_path, extract_root)
        included_ids = {str(item_id) for item_id in plan["includedIds"]}
        jobs = [job for job in loaded.jobs if job.id in included_ids]
        missing = sorted(included_ids - {job.id for job in jobs})
        if missing:
            raise ValueError(f"{len(missing)} planned texture IDs could not be resolved from the worklist")

        disabled = sorted({job.profile_id for job in jobs if not settings["profiles"][job.profile_id]["enabled"]})
        if disabled:
            raise ValueError("planned textures use disabled profiles: " + ", ".join(disabled))

        runner = LocalNcnnUpscaler(log)

        def stop_worker(_signum: int, _frame: Any) -> None:
            log("Stop requested; finishing the current checkpoint.")
            runner.cancel()

        signal.signal(signal.SIGINT, stop_worker)
        if hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, stop_worker)

        def progress(index: int, total: int, job: Any) -> None:
            log(f"[{index}/{total}] {job.category} / {job.name}")

        resuming = (output_directory / "upscale-run.json").is_file()
        log(f"{'Resuming' if resuming else 'Starting'} unattended texture run")
        log(f"Plan: {plan_path}")
        log(f"Output: {output_directory}")
        manifest = run_queue(
            jobs,
            output_directory,
            settings,
            runner,
            progress=progress,
            worklist_path=worklist_path,
            resume=resuming,
        )
        summary = manifest["summary"]
        log(
            f"Finished with status {manifest['status']}: "
            f"{summary['generated']}/{summary['requested']} generated, "
            f"{summary['errors']} errors, {summary['resumed']} resumed"
        )
        return 0 if manifest["status"] == "completed" else 2
    except Exception as error:
        with log_path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(traceback.format_exc())
        print(f"Unattended texture run failed: {error}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
