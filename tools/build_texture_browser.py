#!/usr/bin/env python3
"""Build a standalone visual browser for an OpenXG2 texture extraction."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PROFILE_BY_KIND = {
    "runtime-capture": "track-environment",
    "track-texture": "track-environment",
    "cmp-texture": "vehicle-character",
    "font-glyph": "ui-font",
    "loose-texture": "source-review",
    "bank-texture": "candidate-hold",
    "archive-image-candidate": "candidate-hold",
    "archive-texture": "candidate-hold",
}

CATEGORY_BY_KIND = {
    "runtime-capture": "Runtime Captures",
    "track-texture": "Tracks",
    "cmp-texture": "Bikes & Characters",
    "font-glyph": "Fonts & UI",
    "loose-texture": "Loose Sources",
    "bank-texture": "Shared Banks",
    "archive-image-candidate": "Archive Candidates",
    "archive-texture": "Archive Candidates",
}

CATEGORY_ORDER = {
    "Runtime Captures": 0,
    "Tracks": 1,
    "Bikes & Characters": 2,
    "Fonts & UI": 3,
    "Loose Sources": 4,
    "Shared Banks": 5,
    "Archive Candidates": 6,
    "Other": 7,
}

ASSET_GROUP_ORDER = {
    "Runtime": 0,
    "Bikes": 1,
    "Tracks": 2,
    "General": 3,
    "Other": 4,
}

DISPOSITION_ORDER = {"ready": 0, "review": 1, "hold": 2}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError(f"expected a JSON object in {path}")
    return value


def compact_name(record: dict[str, Any]) -> str:
    if str(record.get("kind", "")) == "runtime-capture":
        return f"Runtime / {record.get('runtimeHash', 'unknown')}"
    source = Path(str(record.get("sourceRelative", "unknown"))).stem
    texture = Path(str(record.get("png", "texture"))).stem
    texture = re.sub(r"_cm[d]?a?[0-9a-f]+.*$", "", texture, flags=re.IGNORECASE)
    texture = re.sub(r"_img[0-9a-f]+.*$", "", texture, flags=re.IGNORECASE)
    texture = texture.replace("_", " ")
    return f"{source} / {texture}"


def profile_for(records: list[dict[str, Any]]) -> str:
    if any(str(record.get("confidence", "")) == "candidate" for record in records):
        return "candidate-hold"
    kinds = {str(record.get("kind", "")) for record in records}
    for kind in ("runtime-capture", "font-glyph", "cmp-texture", "track-texture", "loose-texture"):
        if kind in kinds:
            return PROFILE_BY_KIND[kind]
    return "source-review"


def category_for(records: list[dict[str, Any]]) -> str:
    kinds = {str(record.get("kind", "")) for record in records}
    for kind in (
        "runtime-capture",
        "font-glyph",
        "cmp-texture",
        "track-texture",
        "loose-texture",
        "bank-texture",
        "archive-image-candidate",
        "archive-texture",
    ):
        if kind in kinds:
            return CATEGORY_BY_KIND[kind]
    return "Other"


def asset_group_for(record: dict[str, Any]) -> str:
    kind = str(record.get("kind", ""))
    source = str(record.get("sourceRelative", "")).replace("\\", "/").upper()
    if kind == "runtime-capture":
        return "Runtime"
    if kind == "cmp-texture" or source.startswith("BIKES/"):
        return "Bikes"
    if kind == "track-texture" or source.startswith("TRACKS/"):
        return "Tracks"
    if kind in {
        "font-glyph",
        "loose-texture",
        "bank-texture",
        "archive-image-candidate",
        "archive-texture",
    } or source.startswith("BULK/"):
        return "General"
    return "Other"


def build_catalog(index: dict[str, Any], profiles: dict[str, Any]) -> dict[str, Any]:
    records = list(index.get("textures", []))
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        runtime_identity = str(record.get("runtimeHash", ""))
        digest = str(record.get("rgbaSha256", ""))
        key = f"{runtime_identity}|{digest}"
        grouped[key].append(record)

    profile_lookup = {
        str(profile["id"]): profile
        for profile in profiles.get("profiles", [])
    }
    items: list[dict[str, Any]] = []
    for group_records in grouped.values():
        first = group_records[0]
        profile_id = profile_for(group_records)
        profile = profile_lookup.get(profile_id)
        if profile is None:
            raise ValueError(f"profile {profile_id!r} is not defined")
        sources = sorted({str(record.get("sourceRelative", "")) for record in group_records})
        formats = sorted({str(record.get("sourceFormat", "")) for record in group_records})
        notes = sorted({str(record.get("note", "")) for record in group_records if record.get("note")})
        kinds = sorted({str(record.get("kind", "")) for record in group_records})
        confidence_values = {str(record.get("confidence", "")) for record in group_records}
        runtime_observed = any(bool(record.get("runtimeObserved")) for record in group_records)
        runtime_swept = any(bool(record.get("runtimeSwept")) for record in group_records)
        runtime_ready = runtime_observed or any(bool(record.get("runtimeReady")) for record in group_records)
        confidence = "candidate" if "candidate" in confidence_values else (
            "runtime-captured" if runtime_observed else (
                "runtime-swept" if runtime_swept else (
                    "original-file" if confidence_values == {"original-file"} else "decoded"
                )
            )
        )
        disposition = str(profile.get("disposition", "review"))
        if not runtime_ready and disposition == "ready":
            disposition = "review"
        asset_groups = sorted(
            {asset_group_for(record) for record in group_records},
            key=lambda value: ASSET_GROUP_ORDER.get(value, 9),
        )
        digest = str(first.get("rgbaSha256", ""))
        if not digest:
            digest = hashlib.sha256(str(first.get("uniquePng", "")).encode("utf-8")).hexdigest()
        item_id = f"texture-{digest[:24]}"
        items.append(
            {
                "id": item_id,
                "name": compact_name(first),
                "image": str(first.get("uniquePng", "")),
                "width": int(first.get("width", 0)),
                "height": int(first.get("height", 0)),
                "runtimeHash": str(first.get("runtimeHash", "")),
                "rgbaSha256": str(first.get("rgbaSha256", "")),
                "runtimeObserved": runtime_observed,
                "runtimeSwept": runtime_swept,
                "runtimeReady": runtime_ready,
                "confidence": confidence,
                "category": category_for(group_records),
                "assetGroups": asset_groups,
                "profileId": profile_id,
                "profileLabel": str(profile.get("shortLabel", profile.get("label", profile_id))),
                "disposition": disposition,
                "formats": formats,
                "sources": sources,
                "notes": notes,
                "kinds": kinds,
                "instanceCount": len(group_records),
                "instances": [
                    {
                        "kind": str(record.get("kind", "")),
                        "assetGroup": asset_group_for(record),
                        "confidence": str(record.get("confidence", "")),
                        "source": str(record.get("sourceRelative", "")),
                        "format": str(record.get("sourceFormat", "")),
                        "png": str(record.get("png", "")),
                        "note": str(record.get("note", "")),
                    }
                    for record in group_records
                ],
            }
        )

    items.sort(
        key=lambda item: (
            DISPOSITION_ORDER.get(item["disposition"], 9),
            CATEGORY_ORDER.get(item["category"], 9),
            not item["runtimeReady"],
            not item["runtimeObserved"],
            item["sources"][0].lower(),
            item["name"].lower(),
        )
    )
    disposition_counts = Counter(item["disposition"] for item in items)
    category_counts = Counter(item["category"] for item in items)
    asset_group_counts = Counter(
        asset_group
        for item in items
        for asset_group in item["assetGroups"]
    )
    return {
        "schema": "openxg2.texture-browser.v1",
        "generatedAtUtc": utc_now(),
        "summary": {
            "uniqueTextures": len(items),
            "textureInstances": len(records),
            "ready": disposition_counts.get("ready", 0),
            "review": disposition_counts.get("review", 0),
            "hold": disposition_counts.get("hold", 0),
            "runtimeObserved": sum(1 for item in items if item["runtimeObserved"]),
            "runtimeSwept": sum(1 for item in items if item["runtimeSwept"]),
            "runtimeReady": sum(1 for item in items if item["runtimeReady"]),
        },
        "countsByCategory": dict(sorted(category_counts.items())),
        "countsByAssetGroup": {
            asset_group: asset_group_counts[asset_group]
            for asset_group in ASSET_GROUP_ORDER
            if asset_group_counts[asset_group]
        },
        "globalProfile": profiles.get("global", {}),
        "profiles": profiles.get("profiles", []),
        "items": items,
    }


HTML_TEMPLATE = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OpenXG2 Texture Browser</title>
<style>
:root {
  color-scheme: dark;
  --bg: #0d1015;
  --band: #141922;
  --surface: #1b222d;
  --surface-hover: #222b38;
  --line: #354152;
  --text: #edf2f7;
  --muted: #9aa7b7;
  --cyan: #22b8cf;
  --green: #57c98a;
  --amber: #e9ad43;
  --red: #e46b68;
}
* { box-sizing: border-box; }
html, body { min-height: 100%; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font-family: "Segoe UI", Arial, sans-serif;
  font-size: 14px;
  letter-spacing: 0;
}
button, input, select, textarea { font: inherit; letter-spacing: 0; }
button, select, input[type="checkbox"] { cursor: pointer; }
.topbar {
  position: sticky;
  top: 0;
  z-index: 10;
  background: var(--band);
  border-bottom: 1px solid var(--line);
}
.topbar-inner, main, .pagination-inner {
  width: min(1560px, calc(100% - 32px));
  margin: 0 auto;
}
.title-row {
  min-height: 72px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
}
.brand h1 { margin: 0; font-size: 24px; line-height: 1.1; }
.brand p { margin: 5px 0 0; color: var(--muted); }
.summary { display: flex; gap: 22px; flex-wrap: wrap; justify-content: flex-end; }
.summary-item { min-width: 78px; text-align: right; }
.summary-value { display: block; font-size: 18px; font-weight: 700; }
.summary-label { display: block; color: var(--muted); font-size: 12px; }
.toolbar {
  display: grid;
  grid-template-columns: minmax(220px, 1.7fr) repeat(5, minmax(132px, 0.8fr)) auto auto;
  gap: 10px;
  padding: 12px 0 15px;
}
.control {
  min-width: 0;
  height: 38px;
  border: 1px solid var(--line);
  border-radius: 5px;
  background: #10151d;
  color: var(--text);
  padding: 0 11px;
}
.command {
  height: 38px;
  border: 1px solid var(--line);
  border-radius: 5px;
  background: var(--surface);
  color: var(--text);
  padding: 0 14px;
  white-space: nowrap;
}
.command:hover { background: var(--surface-hover); }
.command.primary { background: var(--cyan); border-color: var(--cyan); color: #07191d; font-weight: 700; }
.command.compact { height: 32px; padding: 0 11px; }
.command:disabled { cursor: default; opacity: 0.45; background: var(--surface); }
.toggle-row {
  min-height: 40px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  padding: 14px 0 6px;
  color: var(--muted);
}
.toggle-row label { display: inline-flex; align-items: center; gap: 8px; }
.result-actions { display: flex; align-items: center; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }
.result-count { color: var(--text); font-weight: 600; }
.queued-count { color: var(--green); font-weight: 700; }
main { padding-bottom: 92px; }
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
  gap: 12px;
  align-items: stretch;
}
.texture-card {
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--surface);
  overflow: hidden;
  display: grid;
  grid-template-rows: 190px 1fr auto;
}
.texture-card:hover { background: var(--surface-hover); border-color: #506078; }
.thumb {
  position: relative;
  min-width: 0;
  background: #080b10;
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}
.thumb img { width: 100%; height: 100%; object-fit: contain; }
body.pixel-preview .thumb img, body.pixel-preview .detail-image img { image-rendering: pixelated; }
.runtime-mark {
  position: absolute;
  top: 8px;
  right: 8px;
  padding: 4px 7px;
  border-radius: 4px;
  background: #153925;
  color: var(--green);
  font-size: 11px;
  font-weight: 700;
}
.runtime-mark.sweep { background: #15313d; color: #65d6ed; }
.card-body { padding: 12px 13px 10px; min-width: 0; }
.card-heading { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.category { color: var(--muted); font-size: 11px; text-transform: uppercase; }
.confidence { font-size: 11px; font-weight: 700; }
.confidence.ready { color: var(--green); }
.confidence.review { color: var(--amber); }
.confidence.hold { color: var(--red); }
.texture-card h2 {
  margin: 8px 0 7px;
  font-size: 15px;
  line-height: 1.25;
  overflow-wrap: anywhere;
}
.meta, .source {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.source { margin-top: 7px; color: #c8d1dc; }
.card-footer {
  display: grid;
  grid-template-columns: 1fr 105px;
  gap: 8px;
  align-items: center;
  border-top: 1px solid var(--line);
  padding: 9px 12px;
}
.profile-label { font-size: 12px; color: var(--cyan); font-weight: 700; }
.work-select {
  width: 100%; height: 31px;
  border: 1px solid var(--line); border-radius: 4px;
  background: #10151d; color: var(--text); padding: 0 7px;
}
.empty { padding: 70px 20px; text-align: center; color: var(--muted); }
.pagination {
  position: fixed;
  left: 0; right: 0; bottom: 0;
  background: var(--band);
  border-top: 1px solid var(--line);
  z-index: 8;
}
.pagination-inner {
  min-height: 64px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 14px;
}
.page-label { min-width: 150px; text-align: center; color: var(--muted); }
.modal-backdrop {
  position: fixed; inset: 0; z-index: 30;
  background: rgba(2, 5, 9, 0.82);
  display: none;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.modal-backdrop.open { display: flex; }
.modal {
  width: min(1120px, 100%);
  max-height: min(820px, calc(100vh - 48px));
  background: var(--band);
  border: 1px solid #526075;
  border-radius: 6px;
  overflow: auto;
}
.modal-header {
  position: sticky; top: 0; z-index: 2;
  min-height: 60px;
  padding: 12px 18px;
  background: var(--band);
  border-bottom: 1px solid var(--line);
  display: flex; align-items: center; justify-content: space-between; gap: 16px;
}
.modal-title { margin: 0; font-size: 18px; overflow-wrap: anywhere; }
.modal-content { display: grid; grid-template-columns: minmax(340px, 1.05fr) minmax(360px, 0.95fr); }
.detail-image {
  min-height: 470px;
  padding: 20px;
  background: #080b10;
  display: flex; align-items: center; justify-content: center;
  border-right: 1px solid var(--line);
}
.detail-image img { width: 100%; max-height: 620px; object-fit: contain; }
.details { min-width: 0; padding: 19px 20px 26px; }
.detail-section { padding: 0 0 18px; margin: 0 0 18px; border-bottom: 1px solid var(--line); }
.detail-section:last-child { border-bottom: 0; }
.detail-section h3 { margin: 0 0 10px; font-size: 13px; color: var(--muted); text-transform: uppercase; }
.detail-grid { display: grid; grid-template-columns: 118px 1fr; gap: 7px 12px; }
.detail-key { color: var(--muted); }
.detail-value { min-width: 0; overflow-wrap: anywhere; }
.profile-table { width: 100%; border-collapse: collapse; }
.profile-table td { padding: 5px 0; vertical-align: top; border-bottom: 1px solid #293241; }
.profile-table td:first-child { width: 118px; color: var(--muted); padding-right: 12px; }
.usage-list { margin: 0; padding: 0; list-style: none; max-height: 190px; overflow: auto; }
.usage-list li { padding: 8px 0; border-bottom: 1px solid #293241; overflow-wrap: anywhere; }
.note-input { width: 100%; min-height: 76px; resize: vertical; padding: 9px; border: 1px solid var(--line); border-radius: 4px; background: #10151d; color: var(--text); }
.modal-actions { display: grid; grid-template-columns: 1fr auto; gap: 10px; margin-top: 10px; }
.hidden-file { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }
@media (max-width: 1050px) {
  .toolbar { grid-template-columns: repeat(3, minmax(150px, 1fr)); }
  .toolbar .search { grid-column: 1 / -1; }
  .modal-content { grid-template-columns: 1fr; }
  .detail-image { min-height: 320px; border-right: 0; border-bottom: 1px solid var(--line); }
}
@media (max-width: 700px) {
  .topbar-inner, main, .pagination-inner { width: min(100% - 20px, 1560px); }
  .title-row { align-items: flex-start; padding: 16px 0; flex-direction: column; gap: 12px; }
  .summary { width: 100%; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
  .summary-item { min-width: 0; text-align: left; }
  .toolbar { grid-template-columns: 1fr 1fr; }
  .toolbar .search { grid-column: 1 / -1; }
  .command { width: 100%; }
  .toggle-row { align-items: flex-start; flex-direction: column; gap: 8px; }
  .result-actions { width: 100%; justify-content: flex-start; }
  .result-actions .command { width: auto; }
  .grid { grid-template-columns: 1fr 1fr; gap: 8px; }
  .texture-card { grid-template-rows: 145px 1fr auto; }
  .card-footer { grid-template-columns: 1fr; }
  .modal-backdrop { padding: 0; }
  .modal { max-height: 100vh; width: 100%; border-radius: 0; }
}
@media (max-width: 600px) {
  .grid { grid-template-columns: 1fr; }
  .toolbar { grid-template-columns: 1fr; }
  .toolbar .search { grid-column: auto; }
  .summary { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .pagination-inner { justify-content: space-between; gap: 8px; }
  .pagination-inner .command { width: auto; min-width: 92px; }
  .page-label { min-width: 0; }
  .modal-header { align-items: flex-start; }
  .modal-header .command { width: auto; flex: 0 0 auto; }
  .detail-image { min-height: 250px; padding: 12px; }
  .details { padding: 16px 14px 22px; }
  .detail-grid { grid-template-columns: 96px minmax(0, 1fr); }
  .profile-table td:first-child { width: 96px; }
}
</style>
</head>
<body class="pixel-preview">
<header class="topbar">
  <div class="topbar-inner">
    <div class="title-row">
      <div class="brand">
        <h1>OpenXG2 Texture Browser</h1>
        <p id="generatedLabel"></p>
      </div>
      <div class="summary" id="summary"></div>
    </div>
    <div class="toolbar">
      <input class="control search" id="search" type="search" placeholder="Search track, bike, file, hash, or format" aria-label="Search textures">
      <select class="control" id="assetGroupFilter" aria-label="Asset group"></select>
      <select class="control" id="sourceFilter" aria-label="Source file"></select>
      <select class="control" id="profileFilter" aria-label="Upscale profile"></select>
      <select class="control" id="confidenceFilter" aria-label="Readiness">
        <option value="all">All readiness</option>
        <option value="ready">Ready to upscale</option>
        <option value="review">Review source</option>
        <option value="hold">Hold candidates</option>
      </select>
      <select class="control" id="workFilter" aria-label="Work status">
        <option value="all">All work status</option>
        <option value="pending">Pending</option>
        <option value="queued">Queued</option>
        <option value="done">Done</option>
        <option value="skip">Skip</option>
      </select>
      <button class="command" id="importButton" type="button">Import Worklist</button>
      <button class="command primary" id="exportButton" type="button">Export Worklist</button>
      <input class="hidden-file" id="importFile" type="file" accept="application/json,.json">
    </div>
  </div>
</header>
<main>
  <div class="toggle-row">
    <span><span class="result-count" id="resultCount"></span> textures / <span class="queued-count" id="queuedCount"></span> queued</span>
    <div class="result-actions">
      <button class="command compact" id="queueReadyButton" type="button">Queue Filtered Ready</button>
      <button class="command compact" id="clearReadyButton" type="button">Clear Filtered Ready</button>
      <label><input id="pixelToggle" type="checkbox" checked> Pixel preview</label>
    </div>
  </div>
  <section class="grid" id="grid" aria-live="polite"></section>
</main>
<footer class="pagination">
  <div class="pagination-inner">
    <button class="command" id="previousPage" type="button">Previous</button>
    <span class="page-label" id="pageLabel"></span>
    <button class="command" id="nextPage" type="button">Next</button>
  </div>
</footer>
<div class="modal-backdrop" id="modalBackdrop" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
  <div class="modal">
    <div class="modal-header">
      <h2 class="modal-title" id="modalTitle"></h2>
      <button class="command" id="closeModal" type="button">Close</button>
    </div>
    <div class="modal-content">
      <div class="detail-image"><img id="modalImage" alt=""></div>
      <div class="details" id="modalDetails"></div>
    </div>
  </div>
</div>
<script>
const CATALOG = __CATALOG_JSON__;
const PAGE_SIZE = 72;
const STORAGE_KEY = "openxg2-texture-work-v2:" + location.pathname;
const state = {
  page: 1,
  filtered: [],
  work: loadWork(),
  activeId: null
};
const profileMap = Object.fromEntries(CATALOG.profiles.map(profile => [profile.id, profile]));
const elements = Object.fromEntries([
  "summary", "generatedLabel", "search", "assetGroupFilter", "sourceFilter", "profileFilter",
  "confidenceFilter", "workFilter", "resultCount", "queuedCount", "grid", "pageLabel",
  "previousPage", "nextPage", "pixelToggle", "modalBackdrop", "modalTitle",
  "modalImage", "modalDetails", "closeModal", "exportButton", "importButton", "importFile",
  "queueReadyButton", "clearReadyButton"
].map(id => [id, document.getElementById(id)]));

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, character => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;"
  })[character]);
}

function imageUrl(path) {
  return String(path).split("/").map(segment => encodeURIComponent(segment)).join("/");
}

function loadWork() {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch (_) {
    return {};
  }
}

function saveWork() {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(state.work));
}

function workFor(id) {
  return state.work[id] || { status: "pending", note: "" };
}

function setWork(id, patch) {
  state.work[id] = Object.assign({}, workFor(id), patch);
  saveWork();
}

function summaryItem(value, label) {
  return `<div class="summary-item"><span class="summary-value">${Number(value).toLocaleString()}</span><span class="summary-label">${escapeHtml(label)}</span></div>`;
}

function populateSourceFilter() {
  const previous = elements.sourceFilter.value || "all";
  const assetGroup = elements.assetGroupFilter.value || "all";
  const sourceItems = new Map();
  CATALOG.items.forEach(item => {
    item.instances.forEach(instance => {
      if (assetGroup !== "all" && instance.assetGroup !== assetGroup) return;
      if (!sourceItems.has(instance.source)) sourceItems.set(instance.source, new Set());
      sourceItems.get(instance.source).add(item.id);
    });
  });
  const sources = Array.from(sourceItems.entries()).sort((left, right) => left[0].localeCompare(right[0], undefined, { numeric: true }));
  elements.sourceFilter.innerHTML = '<option value="all">All source files</option>' + sources.map(([source, ids]) =>
    `<option value="${escapeHtml(source)}">${escapeHtml(source)} (${ids.size})</option>`
  ).join("");
  elements.sourceFilter.value = sourceItems.has(previous) ? previous : "all";
}

function matchesOwnership(item) {
  const assetGroup = elements.assetGroupFilter.value;
  const source = elements.sourceFilter.value;
  return item.instances.some(instance =>
    (assetGroup === "all" || instance.assetGroup === assetGroup) &&
    (source === "all" || instance.source === source)
  );
}

function initialize() {
  elements.generatedLabel.textContent = "Lossless source catalog / " + new Date(CATALOG.generatedAtUtc).toLocaleString();
  elements.summary.innerHTML = [
    summaryItem(CATALOG.summary.uniqueTextures, "unique"),
    summaryItem(CATALOG.summary.textureInstances, "instances"),
    summaryItem(CATALOG.summary.ready, "ready"),
    summaryItem(CATALOG.summary.hold + CATALOG.summary.review, "review"),
    summaryItem(CATALOG.summary.runtimeObserved, "captured"),
    summaryItem(CATALOG.summary.runtimeSwept, "auto swept")
  ].join("");

  const assetGroups = Object.keys(CATALOG.countsByAssetGroup);
  elements.assetGroupFilter.innerHTML = '<option value="all">All asset groups</option>' + assetGroups.map(assetGroup =>
    `<option value="${escapeHtml(assetGroup)}">${escapeHtml(assetGroup)} (${CATALOG.countsByAssetGroup[assetGroup]})</option>`
  ).join("");
  populateSourceFilter();
  elements.profileFilter.innerHTML = '<option value="all">All upscale profiles</option>' + CATALOG.profiles.map(profile =>
    `<option value="${escapeHtml(profile.id)}">${escapeHtml(profile.shortLabel)}</option>`
  ).join("");

  elements.assetGroupFilter.addEventListener("input", () => { populateSourceFilter(); state.page = 1; render(); });
  [elements.search, elements.sourceFilter, elements.profileFilter, elements.confidenceFilter, elements.workFilter].forEach(control => {
    control.addEventListener("input", () => { state.page = 1; render(); });
  });
  elements.pixelToggle.addEventListener("change", () => document.body.classList.toggle("pixel-preview", elements.pixelToggle.checked));
  elements.previousPage.addEventListener("click", () => { if (state.page > 1) { state.page -= 1; renderPage(); scrollTo(0, 0); } });
  elements.nextPage.addEventListener("click", () => { const pages = Math.max(1, Math.ceil(state.filtered.length / PAGE_SIZE)); if (state.page < pages) { state.page += 1; renderPage(); scrollTo(0, 0); } });
  elements.closeModal.addEventListener("click", closeModal);
  elements.modalBackdrop.addEventListener("click", event => { if (event.target === elements.modalBackdrop) closeModal(); });
  document.addEventListener("keydown", event => { if (event.key === "Escape") closeModal(); });
  elements.exportButton.addEventListener("click", exportWorklist);
  elements.importButton.addEventListener("click", () => elements.importFile.click());
  elements.importFile.addEventListener("change", importWorklist);
  elements.queueReadyButton.addEventListener("click", () => setReadyQueue(true));
  elements.clearReadyButton.addEventListener("click", () => setReadyQueue(false));
  render();
}

function searchable(item) {
  return [item.name, item.runtimeHash, item.category, ...item.assetGroups, item.profileLabel, ...item.formats, ...item.sources, ...item.notes].join(" ").toLowerCase();
}

function render() {
  const query = elements.search.value.trim().toLowerCase();
  state.filtered = CATALOG.items.filter(item => {
    const work = workFor(item.id);
    return (!query || searchable(item).includes(query)) &&
      matchesOwnership(item) &&
      (elements.profileFilter.value === "all" || item.profileId === elements.profileFilter.value) &&
      (elements.confidenceFilter.value === "all" || item.disposition === elements.confidenceFilter.value) &&
      (elements.workFilter.value === "all" || work.status === elements.workFilter.value);
  });
  const queued = CATALOG.items.filter(item => workFor(item.id).status === "queued");
  const filteredReady = state.filtered.filter(item => item.disposition === "ready");
  const readyQueued = filteredReady.filter(item => workFor(item.id).status === "queued").length;
  const readyPending = filteredReady.filter(item => workFor(item.id).status === "pending").length;
  elements.queuedCount.textContent = queued.length.toLocaleString();
  elements.queueReadyButton.textContent = `Queue Filtered Ready (${readyPending.toLocaleString()})`;
  elements.clearReadyButton.textContent = `Clear Filtered Ready (${readyQueued.toLocaleString()})`;
  elements.queueReadyButton.disabled = readyPending === 0;
  elements.clearReadyButton.disabled = readyQueued === 0;
  state.page = Math.min(state.page, Math.max(1, Math.ceil(state.filtered.length / PAGE_SIZE)));
  renderPage();
}

function setReadyQueue(queue) {
  const filteredReady = state.filtered.filter(item => item.disposition === "ready");
  filteredReady.forEach(item => {
    const current = workFor(item.id);
    if (queue && current.status === "pending") {
      state.work[item.id] = Object.assign({}, current, { status: "queued" });
    } else if (current.status === "queued") {
      if (String(current.note || "").trim()) {
        state.work[item.id] = Object.assign({}, current, { status: "pending" });
      } else {
        delete state.work[item.id];
      }
    }
  });
  saveWork();
  state.page = 1;
  render();
}

function cardHtml(item) {
  const work = workFor(item.id);
  const runtimeMark = item.runtimeObserved
    ? '<span class="runtime-mark">RUNTIME MATCH</span>'
    : item.runtimeSwept ? '<span class="runtime-mark sweep">AUTO SWEEP</span>' : "";
  const source = item.sources[0] || "Unknown source";
  const statusLabel = item.disposition === "ready" ? "READY" : item.disposition === "hold" ? "HOLD" : "REVIEW";
  return `<article class="texture-card" data-id="${escapeHtml(item.id)}" tabindex="0">
    <div class="thumb"><img loading="lazy" src="${imageUrl(item.image)}" alt="${escapeHtml(item.name)}">${runtimeMark}</div>
    <div class="card-body">
      <div class="card-heading"><span class="category">${escapeHtml(item.assetGroups.join(" + "))} / ${escapeHtml(item.category)}</span><span class="confidence ${item.disposition}">${statusLabel}</span></div>
      <h2>${escapeHtml(item.name)}</h2>
      <div class="meta">${item.width} x ${item.height} / ${escapeHtml(item.formats.join(", ") || "Unknown format")} / ${item.instanceCount} use${item.instanceCount === 1 ? "" : "s"}</div>
      <div class="source">${escapeHtml(source)}</div>
    </div>
    <div class="card-footer">
      <span class="profile-label">${escapeHtml(item.profileLabel)}</span>
      <select class="work-select" data-work-id="${escapeHtml(item.id)}" aria-label="Work status for ${escapeHtml(item.name)}">
        ${["pending", "queued", "done", "skip"].map(status => `<option value="${status}"${work.status === status ? " selected" : ""}>${status[0].toUpperCase() + status.slice(1)}</option>`).join("")}
      </select>
    </div>
  </article>`;
}

function renderPage() {
  elements.resultCount.textContent = state.filtered.length.toLocaleString();
  const pages = Math.max(1, Math.ceil(state.filtered.length / PAGE_SIZE));
  const start = (state.page - 1) * PAGE_SIZE;
  const pageItems = state.filtered.slice(start, start + PAGE_SIZE);
  elements.grid.innerHTML = pageItems.length ? pageItems.map(cardHtml).join("") : '<div class="empty">No textures match the current filters.</div>';
  elements.pageLabel.textContent = `Page ${state.page} of ${pages}`;
  elements.previousPage.disabled = state.page <= 1;
  elements.nextPage.disabled = state.page >= pages;

  elements.grid.querySelectorAll(".texture-card").forEach(card => {
    card.addEventListener("click", event => { if (!event.target.closest(".work-select")) openModal(card.dataset.id); });
    card.addEventListener("keydown", event => { if (event.key === "Enter") openModal(card.dataset.id); });
  });
  elements.grid.querySelectorAll(".work-select").forEach(select => {
    select.addEventListener("change", event => {
      setWork(select.dataset.workId, { status: event.target.value });
      if (elements.workFilter.value !== "all") render();
    });
  });
}

function detailRow(key, value) {
  return `<div class="detail-key">${escapeHtml(key)}</div><div class="detail-value">${escapeHtml(value)}</div>`;
}

function openModal(id) {
  const item = CATALOG.items.find(candidate => candidate.id === id);
  if (!item) return;
  state.activeId = id;
  const profile = profileMap[item.profileId];
  const work = workFor(id);
  elements.modalTitle.textContent = item.name;
  elements.modalImage.src = imageUrl(item.image);
  elements.modalImage.alt = item.name;
  elements.modalDetails.innerHTML = `
    <section class="detail-section">
      <h3>Texture</h3>
      <div class="detail-grid">
        ${detailRow("Asset group", item.assetGroups.join(" + "))}
        ${detailRow("Category", item.category)}
        ${detailRow("Source files", item.sources.join(", "))}
        ${detailRow("Dimensions", `${item.width} x ${item.height}`)}
        ${detailRow("Source format", item.formats.join(", "))}
        ${detailRow("Confidence", item.confidence)}
        ${detailRow("Runtime hash", item.runtimeHash)}
        ${detailRow("Runtime identity", item.runtimeObserved ? "Captured from game" : item.runtimeSwept ? "Automatic retail-loader sweep" : "Not mapped")}
        ${detailRow("Unique PNG", item.image)}
      </div>
    </section>
    <section class="detail-section">
      <h3>${escapeHtml(profile.label)}</h3>
      <table class="profile-table">
        <tr><td>Status</td><td>${escapeHtml(profile.disposition)}</td></tr>
        <tr><td>Model</td><td>${escapeHtml(profile.modelClass)}</td></tr>
        <tr><td>Scale</td><td>${escapeHtml(profile.scale)}</td></tr>
        <tr><td>Denoise</td><td>${escapeHtml(profile.denoise)}</td></tr>
        <tr><td>Deblur</td><td>${escapeHtml(profile.deblur)}</td></tr>
        <tr><td>Sharpen</td><td>${escapeHtml(profile.sharpen)}</td></tr>
        <tr><td>Alpha</td><td>${escapeHtml(profile.alpha)}</td></tr>
        <tr><td>Review</td><td>${escapeHtml(profile.review)}</td></tr>
        <tr><td>Output</td><td>${escapeHtml(CATALOG.globalProfile.outputFormat)} / max ${CATALOG.globalProfile.maximumDimension}px</td></tr>
      </table>
    </section>
    <section class="detail-section">
      <h3>Uses (${item.instances.length})</h3>
      <ul class="usage-list">${item.instances.map(instance => `<li><strong>${escapeHtml(instance.source)}</strong><br><span class="meta">${escapeHtml(instance.kind)} / ${escapeHtml(instance.format)}${instance.note ? " / " + escapeHtml(instance.note) : ""}</span></li>`).join("")}</ul>
    </section>
    <section class="detail-section">
      <h3>Work</h3>
      <textarea class="note-input" id="workNote" placeholder="Texture notes">${escapeHtml(work.note)}</textarea>
      <div class="modal-actions">
        <select class="work-select" id="modalWorkStatus" aria-label="Work status">
          ${["pending", "queued", "done", "skip"].map(status => `<option value="${status}"${work.status === status ? " selected" : ""}>${status[0].toUpperCase() + status.slice(1)}</option>`).join("")}
        </select>
        <button class="command primary" id="saveWork" type="button">Save Work</button>
      </div>
    </section>`;
  document.getElementById("saveWork").addEventListener("click", () => {
    setWork(id, {
      status: document.getElementById("modalWorkStatus").value,
      note: document.getElementById("workNote").value
    });
    closeModal();
    render();
  });
  elements.modalBackdrop.classList.add("open");
  elements.closeModal.focus();
}

function closeModal() {
  elements.modalBackdrop.classList.remove("open");
  state.activeId = null;
}

function exportWorklist() {
  const selectedItems = Object.keys(state.work).map(id => {
    const item = CATALOG.items.find(candidate => candidate.id === id);
    if (!item) return null;
    return {
      id: item.id,
      name: item.name,
      image: item.image,
      width: item.width,
      height: item.height,
      category: item.category,
      assetGroups: item.assetGroups,
      sources: item.sources,
      profileId: item.profileId,
      disposition: item.disposition,
      runtimeHash: item.runtimeHash,
      rgbaSha256: item.rgbaSha256,
      runtimeObserved: item.runtimeObserved,
      runtimeSwept: item.runtimeSwept,
      runtimeReady: item.runtimeReady
    };
  }).filter(Boolean);
  const payload = {
    schema: "openxg2.texture-worklist.v2",
    exportedAtUtc: new Date().toISOString(),
    catalogGeneratedAtUtc: CATALOG.generatedAtUtc,
    catalogFile: decodeURIComponent(location.pathname),
    items: selectedItems,
    work: state.work
  };
  const blob = new Blob([JSON.stringify(payload, null, 2) + "\n"], { type: "application/json" });
  const anchor = document.createElement("a");
  anchor.href = URL.createObjectURL(blob);
  anchor.download = "openxg2-texture-worklist.json";
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(anchor.href), 1000);
}

function importWorklist(event) {
  const file = event.target.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    try {
      const payload = JSON.parse(reader.result);
      const supported = ["openxg2.texture-worklist.v1", "openxg2.texture-worklist.v2"];
      if (!supported.includes(payload.schema) || !payload.work) throw new Error("Unsupported worklist");
      state.work = payload.work;
      saveWork();
      state.page = 1;
      render();
    } catch (error) {
      alert("The selected file is not a valid OpenXG2 texture worklist.");
    }
    elements.importFile.value = "";
  };
  reader.readAsText(file);
}

initialize();
</script>
</body>
</html>
'''


def write_browser(output: Path, catalog: dict[str, Any]) -> None:
    catalog_json = json.dumps(catalog, separators=(",", ":"), ensure_ascii=True)
    catalog_json = catalog_json.replace("</", "<\\/")
    html = HTML_TEMPLATE.replace("__CATALOG_JSON__", catalog_json)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    temporary.write_text(html, encoding="utf-8", newline="\n")
    os.replace(temporary, output)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract-root", required=True, type=Path)
    parser.add_argument("--profiles", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    extract_root = args.extract_root.resolve()
    index_path = extract_root / "texture-index.json"
    output = args.output.resolve() if args.output else extract_root / "texture-browser.html"
    index = load_json(index_path)
    profiles = load_json(args.profiles.resolve())
    if index.get("schema") != "openxg2.pc-texture-index.v1":
        raise ValueError(f"unsupported texture index schema in {index_path}")
    if profiles.get("schema") != "openxg2.texture-upscale-profiles.v1":
        raise ValueError(f"unsupported upscale profile schema in {args.profiles}")

    catalog = build_catalog(index, profiles)
    missing_images = [item["image"] for item in catalog["items"] if not (extract_root / item["image"]).is_file()]
    if missing_images:
        sample = ", ".join(missing_images[:5])
        raise FileNotFoundError(f"{len(missing_images)} catalog images are missing; first entries: {sample}")
    write_browser(output, catalog)
    print(json.dumps(catalog["summary"], indent=2))
    print(f"Browser: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
