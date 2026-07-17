#!/usr/bin/env python3
"""Worklist-driven local-model upscaling for OpenXG2 source textures."""

from __future__ import annotations

import copy
import hashlib
import importlib
import json
import os
import re
import site
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import unquote

from PIL import Image, ImageEnhance, ImageFilter, ImageOps, PngImagePlugin

from build_hd_texture_pack import edge_pad_to_minimum, premultiplied_resize
from build_texture_browser import build_catalog, load_json


WORKLIST_SCHEMAS = {
    "openxg2.texture-worklist.v1",
    "openxg2.texture-worklist.v2",
}
SETTINGS_SCHEMA = "openxg2.texture-upscale-studio-settings.v1"
MANIFEST_SCHEMA = "openxg2.texture-upscale-run.v1"
TEST_PACK_SCHEMA = "openxg2.texture-test-pack.v1"
APPROVED_PACK_SCHEMA = "openxg2.texture-approved-pack.v1"
UNATTENDED_PLAN_SCHEMA = "openxg2.texture-upscale-plan.v1"
RUNTIME_HASH_PATTERN = re.compile(r"^[0-9a-f]{16}$")
RUNTIME_HASH_FILENAME_PATTERN = re.compile(r"^(?P<hash>[0-9a-f]{16})(?:_|$)", re.IGNORECASE)
ERROR_MARKERS = (
    "vkqueuesubmit failed",
    "vkwaitforfences failed",
    "vkallocatememory failed",
    "vkcreatedevice failed",
    "device lost",
    "failed to create pipeline",
)
VALID_WORK_STATUSES = {"pending", "queued", "done", "skip"}
VALID_REVIEW_STATUSES = {"pending", "approved", "rejected"}
PROFILE_IDS = (
    "track-environment",
    "vehicle-character",
    "ui-font",
    "source-review",
    "candidate-hold",
)


class UpscaleCancelled(RuntimeError):
    """Raised when the user stops a preview or queue run."""


@dataclass(frozen=True)
class TextureJob:
    id: str
    name: str
    image: str
    source_path: Path
    width: int
    height: int
    category: str
    profile_id: str
    disposition: str
    runtime_hash: str
    rgba_sha256: str
    work_status: str
    note: str
    runtime_observed: bool = False
    runtime_swept: bool = False
    runtime_ready: bool = False


@dataclass(frozen=True)
class WorklistLoadResult:
    schema: str
    path: Path
    extract_root: Path
    catalog_generated_at: str
    jobs: list[TextureJob]
    unresolved_ids: list[str]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def application_root() -> Path:
    """Return the repo root in development or the install root when frozen."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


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


def atomic_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="ascii", newline="\r\n") as stream:
        stream.write(value)
    os.replace(temporary, path)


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


def default_settings(repo_root: Path | None = None) -> dict[str, Any]:
    root = (repo_root or application_root()).resolve()
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    installed_model_root = root / "runtime" / "realesrgan-ncnn-vulkan"
    development_model_root = root / ".tools" / "realesrgan-ncnn-vulkan-20220424"
    model_root = installed_model_root if installed_model_root.is_dir() else development_model_root
    studio_data = local_app_data / "OpenXG2" / "texture_upscale_studio"
    pytorch_runtime = studio_data / "pytorch-runtime"
    return {
        "schema": SETTINGS_SCHEMA,
        "version": 1,
        "backend": {
            "executable": str(model_root / "realesrgan-ncnn-vulkan.exe"),
            "modelDirectory": str(model_root / "models"),
            "gpuId": 0,
            "threads": "1:2:2",
            "pytorchPython": str(pytorch_runtime / "Scripts" / "python.exe"),
            "pytorchModelDirectory": str(studio_data / "models"),
            "pytorchDevice": "cuda",
            "pytorchPrecision": "fp32",
            "pytorchTileOverlap": 16,
        },
        "outputRoot": str(local_app_data / "OpenXG2" / "texture_upscale_studio" / "runs"),
        "profiles": {
            "track-environment": {
                "enabled": True,
                "backend": "ncnn",
                "model": "realesrgan-x4plus",
                "scale": 4,
                "tileSize": 0,
                "tta": False,
                "minimumInput": 32,
                "maximumDimension": 2048,
                "aiStrength": 82,
                "baseResample": "lanczos",
                "preserveAlpha": True,
                "alphaResample": "lanczos",
                "sharpenPercent": 0,
                "sharpenRadius": 0.8,
                "sharpenThreshold": 2,
            },
            "vehicle-character": {
                "enabled": True,
                "backend": "ncnn",
                "model": "realesrgan-x4plus",
                "scale": 4,
                "tileSize": 0,
                "tta": False,
                "minimumInput": 32,
                "maximumDimension": 2048,
                "aiStrength": 88,
                "baseResample": "lanczos",
                "preserveAlpha": True,
                "alphaResample": "lanczos",
                "sharpenPercent": 0,
                "sharpenRadius": 0.8,
                "sharpenThreshold": 2,
            },
            "ui-font": {
                "enabled": True,
                "backend": "ncnn",
                "model": "realesrgan-x4plus-anime",
                "scale": 4,
                "tileSize": 0,
                "tta": False,
                "minimumInput": 32,
                "maximumDimension": 2048,
                "aiStrength": 62,
                "baseResample": "nearest",
                "preserveAlpha": True,
                "alphaResample": "nearest",
                "sharpenPercent": 0,
                "sharpenRadius": 0.7,
                "sharpenThreshold": 1,
            },
            "source-review": {
                "enabled": False,
                "backend": "ncnn",
                "model": "realesrgan-x4plus",
                "scale": 4,
                "tileSize": 0,
                "tta": False,
                "minimumInput": 32,
                "maximumDimension": 2048,
                "aiStrength": 75,
                "baseResample": "lanczos",
                "preserveAlpha": True,
                "alphaResample": "lanczos",
                "sharpenPercent": 0,
                "sharpenRadius": 0.8,
                "sharpenThreshold": 2,
            },
            "candidate-hold": {
                "enabled": False,
                "backend": "ncnn",
                "model": "realesrgan-x4plus",
                "scale": 4,
                "tileSize": 0,
                "tta": False,
                "minimumInput": 32,
                "maximumDimension": 2048,
                "aiStrength": 70,
                "baseResample": "nearest",
                "preserveAlpha": True,
                "alphaResample": "nearest",
                "sharpenPercent": 0,
                "sharpenRadius": 0.7,
                "sharpenThreshold": 1,
            },
        },
    }


def deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def validate_settings(settings: dict[str, Any]) -> None:
    if settings.get("schema") != SETTINGS_SCHEMA:
        raise ValueError("unsupported Texture Upscale Studio settings schema")
    backend = settings.get("backend", {})
    threads = str(backend.get("threads", ""))
    if not re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*:[1-9][0-9]*", threads):
        raise ValueError("thread counts must use load:process:save, for example 1:2:2")
    int(backend.get("gpuId", 0))
    pytorch_device = str(backend.get("pytorchDevice", ""))
    if not re.fullmatch(r"(?:cpu|cuda(?::[0-9]+)?)", pytorch_device):
        raise ValueError("PyTorch device must be cpu, cuda, or cuda:N")
    if str(backend.get("pytorchPrecision", "")) not in {"fp32", "bf16"}:
        raise ValueError("PyTorch precision must be fp32 or bf16")
    overlap = int(backend.get("pytorchTileOverlap", -1))
    if not 0 <= overlap <= 128:
        raise ValueError("PyTorch tile overlap must be from 0 through 128")
    profiles = settings.get("profiles", {})
    for profile_id in PROFILE_IDS:
        profile = profiles.get(profile_id)
        if not isinstance(profile, dict):
            raise ValueError(f"missing settings for profile {profile_id}")
        profile_backend = str(profile.get("backend", ""))
        if profile_backend not in {"ncnn", "pytorch"}:
            raise ValueError(f"{profile_id}: backend must be ncnn or pytorch")
        if not str(profile.get("model", "")).strip():
            raise ValueError(f"{profile_id}: model is required")
        if profile_backend == "pytorch" and bool(profile.get("tta")):
            raise ValueError(f"{profile_id}: TTA is not available for PyTorch models")
        scale = int(profile.get("scale", 0))
        if scale not in (2, 3, 4):
            raise ValueError(f"{profile_id}: scale must be 2, 3, or 4")
        tile_size = int(profile.get("tileSize", 0))
        if tile_size != 0 and tile_size < 32:
            raise ValueError(f"{profile_id}: tile size must be 0 or at least 32")
        if not 0 <= int(profile.get("aiStrength", -1)) <= 100:
            raise ValueError(f"{profile_id}: AI strength must be from 0 through 100")
        if not 0 <= int(profile.get("sharpenPercent", -1)) <= 300:
            raise ValueError(f"{profile_id}: sharpen percent must be from 0 through 300")
        if str(profile.get("baseResample")) not in {"lanczos", "nearest"}:
            raise ValueError(f"{profile_id}: unsupported base resampling mode")
        if str(profile.get("alphaResample")) not in {"lanczos", "nearest"}:
            raise ValueError(f"{profile_id}: unsupported alpha resampling mode")
        if int(profile.get("minimumInput", 0)) < 1:
            raise ValueError(f"{profile_id}: minimum input must be positive")
        if not 64 <= int(profile.get("maximumDimension", 0)) <= 8192:
            raise ValueError(f"{profile_id}: maximum dimension must be from 64 through 8192")


def load_settings(path: Path, repo_root: Path | None = None) -> dict[str, Any]:
    defaults = default_settings(repo_root)
    if not path.is_file():
        validate_settings(defaults)
        return defaults
    with path.open("r", encoding="utf-8") as stream:
        saved = json.load(stream)
    if not isinstance(saved, dict):
        raise ValueError(f"settings file is not a JSON object: {path}")
    merged = deep_merge(defaults, saved)
    merged["schema"] = SETTINGS_SCHEMA
    validate_settings(merged)
    return merged


def save_settings(path: Path, settings: dict[str, Any]) -> None:
    validate_settings(settings)
    atomic_json(path, settings)


def discover_models(model_directory: Path) -> list[str]:
    if not model_directory.is_dir():
        return []
    parameter_names = {path.stem for path in model_directory.glob("*.param") if path.is_file()}
    binary_names = {path.stem for path in model_directory.glob("*.bin") if path.is_file()}
    paired = parameter_names & binary_names
    models: set[str] = set()
    for name in paired:
        scale_variant = re.fullmatch(r"(.+)-x([234])", name)
        if scale_variant:
            base = scale_variant.group(1)
            if any(f"{base}-x{scale}" in paired for scale in (2, 3, 4)):
                models.add(base)
                continue
        models.add(name)
    return sorted(models, key=str.lower)


def discover_pytorch_models(model_directory: Path) -> list[str]:
    if not model_directory.is_dir():
        return []
    supported = {".pth", ".pt", ".ckpt", ".safetensors"}
    return sorted(
        {
            path.name
            for path in model_directory.iterdir()
            if path.is_file() and path.suffix.lower() in supported
        },
        key=str.lower,
    )


def normalize_catalog_file(value: str) -> Path | None:
    if not value:
        return None
    decoded = unquote(value)
    if re.match(r"^/[A-Za-z]:/", decoded):
        decoded = decoded[1:]
    path = Path(decoded)
    return path.resolve() if path.is_absolute() else None


def latest_extract_root() -> Path:
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    pointer = local_app_data / "OpenXG2" / "full_texture_extract_latest.txt"
    if not pointer.is_file():
        raise FileNotFoundError(f"latest texture extraction pointer was not found: {pointer}")
    value = pointer.read_text(encoding="utf-8-sig").strip()
    root = Path(value).resolve()
    if not (root / "texture-index.json").is_file():
        raise FileNotFoundError(f"texture index was not found below the latest extraction: {root}")
    return root


def worklist_extract_root(payload: dict[str, Any]) -> Path:
    catalog_file = normalize_catalog_file(str(payload.get("catalogFile", "")))
    if catalog_file and (catalog_file.parent / "texture-index.json").is_file():
        return catalog_file.parent
    return latest_extract_root()


def safe_source_path(extract_root: Path, relative: str) -> Path:
    candidate = (extract_root / relative).resolve()
    try:
        candidate.relative_to(extract_root.resolve())
    except ValueError as error:
        raise ValueError(f"texture source escapes the extraction root: {relative}") from error
    if not candidate.is_file():
        raise FileNotFoundError(f"texture source was not found: {candidate}")
    return candidate


def load_catalog_for_extract(extract_root: Path, profiles_path: Path) -> dict[str, Any]:
    index_path = extract_root / "texture-index.json"
    index = load_json(index_path)
    profiles = load_json(profiles_path)
    return build_catalog(index, profiles)


def resolve_legacy_item(item_id: str, catalog_items: list[dict[str, Any]]) -> dict[str, Any] | None:
    match = re.search(r"([0-9a-fA-F]{16})$", item_id)
    if not match:
        return None
    runtime_hash = match.group(1).lower()
    matches = [item for item in catalog_items if str(item.get("runtimeHash", "")).lower() == runtime_hash]
    return matches[0] if len(matches) == 1 else None


def load_worklist(
    path: Path,
    profiles_path: Path,
    extract_root_override: Path | None = None,
) -> WorklistLoadResult:
    worklist_path = path.resolve()
    with worklist_path.open("r", encoding="utf-8-sig") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict) or payload.get("schema") not in WORKLIST_SCHEMAS:
        raise ValueError("the selected JSON is not an OpenXG2 texture worklist")
    work = payload.get("work")
    if not isinstance(work, dict):
        raise ValueError("the texture worklist does not contain a work map")

    if extract_root_override is not None:
        extract_root = extract_root_override.resolve()
        if not (extract_root / "texture-index.json").is_file():
            raise FileNotFoundError(f"texture index was not found below the selected extraction: {extract_root}")
    else:
        extract_root = worklist_extract_root(payload)
    catalog = load_catalog_for_extract(extract_root, profiles_path)
    catalog_items = list(catalog.get("items", []))
    by_id = {str(item.get("id", "")): item for item in catalog_items}
    snapshots = {
        str(item.get("id", "")): item
        for item in payload.get("items", [])
        if isinstance(item, dict) and item.get("id")
    }

    jobs: list[TextureJob] = []
    unresolved: list[str] = []
    for item_id, work_value in work.items():
        if not isinstance(work_value, dict):
            unresolved.append(str(item_id))
            continue
        item = by_id.get(str(item_id)) or snapshots.get(str(item_id))
        if item is None:
            item = resolve_legacy_item(str(item_id), catalog_items)
        if item is None:
            unresolved.append(str(item_id))
            continue
        image = str(item.get("image", ""))
        try:
            source_path = safe_source_path(extract_root, image)
        except (FileNotFoundError, ValueError):
            unresolved.append(str(item_id))
            continue
        status = str(work_value.get("status", "pending")).lower()
        if status not in VALID_WORK_STATUSES:
            status = "pending"
        jobs.append(
            TextureJob(
                id=str(item.get("id", item_id)),
                name=str(item.get("name", source_path.stem)),
                image=image,
                source_path=source_path,
                width=int(item.get("width", 0)),
                height=int(item.get("height", 0)),
                category=str(item.get("category", "Other")),
                profile_id=str(item.get("profileId", "source-review")),
                disposition=str(item.get("disposition", "review")),
                runtime_hash=str(item.get("runtimeHash", "")),
                rgba_sha256=str(item.get("rgbaSha256", "")),
                work_status=status,
                note=str(work_value.get("note", "")),
                runtime_observed=bool(item.get("runtimeObserved")),
                runtime_swept=bool(item.get("runtimeSwept")),
                runtime_ready=bool(item.get("runtimeReady", item.get("runtimeObserved"))),
            )
        )
    jobs.sort(key=lambda job: (job.work_status != "queued", job.category.lower(), job.name.lower()))
    return WorklistLoadResult(
        schema=str(payload["schema"]),
        path=worklist_path,
        extract_root=extract_root,
        catalog_generated_at=str(payload.get("catalogGeneratedAtUtc", "")),
        jobs=jobs,
        unresolved_ids=sorted(unresolved),
    )


def output_size(width: int, height: int, scale: int, maximum: int) -> tuple[int, int]:
    effective = min(float(scale), float(maximum) / width, float(maximum) / height)
    return max(1, round(width * effective)), max(1, round(height * effective))


def resample_image(image: Image.Image, size: tuple[int, int], mode: str) -> Image.Image:
    if mode == "nearest":
        return image.resize(size, Image.Resampling.NEAREST)
    return premultiplied_resize(image, size)


def slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip("-._")
    return cleaned.lower() or "texture"


class LocalNcnnUpscaler:
    def __init__(self, log: Callable[[str], None] | None = None) -> None:
        self.log = log or (lambda _message: None)
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._cancelled = threading.Event()
        self._pytorch_cache_key: tuple[Any, ...] | None = None
        self._pytorch_descriptor: Any = None
        self._pytorch_torch: Any = None
        self._pytorch_numpy: Any = None
        self._pytorch_dll_directories: list[Any] = []
        self._pytorch_bridge_lock = threading.Lock()
        self._pytorch_bridge_process: subprocess.Popen[str] | None = None
        self._pytorch_bridge_key: tuple[str, str] | None = None
        self._pytorch_bridge_errors: list[str] = []

    def reset_cancel(self) -> None:
        self._cancelled.clear()

    def cancel(self) -> None:
        self._cancelled.set()
        with self._lock:
            process = self._process
        if process is not None and process.poll() is None:
            process.terminate()
        bridge = self._pytorch_bridge_process
        self._pytorch_bridge_process = None
        self._pytorch_bridge_key = None
        if bridge is not None and bridge.poll() is None:
            bridge.terminate()

    def _check_cancelled(self) -> None:
        if self._cancelled.is_set():
            raise UpscaleCancelled("upscale operation was cancelled")

    def validate_backend(
        self,
        settings: dict[str, Any],
        model_name: str,
        scale: int,
    ) -> tuple[Path, Path]:
        backend = settings["backend"]
        executable = Path(str(backend["executable"])).resolve()
        model_directory = Path(str(backend["modelDirectory"])).resolve()
        if not executable.is_file():
            raise FileNotFoundError(f"local upscaler executable was not found: {executable}")
        if not model_directory.is_dir():
            raise FileNotFoundError(f"local model directory was not found: {model_directory}")
        direct_files = [model_directory / f"{model_name}{extension}" for extension in (".param", ".bin")]
        scaled_files = [
            model_directory / f"{model_name}-x{scale}{extension}"
            for extension in (".param", ".bin")
        ]
        if not all(path.is_file() for path in direct_files) and not all(path.is_file() for path in scaled_files):
            expected = " or ".join(str(path) for path in direct_files + scaled_files)
            raise FileNotFoundError(f"local model pair was not found; expected {expected}")
        return executable, model_directory

    def _resolve_pytorch_model(
        self,
        settings: dict[str, Any],
        model_name: str,
    ) -> Path:
        backend = settings["backend"]
        runtime_python = Path(str(backend["pytorchPython"])).resolve()
        model_directory = Path(str(backend["pytorchModelDirectory"])).resolve()
        if not runtime_python.is_file():
            raise FileNotFoundError(
                "PyTorch runtime is not installed. Use 'Install / Repair GPU Backend' "
                f"in the Studio. Expected: {runtime_python}"
            )
        if not model_directory.is_dir():
            raise FileNotFoundError(f"PyTorch model directory was not found: {model_directory}")
        candidate = (model_directory / model_name).resolve()
        try:
            candidate.relative_to(model_directory)
        except ValueError as error:
            raise ValueError("PyTorch model must be inside the configured model directory") from error
        if candidate.suffix.lower() not in {".pth", ".pt", ".ckpt", ".safetensors"}:
            raise ValueError(f"unsupported PyTorch model format: {candidate.suffix or '(none)'}")
        if not candidate.is_file():
            raise FileNotFoundError(f"PyTorch model was not found: {candidate}")
        return candidate

    def _activate_pytorch_runtime(self, settings: dict[str, Any]) -> tuple[Any, Any, Any]:
        if self._pytorch_torch is not None:
            return self._pytorch_torch, self._pytorch_numpy, importlib.import_module("spandrel")

        runtime_python = Path(str(settings["backend"]["pytorchPython"])).resolve()
        runtime_root = runtime_python.parent.parent if runtime_python.parent.name.lower() == "scripts" else runtime_python.parent
        site_packages = runtime_root / "Lib" / "site-packages"
        if not runtime_python.is_file() or not site_packages.is_dir():
            raise FileNotFoundError(f"PyTorch runtime is incomplete: {runtime_root}")

        version = subprocess.run(
            [str(runtime_python), "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"],
            check=True,
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        ).stdout.strip()
        current_version = f"{sys.version_info.major}.{sys.version_info.minor}"
        if version != current_version:
            raise RuntimeError(
                f"PyTorch runtime uses Python {version}, but the Studio uses {current_version}; "
                "run Install / Repair GPU Backend from this Studio build"
            )

        base_python = runtime_root
        pyvenv_config = runtime_root / "pyvenv.cfg"
        if pyvenv_config.is_file():
            for line in pyvenv_config.read_text(encoding="utf-8-sig").splitlines():
                key, separator, value = line.partition("=")
                if separator and key.strip().lower() == "home":
                    base_python = Path(value.strip()).resolve()
                    break
        for import_directory in (base_python / "Lib", base_python / "DLLs", site_packages):
            if import_directory.is_dir():
                site.addsitedir(str(import_directory))
        if os.name == "nt" and hasattr(os, "add_dll_directory"):
            for directory in (
                base_python,
                base_python / "DLLs",
                runtime_root,
                runtime_root / "Scripts",
                site_packages / "torch" / "lib",
            ):
                if directory.is_dir():
                    self._pytorch_dll_directories.append(os.add_dll_directory(str(directory)))
        try:
            torch = importlib.import_module("torch")
            numpy = importlib.import_module("numpy")
            spandrel = importlib.import_module("spandrel")
        except Exception as error:
            raise RuntimeError(
                "PyTorch runtime could not be loaded. Run Install / Repair GPU Backend, "
                "then restart Texture Upscale Studio."
            ) from error
        self._pytorch_torch = torch
        self._pytorch_numpy = numpy
        return torch, numpy, spandrel

    def _load_pytorch_model(
        self,
        settings: dict[str, Any],
        model_path: Path,
    ) -> tuple[Any, Any, Any, str, str]:
        torch, numpy, spandrel = self._activate_pytorch_runtime(settings)
        backend = settings["backend"]
        requested_device = str(backend["pytorchDevice"])
        if requested_device == "cuda":
            requested_device = f"cuda:{int(backend['gpuId'])}"
        if requested_device.startswith("cuda") and not torch.cuda.is_available():
            raise RuntimeError("CUDA was selected, but PyTorch cannot see an NVIDIA GPU")
        precision = str(backend["pytorchPrecision"])
        stat = model_path.stat()
        cache_key = (str(model_path), stat.st_size, stat.st_mtime_ns, requested_device, precision)
        if cache_key == self._pytorch_cache_key and self._pytorch_descriptor is not None:
            return self._pytorch_descriptor, torch, numpy, requested_device, precision

        if self._pytorch_descriptor is not None:
            self._pytorch_descriptor = None
            self._pytorch_cache_key = None
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

        self.log(f"Loading PyTorch model: {model_path.name}")
        descriptor = spandrel.ModelLoader(device="cpu").load_from_file(model_path)
        descriptor.eval()
        if precision == "bf16":
            if not bool(descriptor.supports_bfloat16):
                raise RuntimeError(f"{descriptor.architecture} does not support BF16")
            descriptor.to(dtype=torch.bfloat16)
        else:
            descriptor.to(dtype=torch.float32)
        descriptor.to(device=requested_device)
        self._pytorch_descriptor = descriptor
        self._pytorch_cache_key = cache_key
        architecture = getattr(descriptor.architecture, "id", str(descriptor.architecture))
        self.log(
            f"Loaded {architecture} / {descriptor.scale}x / {precision} / {requested_device}"
        )
        return descriptor, torch, numpy, requested_device, precision

    def _run_pytorch_tiles(
        self,
        input_tensor: Any,
        descriptor: Any,
        torch: Any,
        device: str,
        precision: str,
        tile_size: int,
        overlap: int,
    ) -> tuple[Any, int]:
        _, _, height, width = input_tensor.shape
        scale = int(descriptor.scale)
        output = torch.empty(
            (1, int(descriptor.output_channels), height * scale, width * scale),
            dtype=torch.float32,
            device="cpu",
        )
        dtype = torch.bfloat16 if precision == "bf16" else torch.float32
        overlap = min(overlap, max(0, tile_size // 2 - 1))
        tile_count = 0
        for top in range(0, height, tile_size):
            bottom = min(height, top + tile_size)
            input_top = max(0, top - overlap)
            input_bottom = min(height, bottom + overlap)
            for left in range(0, width, tile_size):
                self._check_cancelled()
                right = min(width, left + tile_size)
                input_left = max(0, left - overlap)
                input_right = min(width, right + overlap)
                tile = input_tensor[..., input_top:input_bottom, input_left:input_right]
                tile = tile.to(device=device, dtype=dtype)
                tile_output = descriptor(tile).to(device="cpu", dtype=torch.float32)
                crop_top = (top - input_top) * scale
                crop_left = (left - input_left) * scale
                crop_bottom = crop_top + (bottom - top) * scale
                crop_right = crop_left + (right - left) * scale
                output[
                    ...,
                    top * scale:bottom * scale,
                    left * scale:right * scale,
                ] = tile_output[..., crop_top:crop_bottom, crop_left:crop_right]
                tile_count += 1
                del tile, tile_output
        return output, tile_count

    def _run_pytorch_model(
        self,
        input_path: Path,
        output_path: Path,
        settings: dict[str, Any],
        profile: dict[str, Any],
    ) -> str:
        if getattr(sys, "frozen", False):
            return self._run_pytorch_bridge(input_path, output_path, settings, profile)
        model_path = self._resolve_pytorch_model(settings, str(profile["model"]))
        descriptor, torch, numpy, device, precision = self._load_pytorch_model(settings, model_path)
        scale = int(profile["scale"])
        if int(descriptor.scale) != scale:
            raise ValueError(
                f"{model_path.name} is a {descriptor.scale}x model, but this profile requests {scale}x"
            )
        if int(descriptor.input_channels) not in {1, 3}:
            raise ValueError(
                f"unsupported PyTorch model input channel count: {descriptor.input_channels}"
            )

        with Image.open(input_path) as source_file:
            source_file.load()
            source = source_file.convert("L" if descriptor.input_channels == 1 else "RGB")
        array = numpy.asarray(source, dtype=numpy.float32) / 255.0
        if array.ndim == 2:
            array = array[..., numpy.newaxis]
        input_tensor = torch.from_numpy(array).permute(2, 0, 1).unsqueeze(0).contiguous()

        requested_tile = int(profile["tileSize"])
        initial_tile = requested_tile or (128 if device.startswith("cuda") else 64)
        candidates = [initial_tile]
        if requested_tile == 0:
            candidates.extend((max(32, initial_tile // 2), 32))
        candidates = list(dict.fromkeys(candidates))
        overlap = int(settings["backend"]["pytorchTileOverlap"])
        output_tensor = None
        tile_count = 0
        actual_tile = initial_tile
        for actual_tile in candidates:
            try:
                self.log(
                    f"Model: {model_path.name} / scale {scale}x / tile {actual_tile} / overlap {overlap}"
                )
                output_tensor, tile_count = self._run_pytorch_tiles(
                    input_tensor,
                    descriptor,
                    torch,
                    device,
                    precision,
                    actual_tile,
                    overlap,
                )
                break
            except Exception as error:
                out_of_memory = "out of memory" in str(error).lower()
                if not out_of_memory or requested_tile != 0 or actual_tile == candidates[-1]:
                    if out_of_memory:
                        raise RuntimeError(
                            "PyTorch ran out of GPU memory. Select a smaller tile size, such as 64 or 32."
                        ) from error
                    raise
                self.log(f"GPU memory limit reached at tile {actual_tile}; retrying smaller")
                output_tensor = None
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
        if output_tensor is None:
            raise RuntimeError("PyTorch model did not produce an output")

        output_array = output_tensor.squeeze(0).permute(1, 2, 0).clamp(0, 1).numpy()
        output_array = numpy.rint(output_array * 255.0).astype(numpy.uint8)
        channels = output_array.shape[2]
        if channels == 1:
            result = Image.fromarray(output_array[..., 0], mode="L")
        elif channels == 3:
            result = Image.fromarray(output_array, mode="RGB")
        elif channels == 4:
            result = Image.fromarray(output_array, mode="RGBA")
        else:
            raise ValueError(f"unsupported PyTorch model output channel count: {channels}")
        result.save(output_path, format="PNG", compress_level=2)
        architecture = getattr(descriptor.architecture, "id", str(descriptor.architecture))
        return (
            f"PyTorch {architecture} completed {tile_count} tiles at {actual_tile}px "
            f"on {device} ({precision})"
        )

    def _run_pytorch_bridge(
        self,
        input_path: Path,
        output_path: Path,
        settings: dict[str, Any],
        profile: dict[str, Any],
    ) -> str:
        runtime_python = Path(str(settings["backend"]["pytorchPython"])).resolve()
        bridge_root = application_root() / "runtime" / "pytorch-bridge"
        bridge_script = bridge_root / "texture_pytorch_bridge.py"
        if not runtime_python.is_file():
            raise FileNotFoundError(
                "PyTorch runtime is not installed. Use 'Install / Repair GPU Backend' "
                f"in the Studio. Expected: {runtime_python}"
            )
        if not bridge_script.is_file():
            raise FileNotFoundError(f"PyTorch bridge was not installed: {bridge_script}")
        bridge_key = (str(runtime_python), str(bridge_script))

        with self._pytorch_bridge_lock:
            process = self._pytorch_bridge_process
            if process is None or process.poll() is not None or self._pytorch_bridge_key != bridge_key:
                if process is not None and process.poll() is None:
                    process.terminate()
                self._pytorch_bridge_errors.clear()
                process = subprocess.Popen(
                    [str(runtime_python), "-u", str(bridge_script)],
                    cwd=bridge_root,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                self._pytorch_bridge_process = process
                self._pytorch_bridge_key = bridge_key

                def drain_errors() -> None:
                    assert process is not None and process.stderr is not None
                    for line in process.stderr:
                        message = line.rstrip()
                        if message:
                            self._pytorch_bridge_errors.append(message)
                            del self._pytorch_bridge_errors[:-80]
                            self.log(message)

                threading.Thread(target=drain_errors, daemon=True).start()

            assert process.stdin is not None and process.stdout is not None
            request = {
                "input": str(input_path.resolve()),
                "output": str(output_path.resolve()),
                "settings": settings,
                "profile": profile,
            }
            try:
                process.stdin.write(json.dumps(request, separators=(",", ":")) + "\n")
                process.stdin.flush()
                response_line = process.stdout.readline()
            except (BrokenPipeError, OSError) as error:
                response_line = ""
                bridge_error = error
            else:
                bridge_error = None

            if not response_line:
                tail = "\n".join(self._pytorch_bridge_errors[-30:])
                self._pytorch_bridge_process = None
                self._pytorch_bridge_key = None
                self._check_cancelled()
                reason = f": {bridge_error}" if bridge_error else ""
                raise RuntimeError(f"PyTorch bridge stopped unexpectedly{reason}\n{tail}".rstrip())
            try:
                response = json.loads(response_line)
            except ValueError as error:
                raise RuntimeError(f"PyTorch bridge returned invalid data: {response_line[:500]}") from error
            if not bool(response.get("ok")):
                raise RuntimeError(str(response.get("error") or "PyTorch bridge failed"))
            if not output_path.is_file():
                raise RuntimeError("PyTorch bridge returned success without producing an output image")
            return str(response.get("diagnostic") or "PyTorch bridge completed")

    def _run_model(
        self,
        input_path: Path,
        output_path: Path,
        settings: dict[str, Any],
        profile: dict[str, Any],
    ) -> str:
        if str(profile.get("backend", "ncnn")) == "pytorch":
            return self._run_pytorch_model(input_path, output_path, settings, profile)
        model_name = str(profile["model"])
        executable, model_directory = self.validate_backend(
            settings,
            model_name,
            int(profile["scale"]),
        )
        command = [
            str(executable),
            "-i", str(input_path),
            "-o", str(output_path),
            "-m", str(model_directory),
            "-n", model_name,
            "-s", str(int(profile["scale"])),
            "-t", str(int(profile["tileSize"])),
            "-g", str(int(settings["backend"]["gpuId"])),
            "-j", str(settings["backend"]["threads"]),
            "-f", "png",
            "-v",
        ]
        if bool(profile.get("tta")):
            command.append("-x")
        self.log(f"Model: {model_name} / scale {profile['scale']}x / tile {profile['tileSize']}")
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = subprocess.Popen(
            command,
            cwd=executable.parent,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            creationflags=creation_flags,
        )
        with self._lock:
            self._process = process
        try:
            diagnostic, _ = process.communicate()
        finally:
            with self._lock:
                self._process = None
        self._check_cancelled()
        diagnostic = diagnostic or ""
        lowered = diagnostic.lower()
        marker = next((candidate for candidate in ERROR_MARKERS if candidate in lowered), None)
        if process.returncode != 0 or marker:
            tail = "\n".join(diagnostic.splitlines()[-30:])
            reason = f"exit code {process.returncode}"
            if marker:
                reason += f", reported '{marker}'"
            raise RuntimeError(f"local model failed: {reason}\n{tail}")
        if not output_path.is_file():
            raise RuntimeError("local model returned success without producing an output image")
        return diagnostic

    def upscale(
        self,
        job: TextureJob,
        output_path: Path,
        settings: dict[str, Any],
    ) -> dict[str, Any]:
        validate_settings(settings)
        profile = copy.deepcopy(settings["profiles"].get(job.profile_id, {}))
        if not profile:
            raise ValueError(f"no upscale settings exist for profile {job.profile_id}")
        if not bool(profile.get("enabled")):
            raise ValueError(f"the {job.profile_id} profile is disabled")
        self._check_cancelled()

        with Image.open(job.source_path) as source_file:
            source_file.load()
            source = source_file.convert("RGBA")
        if source.size != (job.width, job.height):
            raise ValueError(
                f"source dimensions changed for {job.name}: {source.size} != {(job.width, job.height)}"
            )
        source_sha256 = sha256_file(job.source_path)
        target = output_size(
            source.width,
            source.height,
            int(profile["scale"]),
            int(profile["maximumDimension"]),
        )
        padded, padding = edge_pad_to_minimum(source, int(profile["minimumInput"]))

        output_path = output_path.resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="openxg2-upscale-") as temporary_text:
            temporary = Path(temporary_text)
            model_input = temporary / "input.png"
            model_output = temporary / "output.png"
            atomic_png(padded, model_input, {"OpenXG2.Role": "local-model-input"})
            self._run_model(model_input, model_output, settings, profile)
            self._check_cancelled()
            with Image.open(model_output) as model_file:
                model_file.load()
                ai_result = model_file.convert("RGBA")

        scale = int(profile["scale"])
        left, top, right, bottom = padding
        if left or top or right or bottom:
            ai_result = ai_result.crop(
                (
                    left * scale,
                    top * scale,
                    ai_result.width - right * scale,
                    ai_result.height - bottom * scale,
                )
            )
        if ai_result.size != target:
            ai_result = premultiplied_resize(ai_result, target)

        base = resample_image(source, target, str(profile["baseResample"]))
        strength = int(profile["aiStrength"]) / 100.0
        color = Image.blend(base.convert("RGB"), ai_result.convert("RGB"), strength)
        sharpen_percent = int(profile["sharpenPercent"])
        if sharpen_percent:
            color = color.filter(
                ImageFilter.UnsharpMask(
                    radius=float(profile["sharpenRadius"]),
                    percent=sharpen_percent,
                    threshold=int(profile["sharpenThreshold"]),
                )
            )
        result = color.convert("RGBA")
        if bool(profile["preserveAlpha"]):
            alpha = source.getchannel("A").resize(
                target,
                Image.Resampling.NEAREST
                if profile["alphaResample"] == "nearest"
                else Image.Resampling.LANCZOS,
            )
            result.putalpha(alpha)
        else:
            result.putalpha(ai_result.getchannel("A"))

        metadata = {
            "OpenXG2.TextureId": job.id,
            "OpenXG2.Source": job.image,
            "OpenXG2.RuntimeHash": job.runtime_hash,
            "OpenXG2.SourceSHA256": source_sha256,
            "OpenXG2.Profile": job.profile_id,
            "OpenXG2.Backend": str(profile["backend"]),
            "OpenXG2.Model": str(profile["model"]),
            "OpenXG2.Scale": str(profile["scale"]),
            "OpenXG2.AIStrength": str(profile["aiStrength"]),
        }
        atomic_png(result, output_path, metadata)
        with Image.open(output_path) as verification:
            verification.verify()
        with Image.open(output_path) as verification:
            if verification.format != "PNG" or verification.mode != "RGBA" or verification.size != target:
                raise RuntimeError(f"generated texture failed verification: {output_path}")

        return {
            "id": job.id,
            "name": job.name,
            "category": job.category,
            "profileId": job.profile_id,
            "runtimeHash": job.runtime_hash,
            "runtimeObserved": job.runtime_observed,
            "runtimeSwept": job.runtime_swept,
            "runtimeReady": job.runtime_ready,
            "source": str(job.source_path),
            "sourceRelative": job.image,
            "sourceWidth": job.width,
            "sourceHeight": job.height,
            "sourceSHA256": source_sha256,
            "output": str(output_path),
            "outputWidth": target[0],
            "outputHeight": target[1],
            "outputSHA256": sha256_file(output_path),
            "backend": str(profile["backend"]),
            "model": str(profile["model"]),
            "settings": profile,
            "status": "generated",
            "note": job.note,
        }


def output_name(job: TextureJob, settings: dict[str, Any]) -> str:
    scale = int(settings["profiles"][job.profile_id]["scale"])
    source_stem = Path(job.image).stem
    identity = job.id.removeprefix("texture-")[:12]
    return f"{slug(source_stem)}_{identity}_x{scale}.png"


def run_queue(
    jobs: Iterable[TextureJob],
    output_directory: Path,
    settings: dict[str, Any],
    runner: LocalNcnnUpscaler,
    progress: Callable[[int, int, TextureJob], None] | None = None,
    worklist_path: Path | None = None,
    resume: bool = False,
) -> dict[str, Any]:
    selected = list(jobs)
    if not selected:
        raise ValueError("the upscale queue is empty")
    validate_settings(settings)
    output_directory = output_directory.resolve()
    masters = output_directory / "masters"
    masters.mkdir(parents=True, exist_ok=True)
    manifest_path = output_directory / "upscale-run.json"
    started_at = utc_now()
    prior_results: dict[str, dict[str, Any]] = {}
    if resume and manifest_path.is_file():
        with manifest_path.open("r", encoding="utf-8-sig") as stream:
            prior_manifest = json.load(stream)
        if prior_manifest.get("schema") != MANIFEST_SCHEMA:
            raise ValueError(f"unsupported run manifest schema: {manifest_path}")
        if prior_manifest.get("settings") != settings:
            raise ValueError("the saved run settings do not match this unattended plan")
        started_at = str(
            prior_manifest.get("startedAtUtc")
            or prior_manifest.get("generatedAtUtc")
            or started_at
        )
        prior_results = {
            str(result.get("id", "")): result
            for result in prior_manifest.get("results", [])
            if isinstance(result, dict) and result.get("id")
        }

    results: list[dict[str, Any]] = []
    cancelled = False
    fatal_error = False
    skipped_existing = 0
    runner.reset_cancel()

    def reusable_result(job: TextureJob) -> dict[str, Any] | None:
        result = prior_results.get(job.id)
        if not result or result.get("status") != "generated":
            return None
        output = Path(str(result.get("output", "")))
        expected_sha256 = str(result.get("outputSHA256", ""))
        if not output.is_file() or not expected_sha256:
            return None
        if sha256_file(output) != expected_sha256:
            return None
        return result

    def write_manifest(status: str) -> dict[str, Any]:
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "startedAtUtc": started_at,
            "updatedAtUtc": utc_now(),
            "generatedAtUtc": utc_now(),
            "status": status,
            "worklist": str(worklist_path.resolve()) if worklist_path else "",
            "outputDirectory": str(output_directory),
            "settings": copy.deepcopy(settings),
            "summary": {
                "requested": len(selected),
                "processed": len(results),
                "generated": sum(result.get("status") == "generated" for result in results),
                "errors": sum(result.get("status") == "error" for result in results),
                "cancelled": cancelled,
                "resumed": skipped_existing,
            },
            "reviewSummary": summarize_reviews(results),
            "results": results,
        }
        atomic_json(manifest_path, manifest)
        return manifest

    write_manifest("running")
    for index, job in enumerate(selected, start=1):
        if progress:
            progress(index, len(selected), job)
        existing = reusable_result(job)
        if existing:
            results.append(existing)
            skipped_existing += 1
            write_manifest("running")
            continue
        profile_folder = masters / slug(job.category)
        destination = profile_folder / output_name(job, settings)
        try:
            results.append(runner.upscale(job, destination, settings))
        except UpscaleCancelled as error:
            cancelled = True
            results.append({"id": job.id, "name": job.name, "status": "cancelled", "error": str(error)})
            break
        except Exception as error:
            results.append({"id": job.id, "name": job.name, "status": "error", "error": str(error)})
            if any(marker in str(error).lower() for marker in ERROR_MARKERS):
                fatal_error = True
                write_manifest("failed")
                break
        write_manifest("cancelled" if cancelled else "running")

    if cancelled:
        final_status = "cancelled"
    elif fatal_error or len(results) < len(selected):
        final_status = "failed"
    elif any(result.get("status") == "error" for result in results):
        final_status = "completed_with_errors"
    else:
        final_status = "completed"
    return write_manifest(final_status)


def runtime_hash_from_result(result: dict[str, Any]) -> str:
    explicit = str(result.get("runtimeHash", "")).strip().lower()
    if explicit:
        if not RUNTIME_HASH_PATTERN.fullmatch(explicit):
            raise ValueError(f"invalid runtime hash for {result.get('name', result.get('id', 'texture'))}: {explicit}")
        return explicit

    for key in ("sourceRelative", "source"):
        raw_path = str(result.get(key, "")).strip()
        if not raw_path:
            continue
        filename = raw_path.replace("\\", "/").rsplit("/", 1)[-1]
        match = RUNTIME_HASH_FILENAME_PATTERN.match(Path(filename).stem)
        if match:
            return match.group("hash").lower()
    raise ValueError(
        f"run result {result.get('name', result.get('id', 'texture'))} has no recoverable runtime hash"
    )


def result_has_verified_runtime_identity(result: dict[str, Any]) -> bool:
    if bool(result.get("runtimeReady")) or bool(result.get("runtimeObserved")):
        return True
    for key in ("sourceRelative", "source"):
        normalized = str(result.get(key, "")).replace("\\", "/").lower()
        if normalized.startswith("runtime/") or "/runtime/" in normalized:
            return True
    return False


def result_review_status(result: dict[str, Any]) -> str:
    status = str(result.get("reviewStatus", "pending")).strip().lower()
    return status if status in VALID_REVIEW_STATUSES else "pending"


def summarize_reviews(results: Iterable[dict[str, Any]]) -> dict[str, int]:
    generated = [result for result in results if result.get("status") == "generated"]
    counts = {status: 0 for status in sorted(VALID_REVIEW_STATUSES)}
    for result in generated:
        counts[result_review_status(result)] += 1
    return {
        "reviewable": len(generated),
        "pending": counts["pending"],
        "approved": counts["approved"],
        "rejected": counts["rejected"],
    }


def load_run_manifest(path: Path) -> dict[str, Any]:
    manifest_path = path.resolve()
    if not manifest_path.is_file():
        raise FileNotFoundError(f"upscale run manifest was not found: {manifest_path}")
    with manifest_path.open("r", encoding="utf-8-sig") as stream:
        manifest = json.load(stream)
    if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
        raise ValueError(f"unsupported upscale run manifest: {manifest_path}")
    if not isinstance(manifest.get("results"), list):
        raise ValueError(f"upscale run manifest has no result list: {manifest_path}")
    return manifest


def update_run_review(
    run_manifest_path: Path,
    result_id: str,
    review_status: str,
    note: str = "",
) -> dict[str, Any]:
    status = review_status.strip().lower()
    if status not in VALID_REVIEW_STATUSES:
        raise ValueError(f"unsupported texture review status: {review_status}")
    manifest_path = run_manifest_path.resolve()
    manifest = load_run_manifest(manifest_path)
    result = next(
        (item for item in manifest["results"] if str(item.get("id", "")) == result_id),
        None,
    )
    if result is None:
        raise KeyError(f"texture result was not found in the run manifest: {result_id}")
    if result.get("status") != "generated":
        raise ValueError(f"only generated textures can be reviewed: {result_id}")
    result["reviewStatus"] = status
    result["reviewNote"] = note.strip()
    result["reviewedAtUtc"] = utc_now()
    manifest["updatedAtUtc"] = utc_now()
    manifest["reviewSummary"] = summarize_reviews(manifest["results"])
    atomic_json(manifest_path, manifest)
    return manifest


def new_test_pack_path(test_pack_root: Path) -> Path:
    root = test_pack_root.resolve()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = root / f"batch_{stamp}"
    suffix = 1
    while candidate.exists():
        candidate = root / f"batch_{stamp}_{suffix:02d}"
        suffix += 1
    return candidate


def new_approved_pack_path(approved_pack_root: Path) -> Path:
    root = approved_pack_root.resolve()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = root / f"approved_{stamp}"
    suffix = 1
    while candidate.exists():
        candidate = root / f"approved_{stamp}_{suffix:02d}"
        suffix += 1
    return candidate


def build_test_texture_pack(run_manifest_path: Path, pack_root: Path) -> dict[str, Any]:
    manifest_path = run_manifest_path.resolve()
    if not manifest_path.is_file():
        raise FileNotFoundError(f"upscale run manifest was not found: {manifest_path}")
    with manifest_path.open("r", encoding="utf-8") as stream:
        run_manifest = json.load(stream)
    if run_manifest.get("schema") != MANIFEST_SCHEMA:
        raise ValueError(f"unsupported upscale run manifest: {manifest_path}")

    prepared: dict[str, dict[str, Any]] = {}
    duplicate_count = 0
    unverified_count = 0
    for result in run_manifest.get("results", []):
        if result.get("status") != "generated":
            continue
        if not result_has_verified_runtime_identity(result):
            unverified_count += 1
            continue
        runtime_hash = runtime_hash_from_result(result)
        output_value = str(result.get("output", "")).strip()
        if not output_value:
            raise ValueError(f"generated result {result.get('name', runtime_hash)} has no output path")
        output_path = Path(output_value)
        if not output_path.is_absolute():
            output_path = manifest_path.parent / output_path
        output_path = output_path.resolve()
        if not output_path.is_file():
            raise FileNotFoundError(f"generated texture was not found: {output_path}")

        output_sha256 = sha256_file(output_path)
        expected_sha256 = str(result.get("outputSHA256", "")).strip().lower()
        if expected_sha256 and output_sha256 != expected_sha256:
            raise ValueError(f"generated texture checksum changed: {output_path}")
        with Image.open(output_path) as verification:
            verification.verify()

        existing = prepared.get(runtime_hash)
        if existing:
            if existing["outputSHA256"] != output_sha256:
                raise ValueError(f"runtime hash {runtime_hash} maps to more than one generated image")
            duplicate_count += 1
            continue
        prepared[runtime_hash] = {
            "id": str(result.get("id", "")),
            "name": str(result.get("name", runtime_hash)),
            "category": str(result.get("category", "")),
            "runtimeHash": runtime_hash,
            "runtimeObserved": bool(result.get("runtimeObserved")),
            "runtimeSwept": bool(result.get("runtimeSwept")),
            "runtimeReady": True,
            "source": str(result.get("source", "")),
            "sourceWidth": int(result.get("sourceWidth", 0)),
            "sourceHeight": int(result.get("sourceHeight", 0)),
            "generatedOutput": str(output_path),
            "outputWidth": int(result.get("outputWidth", 0)),
            "outputHeight": int(result.get("outputHeight", 0)),
            "outputSHA256": output_sha256,
            "_outputPath": output_path,
        }

    if not prepared:
        raise ValueError(
            "the upscale run contains no runtime-ready textures to test; "
            "run the automatic sweep or queue captured textures and upscale them again"
        )

    destination_root = pack_root.resolve()
    if destination_root.exists():
        raise FileExistsError(f"test-pack destination already exists: {destination_root}")
    destination_root.parent.mkdir(parents=True, exist_ok=True)
    staging_root = Path(tempfile.mkdtemp(prefix=".openxg2-test-pack-", dir=destination_root.parent))
    try:
        staging_replacements = staging_root / "replacements"
        staging_replacements.mkdir(parents=True)
        entries: list[dict[str, Any]] = []
        for runtime_hash, prepared_entry in sorted(prepared.items()):
            output_name = f"{runtime_hash}.png"
            atomic_copy(prepared_entry["_outputPath"], staging_replacements / output_name)
            entries.append(
                {
                    key: value
                    for key, value in prepared_entry.items()
                    if key != "_outputPath"
                }
                | {"outputFile": output_name}
            )

        test_manifest = {
            "schema": TEST_PACK_SCHEMA,
            "createdAtUtc": utc_now(),
            "sourceRunManifest": str(manifest_path),
            "sourceRunManifestSHA256": sha256_file(manifest_path),
            "packRoot": str(destination_root),
            "replacementDirectory": str(destination_root / "replacements"),
            "summary": {
                "runResults": len(run_manifest.get("results", [])),
                "replacements": len(entries),
                "duplicateHashesCollapsed": duplicate_count,
                "unverifiedResultsSkipped": unverified_count,
            },
            "entries": entries,
        }
        atomic_json(staging_root / "test-batch.json", test_manifest)
        atomic_json(staging_root / "installed-hd-manifest.json", test_manifest)
        os.replace(staging_root, destination_root)
    finally:
        if staging_root.exists():
            shutil.rmtree(staging_root, ignore_errors=True)
    return test_manifest


def build_approved_texture_pack(
    run_manifest_paths: Iterable[Path],
    pack_root: Path,
) -> dict[str, Any]:
    manifest_paths = sorted(
        {path.resolve() for path in run_manifest_paths},
        key=lambda path: (path.stat().st_mtime if path.is_file() else 0.0, str(path).lower()),
    )
    if not manifest_paths:
        raise ValueError("no upscale run manifests were supplied for the approved pack")

    prepared: dict[str, dict[str, Any]] = {}
    duplicate_count = 0
    superseded_count = 0
    run_result_count = 0
    approved_result_count = 0
    unverified_count = 0
    manifest_records: list[dict[str, str]] = []
    for manifest_path in manifest_paths:
        run_manifest = load_run_manifest(manifest_path)
        manifest_records.append(
            {
                "path": str(manifest_path),
                "sha256": sha256_file(manifest_path),
            }
        )
        run_result_count += len(run_manifest["results"])
        for result in run_manifest["results"]:
            if result.get("status") != "generated" or result_review_status(result) != "approved":
                continue
            approved_result_count += 1
            if not result_has_verified_runtime_identity(result):
                unverified_count += 1
                continue
            runtime_hash = runtime_hash_from_result(result)
            output_value = str(result.get("output", "")).strip()
            if not output_value:
                raise ValueError(f"approved result {result.get('name', runtime_hash)} has no output path")
            output_path = Path(output_value)
            if not output_path.is_absolute():
                output_path = manifest_path.parent / output_path
            output_path = output_path.resolve()
            if not output_path.is_file():
                raise FileNotFoundError(f"approved texture was not found: {output_path}")

            output_sha256 = sha256_file(output_path)
            expected_sha256 = str(result.get("outputSHA256", "")).strip().lower()
            if expected_sha256 and output_sha256 != expected_sha256:
                raise ValueError(f"approved texture checksum changed: {output_path}")
            with Image.open(output_path) as verification:
                verification.verify()

            prepared_entry = {
                "id": str(result.get("id", "")),
                "name": str(result.get("name", runtime_hash)),
                "category": str(result.get("category", "")),
                "runtimeHash": runtime_hash,
                "runtimeObserved": bool(result.get("runtimeObserved")),
                "runtimeSwept": bool(result.get("runtimeSwept")),
                "runtimeReady": True,
                "source": str(result.get("source", "")),
                "sourceWidth": int(result.get("sourceWidth", 0)),
                "sourceHeight": int(result.get("sourceHeight", 0)),
                "generatedOutput": str(output_path),
                "outputWidth": int(result.get("outputWidth", 0)),
                "outputHeight": int(result.get("outputHeight", 0)),
                "outputSHA256": output_sha256,
                "reviewNote": str(result.get("reviewNote", "")),
                "reviewedAtUtc": str(result.get("reviewedAtUtc", "")),
                "sourceRunManifest": str(manifest_path),
                "_outputPath": output_path,
            }
            existing = prepared.get(runtime_hash)
            if existing:
                if existing["outputSHA256"] == output_sha256:
                    duplicate_count += 1
                    continue
                superseded_count += 1
            prepared[runtime_hash] = prepared_entry

    if not prepared:
        raise ValueError(
            "no approved runtime-ready textures were found in the selected runs; "
            "approve results created from captured or automatically swept browser entries"
        )

    destination_root = pack_root.resolve()
    if destination_root.exists():
        raise FileExistsError(f"approved-pack destination already exists: {destination_root}")
    destination_root.parent.mkdir(parents=True, exist_ok=True)
    staging_root = Path(tempfile.mkdtemp(prefix=".openxg2-approved-pack-", dir=destination_root.parent))
    try:
        staging_replacements = staging_root / "replacements"
        staging_replacements.mkdir(parents=True)
        entries: list[dict[str, Any]] = []
        for runtime_hash, prepared_entry in sorted(prepared.items()):
            output_file = f"{runtime_hash}.png"
            atomic_copy(prepared_entry["_outputPath"], staging_replacements / output_file)
            entries.append(
                {
                    key: value
                    for key, value in prepared_entry.items()
                    if key != "_outputPath"
                }
                | {"outputFile": output_file}
            )

        approved_manifest = {
            "schema": APPROVED_PACK_SCHEMA,
            "createdAtUtc": utc_now(),
            "sourceRunManifests": manifest_records,
            "packRoot": str(destination_root),
            "replacementDirectory": str(destination_root / "replacements"),
            "summary": {
                "runManifests": len(manifest_records),
                "runResults": run_result_count,
                "approvedResults": approved_result_count,
                "replacements": len(entries),
                "duplicateHashesCollapsed": duplicate_count,
                "supersededVersions": superseded_count,
                "unverifiedResultsSkipped": unverified_count,
            },
            "entries": entries,
        }
        atomic_json(staging_root / "approved-texture-pack.json", approved_manifest)
        atomic_json(staging_root / "installed-hd-manifest.json", approved_manifest)
        os.replace(staging_root, destination_root)
    finally:
        if staging_root.exists():
            shutil.rmtree(staging_root, ignore_errors=True)
    return approved_manifest


def write_launcher_texture_settings(settings_path: Path, mode: str, pack_root: Path) -> None:
    normalized_mode = mode.strip().lower()
    if normalized_mode not in {"original", "hd"}:
        raise ValueError("launcher texture mode must be Original or HD")
    value = "HD" if normalized_mode == "hd" else "Original"
    atomic_text(
        settings_path.resolve(),
        f"TextureMode={value}\nTexturePackRoot={pack_root.resolve()}\n",
    )


def create_run_directory(output_root: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = output_root.resolve() / f"run_{stamp}"
    suffix = 1
    while candidate.exists():
        candidate = output_root.resolve() / f"run_{stamp}_{suffix:02d}"
        suffix += 1
    candidate.mkdir(parents=True)
    return candidate
