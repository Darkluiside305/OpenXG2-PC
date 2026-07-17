#!/usr/bin/env python3
"""Build and verify deterministic HD replacements from OpenXG2 texture dumps."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from PIL import Image, ImageDraw, ImageFilter, PngImagePlugin, __version__ as PILLOW_VERSION


SCHEMA_VERSION = 1
MANIFEST_NAME = "hd-texture-pack.json"
CSV_NAME = "hd-texture-pack.csv"
PREVIEW_NAME = "hd-texture-preview.png"
INSTALL_MANIFEST_NAME = "installed-hd-manifest.json"
DUMP_PATTERN = re.compile(r"^(?P<hash>[0-9a-fA-F]{16})_(?P<width>[0-9]+)x(?P<height>[0-9]+)\.png$")
OUTPUT_PATTERN = re.compile(r"^(?P<hash>[0-9a-fA-F]{16})\.png$")

PRESETS = {
    "sharp-aa": {
        "edge_radius": 0.65,
        "edge_percent": 75,
        "edge_threshold": 2,
        "texture_radius": 1.0,
        "texture_percent": 115,
        "texture_threshold": 2,
    },
    "balanced": {
        "edge_radius": 0.6,
        "edge_percent": 45,
        "edge_threshold": 3,
        "texture_radius": 0.9,
        "texture_percent": 80,
        "texture_threshold": 3,
    },
    "crisp": {
        "edge_radius": 0.55,
        "edge_percent": 100,
        "edge_threshold": 1,
        "texture_radius": 0.85,
        "texture_percent": 145,
        "texture_threshold": 1,
    },
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, indent=2, sort_keys=False)
        stream.write("\n")
    os.replace(temporary, path)


def atomic_png(image: Image.Image, path: Path, metadata: dict[str, str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    info = PngImagePlugin.PngInfo()
    for key, value in (metadata or {}).items():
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


def parse_dump_name(path: Path) -> tuple[str, int, int]:
    match = DUMP_PATTERN.fullmatch(path.name)
    if not match:
        raise ValueError(f"invalid dump filename: {path.name}")
    return (
        match.group("hash").lower(),
        int(match.group("width")),
        int(match.group("height")),
    )


def alpha_kind(image: Image.Image) -> str:
    alpha = image.getchannel("A")
    low, high = alpha.getextrema()
    if high == 0:
        return "transparent"
    if low == 255:
        return "opaque"
    colors = alpha.getcolors(maxcolors=3)
    if colors is not None and all(value in (0, 255) for _, value in colors):
        return "binary"
    return "graded"


def unique_color_count(image: Image.Image) -> int | None:
    colors = image.getcolors(maxcolors=257)
    return None if colors is None else len(colors)


def blank_reason(image: Image.Image) -> str | None:
    extrema = image.getextrema()
    if extrema[3][1] == 0:
        return "fully_transparent"
    if all(low == high for low, high in extrema):
        return "solid_color"
    return None


def choose_mode(
    width: int,
    height: int,
    alpha: str,
    color_count: int | None,
) -> str:
    shortest = min(width, height)
    longest = max(width, height)
    few_colors = color_count is not None and color_count <= 96
    palette_sized = color_count is not None and color_count <= 256

    if longest <= 64 and few_colors:
        return "edge-aa"
    if longest <= 128 and shortest <= 16:
        return "edge-aa"
    if longest <= 128 and alpha != "opaque" and palette_sized:
        return "edge-aa"
    if longest <= 256 and shortest <= 8 and palette_sized:
        return "edge-aa"
    return "lanczos-aa"


def target_size(width: int, height: int, scale: int, max_dimension: int) -> tuple[int, int, float]:
    effective_scale = min(
        float(scale),
        float(max_dimension) / float(width),
        float(max_dimension) / float(height),
    )
    output_width = max(1, min(max_dimension, int(round(width * effective_scale))))
    output_height = max(1, min(max_dimension, int(round(height * effective_scale))))
    return output_width, output_height, effective_scale


def scale2x(image: Image.Image) -> Image.Image:
    source = image.convert("RGBA")
    width, height = source.size
    result = Image.new("RGBA", (width * 2, height * 2))
    source_pixels = source.load()
    result_pixels = result.load()

    for y in range(height):
        up_y = max(0, y - 1)
        down_y = min(height - 1, y + 1)
        for x in range(width):
            left_x = max(0, x - 1)
            right_x = min(width - 1, x + 1)
            center = source_pixels[x, y]
            up = source_pixels[x, up_y]
            left = source_pixels[left_x, y]
            right = source_pixels[right_x, y]
            down = source_pixels[x, down_y]

            if up != down and left != right:
                top_left = left if left == up else center
                top_right = right if up == right else center
                bottom_left = left if left == down else center
                bottom_right = right if down == right else center
            else:
                top_left = top_right = bottom_left = bottom_right = center

            output_x = x * 2
            output_y = y * 2
            result_pixels[output_x, output_y] = top_left
            result_pixels[output_x + 1, output_y] = top_right
            result_pixels[output_x, output_y + 1] = bottom_left
            result_pixels[output_x + 1, output_y + 1] = bottom_right

    return result


def premultiplied_resize(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    if image.size == size:
        return image.convert("RGBA")
    # Pillow's RGBa mode stores premultiplied color channels. Resampling in this
    # mode avoids dark fringes around transparent HUD and sprite edges.
    premultiplied = image.convert("RGBA").convert("RGBa")
    resized = premultiplied.resize(size, Image.Resampling.LANCZOS)
    return resized.convert("RGBA")


def edge_pad_to_minimum(
    image: Image.Image,
    minimum: int,
) -> tuple[Image.Image, tuple[int, int, int, int]]:
    source = image.convert("RGBA")
    target_width = max(source.width, minimum)
    target_height = max(source.height, minimum)
    left = (target_width - source.width) // 2
    top = (target_height - source.height) // 2
    right = target_width - source.width - left
    bottom = target_height - source.height - top
    if left == 0 and top == 0 and right == 0 and bottom == 0:
        return source, (0, 0, 0, 0)

    padded = Image.new("RGBA", (target_width, target_height))
    padded.paste(source, (left, top))
    if top:
        top_edge = source.crop((0, 0, source.width, 1)).resize(
            (source.width, top), Image.Resampling.NEAREST
        )
        padded.paste(top_edge, (left, 0))
    if bottom:
        bottom_edge = source.crop((0, source.height - 1, source.width, source.height)).resize(
            (source.width, bottom), Image.Resampling.NEAREST
        )
        padded.paste(bottom_edge, (left, top + source.height))
    if left:
        left_edge = source.crop((0, 0, 1, source.height)).resize(
            (left, source.height), Image.Resampling.NEAREST
        )
        padded.paste(left_edge, (0, top))
    if right:
        right_edge = source.crop((source.width - 1, 0, source.width, source.height)).resize(
            (right, source.height), Image.Resampling.NEAREST
        )
        padded.paste(right_edge, (left + source.width, top))

    if left and top:
        padded.paste(source.getpixel((0, 0)), (0, 0, left, top))
    if right and top:
        padded.paste(source.getpixel((source.width - 1, 0)), (left + source.width, 0, target_width, top))
    if left and bottom:
        padded.paste(source.getpixel((0, source.height - 1)), (0, top + source.height, left, target_height))
    if right and bottom:
        padded.paste(
            source.getpixel((source.width - 1, source.height - 1)),
            (left + source.width, top + source.height, target_width, target_height),
        )
    return padded, (left, top, right, bottom)


def edge_aware_resize(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    supersample_size = (size[0] * 2, size[1] * 2)
    work = image.convert("RGBA")
    while work.width < supersample_size[0] or work.height < supersample_size[1]:
        work = scale2x(work)
    if work.size != supersample_size:
        work = work.resize(supersample_size, Image.Resampling.NEAREST)
    return premultiplied_resize(work, size)


def sharpen(image: Image.Image, preset_name: str, mode: str) -> Image.Image:
    preset = PRESETS[preset_name]
    prefix = "edge" if mode == "edge-aa" else "texture"
    alpha = image.getchannel("A")
    rgb = image.convert("RGB").filter(
        ImageFilter.UnsharpMask(
            radius=float(preset[f"{prefix}_radius"]),
            percent=int(preset[f"{prefix}_percent"]),
            threshold=int(preset[f"{prefix}_threshold"]),
        )
    )
    rgb.putalpha(alpha)
    return rgb


def remaster_texture(
    image: Image.Image,
    size: tuple[int, int],
    mode: str,
    preset: str,
) -> Image.Image:
    if mode == "edge-aa":
        resized = edge_aware_resize(image, size)
    else:
        resized = premultiplied_resize(image, size)
    return sharpen(resized, preset, mode)


def select_evenly(entries: Sequence[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    if count <= 0 or not entries:
        return []
    ordered = sorted(
        entries,
        key=lambda entry: (
            int(entry["source_width"]) * int(entry["source_height"]),
            str(entry["hash"]),
        ),
    )
    if len(ordered) <= count:
        return list(ordered)
    if count == 1:
        return [ordered[len(ordered) // 2]]
    indices = {
        int(round(index * (len(ordered) - 1) / (count - 1)))
        for index in range(count)
    }
    return [ordered[index] for index in sorted(indices)]


def checkerboard(size: tuple[int, int], cell: int = 12) -> Image.Image:
    background = Image.new("RGBA", size, (42, 45, 52, 255))
    draw = ImageDraw.Draw(background)
    alternate = (67, 71, 80, 255)
    for y in range(0, size[1], cell):
        for x in range(0, size[0], cell):
            if ((x // cell) + (y // cell)) % 2:
                draw.rectangle((x, y, min(x + cell - 1, size[0]), min(y + cell - 1, size[1])), fill=alternate)
    return background


def contain(image: Image.Image, size: tuple[int, int], resample: Image.Resampling) -> Image.Image:
    copy = image.copy()
    copy.thumbnail(size, resample)
    return copy


def make_preview(
    entries: Sequence[dict[str, Any]],
    dump_dir: Path,
    output_dir: Path,
    preview_count: int,
) -> Path | None:
    generated = [entry for entry in entries if entry.get("status") == "generated"]
    groups = {
        mode: [entry for entry in generated if entry.get("mode") == mode]
        for mode in sorted({str(entry.get("mode")) for entry in generated})
    }
    selected: list[dict[str, Any]] = []
    if groups and preview_count > 0:
        base_count, remainder = divmod(preview_count, len(groups))
        for index, group in enumerate(groups.values()):
            requested = base_count + (1 if index < remainder else 0)
            selected.extend(select_evenly(group, requested))
    if not selected:
        return None

    columns = 3
    tile_width = 500
    tile_height = 245
    rows = math.ceil(len(selected) / columns)
    sheet = Image.new("RGBA", (columns * tile_width, rows * tile_height), (20, 22, 27, 255))
    draw = ImageDraw.Draw(sheet)
    draw_options = {"fill": (232, 235, 241, 255)}

    for index, entry in enumerate(selected):
        column = index % columns
        row = index // columns
        origin_x = column * tile_width
        origin_y = row * tile_height
        source_path = dump_dir / str(entry["source_file"])
        output_path = output_dir / str(entry["output_file"])
        with Image.open(source_path) as source_file:
            source = source_file.convert("RGBA")
        with Image.open(output_path) as output_file:
            output = output_file.convert("RGBA")

        label = (
            f"{entry['hash'][:8]}  {entry['mode']}  "
            f"{entry['source_width']}x{entry['source_height']} -> "
            f"{entry['output_width']}x{entry['output_height']}"
        )
        draw.text((origin_x + 10, origin_y + 8), label, **draw_options)
        draw.text((origin_x + 12, origin_y + 29), "Original", fill=(175, 181, 191, 255))
        draw.text((origin_x + 254, origin_y + 29), "HD result", fill=(175, 181, 191, 255))

        left_panel = checkerboard((228, 190))
        right_panel = checkerboard((228, 190))
        source_preview = contain(source, (212, 174), Image.Resampling.NEAREST)
        output_preview = contain(output, (212, 174), Image.Resampling.LANCZOS)
        left_panel.alpha_composite(
            source_preview,
            ((left_panel.width - source_preview.width) // 2, (left_panel.height - source_preview.height) // 2),
        )
        right_panel.alpha_composite(
            output_preview,
            ((right_panel.width - output_preview.width) // 2, (right_panel.height - output_preview.height) // 2),
        )
        sheet.alpha_composite(left_panel, (origin_x + 10, origin_y + 48))
        sheet.alpha_composite(right_panel, (origin_x + 252, origin_y + 48))

    preview_path = output_dir / PREVIEW_NAME
    atomic_png(sheet, preview_path, {"OpenXG2.Preview": "HD texture pack before/after"})
    return preview_path


def write_csv(path: Path, entries: Sequence[dict[str, Any]]) -> None:
    fields = [
        "hash",
        "source_file",
        "source_width",
        "source_height",
        "output_file",
        "output_width",
        "output_height",
        "effective_scale",
        "mode",
        "backend",
        "ai_model",
        "alpha",
        "unique_colors",
        "status",
        "reason",
        "source_sha256",
        "output_sha256",
    ]
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(entries)
    os.replace(temporary, path)


def verify_manifest(manifest_path: Path, quiet: bool = False) -> dict[str, Any]:
    if not manifest_path.is_file():
        raise RuntimeError(f"manifest was not found: {manifest_path}")
    with manifest_path.open("r", encoding="utf-8") as stream:
        manifest = json.load(stream)

    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise RuntimeError(f"unsupported manifest schema in {manifest_path}")
    output_dir = Path(manifest["output_dir"])
    dump_dir = Path(manifest["dump_dir"])
    max_dimension = int(manifest["max_dimension"])
    seen_hashes: set[str] = set()
    errors: list[str] = []
    generated_count = 0
    total_rgba_bytes = 0

    for entry in manifest.get("entries", []):
        if entry.get("status") != "generated":
            continue
        generated_count += 1
        texture_hash = str(entry.get("hash", "")).lower()
        output_name = str(entry.get("output_file", ""))
        output_match = OUTPUT_PATTERN.fullmatch(output_name)
        if not output_match or output_match.group("hash").lower() != texture_hash:
            errors.append(f"bad output name for {texture_hash}: {output_name}")
            continue
        if texture_hash in seen_hashes:
            errors.append(f"duplicate generated hash: {texture_hash}")
            continue
        seen_hashes.add(texture_hash)

        source_path = dump_dir / str(entry.get("source_file", ""))
        output_path = output_dir / output_name
        if not source_path.is_file():
            errors.append(f"missing source: {source_path}")
        else:
            try:
                source_hash, source_width, source_height = parse_dump_name(source_path)
                if source_hash != texture_hash:
                    errors.append(f"source hash mismatch for {output_name}")
                if (source_width, source_height) != (
                    int(entry["source_width"]),
                    int(entry["source_height"]),
                ):
                    errors.append(f"source dimensions changed for {output_name}")
                if sha256_file(source_path) != entry.get("source_sha256"):
                    errors.append(f"source checksum changed for {output_name}")
            except Exception as error:
                errors.append(f"invalid source record for {output_name}: {error}")
        if not output_path.is_file():
            errors.append(f"missing output: {output_path}")
            continue

        try:
            with Image.open(output_path) as check:
                check.verify()
            with Image.open(output_path) as check:
                actual_size = check.size
                actual_format = check.format
                actual_mode = check.mode
                check.load()
                output_alpha = alpha_kind(check.convert("RGBA"))
        except Exception as error:
            errors.append(f"invalid PNG {output_name}: {error}")
            continue

        expected_size = (int(entry["output_width"]), int(entry["output_height"]))
        if actual_format != "PNG":
            errors.append(f"wrong format for {output_name}: {actual_format}")
        if actual_mode != "RGBA":
            errors.append(f"alpha channel missing from {output_name}: mode={actual_mode}")
        source_alpha = str(entry.get("alpha", ""))
        if source_alpha == "opaque" and output_alpha != "opaque":
            errors.append(f"opaque source gained transparency in {output_name}")
        if source_alpha in ("binary", "graded") and output_alpha == "opaque":
            errors.append(f"source transparency was lost in {output_name}")
        if actual_size != expected_size:
            errors.append(f"wrong size for {output_name}: {actual_size} != {expected_size}")
        if max(actual_size) > max_dimension:
            errors.append(f"runtime limit exceeded by {output_name}: {actual_size}")
        actual_sha256 = sha256_file(output_path)
        if actual_sha256 != entry.get("output_sha256"):
            errors.append(f"checksum mismatch for {output_name}")
        total_rgba_bytes += actual_size[0] * actual_size[1] * 4

    expected_count = int(manifest.get("summary", {}).get("generated", generated_count))
    if generated_count != expected_count:
        errors.append(f"generated count mismatch: entries={generated_count}, summary={expected_count}")
    if generated_count == 0:
        errors.append("manifest contains no generated textures")
    if errors:
        details = "\n".join(f"  - {error}" for error in errors[:30])
        if len(errors) > 30:
            details += f"\n  - ... and {len(errors) - 30} more"
        raise RuntimeError(f"HD texture-pack verification failed:\n{details}")

    result = {
        "generated": generated_count,
        "estimated_rgba_bytes": total_rgba_bytes,
        "max_dimension": max_dimension,
    }
    if not quiet:
        print(
            f"VERIFIED {generated_count} HD textures; "
            f"estimated GPU upload {total_rgba_bytes / (1024 * 1024):.1f} MiB; "
            f"maximum dimension {max_dimension}."
        )
    return result


def run_ai_batch(
    executable: Path,
    model_path: Path,
    input_dir: Path,
    output_dir: Path,
    model_name: str,
    scale: int,
    gpu_id: int,
    threads: str,
    batch_size: int,
) -> None:
    input_files = sorted(input_dir.glob("*.png"))
    if not input_files:
        return
    output_dir.mkdir(parents=True, exist_ok=True)
    error_markers = (
        "vkqueuesubmit failed",
        "vkwaitforfences failed",
        "vkallocatememory failed",
        "vkcreatedevice failed",
        "device lost",
    )
    chunk_count = math.ceil(len(input_files) / batch_size)
    print(
        f"Running {model_name} on {len(input_files)} textures in {chunk_count} verified chunks...",
        flush=True,
    )
    for chunk_index, offset in enumerate(range(0, len(input_files), batch_size), start=1):
        chunk_files = input_files[offset : offset + batch_size]
        chunk_input = input_dir.parent / f"{input_dir.name}-chunk-{chunk_index:04d}"
        chunk_output = input_dir.parent / f"{output_dir.name}-chunk-{chunk_index:04d}"
        chunk_input.mkdir(parents=True, exist_ok=True)
        chunk_output.mkdir(parents=True, exist_ok=True)
        for source in chunk_files:
            shutil.copyfile(source, chunk_input / source.name)

        command = [
            str(executable),
            "-i",
            str(chunk_input),
            "-o",
            str(chunk_output),
            "-m",
            str(model_path),
            "-n",
            model_name,
            "-s",
            str(scale),
            "-t",
            "0",
            "-g",
            str(gpu_id),
            "-j",
            threads,
            "-f",
            "png",
        ]
        result = subprocess.run(
            command,
            cwd=executable.parent,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
        diagnostic = result.stdout or ""
        lowered_diagnostic = diagnostic.lower()
        detected_error = next(
            (marker for marker in error_markers if marker in lowered_diagnostic),
            None,
        )
        if result.returncode != 0 or detected_error:
            tail = "\n".join(diagnostic.splitlines()[-30:])
            reason = f"exit code {result.returncode}"
            if detected_error:
                reason += f", reported '{detected_error}'"
            raise RuntimeError(f"{model_name} failed in chunk {chunk_index}: {reason}\n{tail}")

        for source in chunk_files:
            generated = chunk_output / source.name
            if not generated.is_file():
                raise RuntimeError(
                    f"{model_name} returned success but did not produce {source.name}"
                )
            shutil.copyfile(generated, output_dir / source.name)
        print(
            f"Completed {model_name} chunk {chunk_index}/{chunk_count} "
            f"({min(offset + len(chunk_files), len(input_files))}/{len(input_files)} textures).",
            flush=True,
        )


def build_ai_pack(
    args: argparse.Namespace,
    dump_dir: Path,
    output_dir: Path,
    dump_files: Sequence[Path],
) -> int:
    if args.ai_executable is None or args.ai_model_path is None:
        raise RuntimeError("Real-ESRGAN requires --ai-executable and --ai-model-path")
    executable = args.ai_executable.resolve()
    model_path = args.ai_model_path.resolve()
    if not executable.is_file():
        raise RuntimeError(f"Real-ESRGAN executable was not found: {executable}")
    if not model_path.is_dir():
        raise RuntimeError(f"Real-ESRGAN model directory was not found: {model_path}")
    if args.scale != 4:
        raise RuntimeError("the pinned Real-ESRGAN x4 models require --scale 4")

    required_models = {
        "ai-line": "realesrgan-x4plus-anime",
        "ai-general": "realesrgan-x4plus",
    }
    for model_name in required_models.values():
        for extension in (".bin", ".param"):
            model_file = model_path / f"{model_name}{extension}"
            if not model_file.is_file():
                raise RuntimeError(f"required Real-ESRGAN model was not found: {model_file}")

    entries: list[dict[str, Any]] = []
    sources: dict[str, Path] = {}
    seen_hashes: set[str] = set()
    with tempfile.TemporaryDirectory(prefix="openxg2-ai-") as temporary_name:
        temporary = Path(temporary_name)
        input_dirs = {
            "ai-line": temporary / "input-line",
            "ai-general": temporary / "input-general",
        }
        output_dirs = {
            "ai-line": temporary / "output-line",
            "ai-general": temporary / "output-general",
        }
        for directory in input_dirs.values():
            directory.mkdir(parents=True, exist_ok=True)

        for index, source_path in enumerate(dump_files, start=1):
            entry: dict[str, Any] = {
                "hash": "",
                "source_file": source_path.name,
                "source_width": 0,
                "source_height": 0,
                "output_file": "",
                "output_width": 0,
                "output_height": 0,
                "effective_scale": 0.0,
                "mode": "",
                "backend": "real-esrgan-ncnn-vulkan",
                "ai_model": "",
                "ai_padding": [0, 0, 0, 0],
                "alpha": "",
                "unique_colors": None,
                "status": "error",
                "reason": "",
                "source_sha256": "",
                "output_sha256": "",
            }
            try:
                texture_hash, filename_width, filename_height = parse_dump_name(source_path)
                entry["hash"] = texture_hash
                entry["source_sha256"] = sha256_file(source_path)
                if texture_hash in seen_hashes:
                    raise RuntimeError(f"duplicate texture hash {texture_hash}")
                seen_hashes.add(texture_hash)
                with Image.open(source_path) as source_file:
                    source_file.load()
                    source = source_file.convert("RGBA")
                if source.size != (filename_width, filename_height):
                    raise RuntimeError(
                        f"filename says {filename_width}x{filename_height}, PNG is {source.width}x{source.height}"
                    )

                entry["source_width"] = source.width
                entry["source_height"] = source.height
                entry["alpha"] = alpha_kind(source)
                entry["unique_colors"] = unique_color_count(source)
                reason = blank_reason(source)
                if reason:
                    entry["status"] = "skipped"
                    entry["reason"] = reason
                else:
                    deterministic_mode = choose_mode(
                        source.width,
                        source.height,
                        str(entry["alpha"]),
                        entry["unique_colors"],
                    )
                    if args.ai_strategy == "general":
                        mode = "ai-general"
                    elif args.ai_strategy == "line":
                        mode = "ai-line"
                    else:
                        mode = "ai-line" if deterministic_mode == "edge-aa" else "ai-general"
                    output_width, output_height, effective_scale = target_size(
                        source.width,
                        source.height,
                        args.scale,
                        args.max_dimension,
                    )
                    output_name = f"{texture_hash}.png"
                    entry.update(
                        {
                            "output_file": output_name,
                            "output_width": output_width,
                            "output_height": output_height,
                            "effective_scale": round(effective_scale, 6),
                            "mode": mode,
                            "ai_model": required_models[mode],
                            "status": "prepared",
                        }
                    )
                    ai_input, padding = edge_pad_to_minimum(source, args.ai_min_input)
                    entry["ai_padding"] = list(padding)
                    atomic_png(ai_input, input_dirs[mode] / output_name)
                    sources[texture_hash] = source_path
            except Exception as error:
                entry["status"] = "error"
                entry["reason"] = str(error)
            entries.append(entry)
            if index % 50 == 0 or index == len(dump_files):
                print(f"Prepared {index}/{len(dump_files)} texture dumps for AI...", flush=True)

        run_ai_batch(
            executable,
            model_path,
            input_dirs["ai-line"],
            output_dirs["ai-line"],
            required_models["ai-line"],
            args.scale,
            args.ai_gpu,
            args.ai_threads,
            args.ai_batch_size,
        )
        run_ai_batch(
            executable,
            model_path,
            input_dirs["ai-general"],
            output_dirs["ai-general"],
            required_models["ai-general"],
            args.scale,
            args.ai_gpu,
            args.ai_threads,
            args.ai_batch_size,
        )

        prepared = [entry for entry in entries if entry.get("status") == "prepared"]
        for index, entry in enumerate(prepared, start=1):
            try:
                texture_hash = str(entry["hash"])
                source_path = sources[texture_hash]
                ai_path = output_dirs[str(entry["mode"])] / str(entry["output_file"])
                if not ai_path.is_file():
                    raise RuntimeError(f"Real-ESRGAN did not produce {ai_path.name}")
                with Image.open(source_path) as source_file:
                    source = source_file.convert("RGBA")
                    source.load()
                with Image.open(ai_path) as ai_file:
                    ai_result = ai_file.convert("RGBA")
                    ai_result.load()
                left, top, right, bottom = (
                    int(value) for value in entry.get("ai_padding", [0, 0, 0, 0])
                )
                if left or top or right or bottom:
                    ai_result = ai_result.crop(
                        (
                            left * args.scale,
                            top * args.scale,
                            ai_result.width - right * args.scale,
                            ai_result.height - bottom * args.scale,
                        )
                    )
                expected_size = (int(entry["output_width"]), int(entry["output_height"]))
                if ai_result.size != expected_size:
                    ai_result = premultiplied_resize(ai_result, expected_size)

                # The network restores color detail. Keep transparency tied to
                # the original asset so an AI artifact cannot change HUD shape.
                if entry["alpha"] == "opaque":
                    ai_result.putalpha(Image.new("L", expected_size, 255))
                else:
                    restored_alpha = premultiplied_resize(source, expected_size).getchannel("A")
                    ai_result.putalpha(restored_alpha)

                output_path = output_dir / str(entry["output_file"])
                atomic_png(
                    ai_result,
                    output_path,
                    {
                        "OpenXG2.SourceHash": texture_hash,
                        "OpenXG2.SourceFile": str(entry["source_file"]),
                        "OpenXG2.Backend": "real-esrgan-ncnn-vulkan",
                        "OpenXG2.Model": str(entry["ai_model"]),
                        "OpenXG2.Scale": str(entry["effective_scale"]),
                        "Software": f"OpenXG2 HD builder; Pillow {PILLOW_VERSION}",
                    },
                )
                entry["status"] = "generated"
                entry["output_sha256"] = sha256_file(output_path)
            except Exception as error:
                entry["status"] = "error"
                entry["reason"] = str(error)
            if index % 50 == 0 or index == len(prepared):
                print(f"Finalized {index}/{len(prepared)} AI textures...", flush=True)

    statuses = Counter(str(entry["status"]) for entry in entries)
    modes = Counter(
        str(entry["mode"])
        for entry in entries
        if entry.get("status") == "generated"
    )
    generated_entries = [entry for entry in entries if entry.get("status") == "generated"]
    estimated_rgba_bytes = sum(
        int(entry["output_width"]) * int(entry["output_height"]) * 4
        for entry in generated_entries
    )
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": utc_now(),
        "generator": "OpenXG2 HD texture pack builder",
        "backend": "real-esrgan-ncnn-vulkan",
        "pillow_version": PILLOW_VERSION,
        "dump_dir": str(dump_dir),
        "output_dir": str(output_dir),
        "requested_scale": args.scale,
        "max_dimension": args.max_dimension,
        "ai": {
            "strategy": args.ai_strategy,
            "executable": str(executable),
            "executable_sha256": sha256_file(executable),
            "model_path": str(model_path),
            "line_model": required_models["ai-line"],
            "general_model": required_models["ai-general"],
            "gpu_id": args.ai_gpu,
            "threads": args.ai_threads,
            "batch_size": args.ai_batch_size,
            "minimum_input_dimension": args.ai_min_input,
        },
        "summary": {
            "source_dumps": len(dump_files),
            "generated": statuses["generated"],
            "skipped": statuses["skipped"],
            "errors": statuses["error"],
            "ai_line": modes["ai-line"],
            "ai_general": modes["ai-general"],
            "estimated_rgba_bytes": estimated_rgba_bytes,
        },
        "entries": entries,
    }
    manifest_path = output_dir / MANIFEST_NAME
    atomic_json(manifest_path, manifest)
    write_csv(output_dir / CSV_NAME, entries)
    preview_path = make_preview(entries, dump_dir, output_dir, args.preview_count)

    print(
        f"Generated {statuses['generated']} AI replacements "
        f"({modes['ai-line']} line-art, {modes['ai-general']} general); "
        f"skipped {statuses['skipped']}; errors {statuses['error']}."
    )
    print(f"Manifest: {manifest_path}")
    if preview_path:
        print(f"Preview: {preview_path}")
    verify_manifest(manifest_path)
    if statuses["error"]:
        return 2
    return 0


def build_pack(args: argparse.Namespace) -> int:
    dump_dir = args.dump_dir.resolve()
    output_dir = args.output_dir.resolve()
    if not dump_dir.is_dir():
        raise RuntimeError(f"texture dump directory was not found: {dump_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)

    dump_files = sorted(path for path in dump_dir.glob("*.png") if path.is_file())
    if not dump_files:
        raise RuntimeError(f"no PNG texture dumps were found in {dump_dir}")
    if args.backend == "real-esrgan":
        return build_ai_pack(args, dump_dir, output_dir, dump_files)

    entries: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()
    for index, source_path in enumerate(dump_files, start=1):
        entry: dict[str, Any] = {
            "hash": "",
            "source_file": source_path.name,
            "source_width": 0,
            "source_height": 0,
            "output_file": "",
            "output_width": 0,
            "output_height": 0,
            "effective_scale": 0.0,
            "mode": "",
            "backend": "deterministic",
            "ai_model": "",
            "alpha": "",
            "unique_colors": None,
            "status": "error",
            "reason": "",
            "source_sha256": "",
            "output_sha256": "",
        }
        try:
            texture_hash, filename_width, filename_height = parse_dump_name(source_path)
            entry["hash"] = texture_hash
            entry["source_sha256"] = sha256_file(source_path)
            if texture_hash in seen_hashes:
                raise RuntimeError(f"duplicate texture hash {texture_hash}")
            seen_hashes.add(texture_hash)

            with Image.open(source_path) as source_file:
                source_file.load()
                source = source_file.convert("RGBA")
            if source.size != (filename_width, filename_height):
                raise RuntimeError(
                    f"filename says {filename_width}x{filename_height}, PNG is {source.width}x{source.height}"
                )

            entry["source_width"] = source.width
            entry["source_height"] = source.height
            entry["alpha"] = alpha_kind(source)
            entry["unique_colors"] = unique_color_count(source)
            reason = blank_reason(source)
            if reason:
                entry["status"] = "skipped"
                entry["reason"] = reason
            else:
                output_width, output_height, effective_scale = target_size(
                    source.width,
                    source.height,
                    args.scale,
                    args.max_dimension,
                )
                mode = choose_mode(
                    source.width,
                    source.height,
                    str(entry["alpha"]),
                    entry["unique_colors"],
                )
                output = remaster_texture(
                    source,
                    (output_width, output_height),
                    mode,
                    args.preset,
                )
                output_name = f"{texture_hash}.png"
                output_path = output_dir / output_name
                atomic_png(
                    output,
                    output_path,
                    {
                        "OpenXG2.SourceHash": texture_hash,
                        "OpenXG2.SourceFile": source_path.name,
                        "OpenXG2.Preset": args.preset,
                        "OpenXG2.Mode": mode,
                        "OpenXG2.Scale": f"{effective_scale:.6f}",
                        "Software": f"OpenXG2 HD builder; Pillow {PILLOW_VERSION}",
                    },
                )
                entry.update(
                    {
                        "output_file": output_name,
                        "output_width": output_width,
                        "output_height": output_height,
                        "effective_scale": round(effective_scale, 6),
                        "mode": mode,
                        "status": "generated",
                        "output_sha256": sha256_file(output_path),
                    }
                )
        except Exception as error:
            entry["status"] = "error"
            entry["reason"] = str(error)
        entries.append(entry)
        if index % 50 == 0 or index == len(dump_files):
            print(f"Processed {index}/{len(dump_files)} texture dumps...", flush=True)

    statuses = Counter(str(entry["status"]) for entry in entries)
    modes = Counter(
        str(entry["mode"])
        for entry in entries
        if entry.get("status") == "generated"
    )
    generated_entries = [entry for entry in entries if entry.get("status") == "generated"]
    estimated_rgba_bytes = sum(
        int(entry["output_width"]) * int(entry["output_height"]) * 4
        for entry in generated_entries
    )
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": utc_now(),
        "generator": "OpenXG2 HD texture pack builder",
        "backend": "deterministic",
        "pillow_version": PILLOW_VERSION,
        "dump_dir": str(dump_dir),
        "output_dir": str(output_dir),
        "preset": args.preset,
        "requested_scale": args.scale,
        "max_dimension": args.max_dimension,
        "summary": {
            "source_dumps": len(dump_files),
            "generated": statuses["generated"],
            "skipped": statuses["skipped"],
            "errors": statuses["error"],
            "edge_aa": modes["edge-aa"],
            "lanczos_aa": modes["lanczos-aa"],
            "estimated_rgba_bytes": estimated_rgba_bytes,
        },
        "entries": entries,
    }
    manifest_path = output_dir / MANIFEST_NAME
    atomic_json(manifest_path, manifest)
    write_csv(output_dir / CSV_NAME, entries)
    preview_path = make_preview(entries, dump_dir, output_dir, args.preview_count)

    print(
        f"Generated {statuses['generated']} replacements "
        f"({modes['edge-aa']} edge-AA, {modes['lanczos-aa']} Lanczos-AA); "
        f"skipped {statuses['skipped']}; errors {statuses['error']}."
    )
    print(f"Manifest: {manifest_path}")
    if preview_path:
        print(f"Preview: {preview_path}")
    verify_manifest(manifest_path)
    if statuses["error"]:
        return 2
    return 0


def atomic_copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        prefix=destination.stem + "-",
        suffix=".tmp",
        dir=destination.parent,
        delete=False,
    ) as temporary:
        temporary_path = Path(temporary.name)
    try:
        shutil.copyfile(source, temporary_path)
        os.replace(temporary_path, destination)
    finally:
        temporary_path.unlink(missing_ok=True)


def install_pack(args: argparse.Namespace) -> int:
    manifest_path = args.manifest.resolve()
    verify_manifest(manifest_path)
    with manifest_path.open("r", encoding="utf-8") as stream:
        manifest = json.load(stream)

    output_dir = Path(manifest["output_dir"])
    replacement_dir = args.replacement_dir.resolve()
    replacement_dir.mkdir(parents=True, exist_ok=True)
    install_manifest_path = replacement_dir.parent / INSTALL_MANIFEST_NAME
    previous: dict[str, Any] = {}
    if install_manifest_path.is_file():
        with install_manifest_path.open("r", encoding="utf-8") as stream:
            previous_manifest = json.load(stream)
        previous = {
            str(entry["output_file"]): entry
            for entry in previous_manifest.get("entries", [])
            if entry.get("output_file")
        }

    generated = {
        str(entry["output_file"]): entry
        for entry in manifest.get("entries", [])
        if entry.get("status") == "generated"
    }
    removed: list[str] = []
    preserved_stale: list[str] = []
    for output_name, old_entry in previous.items():
        if output_name in generated:
            continue
        destination = replacement_dir / output_name
        if not destination.is_file():
            continue
        if sha256_file(destination) == old_entry.get("output_sha256"):
            destination.unlink()
            removed.append(output_name)
        else:
            preserved_stale.append(output_name)

    installed: list[dict[str, Any]] = []
    conflicts: list[str] = []
    unchanged = 0
    for output_name, entry in sorted(generated.items()):
        source = output_dir / output_name
        destination = replacement_dir / output_name
        expected_sha256 = str(entry["output_sha256"])
        can_replace = not destination.exists()
        if destination.is_file():
            current_sha256 = sha256_file(destination)
            if current_sha256 == expected_sha256:
                unchanged += 1
                can_replace = False
            elif args.force:
                can_replace = True
            elif output_name in previous and current_sha256 == previous[output_name].get("output_sha256"):
                can_replace = True
            else:
                conflicts.append(output_name)
                continue
        if can_replace:
            atomic_copy(source, destination)
        installed.append(
            {
                "hash": entry["hash"],
                "output_file": output_name,
                "output_sha256": expected_sha256,
                "output_width": entry["output_width"],
                "output_height": entry["output_height"],
                "mode": entry["mode"],
            }
        )

    install_manifest = {
        "schema_version": SCHEMA_VERSION,
        "installed_at": utc_now(),
        "source_manifest": str(manifest_path),
        "source_manifest_sha256": sha256_file(manifest_path),
        "replacement_dir": str(replacement_dir),
        "summary": {
            "installed_or_managed": len(installed),
            "unchanged": unchanged,
            "conflicts_preserved": len(conflicts),
            "stale_removed": len(removed),
            "modified_stale_preserved": len(preserved_stale),
        },
        "conflicts": conflicts,
        "modified_stale_preserved": preserved_stale,
        "entries": installed,
    }
    atomic_json(install_manifest_path, install_manifest)
    print(
        f"Installed/managed {len(installed)} HD replacements in {replacement_dir}; "
        f"preserved {len(conflicts)} custom conflicts."
    )
    print(f"Install manifest: {install_manifest_path}")
    if conflicts:
        print("Custom replacements were preserved for: " + ", ".join(conflicts[:12]))
        if len(conflicts) > 12:
            print(f"... and {len(conflicts) - 12} more")
    return 0


def path_argument(value: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(value)))


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser("build", help="Generate and verify an HD pack")
    build.add_argument("--dump-dir", type=path_argument, required=True)
    build.add_argument("--output-dir", type=path_argument, required=True)
    build.add_argument("--scale", type=int, choices=(2, 4, 8), default=4)
    build.add_argument("--max-dimension", type=int, default=2048)
    build.add_argument("--preset", choices=tuple(PRESETS), default="sharp-aa")
    build.add_argument("--preview-count", type=int, default=18)
    build.add_argument("--backend", choices=("deterministic", "real-esrgan"), default="deterministic")
    build.add_argument("--ai-executable", type=path_argument)
    build.add_argument("--ai-model-path", type=path_argument)
    build.add_argument("--ai-strategy", choices=("hybrid", "general", "line"), default="hybrid")
    build.add_argument("--ai-gpu", type=int, default=0)
    build.add_argument("--ai-threads", default="1:2:2")
    build.add_argument("--ai-batch-size", type=int, default=16)
    build.add_argument("--ai-min-input", type=int, default=32)
    build.set_defaults(handler=build_pack)

    verify = subparsers.add_parser("verify", help="Verify every PNG in a generated manifest")
    verify.add_argument("--manifest", type=path_argument, required=True)
    verify.set_defaults(handler=lambda args: (verify_manifest(args.manifest.resolve()), 0)[1])

    install = subparsers.add_parser("install", help="Install a verified pack without erasing custom replacements")
    install.add_argument("--manifest", type=path_argument, required=True)
    install.add_argument("--replacement-dir", type=path_argument, required=True)
    install.add_argument("--force", action="store_true", help="Overwrite conflicting hand-made replacements")
    install.set_defaults(handler=install_pack)
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if getattr(args, "max_dimension", 2048) < 1:
        parser.error("--max-dimension must be positive")
    if getattr(args, "preview_count", 18) < 0:
        parser.error("--preview-count cannot be negative")
    if getattr(args, "ai_batch_size", 16) < 1:
        parser.error("--ai-batch-size must be positive")
    if getattr(args, "ai_min_input", 32) < 1:
        parser.error("--ai-min-input must be positive")
    try:
        return int(args.handler(args))
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
