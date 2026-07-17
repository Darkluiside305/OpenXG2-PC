#!/usr/bin/env python3
"""Tests for the worklist-driven OpenXG2 texture upscale core."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_texture_browser import build_catalog, write_browser
from index_pc_texture_extract import index_extract, runtime_hash
from texture_upscale_core import (
    APPROVED_PACK_SCHEMA,
    SETTINGS_SCHEMA,
    TEST_PACK_SCHEMA,
    TextureJob,
    build_approved_texture_pack,
    build_test_texture_pack,
    default_settings,
    discover_models,
    discover_pytorch_models,
    load_settings,
    load_worklist,
    new_test_pack_path,
    output_size,
    run_queue,
    sha256_file,
    update_run_review,
    validate_settings,
    write_launcher_texture_settings,
)
from texture_upscale_worker import latest_unfinished_plan


class TextureUpscaleCoreTests(unittest.TestCase):
    def test_browser_bulk_queue_is_limited_to_filtered_results(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_text:
            browser = Path(temporary_text) / "texture-browser.html"
            write_browser(browser, {"items": []})
            html = browser.read_text(encoding="utf-8")
            self.assertIn("Queue Filtered Ready", html)
            self.assertIn("Clear Filtered Ready", html)
            self.assertIn(
                'const filteredReady = state.filtered.filter(item => item.disposition === "ready");',
                html,
            )
            self.assertNotIn(
                'CATALOG.items.filter(item => item.disposition === "ready").forEach',
                html,
            )

    def test_browser_catalog_tracks_each_asset_group_and_source_file(self) -> None:
        shared = {
            "confidence": "decoded",
            "sourceFormat": "CI8",
            "png": "png/shared.png",
            "uniquePng": "unique/0123456789abcdef_2x2.png",
            "width": 2,
            "height": 2,
            "runtimeHash": "0123456789abcdef",
            "rgbaSha256": "a" * 64,
            "runtimeObserved": False,
            "note": "",
        }
        index = {
            "textures": [
                shared | {"kind": "cmp-texture", "sourceRelative": "BIKES/Bike1.cmp"},
                shared | {"kind": "track-texture", "sourceRelative": "TRACKS/aqua1.pcb"},
                {
                    **shared,
                    "kind": "font-glyph",
                    "sourceRelative": "BULK/DATA/font.bin",
                    "uniquePng": "unique/fedcba9876543210_2x2.png",
                    "runtimeHash": "fedcba9876543210",
                    "rgbaSha256": "b" * 64,
                },
            ]
        }
        profiles_path = Path(__file__).resolve().parent.parent / "texture_upscale_profiles.json"
        profiles = json.loads(profiles_path.read_text(encoding="utf-8"))
        catalog = build_catalog(index, profiles)
        mixed = next(item for item in catalog["items"] if item["runtimeHash"] == "0123456789abcdef")
        self.assertEqual(mixed["assetGroups"], ["Bikes", "Tracks"])
        self.assertEqual(
            {instance["source"]: instance["assetGroup"] for instance in mixed["instances"]},
            {"BIKES/Bike1.cmp": "Bikes", "TRACKS/aqua1.pcb": "Tracks"},
        )
        self.assertEqual(mixed["disposition"], "review")
        self.assertEqual(catalog["countsByAssetGroup"], {"Bikes": 1, "Tracks": 1, "General": 1})

    def test_runtime_capture_is_indexed_as_a_verified_browser_source(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_text:
            root = Path(temporary_text)
            extract = root / "extract"
            textures = extract / "textures"
            textures.mkdir(parents=True)
            offline_source = textures / "offline.png"
            Image.new("RGBA", (2, 2), (10, 20, 30, 255)).save(offline_source)
            (extract / "manifest.json").write_text(
                json.dumps(
                    {
                        "sourceRoot": str(root / "game"),
                        "items": [
                            {
                                "kind": "track-texture",
                                "source": str(root / "game" / "TRACKS" / "test.pcb"),
                                "output": str(offline_source),
                                "format": "PCB-CI8",
                                "note": "",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            runtime_dump = root / "texture_pack" / "dump"
            runtime_dump.mkdir(parents=True)
            runtime_image = Image.new("RGBA", (4, 4), (90, 80, 70, 255))
            texture_hash = runtime_hash(4, 4, runtime_image.tobytes("raw", "BGRA"))
            runtime_image.save(runtime_dump / f"{texture_hash}_4x4.png")

            report = index_extract(extract, runtime_dump, root / "game")
            runtime_record = next(
                record for record in report["textures"] if record["kind"] == "runtime-capture"
            )
            self.assertTrue(runtime_record["runtimeObserved"])
            self.assertEqual(runtime_record["runtimeHash"], texture_hash)
            self.assertTrue((extract / runtime_record["uniquePng"]).is_file())
            self.assertEqual(report["summary"]["runtimeCaptureEntries"], 1)

            profiles_path = Path(__file__).resolve().parent.parent / "texture_upscale_profiles.json"
            profiles = json.loads(profiles_path.read_text(encoding="utf-8"))
            catalog = build_catalog(report, profiles)
            runtime_item = next(item for item in catalog["items"] if item["runtimeHash"] == texture_hash)
            self.assertEqual(runtime_item["assetGroups"], ["Runtime"])
            self.assertEqual(runtime_item["category"], "Runtime Captures")
            self.assertEqual(runtime_item["disposition"], "ready")
            self.assertTrue(runtime_item["runtimeObserved"])

    def test_default_settings_are_valid(self) -> None:
        settings = default_settings(Path(__file__).resolve().parent.parent)
        self.assertEqual(settings["schema"], SETTINGS_SCHEMA)
        validate_settings(settings)
        self.assertEqual(settings["profiles"]["track-environment"]["backend"], "ncnn")
        self.assertTrue(settings["backend"]["pytorchPython"].endswith("python.exe"))
        self.assertEqual(settings["profiles"]["ui-font"]["alphaResample"], "nearest")
        self.assertFalse(settings["profiles"]["candidate-hold"]["enabled"])

    def test_old_settings_gain_pytorch_defaults_without_losing_tuning(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_text:
            root = Path(temporary_text)
            path = root / "settings.json"
            saved = default_settings(root)
            saved["backend"].pop("pytorchPython")
            saved["backend"].pop("pytorchModelDirectory")
            saved["backend"].pop("pytorchDevice")
            saved["backend"].pop("pytorchPrecision")
            saved["backend"].pop("pytorchTileOverlap")
            for profile in saved["profiles"].values():
                profile.pop("backend")
            saved["profiles"]["track-environment"]["aiStrength"] = 22
            path.write_text(json.dumps(saved), encoding="utf-8")
            migrated = load_settings(path, root)
            validate_settings(migrated)
            self.assertEqual(migrated["profiles"]["track-environment"]["aiStrength"], 22)
            self.assertEqual(migrated["profiles"]["track-environment"]["backend"], "ncnn")
            self.assertEqual(migrated["backend"]["pytorchDevice"], "cuda")

    def test_output_size_honors_maximum_dimension(self) -> None:
        self.assertEqual(output_size(32, 16, 4, 2048), (128, 64))
        self.assertEqual(output_size(1024, 512, 4, 2048), (2048, 1024))

    def test_queue_checkpoints_and_resumes_completed_textures(self) -> None:
        class FakeRunner:
            def __init__(self, fail_id: str = "") -> None:
                self.fail_id = fail_id
                self.calls: list[str] = []

            def reset_cancel(self) -> None:
                pass

            def upscale(self, job: TextureJob, destination: Path, _settings: dict) -> dict:
                self.calls.append(job.id)
                if job.id == self.fail_id:
                    raise RuntimeError("vkQueueSubmit failed during test")
                destination.parent.mkdir(parents=True, exist_ok=True)
                Image.new("RGBA", (8, 8), (20, 40, 60, 255)).save(destination)
                return {
                    "id": job.id,
                    "name": job.name,
                    "output": str(destination),
                    "outputSHA256": sha256_file(destination),
                    "status": "generated",
                }

        with tempfile.TemporaryDirectory() as temporary_text:
            root = Path(temporary_text)
            source = root / "source.png"
            Image.new("RGBA", (2, 2), (10, 20, 30, 255)).save(source)
            jobs = [
                TextureJob(
                    id=f"texture-{index}",
                    name=f"Texture {index}",
                    image=f"unique/{index}.png",
                    source_path=source,
                    width=2,
                    height=2,
                    category="Tracks",
                    profile_id="track-environment",
                    disposition="ready",
                    runtime_hash=f"{index:016x}",
                    rgba_sha256=str(index) * 64,
                    work_status="queued",
                    note="",
                )
                for index in (1, 2)
            ]
            settings = default_settings(Path(__file__).resolve().parent.parent)
            run_directory = root / "run"
            first_runner = FakeRunner(fail_id="texture-2")
            first = run_queue(jobs, run_directory, settings, first_runner)
            self.assertEqual(first["status"], "failed")
            self.assertEqual(first["summary"]["generated"], 1)
            self.assertEqual(first["reviewSummary"]["pending"], 1)
            self.assertTrue((run_directory / "upscale-run.json").is_file())

            second_runner = FakeRunner()
            resumed = run_queue(jobs, run_directory, settings, second_runner, resume=True)
            self.assertEqual(second_runner.calls, ["texture-2"])
            self.assertEqual(resumed["status"], "completed")
            self.assertEqual(resumed["summary"]["generated"], 2)
            self.assertEqual(resumed["summary"]["resumed"], 1)
            self.assertEqual(resumed["reviewSummary"]["pending"], 2)

    def test_resume_latest_ignores_completed_unattended_run(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_text:
            local_app_data = Path(temporary_text)
            runs = local_app_data / "OpenXG2" / "texture_upscale_studio" / "runs"
            completed = runs / "run_1"
            unfinished = runs / "run_2"
            for directory, status in ((completed, "completed"), (unfinished, "failed")):
                directory.mkdir(parents=True)
                (directory / "unattended-plan.json").write_text("{}", encoding="utf-8")
                (directory / "upscale-run.json").write_text(
                    json.dumps({"status": status}),
                    encoding="utf-8",
                )
            with patch.dict("os.environ", {"LOCALAPPDATA": str(local_app_data)}):
                self.assertEqual(latest_unfinished_plan(), unfinished / "unattended-plan.json")

    def test_model_discovery_collapses_scaled_variants(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_text:
            root = Path(temporary_text)
            for name in ("video-x2", "video-x3", "video-x4", "general"):
                (root / f"{name}.param").write_bytes(b"param")
                (root / f"{name}.bin").write_bytes(b"bin")
            self.assertEqual(discover_models(root), ["general", "video"])

    def test_pytorch_model_discovery_accepts_supported_checkpoints(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_text:
            root = Path(temporary_text)
            for name in ("detail.pth", "safe.safetensors", "legacy.ckpt", "script.pt"):
                (root / name).write_bytes(b"model")
            (root / "ignore.bin").write_bytes(b"not a pytorch model")
            self.assertEqual(
                discover_pytorch_models(root),
                ["detail.pth", "legacy.ckpt", "safe.safetensors", "script.pt"],
            )

    def test_v2_worklist_resolves_stable_texture_id(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_text:
            root = Path(temporary_text)
            unique = root / "unique"
            unique.mkdir()
            source = unique / "0123456789abcdef_2x2.png"
            Image.new("RGBA", (2, 2), (20, 40, 60, 128)).save(source)
            rgba_sha256 = "a" * 64
            index = {
                "schema": "openxg2.pc-texture-index.v1",
                "textures": [
                    {
                        "kind": "track-texture",
                        "confidence": "decoded",
                        "sourceRelative": "TRACKS/test.pcb",
                        "sourceFormat": "PCB-CI8",
                        "png": "png/test.png",
                        "uniquePng": "unique/0123456789abcdef_2x2.png",
                        "width": 2,
                        "height": 2,
                        "runtimeHash": "0123456789abcdef",
                        "rgbaSha256": rgba_sha256,
                        "runtimeObserved": False,
                        "note": "",
                    }
                ],
            }
            (root / "texture-index.json").write_text(json.dumps(index), encoding="utf-8")
            browser = root / "texture-browser.html"
            browser.write_text("test", encoding="utf-8")
            item_id = "texture-" + rgba_sha256[:24]
            worklist = root / "worklist.json"
            worklist.write_text(
                json.dumps(
                    {
                        "schema": "openxg2.texture-worklist.v2",
                        "catalogFile": str(browser),
                        "items": [],
                        "work": {item_id: {"status": "queued", "note": "test"}},
                    }
                ),
                encoding="utf-8",
            )
            profiles = Path(__file__).resolve().parent.parent / "texture_upscale_profiles.json"
            loaded = load_worklist(worklist, profiles)
            self.assertEqual(len(loaded.jobs), 1)
            self.assertEqual(loaded.jobs[0].id, item_id)
            self.assertEqual(loaded.jobs[0].work_status, "queued")
            self.assertEqual(loaded.jobs[0].source_path, source)
            self.assertEqual(loaded.unresolved_ids, [])

    def test_sparse_test_pack_uses_runtime_hash_names(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_text:
            root = Path(temporary_text)
            source = root / "unique" / "0123456789abcdef_2x2.png"
            source.parent.mkdir()
            Image.new("RGBA", (2, 2), (10, 20, 30, 255)).save(source)
            output = root / "run" / "masters" / "test.png"
            output.parent.mkdir(parents=True)
            Image.new("RGBA", (8, 8), (15, 25, 35, 255)).save(output)
            run_manifest = root / "run" / "upscale-run.json"
            run_manifest.write_text(
                json.dumps(
                    {
                        "schema": "openxg2.texture-upscale-run.v1",
                        "results": [
                            {
                                "id": "texture-a",
                                "name": "Test texture",
                                "category": "Track & Environment",
                                "source": str(source),
                                "sourceRelative": "unique/0123456789abcdef_2x2.png",
                                "sourceWidth": 2,
                                "sourceHeight": 2,
                                "output": str(output),
                                "outputWidth": 8,
                                "outputHeight": 8,
                                "outputSHA256": sha256_file(output),
                                "status": "generated",
                                "runtimeObserved": False,
                                "runtimeSwept": True,
                                "runtimeReady": True,
                            },
                            {"id": "texture-b", "name": "Skipped failure", "status": "error"},
                        ],
                    }
                ),
                encoding="utf-8",
            )

            test_root = root / "test-packs"
            pack_root = new_test_pack_path(test_root)
            manifest = build_test_texture_pack(run_manifest, pack_root)
            replacement = pack_root / "replacements" / "0123456789abcdef.png"
            self.assertTrue(replacement.is_file())
            self.assertEqual(replacement.read_bytes(), output.read_bytes())
            self.assertEqual(manifest["schema"], TEST_PACK_SCHEMA)
            self.assertEqual(manifest["summary"]["replacements"], 1)
            self.assertFalse(manifest["entries"][0]["runtimeObserved"])
            self.assertTrue(manifest["entries"][0]["runtimeSwept"])
            self.assertTrue((pack_root / "installed-hd-manifest.json").is_file())
            self.assertTrue((pack_root / "test-batch.json").is_file())

            launcher_settings = root / "launcher.ini"
            write_launcher_texture_settings(launcher_settings, "HD", pack_root)
            self.assertEqual(
                launcher_settings.read_text(encoding="ascii").splitlines(),
                ["TextureMode=HD", f"TexturePackRoot={pack_root.resolve()}"],
            )
            write_launcher_texture_settings(launcher_settings, "Original", root / "full-pack")
            self.assertEqual(
                launcher_settings.read_text(encoding="ascii").splitlines(),
                ["TextureMode=Original", f"TexturePackRoot={(root / 'full-pack').resolve()}"],
            )

    def test_sparse_test_pack_rejects_offline_only_results(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_text:
            root = Path(temporary_text)
            output = root / "run" / "masters" / "offline.png"
            output.parent.mkdir(parents=True)
            Image.new("RGBA", (8, 8), (15, 25, 35, 255)).save(output)
            manifest = root / "run" / "upscale-run.json"
            manifest.write_text(
                json.dumps(
                    {
                        "schema": "openxg2.texture-upscale-run.v1",
                        "results": [
                            {
                                "id": "texture-offline",
                                "name": "Offline-only texture",
                                "runtimeHash": "0123456789abcdef",
                                "source": str(root / "unique" / "0123456789abcdef_2x2.png"),
                                "output": str(output),
                                "outputSHA256": sha256_file(output),
                                "status": "generated",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "no runtime-ready textures"):
                build_test_texture_pack(manifest, root / "test-pack")

    def test_review_decision_and_note_persist_in_run_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_text:
            manifest_path = Path(temporary_text) / "upscale-run.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "schema": "openxg2.texture-upscale-run.v1",
                        "results": [
                            {
                                "id": "texture-review",
                                "name": "Review texture",
                                "status": "generated",
                            },
                            {
                                "id": "texture-error",
                                "name": "Failed texture",
                                "status": "error",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            updated = update_run_review(
                manifest_path,
                "texture-review",
                "approved",
                "Edges and alpha look clean.",
            )
            reviewed = updated["results"][0]
            self.assertEqual(reviewed["reviewStatus"], "approved")
            self.assertEqual(reviewed["reviewNote"], "Edges and alpha look clean.")
            self.assertTrue(reviewed["reviewedAtUtc"])
            self.assertEqual(
                updated["reviewSummary"],
                {"reviewable": 1, "pending": 0, "approved": 1, "rejected": 0},
            )
            persisted = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(persisted["results"][0]["reviewStatus"], "approved")

    def test_approved_pack_aggregates_runs_and_uses_latest_approved_version(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_text:
            root = Path(temporary_text)
            runtime_hash = "0123456789abcdef"
            source = root / "source.png"
            Image.new("RGBA", (2, 2), (1, 2, 3, 255)).save(source)

            manifests: list[Path] = []
            outputs: list[Path] = []
            for index, color in enumerate(((20, 40, 60, 255), (80, 100, 120, 255)), start=1):
                run = root / f"run_{index}"
                output = run / "masters" / "texture.png"
                output.parent.mkdir(parents=True)
                Image.new("RGBA", (8, 8), color).save(output)
                manifest_path = run / "upscale-run.json"
                manifest_path.write_text(
                    json.dumps(
                        {
                            "schema": "openxg2.texture-upscale-run.v1",
                            "results": [
                                {
                                    "id": f"texture-version-{index}",
                                    "name": f"Version {index}",
                                    "category": "Tracks",
                                    "runtimeHash": runtime_hash,
                                    "source": str(source),
                                    "sourceWidth": 2,
                                    "sourceHeight": 2,
                                    "output": str(output),
                                    "outputWidth": 8,
                                    "outputHeight": 8,
                                    "outputSHA256": sha256_file(output),
                                    "status": "generated",
                                    "runtimeObserved": True,
                                    "reviewStatus": "approved",
                                    "reviewNote": f"Approved version {index}",
                                }
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                os.utime(manifest_path, (1000 + index, 1000 + index))
                manifests.append(manifest_path)
                outputs.append(output)

            rejected_output = root / "run_3" / "masters" / "rejected.png"
            rejected_output.parent.mkdir(parents=True)
            Image.new("RGBA", (8, 8), (200, 10, 10, 255)).save(rejected_output)
            rejected_manifest = root / "run_3" / "upscale-run.json"
            rejected_manifest.write_text(
                json.dumps(
                    {
                        "schema": "openxg2.texture-upscale-run.v1",
                        "results": [
                            {
                                "id": "texture-rejected",
                                "name": "Rejected texture",
                                "runtimeHash": "fedcba9876543210",
                                "source": str(source),
                                "output": str(rejected_output),
                                "outputSHA256": sha256_file(rejected_output),
                                "status": "generated",
                                "reviewStatus": "rejected",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            manifests.append(rejected_manifest)

            pack_root = root / "approved-pack"
            approved = build_approved_texture_pack(manifests, pack_root)
            replacement = pack_root / "replacements" / f"{runtime_hash}.png"
            self.assertEqual(approved["schema"], APPROVED_PACK_SCHEMA)
            self.assertEqual(approved["summary"]["approvedResults"], 2)
            self.assertEqual(approved["summary"]["replacements"], 1)
            self.assertEqual(approved["summary"]["supersededVersions"], 1)
            self.assertEqual(replacement.read_bytes(), outputs[1].read_bytes())
            self.assertFalse((pack_root / "replacements" / "fedcba9876543210.png").exists())
            self.assertTrue((pack_root / "approved-texture-pack.json").is_file())
            self.assertTrue((pack_root / "installed-hd-manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
