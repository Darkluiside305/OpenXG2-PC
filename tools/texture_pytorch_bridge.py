#!/usr/bin/env python3
"""Persistent external PyTorch bridge for frozen Texture Upscale Studio builds."""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path
from typing import Any

from texture_upscale_core import LocalNcnnUpscaler


def emit(value: dict[str, Any]) -> None:
    print(json.dumps(value, separators=(",", ":")), flush=True)


def main() -> int:
    runner = LocalNcnnUpscaler(lambda message: print(message, file=sys.stderr, flush=True))
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
            settings = request["settings"]
            profile = request["profile"]
            runner.reset_cancel()
            diagnostic = runner._run_pytorch_model(
                Path(str(request["input"])),
                Path(str(request["output"])),
                settings,
                profile,
            )
            emit({"ok": True, "diagnostic": diagnostic})
        except Exception as error:
            print(traceback.format_exc(), file=sys.stderr, flush=True)
            emit({"ok": False, "error": str(error)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
