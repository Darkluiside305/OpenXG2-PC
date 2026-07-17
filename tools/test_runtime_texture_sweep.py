#!/usr/bin/env python3
"""Tests for progression-independent retail texture cooking."""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_runtime_texture_sweep import build_sweep, cook_runtime_surface
from build_texture_browser import build_catalog
from index_pc_texture_extract import runtime_hash
from texture_upscale_core import result_has_verified_runtime_identity


class RuntimeTextureSweepTests(unittest.TestCase):
    def test_cooker_replays_palette_guard_alpha_and_surface_fill(self) -> None:
        source = Image.new("RGBA", (3, 2))
        source.putdata(
            [
                (0, 0, 0, 255),
                (255, 0, 0, 0),
                (255, 255, 255, 255),
                (65, 74, 57, 255),
                (197, 205, 230, 255),
                (32, 32, 32, 255),
            ]
        )

        cooked = cook_runtime_surface(source)

        self.assertEqual(cooked.size, (4, 2))
        self.assertEqual(cooked.getpixel((0, 0)), (0, 0, 8, 255))
        self.assertEqual(cooked.getpixel((1, 0)), (0, 0, 0, 255))
        self.assertEqual(cooked.getpixel((0, 1)), (66, 74, 58, 255))
        self.assertEqual(cooked.getpixel((1, 1)), (197, 206, 230, 255))
        self.assertEqual(cooked.getpixel((3, 0)), cooked.getpixel((2, 1)))
        self.assertEqual(cooked.getpixel((3, 1)), cooked.getpixel((2, 1)))

    def test_sweep_rekeys_track_texture_and_marks_exact_capture(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            unique = root / "unique" / "decoded_3x2.png"
            unique.parent.mkdir(parents=True)
            source = Image.new("RGBA", (3, 2), (65, 74, 57, 255))
            source.putpixel((2, 1), (32, 32, 32, 255))
            source.save(unique)
            cooked = cook_runtime_surface(source)
            cooked_hash = runtime_hash(
                cooked.width,
                cooked.height,
                cooked.tobytes("raw", "BGRA"),
            )
            cooked_digest = __import__("hashlib").sha256(cooked.tobytes("raw", "RGBA")).hexdigest()
            decoded_hash = runtime_hash(3, 2, source.tobytes("raw", "BGRA"))
            decoded_digest = __import__("hashlib").sha256(source.tobytes("raw", "RGBA")).hexdigest()
            index = {
                "schema": "openxg2.pc-texture-index.v1",
                "summary": {},
                "textures": [
                    {
                        "index": 0,
                        "kind": "track-texture",
                        "confidence": "decoded",
                        "source": "C:/game/TRACKS/test.pcb",
                        "sourceRelative": "TRACKS/test.pcb",
                        "sourceFormat": "PCB-CI8",
                        "sourceImage": unique.as_posix(),
                        "png": "unique/decoded_3x2.png",
                        "uniquePng": "unique/decoded_3x2.png",
                        "width": 3,
                        "height": 2,
                        "runtimeHash": decoded_hash,
                        "rgbaSha256": decoded_digest,
                        "runtimeObserved": False,
                        "note": "fixture",
                    },
                    {
                        "index": 1,
                        "kind": "runtime-capture",
                        "confidence": "runtime-captured",
                        "source": "C:/capture.png",
                        "sourceRelative": "RUNTIME/test",
                        "sourceFormat": "D3D9 final upload RGBA8",
                        "sourceImage": "C:/capture.png",
                        "png": "runtime/capture.png",
                        "uniquePng": "runtime/capture.png",
                        "width": cooked.width,
                        "height": cooked.height,
                        "runtimeHash": cooked_hash,
                        "rgbaSha256": cooked_digest,
                        "runtimeObserved": True,
                        "note": "fixture",
                    },
                ],
            }
            (root / "texture-index.json").write_text(json.dumps(index), encoding="utf-8")

            report = build_sweep(root)
            updated = json.loads((root / "texture-index.json").read_text(encoding="utf-8"))
            track = updated["textures"][0]

            self.assertEqual(report["summary"]["uniqueRuntimeTextures"], 1)
            self.assertEqual(report["summary"]["observedUniqueRuntimeTextures"], 1)
            self.assertEqual(track["runtimeHash"], cooked_hash)
            self.assertTrue(track["runtimeObserved"])
            self.assertTrue(track["runtimeSwept"])
            self.assertTrue(track["runtimeReady"])
            self.assertEqual((track["width"], track["height"]), cooked.size)
            self.assertEqual(track["decodedRuntimeHash"], decoded_hash)
            self.assertTrue((root / track["uniquePng"]).is_file())
            self.assertTrue((root / "texture-index.pre-sweep.json").is_file())

            profiles = {
                "profiles": [
                    {
                        "id": "track-environment",
                        "shortLabel": "Track",
                        "label": "Track",
                        "disposition": "ready",
                    }
                ]
            }
            catalog = build_catalog(updated, profiles)
            item = next(item for item in catalog["items"] if "track-texture" in item["kinds"])
            self.assertTrue(item["runtimeReady"])
            self.assertTrue(item["runtimeSwept"])
            self.assertEqual(item["disposition"], "ready")
            self.assertTrue(result_has_verified_runtime_identity(item))


if __name__ == "__main__":
    unittest.main()
