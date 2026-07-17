#!/usr/bin/env python3
"""Convert and index a full OpenXG2 PC texture extraction without resampling."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import struct
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, PngImagePlugin


TEXTURE_KINDS = {
    "archive-image-candidate",
    "archive-texture",
    "bank-texture",
    "cmp-texture",
    "font-glyph",
    "loose-texture",
    "track-texture",
}
RUNTIME_NAME = re.compile(
    r"^(?P<hash>[0-9a-fA-F]{16})_(?P<width>[0-9]+)x(?P<height>[0-9]+)\.png$"
)
FNV_OFFSET = 14695981039346656037
FNV_PRIME = 1099511628211
FNV_MASK = (1 << 64) - 1


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, indent=2, sort_keys=False)
        stream.write("\n")
    os.replace(temporary, path)


def atomic_png(image: Image.Image, path: Path, metadata: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    info = PngImagePlugin.PngInfo()
    for key, value in metadata.items():
        info.add_text(key, value)
    with tempfile.NamedTemporaryFile(
        prefix=path.stem + "-",
        suffix=".tmp.png",
        dir=path.parent,
        delete=False,
    ) as temporary:
        temporary_path = Path(temporary.name)
    try:
        image.save(temporary_path, format="PNG", pnginfo=info, compress_level=6)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def runtime_hash(width: int, height: int, bgra: bytes) -> str:
    value = FNV_OFFSET
    for byte in struct.pack("<II", width, height):
        value ^= byte
        value = (value * FNV_PRIME) & FNV_MASK
    for byte in bgra:
        value ^= byte
        value = (value * FNV_PRIME) & FNV_MASK
    return f"{value:016x}"


def confidence(item: dict[str, Any]) -> str:
    kind = str(item.get("kind", ""))
    note = str(item.get("note", "")).lower()
    if kind in {"archive-image-candidate", "bank-texture"} or "best coherence-scored" in note:
        return "candidate"
    if kind == "loose-texture":
        return "original-file"
    return "decoded"


def relative_or_name(path: Path, root: Path) -> Path:
    try:
        return path.resolve().relative_to(root.resolve())
    except ValueError:
        return Path(path.name)


def source_relative(source: str, game_root: Path | None) -> str:
    source_path = Path(source)
    if game_root is None:
        return source_path.as_posix()
    try:
        return source_path.resolve().relative_to(game_root.resolve()).as_posix()
    except (OSError, ValueError):
        return source_path.as_posix()


def load_runtime_captures(runtime_dir: Path | None) -> tuple[dict[str, dict[str, Any]], list[str]]:
    captures: dict[str, dict[str, Any]] = {}
    invalid: list[str] = []
    if runtime_dir is None or not runtime_dir.is_dir():
        return captures, invalid

    for path in sorted(runtime_dir.glob("*.png"), key=lambda value: value.name.lower()):
        match = RUNTIME_NAME.fullmatch(path.name)
        if not match:
            invalid.append(path.name)
            continue
        expected_hash = match.group("hash").lower()
        expected_width = int(match.group("width"))
        expected_height = int(match.group("height"))
        try:
            with Image.open(path) as source:
                image = source.convert("RGBA")
                image.load()
            rgba = image.tobytes("raw", "RGBA")
            bgra = image.tobytes("raw", "BGRA")
            actual_hash = runtime_hash(image.width, image.height, bgra)
        except Exception as error:  # Pillow reports the useful decoder context.
            invalid.append(f"{path.name}: {error}")
            continue
        valid = (
            image.width == expected_width
            and image.height == expected_height
            and actual_hash == expected_hash
        )
        if not valid:
            invalid.append(
                f"{path.name}: decoded {image.width}x{image.height} hash {actual_hash}"
            )
        captures[expected_hash] = {
            "file": path.as_posix(),
            "width": expected_width,
            "height": expected_height,
            "selfValid": valid,
            "rgbaSha256": sha256_bytes(rgba),
        }
    return captures, invalid


def write_csv(path: Path, records: list[dict[str, Any]]) -> None:
    fields = [
        "index",
        "kind",
        "confidence",
        "source",
        "sourceRelative",
        "sourceFormat",
        "sourceImage",
        "png",
        "uniquePng",
        "width",
        "height",
        "runtimeHash",
        "rgbaSha256",
        "runtimeObserved",
        "runtimeSwept",
        "runtimeReady",
        "sweepRecipe",
        "decodedPng",
        "decodedUniquePng",
        "decodedWidth",
        "decodedHeight",
        "decodedRuntimeHash",
        "decodedRgbaSha256",
        "note",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


def index_extract(
    extract_root: Path,
    runtime_dir: Path | None,
    game_root: Path | None,
) -> dict[str, Any]:
    manifest_path = extract_root / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"extract manifest was not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    texture_root = extract_root / "textures"
    png_root = extract_root / "png"
    unique_root = extract_root / "unique"
    png_root.mkdir(parents=True, exist_ok=True)
    unique_root.mkdir(parents=True, exist_ok=True)

    runtime_captures, invalid_runtime = load_runtime_captures(runtime_dir)
    valid_runtime_captures = {
        texture_hash: capture
        for texture_hash, capture in runtime_captures.items()
        if capture.get("selfValid")
    }
    texture_items = [item for item in manifest.get("items", []) if item.get("kind") in TEXTURE_KINDS]
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    unique_by_key: dict[tuple[str, str], str] = {}
    hash_digests: dict[str, set[str]] = {}

    for item_index, item in enumerate(texture_items):
        source_image = Path(str(item.get("output", "")))
        if not source_image.is_file():
            errors.append(f"missing source image: {source_image}")
            continue
        relative = relative_or_name(source_image, texture_root)
        png_path = (png_root / relative).with_suffix(".png")
        try:
            with Image.open(source_image) as opened:
                image = opened.convert("RGBA")
                image.load()
            rgba = image.tobytes("raw", "RGBA")
            bgra = image.tobytes("raw", "BGRA")
        except Exception as error:
            errors.append(f"{source_image}: {error}")
            continue

        pixel_digest = sha256_bytes(rgba)
        texture_hash = runtime_hash(image.width, image.height, bgra)
        observed = texture_hash in valid_runtime_captures
        metadata = {
            "OpenXG2.Source": str(item.get("source", "")),
            "OpenXG2.Kind": str(item.get("kind", "")),
            "OpenXG2.Format": str(item.get("format", "")),
            "OpenXG2.RuntimeHash": texture_hash,
            "OpenXG2.RgbaSha256": pixel_digest,
            "OpenXG2.Resampled": "false",
        }
        atomic_png(image, png_path, metadata)

        hash_digests.setdefault(texture_hash, set()).add(pixel_digest)
        unique_key = (texture_hash, pixel_digest)
        unique_relative = unique_by_key.get(unique_key)
        if unique_relative is None:
            unique_name = f"{texture_hash}_{image.width}x{image.height}.png"
            if len(hash_digests[texture_hash]) > 1:
                unique_name = f"{texture_hash}_{pixel_digest[:12]}_{image.width}x{image.height}.png"
            unique_path = unique_root / unique_name
            shutil.copy2(png_path, unique_path)
            unique_relative = unique_path.relative_to(extract_root).as_posix()
            unique_by_key[unique_key] = unique_relative

        records.append(
            {
                "index": item_index,
                "kind": item.get("kind", ""),
                "confidence": confidence(item),
                "source": item.get("source", ""),
                "sourceRelative": source_relative(str(item.get("source", "")), game_root),
                "sourceFormat": item.get("format", ""),
                "sourceImage": source_image.as_posix(),
                "png": png_path.relative_to(extract_root).as_posix(),
                "uniquePng": unique_relative,
                "width": image.width,
                "height": image.height,
                "runtimeHash": texture_hash,
                "rgbaSha256": pixel_digest,
                "runtimeObserved": observed,
                "runtimeSwept": False,
                "runtimeReady": observed,
                "note": item.get("note", ""),
            }
        )
        if len(records) % 250 == 0:
            print(f"Indexed {len(records)}/{len(texture_items)} texture instances")

    offline_record_count = len(records)
    offline_hashes = {record["runtimeHash"] for record in records}
    observed_unique = offline_hashes.intersection(valid_runtime_captures)
    unmatched_runtime = sorted(set(valid_runtime_captures).difference(offline_hashes))
    runtime_capture_root = extract_root / "runtime"
    runtime_capture_count = 0
    if valid_runtime_captures:
        runtime_capture_root.mkdir(parents=True, exist_ok=True)
        runtime_session = runtime_dir.parent.name if runtime_dir and runtime_dir.name.lower() == "dump" else (
            runtime_dir.name if runtime_dir else "capture"
        )
        runtime_source = f"RUNTIME/{runtime_session}"
        for texture_hash in sorted(valid_runtime_captures):
            capture = valid_runtime_captures[texture_hash]
            source_path = Path(str(capture["file"]))
            destination = runtime_capture_root / source_path.name
            shutil.copy2(source_path, destination)
            relative = destination.relative_to(extract_root).as_posix()
            records.append(
                {
                    "index": offline_record_count + runtime_capture_count,
                    "kind": "runtime-capture",
                    "confidence": "runtime-captured",
                    "source": source_path.as_posix(),
                    "sourceRelative": runtime_source,
                    "sourceFormat": "D3D9 final upload RGBA8",
                    "sourceImage": source_path.as_posix(),
                    "png": relative,
                    "uniquePng": relative,
                    "width": int(capture["width"]),
                    "height": int(capture["height"]),
                    "runtimeHash": texture_hash,
                    "rgbaSha256": str(capture["rgbaSha256"]),
                    "runtimeObserved": True,
                    "runtimeSwept": False,
                    "runtimeReady": True,
                    "note": (
                        "Captured from the game's final D3D9 texture upload; "
                        "this identity is verified for runtime replacement."
                    ),
                }
            )
            runtime_capture_count += 1

    kind_counts = Counter(record["kind"] for record in records)
    confidence_counts = Counter(record["confidence"] for record in records)
    source_counts = Counter(record["sourceRelative"] for record in records)
    collisions = {
        texture_hash: sorted(digests)
        for texture_hash, digests in hash_digests.items()
        if len(digests) > 1
    }
    extractor_warnings = [
        item
        for item in manifest.get("items", [])
        if str(item.get("kind", "")).endswith("warning")
    ]

    report = {
        "schema": "openxg2.pc-texture-index.v1",
        "generatedAtUtc": utc_now(),
        "extractRoot": extract_root.as_posix(),
        "sourceRoot": manifest.get("sourceRoot", game_root.as_posix() if game_root else ""),
        "runtimeDump": runtime_dir.as_posix() if runtime_dir else None,
        "notice": (
            "Lossless decode/index pass plus verified runtime-capture copies. "
            "No texture was resized, filtered, or upscaled."
        ),
        "summary": {
            "manifestTextureItems": len(texture_items),
            "indexedTextureInstances": len(records),
            "offlineIndexedTextureInstances": offline_record_count,
            "uniqueDecodedImages": len(unique_by_key),
            "uniqueBrowserImages": len(unique_by_key) + len(unmatched_runtime),
            "duplicateInstances": offline_record_count - len(unique_by_key),
            "runtimeCaptureFiles": len(runtime_captures),
            "runtimeCaptureFilesValid": len(valid_runtime_captures),
            "runtimeCaptureEntries": runtime_capture_count,
            "offlineUniqueHashesObservedAtRuntime": len(observed_unique),
            "runtimeCapturesNotMatchedOffline": len(unmatched_runtime),
            "runtimeSelfValidationErrors": len(invalid_runtime),
            "extractorWarnings": len(extractor_warnings),
            "indexErrors": len(errors),
            "hashCollisions": len(collisions),
        },
        "countsByKind": dict(sorted(kind_counts.items())),
        "countsByConfidence": dict(sorted(confidence_counts.items())),
        "countsBySource": dict(sorted(source_counts.items())),
        "extractorSummary": manifest.get("summary", {}),
        "extractorWarnings": extractor_warnings,
        "runtimeValidationErrors": invalid_runtime,
        "indexErrors": errors,
        "hashCollisions": collisions,
        "unmatchedRuntimeHashes": unmatched_runtime,
        "textures": records,
    }
    atomic_json(extract_root / "texture-index.json", report)
    write_csv(extract_root / "texture-index.csv", records)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract-root", required=True, type=Path)
    parser.add_argument("--runtime-dump", type=Path)
    parser.add_argument("--game-root", type=Path)
    args = parser.parse_args()
    report = index_extract(args.extract_root, args.runtime_dump, args.game_root)
    print(json.dumps(report["summary"], indent=2))
    return 0 if report["summary"]["indexErrors"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
