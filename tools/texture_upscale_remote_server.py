#!/usr/bin/env python3
"""LAN control server for OpenXG2 texture upscaling."""

from __future__ import annotations

import argparse
import copy
import hmac
import json
import mimetypes
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from texture_upscale_core import (
    UNATTENDED_PLAN_SCHEMA,
    LocalNcnnUpscaler,
    atomic_json,
    create_run_directory,
    default_settings,
    discover_models,
    discover_pytorch_models,
    load_run_manifest,
    load_settings,
    load_worklist,
    save_settings,
    utc_now,
    validate_settings,
)


CONFIG_SCHEMA = "openxg2.remote-upscale-server.v1"
ALLOWED_MODEL_SUFFIXES = {".pth", ".pt", ".ckpt", ".safetensors"}
MAX_JSON_BODY = 32 * 1024 * 1024
MAX_MODEL_BODY = 2 * 1024 * 1024 * 1024


def application_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_root() -> Path:
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return local / "OpenXG2" / "remote_upscale_server"


def default_config() -> dict[str, Any]:
    root = data_root()
    return {
        "schema": CONFIG_SCHEMA,
        "version": 1,
        "host": "0.0.0.0",
        "port": 8765,
        "token": secrets.token_urlsafe(24),
        "extractRoot": "",
        "worklist": "",
        "outputRoot": str(root / "runs"),
        "modelRoot": str(root / "models"),
    }


def load_config(path: Path) -> dict[str, Any]:
    config = default_config()
    if path.is_file():
        saved = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(saved, dict) or saved.get("schema") != CONFIG_SCHEMA:
            raise ValueError(f"unsupported remote server config: {path}")
        config.update(saved)
    config["schema"] = CONFIG_SCHEMA
    config["port"] = int(config.get("port", 8765))
    if not 1 <= config["port"] <= 65535:
        raise ValueError("server port must be from 1 through 65535")
    if not str(config.get("token", "")).strip():
        config["token"] = secrets.token_urlsafe(24)
    return config


def save_config(path: Path, config: dict[str, Any]) -> None:
    atomic_json(path, config)


def apply_bundle(config: dict[str, Any], bundle: Path) -> None:
    bundle = bundle.resolve()
    extract = bundle / "source-textures"
    worklist = bundle / "openxg2-texture-worklist.json"
    models = bundle / "models"
    runs = bundle / "completed-runs"
    if not (extract / "texture-index.json").is_file():
        raise FileNotFoundError(f"bundle source texture index was not found: {extract}")
    if not worklist.is_file():
        raise FileNotFoundError(f"bundle worklist was not found: {worklist}")
    config["extractRoot"] = str(extract)
    config["worklist"] = str(worklist)
    config["modelRoot"] = str(models)
    config["outputRoot"] = str(runs)


def lan_address() -> str:
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))
        return str(probe.getsockname()[0])
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"
    finally:
        probe.close()


class RemoteUpscaleState:
    def __init__(self, config_path: Path, bundle: Path | None = None) -> None:
        self.root = application_root()
        self.config_path = config_path.resolve()
        self.settings_path = data_root() / "settings.json"
        self.uploaded_worklist = data_root() / "worklists" / "current.json"
        self.preview_root = data_root() / "previews"
        self.log_path = data_root() / "remote-server.log"
        self.lock = threading.RLock()
        self.worker: subprocess.Popen[Any] | None = None
        self.worker_plan: Path | None = None
        self.preview_thread: threading.Thread | None = None
        self.preview_status: dict[str, Any] = {"state": "idle", "jobId": "", "error": "", "path": ""}
        self.config = load_config(self.config_path)
        self.bundle_settings: Path | None = None
        if bundle:
            apply_bundle(self.config, bundle)
            candidate = bundle.resolve() / "remote-settings.json"
            if candidate.is_file():
                self.bundle_settings = candidate
        self._ensure_directories()
        self._load_server_settings()
        save_config(self.config_path, self.config)

    def _ensure_directories(self) -> None:
        for key in ("outputRoot", "modelRoot"):
            value = str(self.config.get(key, "")).strip()
            if value:
                Path(value).expanduser().resolve().mkdir(parents=True, exist_ok=True)
        self.preview_root.mkdir(parents=True, exist_ok=True)
        self.uploaded_worklist.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def _load_server_settings(self) -> None:
        import_path = str(self.bundle_settings) if self.bundle_settings else ""
        if self.bundle_settings and self.config.get("importedSettingsFrom") != import_path:
            self.settings = load_settings(self.bundle_settings, self.root)
            self.config["importedSettingsFrom"] = import_path
            self.log(f"Imported profile settings from bundle: {self.bundle_settings}")
        else:
            self.settings = load_settings(self.settings_path, self.root)
        self._rebase_settings()
        save_settings(self.settings_path, self.settings)

    def _rebase_settings(self) -> None:
        defaults = default_settings(self.root)
        backend = self.settings["backend"]
        backend["executable"] = defaults["backend"]["executable"]
        backend["modelDirectory"] = defaults["backend"]["modelDirectory"]
        backend["pytorchModelDirectory"] = str(Path(self.config["modelRoot"]).resolve())
        runtime_python = Path(defaults["backend"]["pytorchPython"])
        shared_runtime = data_root().parent / "texture_upscale_studio" / "pytorch-runtime" / "Scripts" / "python.exe"
        if not runtime_python.is_file() and shared_runtime.is_file():
            runtime_python = shared_runtime
        backend["pytorchPython"] = str(runtime_python)
        self.settings["outputRoot"] = str(Path(self.config["outputRoot"]).resolve())

    def log(self, message: str) -> None:
        line = f"[{utc_now()}] {str(message).rstrip()}"
        with self.lock:
            with self.log_path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(line + "\n")
        print(line, flush=True)

    def update_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            for key in ("extractRoot", "worklist", "outputRoot", "modelRoot"):
                if key in payload:
                    self.config[key] = str(Path(str(payload[key])).expanduser().resolve()) if payload[key] else ""
            if "port" in payload:
                port = int(payload["port"])
                if not 1 <= port <= 65535:
                    raise ValueError("port must be from 1 through 65535")
                self.config["port"] = port
            extract_value = str(self.config.get("extractRoot", "")).strip()
            extract = Path(extract_value) if extract_value else None
            if extract and not (extract / "texture-index.json").is_file():
                raise FileNotFoundError(f"texture-index.json was not found under {extract}")
            worklist_value = str(self.config.get("worklist", "")).strip()
            worklist = Path(worklist_value) if worklist_value else None
            if worklist and not worklist.is_file():
                raise FileNotFoundError(f"worklist was not found: {worklist}")
            self._ensure_directories()
            self._rebase_settings()
            save_settings(self.settings_path, self.settings)
            save_config(self.config_path, self.config)
        self.log("Server paths updated")
        return self.public_config()

    def public_config(self) -> dict[str, Any]:
        return {key: value for key, value in self.config.items() if key != "token"}

    def load_jobs(self) -> Any:
        worklist = Path(str(self.config.get("worklist", "")))
        extract = Path(str(self.config.get("extractRoot", "")))
        if not worklist.is_file():
            raise FileNotFoundError("configure or upload a worklist first")
        if not (extract / "texture-index.json").is_file():
            raise FileNotFoundError("configure the source-textures extraction first")
        return load_worklist(worklist, self.root / "texture_upscale_profiles.json", extract)

    def jobs_payload(self) -> dict[str, Any]:
        loaded = self.load_jobs()
        return {
            "schema": loaded.schema,
            "unresolved": loaded.unresolved_ids,
            "jobs": [
                {
                    "id": job.id,
                    "name": job.name,
                    "category": job.category,
                    "profile": job.profile_id,
                    "status": job.work_status,
                    "width": job.width,
                    "height": job.height,
                    "runtimeReady": job.runtime_ready,
                }
                for job in loaded.jobs
            ],
        }

    def upload_worklist_json(self, raw: bytes) -> dict[str, Any]:
        payload = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(payload, dict) or not str(payload.get("schema", "")).startswith("openxg2.texture-worklist.v"):
            raise ValueError("the uploaded JSON is not an OpenXG2 texture worklist")
        atomic_json(self.uploaded_worklist, payload)
        self.config["worklist"] = str(self.uploaded_worklist.resolve())
        save_config(self.config_path, self.config)
        loaded = self.load_jobs()
        self.log(f"Uploaded worklist with {len(loaded.jobs)} resolved textures")
        return {"jobs": len(loaded.jobs), "unresolved": len(loaded.unresolved_ids)}

    def models_payload(self) -> dict[str, list[str]]:
        backend = self.settings["backend"]
        return {
            "ncnn": discover_models(Path(str(backend["modelDirectory"]))),
            "pytorch": discover_pytorch_models(Path(str(backend["pytorchModelDirectory"]))),
        }

    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        candidate = copy.deepcopy(self.settings)
        if "backend" in payload and isinstance(payload["backend"], dict):
            for key in ("gpuId", "threads", "pytorchDevice", "pytorchPrecision", "pytorchTileOverlap"):
                if key in payload["backend"]:
                    candidate["backend"][key] = payload["backend"][key]
        if "profiles" in payload and isinstance(payload["profiles"], dict):
            for profile_id, values in payload["profiles"].items():
                if profile_id not in candidate["profiles"] or not isinstance(values, dict):
                    continue
                for key in (
                    "enabled", "backend", "model", "scale", "tileSize", "tta", "minimumInput",
                    "maximumDimension", "aiStrength", "baseResample", "preserveAlpha", "alphaResample",
                    "sharpenPercent", "sharpenRadius", "sharpenThreshold",
                ):
                    if key in values:
                        candidate["profiles"][profile_id][key] = values[key]
        self.settings = candidate
        self._rebase_settings()
        validate_settings(self.settings)
        save_settings(self.settings_path, self.settings)
        self.log("Remote profile settings saved")
        return self.settings

    def import_model(self, filename: str, stream: Any, length: int) -> dict[str, Any]:
        safe_name = Path(filename).name
        if not safe_name or Path(safe_name).suffix.lower() not in ALLOWED_MODEL_SUFFIXES:
            raise ValueError("model must use .pth, .pt, .ckpt, or .safetensors")
        if length <= 0 or length > MAX_MODEL_BODY:
            raise ValueError(f"model upload must be from 1 through {MAX_MODEL_BODY} bytes")
        destination = Path(self.config["modelRoot"]) / safe_name
        temporary = destination.with_suffix(destination.suffix + ".upload")
        remaining = length
        try:
            with temporary.open("wb") as output:
                while remaining:
                    chunk = stream.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ConnectionError("model upload ended before all bytes arrived")
                    output.write(chunk)
                    remaining -= len(chunk)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        self.log(f"Imported PyTorch model: {safe_name}")
        return {"name": safe_name, "bytes": destination.stat().st_size}

    def _worker_command(self, plan_path: Path) -> list[str]:
        if getattr(sys, "frozen", False):
            worker = self.root / "Texture Upscale Worker.exe"
            command = [str(worker), "--plan", str(plan_path)]
        else:
            worker = self.root / "tools" / "texture_upscale_worker.py"
            command = [sys.executable, str(worker), "--plan", str(plan_path)]
        if not worker.is_file():
            raise FileNotFoundError(f"upscale worker was not found: {worker}")
        return command

    def _spawn_worker(self, plan_path: Path) -> None:
        if self.worker and self.worker.poll() is None:
            raise RuntimeError("an upscale worker is already running")
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.worker = subprocess.Popen(
            self._worker_command(plan_path),
            cwd=self.root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )
        self.worker_plan = plan_path

    def start_run(self, included_ids: list[str]) -> dict[str, Any]:
        with self.lock:
            loaded = self.load_jobs()
            available = {job.id: job for job in loaded.jobs}
            ids = [str(item) for item in included_ids if str(item) in available]
            if not ids:
                ids = [job.id for job in loaded.jobs if job.work_status == "queued"]
            if not ids:
                raise ValueError("the remote queue has no included textures")
            disabled = sorted({available[item].profile_id for item in ids if not self.settings["profiles"][available[item].profile_id]["enabled"]})
            if disabled:
                raise ValueError("selected textures use disabled profiles: " + ", ".join(disabled))
            validate_settings(self.settings)
            run_directory = create_run_directory(Path(self.config["outputRoot"]))
            plan_path = run_directory / "unattended-plan.json"
            plan = {
                "schema": UNATTENDED_PLAN_SCHEMA,
                "createdAtUtc": utc_now(),
                "worklist": str(Path(self.config["worklist"]).resolve()),
                "extractRoot": str(Path(self.config["extractRoot"]).resolve()),
                "outputDirectory": str(run_directory.resolve()),
                "includedIds": ids,
                "settings": copy.deepcopy(self.settings),
            }
            atomic_json(plan_path, plan)
            self._spawn_worker(plan_path)
        self.log(f"Started remote run with {len(ids)} textures: {run_directory.name}")
        return {"runDirectory": str(run_directory), "textures": len(ids)}

    def latest_plan(self, unfinished_only: bool = True) -> Path:
        output = Path(self.config["outputRoot"])
        candidates: list[Path] = []
        for plan in output.glob("run_*/unattended-plan.json"):
            manifest = plan.parent / "upscale-run.json"
            status = ""
            if manifest.is_file():
                try:
                    status = str(load_run_manifest(manifest).get("status", ""))
                except (OSError, ValueError):
                    pass
            if not unfinished_only or status != "completed":
                candidates.append(plan)
        if not candidates:
            raise FileNotFoundError("no unfinished remote run was found")
        return max(candidates, key=lambda item: item.stat().st_mtime)

    def resume_run(self) -> dict[str, Any]:
        with self.lock:
            plan = self.latest_plan()
            self._spawn_worker(plan)
        self.log(f"Resumed remote run: {plan.parent.name}")
        return {"runDirectory": str(plan.parent)}

    def stop_run(self) -> dict[str, Any]:
        with self.lock:
            if not self.worker or self.worker.poll() is not None:
                return {"stopped": False, "message": "no worker owned by this server is running"}
            pid = self.worker.pid
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/T"], capture_output=True, check=False)
            else:
                self.worker.terminate()
            self.worker.wait(timeout=10)
        self.log(f"Stopped remote worker process {pid}")
        return {"stopped": True, "pid": pid}

    def start_preview(self, job_id: str) -> dict[str, Any]:
        with self.lock:
            if self.preview_thread and self.preview_thread.is_alive():
                raise RuntimeError("a preview is already running")
            loaded = self.load_jobs()
            job = next((item for item in loaded.jobs if item.id == job_id), None)
            if not job:
                raise KeyError("texture was not found in the current worklist")
            output = self.preview_root / f"{job.id}.png"
            self.preview_status = {"state": "running", "jobId": job.id, "error": "", "path": ""}

            def work() -> None:
                try:
                    runner = LocalNcnnUpscaler(self.log)
                    runner.upscale(job, output, copy.deepcopy(self.settings))
                    with self.lock:
                        self.preview_status = {"state": "ready", "jobId": job.id, "error": "", "path": str(output)}
                    self.log(f"Preview ready: {job.name}")
                except Exception as error:
                    with self.lock:
                        self.preview_status = {"state": "error", "jobId": job.id, "error": str(error), "path": ""}
                    self.log(f"Preview failed: {error}")

            self.preview_thread = threading.Thread(target=work, name="remote-preview", daemon=True)
            self.preview_thread.start()
        return copy.deepcopy(self.preview_status)

    def latest_run_state(self) -> dict[str, Any]:
        output = Path(self.config["outputRoot"])
        manifests = list(output.glob("run_*/upscale-run.json")) if output.is_dir() else []
        if not manifests:
            return {"status": "idle", "summary": {}, "directory": "", "results": []}
        manifest_path = max(manifests, key=lambda item: item.stat().st_mtime)
        try:
            manifest = load_run_manifest(manifest_path)
        except (OSError, ValueError) as error:
            return {"status": "error", "summary": {}, "directory": str(manifest_path.parent), "error": str(error), "results": []}
        results = manifest.get("results", [])
        return {
            "status": manifest.get("status", ""),
            "summary": manifest.get("summary", {}),
            "directory": str(manifest_path.parent),
            "results": [
                {"id": item.get("id", ""), "name": item.get("name", ""), "profile": item.get("profile", ""), "error": item.get("error", "")}
                for item in results[-25:]
            ],
        }

    def status_payload(self) -> dict[str, Any]:
        with self.lock:
            worker_running = bool(self.worker and self.worker.poll() is None)
            worker_pid = self.worker.pid if worker_running and self.worker else None
            config = self.public_config()
            preview = copy.deepcopy(self.preview_status)
        configured = False
        queue_count = 0
        unresolved = 0
        config_error = ""
        try:
            loaded = self.load_jobs()
            queue_count = len(loaded.jobs)
            unresolved = len(loaded.unresolved_ids)
            configured = True
        except Exception as error:
            config_error = str(error)
        return {
            "server": {"name": socket.gethostname(), "version": 1, "lanAddress": lan_address()},
            "configured": configured,
            "configurationError": config_error,
            "config": config,
            "queueCount": queue_count,
            "unresolved": unresolved,
            "worker": {"running": worker_running, "pid": worker_pid},
            "run": self.latest_run_state(),
            "preview": preview,
            "models": self.models_payload(),
        }

    def log_tail(self, count: int) -> str:
        paths = [self.log_path]
        try:
            plan = self.latest_plan(unfinished_only=False)
            paths.append(plan.parent / "upscale-worker.log")
        except FileNotFoundError:
            pass
        lines: list[str] = []
        for path in paths:
            if path.is_file():
                try:
                    lines.extend(path.read_text(encoding="utf-8", errors="replace").splitlines())
                except OSError:
                    pass
        return "\n".join(lines[-max(1, min(count, 2000)):])

    def image_path(self, kind: str, job_id: str) -> Path:
        loaded = self.load_jobs()
        job = next((item for item in loaded.jobs if item.id == job_id), None)
        if not job:
            raise KeyError("texture was not found")
        if kind == "source":
            return job.source_path
        if kind == "preview":
            path = self.preview_root / f"{job.id}.png"
            if path.is_file():
                return path
            raise FileNotFoundError("preview is not ready")
        if kind == "output":
            output = Path(self.config["outputRoot"])
            manifests = sorted(output.glob("run_*/upscale-run.json"), key=lambda item: item.stat().st_mtime, reverse=True)
            for manifest_path in manifests:
                manifest = load_run_manifest(manifest_path)
                result = next((item for item in manifest.get("results", []) if item.get("id") == job.id and item.get("output")), None)
                if result:
                    path = Path(str(result["output"]))
                    if not path.is_absolute():
                        path = manifest_path.parent / path
                    if path.is_file():
                        return path
            raise FileNotFoundError("no completed output was found for this texture")
        raise ValueError("unsupported image kind")


class RemoteRequestHandler(BaseHTTPRequestHandler):
    server_version = "OpenXG2Remote/1"

    @property
    def state(self) -> RemoteUpscaleState:
        return self.server.state  # type: ignore[attr-defined]

    def log_message(self, _format: str, *_args: Any) -> None:
        return

    def _authorized(self) -> bool:
        token = self.headers.get("Authorization", "")
        if token.lower().startswith("bearer "):
            token = token[7:]
        else:
            query = parse_qs(urlparse(self.path).query)
            token = query.get("token", [""])[0]
        return hmac.compare_digest(token, str(self.state.config["token"]))

    def _json(self, payload: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, error: Exception, status: HTTPStatus = HTTPStatus.BAD_REQUEST) -> None:
        self.state.log(f"API error: {error}")
        self._json({"error": str(error)}, status)

    def _body(self, maximum: int = MAX_JSON_BODY) -> bytes:
        length = int(self.headers.get("Content-Length", "0"))
        if length < 0 or length > maximum:
            raise ValueError(f"request body is larger than {maximum} bytes")
        return self.rfile.read(length)

    def _request_json(self) -> dict[str, Any]:
        raw = self._body()
        if not raw:
            return {}
        value = json.loads(raw.decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("request JSON must be an object")
        return value

    def _require_auth(self) -> bool:
        if self._authorized():
            return True
        self._json({"error": "invalid or missing access token"}, HTTPStatus.UNAUTHORIZED)
        return False

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/index.html"}:
            dashboard = self.state.root / "remote_dashboard.html"
            if not dashboard.is_file():
                self._error(FileNotFoundError(f"dashboard was not found: {dashboard}"), HTTPStatus.NOT_FOUND)
                return
            body = dashboard.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if not self._require_auth():
            return
        try:
            query = parse_qs(parsed.query)
            if parsed.path == "/api/status":
                self._json(self.state.status_payload())
            elif parsed.path == "/api/jobs":
                self._json(self.state.jobs_payload())
            elif parsed.path == "/api/settings":
                self._json(self.state.settings)
            elif parsed.path == "/api/log":
                count = int(query.get("tail", ["300"])[0])
                body = self.state.log_tail(count).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            elif parsed.path == "/api/image":
                path = self.state.image_path(query.get("kind", ["source"])[0], query.get("id", [""])[0])
                body = path.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            else:
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except Exception as error:
            self._error(error)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if not self._require_auth():
            return
        try:
            if parsed.path == "/api/config":
                self._json(self.state.update_config(self._request_json()))
            elif parsed.path == "/api/worklist":
                self._json(self.state.upload_worklist_json(self._body()))
            elif parsed.path == "/api/settings":
                self._json(self.state.update_settings(self._request_json()))
            elif parsed.path == "/api/model":
                filename = self.headers.get("X-Filename", "")
                length = int(self.headers.get("Content-Length", "0"))
                self._json(self.state.import_model(filename, self.rfile, length))
            elif parsed.path == "/api/start":
                payload = self._request_json()
                ids = payload.get("includedIds", [])
                if not isinstance(ids, list):
                    raise ValueError("includedIds must be a list")
                self._json(self.state.start_run(ids))
            elif parsed.path == "/api/resume":
                self._json(self.state.resume_run())
            elif parsed.path == "/api/stop":
                self._json(self.state.stop_run())
            elif parsed.path == "/api/preview":
                self._json(self.state.start_preview(str(self._request_json().get("id", ""))))
            else:
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except Exception as error:
            self._error(error)


class RemoteHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], state: RemoteUpscaleState) -> None:
        self.state = state
        super().__init__(address, RemoteRequestHandler)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, help="portable server bundle containing source-textures and a worklist")
    parser.add_argument("--host", help="listen address; defaults to the saved setting")
    parser.add_argument("--port", type=int, help="listen port; defaults to 8765")
    parser.add_argument("--token", help="replace the saved access token")
    parser.add_argument("--no-browser", action="store_true", help="do not open the local dashboard")
    parser.add_argument("--self-test", action="store_true")
    return parser.parse_args()


def run_self_test() -> int:
    root = data_root() / "self-test"
    config = default_config()
    config["outputRoot"] = str(root / "runs")
    config["modelRoot"] = str(root / "models")
    atomic_json(root / "config.json", config)
    loaded = load_config(root / "config.json")
    assert loaded["schema"] == CONFIG_SCHEMA
    assert loaded["token"]
    print("OpenXG2 Remote Upscale Server self-test passed")
    return 0


def main() -> int:
    args = parse_args()
    if args.self_test:
        return run_self_test()
    config_path = data_root() / "config.json"
    try:
        state = RemoteUpscaleState(config_path, args.bundle)
        if args.host:
            state.config["host"] = args.host
        if args.port:
            state.config["port"] = args.port
        if args.token:
            state.config["token"] = args.token
        save_config(config_path, state.config)
        host = str(state.config["host"])
        port = int(state.config["port"])
        server = RemoteHTTPServer((host, port), state)
        local_url = f"http://127.0.0.1:{port}/?token={state.config['token']}"
        remote_url = f"http://{lan_address()}:{port}/?token={state.config['token']}"
        info = (
            "OpenXG2 Remote Upscale Server\n"
            f"Local dashboard: {local_url}\n"
            f"LAN dashboard:   {remote_url}\n"
            "Keep the access token private. Press Ctrl+C to stop the control server.\n"
        )
        (data_root() / "connection-info.txt").write_text(info, encoding="utf-8")
        print(info, flush=True)
        state.log(f"Listening on {host}:{port}")
        if not args.no_browser:
            threading.Timer(1.0, lambda: webbrowser.open(local_url)).start()
        try:
            server.serve_forever(poll_interval=0.5)
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0
    except Exception as error:
        print(f"Remote server failed: {error}", file=sys.stderr)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
