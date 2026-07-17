#!/usr/bin/env python3
"""Cook decoded PC assets into the runtime texture identities used by Extreme-G 2."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, PngImagePlugin

from build_texture_browser import build_catalog, load_json, write_browser
from index_pc_texture_extract import atomic_json, runtime_hash, write_csv


SWEEP_SCHEMA = "openxg2.runtime-texture-sweep.v1"
SWEEP_RECIPE = "pc-x1r5g5b5-v1"
TRACK_FORMATS = {
    "PCB-CI4",
    "PCB-CI8",
    "PCB-CI8-RAW",
    "PCB-RGBA5551LE-RAW",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def application_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundled_root() -> Path:
    return Path(getattr(sys, "_MEIPASS", application_root()))


def latest_extract_root() -> Path:
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    pointer = local_app_data / "OpenXG2" / "full_texture_extract_latest.txt"
    if not pointer.is_file():
        raise FileNotFoundError(f"latest texture extraction pointer was not found: {pointer}")
    value = pointer.read_text(encoding="utf-8-sig").strip()
    if not value:
        raise ValueError(f"latest texture extraction pointer is empty: {pointer}")
    return Path(value).resolve()


def default_profiles_path() -> Path:
    candidates = [
        application_root() / "texture_upscale_profiles.json",
        bundled_root() / "texture_upscale_profiles.json",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("texture_upscale_profiles.json was not found beside the sweep tool")


def next_power_of_two(value: int) -> int:
    if value <= 0:
        raise ValueError(f"texture dimension must be positive, got {value}")
    return 1 << (value - 1).bit_length()


def quantize_5(value: int) -> int:
    return (int(value) * 31 + 127) // 255


def expand_pc_5(value: int) -> int:
    return (int(value) * 255 + 15) // 31


def cook_runtime_surface(source: Image.Image) -> Image.Image:
    """Replay the retail palette conversion and power-of-two surface fill."""
    rgba = source.convert("RGBA")
    converted: list[tuple[int, int, int, int]] = []
    for red, green, blue, alpha in rgba.get_flattened_data():
        red_5 = quantize_5(red)
        green_5 = quantize_5(green)
        blue_5 = quantize_5(blue)
        if alpha == 0:
            red_5 = green_5 = blue_5 = 0
        elif red_5 == 0 and blue_5 == 0:
            # The retail palette loader avoids color-key zero by forcing bit 0.
            blue_5 = 1
        converted.append(
            (
                expand_pc_5(red_5),
                expand_pc_5(green_5),
                expand_pc_5(blue_5),
                255,
            )
        )

    logical = Image.new("RGBA", rgba.size)
    logical.putdata(converted)
    runtime_size = (next_power_of_two(logical.width), next_power_of_two(logical.height))
    fill = logical.getpixel((logical.width - 1, logical.height - 1))
    runtime = Image.new("RGBA", runtime_size, fill)
    runtime.paste(logical, (0, 0))
    return runtime


def sweep_eligible(record: dict[str, Any]) -> bool:
    kind = str(record.get("kind", ""))
    source_format = str(record.get("sourceFormat", ""))
    if kind == "track-texture":
        return source_format in TRACK_FORMATS
    if kind == "cmp-texture":
        return source_format.startswith("CI4_") or source_format.startswith("CI8_")
    return False


def original_value(record: dict[str, Any], key: str) -> Any:
    return record.get(f"decoded{key[0].upper()}{key[1:]}", record.get(key))


def atomic_png(image: Image.Image, path: Path, metadata: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    png_info = PngImagePlugin.PngInfo()
    for key, value in metadata.items():
        png_info.add_text(key, value)
    image.save(temporary, format="PNG", optimize=False, compress_level=9, pnginfo=png_info)
    os.replace(temporary, path)


def restore_decoded_fields(record: dict[str, Any]) -> None:
    field_pairs = {
        "png": "decodedPng",
        "uniquePng": "decodedUniquePng",
        "width": "decodedWidth",
        "height": "decodedHeight",
        "runtimeHash": "decodedRuntimeHash",
        "rgbaSha256": "decodedRgbaSha256",
    }
    for active, decoded in field_pairs.items():
        if decoded in record:
            record[active] = record[decoded]
    record["runtimeSwept"] = False
    record["runtimeReady"] = bool(record.get("runtimeObserved"))
    record.pop("sweepRecipe", None)


def preserve_decoded_fields(record: dict[str, Any]) -> None:
    field_pairs = {
        "decodedPng": "png",
        "decodedUniquePng": "uniquePng",
        "decodedWidth": "width",
        "decodedHeight": "height",
        "decodedRuntimeHash": "runtimeHash",
        "decodedRgbaSha256": "rgbaSha256",
    }
    for decoded, active in field_pairs.items():
        if decoded not in record:
            record[decoded] = record.get(active)


def rebuild_index_summary(index: dict[str, Any]) -> None:
    records = list(index.get("textures", []))
    offline = [record for record in records if record.get("kind") != "runtime-capture"]
    captures = [record for record in records if record.get("kind") == "runtime-capture"]
    capture_hashes = {str(record.get("runtimeHash", "")) for record in captures}
    offline_hashes = {str(record.get("runtimeHash", "")) for record in offline}
    unique_offline_images = {str(record.get("uniquePng", "")) for record in offline}
    summary = dict(index.get("summary", {}))
    summary.update(
        {
            "indexedTextureInstances": len(records),
            "offlineIndexedTextureInstances": len(offline),
            "uniqueDecodedImages": len(
                {
                    str(original_value(record, "uniquePng"))
                    for record in offline
                    if original_value(record, "uniquePng")
                }
            ),
            "uniqueBrowserImages": len(unique_offline_images | {str(r.get("uniquePng", "")) for r in captures}),
            "runtimeCaptureEntries": len(captures),
            "offlineUniqueHashesObservedAtRuntime": len(offline_hashes & capture_hashes),
            "runtimeCapturesNotMatchedOffline": len(capture_hashes - offline_hashes),
            "runtimeSweptInstances": sum(bool(record.get("runtimeSwept")) for record in offline),
            "runtimeSweptUniqueHashes": len(
                {str(record.get("runtimeHash", "")) for record in offline if record.get("runtimeSwept")}
            ),
            "runtimeSweptObservedHashes": len(
                {
                    str(record.get("runtimeHash", ""))
                    for record in offline
                    if record.get("runtimeSwept") and record.get("runtimeObserved")
                }
            ),
            "runtimeReadyEntries": sum(bool(record.get("runtimeReady")) for record in records),
        }
    )
    index["summary"] = summary
    index["countsByKind"] = dict(sorted(Counter(str(r.get("kind", "")) for r in records).items()))
    index["countsByConfidence"] = dict(
        sorted(Counter(str(r.get("confidence", "")) for r in records).items())
    )
    index["countsBySource"] = dict(
        sorted(Counter(str(r.get("sourceRelative", "")) for r in records).items())
    )
    index["unmatchedRuntimeHashes"] = sorted(capture_hashes - offline_hashes)


def build_sweep(extract_root: Path) -> dict[str, Any]:
    extract_root = extract_root.resolve()
    index_path = extract_root / "texture-index.json"
    if not index_path.is_file():
        raise FileNotFoundError(f"texture index was not found: {index_path}")
    index = load_json(index_path)
    if index.get("schema") != "openxg2.pc-texture-index.v1":
        raise ValueError(f"unsupported texture index: {index_path}")

    backup = extract_root / "texture-index.pre-sweep.json"
    if not backup.exists():
        shutil.copy2(index_path, backup)

    records = list(index.get("textures", []))
    capture_hashes = {
        str(record.get("runtimeHash", "")).lower()
        for record in records
        if record.get("kind") == "runtime-capture"
    }
    sweep_root = extract_root / "runtime-sweep"
    sweep_root.mkdir(parents=True, exist_ok=True)
    written: dict[str, str] = {}
    mappings: list[dict[str, Any]] = []
    errors: list[str] = []
    eligible_count = 0

    for record_index, record in enumerate(records):
        if record.get("kind") == "runtime-capture":
            record["runtimeSwept"] = False
            record["runtimeReady"] = True
            continue
        if not sweep_eligible(record):
            restore_decoded_fields(record)
            continue

        eligible_count += 1
        preserve_decoded_fields(record)
        decoded_relative = str(original_value(record, "uniquePng") or "")
        decoded_path = (extract_root / decoded_relative).resolve()
        try:
            decoded_path.relative_to(extract_root)
            with Image.open(decoded_path) as opened:
                cooked = cook_runtime_surface(opened)
                cooked.load()
        except Exception as error:
            errors.append(f"{record.get('sourceRelative', decoded_relative)}: {error}")
            restore_decoded_fields(record)
            continue

        rgba = cooked.tobytes("raw", "RGBA")
        bgra = cooked.tobytes("raw", "BGRA")
        cooked_hash = runtime_hash(cooked.width, cooked.height, bgra)
        rgba_digest = hashlib.sha256(rgba).hexdigest()
        previous_digest = written.get(cooked_hash)
        if previous_digest is not None and previous_digest != rgba_digest:
            errors.append(f"runtime hash collision for {cooked_hash}")
            restore_decoded_fields(record)
            continue

        output = sweep_root / f"{cooked_hash}_{cooked.width}x{cooked.height}.png"
        if previous_digest is None or not output.is_file():
            atomic_png(
                cooked,
                output,
                {
                    "OpenXG2.RuntimeHash": cooked_hash,
                    "OpenXG2.RuntimeSweepRecipe": SWEEP_RECIPE,
                    "OpenXG2.DecodedSource": decoded_relative,
                    "OpenXG2.Source": str(record.get("sourceRelative", "")),
                },
            )
        written[cooked_hash] = rgba_digest
        relative = output.relative_to(extract_root).as_posix()
        record.update(
            {
                "png": relative,
                "uniquePng": relative,
                "width": cooked.width,
                "height": cooked.height,
                "runtimeHash": cooked_hash,
                "rgbaSha256": rgba_digest,
                "runtimeObserved": cooked_hash in capture_hashes,
                "runtimeSwept": True,
                "runtimeReady": True,
                "sweepRecipe": SWEEP_RECIPE,
            }
        )
        mappings.append(
            {
                "index": record_index,
                "source": str(record.get("sourceRelative", "")),
                "format": str(record.get("sourceFormat", "")),
                "decodedPng": decoded_relative,
                "decodedWidth": int(record.get("decodedWidth", 0)),
                "decodedHeight": int(record.get("decodedHeight", 0)),
                "runtimePng": relative,
                "runtimeWidth": cooked.width,
                "runtimeHeight": cooked.height,
                "runtimeHash": cooked_hash,
                "runtimeObserved": cooked_hash in capture_hashes,
            }
        )
        if eligible_count % 200 == 0:
            print(f"Cooked {eligible_count} eligible texture instances")

    index["generatedAtUtc"] = utc_now()
    index["runtimeSweep"] = {
        "schema": SWEEP_SCHEMA,
        "recipe": SWEEP_RECIPE,
        "generatedAtUtc": index["generatedAtUtc"],
        "report": "texture-sweep.json",
    }
    index["notice"] = (
        "Lossless decode/index pass plus verified runtime captures and deterministic PC runtime-surface cooking. "
        "No texture was resized beyond the retail power-of-two upload surface or upscaled."
    )
    rebuild_index_summary(index)
    atomic_json(index_path, index)
    write_csv(extract_root / "texture-index.csv", records)

    report = {
        "schema": SWEEP_SCHEMA,
        "recipe": SWEEP_RECIPE,
        "generatedAtUtc": index["generatedAtUtc"],
        "extractRoot": extract_root.as_posix(),
        "summary": {
            "eligibleTextureInstances": eligible_count,
            "cookedTextureInstances": len(mappings),
            "uniqueRuntimeTextures": len(written),
            "observedTextureInstances": sum(bool(item["runtimeObserved"]) for item in mappings),
            "observedUniqueRuntimeTextures": len(
                {item["runtimeHash"] for item in mappings if item["runtimeObserved"]}
            ),
            "errors": len(errors),
        },
        "validation": {
            "captureCount": len(capture_hashes),
            "exactObservedHashes": sorted(
                {item["runtimeHash"] for item in mappings if item["runtimeObserved"]}
            ),
        },
        "errors": errors,
        "mappings": mappings,
    }
    atomic_json(extract_root / "texture-sweep.json", report)
    return report


def refresh_browser(extract_root: Path, profiles_path: Path) -> Path:
    index = load_json(extract_root / "texture-index.json")
    profiles = load_json(profiles_path)
    catalog = build_catalog(index, profiles)
    output = extract_root / "texture-browser.html"
    write_browser(output, catalog)
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract-root", type=Path)
    parser.add_argument("--profiles", type=Path)
    parser.add_argument("--open-browser", action="store_true")
    args = parser.parse_args()

    extract_root = (args.extract_root or latest_extract_root()).resolve()
    profiles_path = (args.profiles or default_profiles_path()).resolve()
    report = build_sweep(extract_root)
    browser = refresh_browser(extract_root, profiles_path)
    print(json.dumps(report["summary"], indent=2))
    print(f"Texture browser: {browser}")
    if args.open_browser:
        os.startfile(browser)
    return 0 if report["summary"]["errors"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
