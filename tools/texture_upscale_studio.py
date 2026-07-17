#!/usr/bin/env python3
"""Windows GUI for worklist-driven OpenXG2 texture upscaling."""

from __future__ import annotations

import argparse
import copy
import os
import queue
import shutil
import subprocess
import sys
import threading
import traceback
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from PIL import Image, ImageDraw, ImageTk

from texture_upscale_core import (
    UNATTENDED_PLAN_SCHEMA,
    LocalNcnnUpscaler,
    TextureJob,
    UpscaleCancelled,
    application_root,
    atomic_json,
    build_approved_texture_pack,
    build_test_texture_pack,
    create_run_directory,
    default_settings,
    discover_models,
    discover_pytorch_models,
    load_run_manifest,
    load_settings,
    load_worklist,
    new_approved_pack_path,
    new_test_pack_path,
    output_name,
    result_review_status,
    runtime_hash_from_result,
    run_queue,
    save_settings,
    summarize_reviews,
    update_run_review,
    utc_now,
    validate_settings,
    write_launcher_texture_settings,
)


APP_TITLE = "OpenXG2 Texture Upscale Studio"
PROFILE_LABELS = {
    "track-environment": "Track / Environment",
    "vehicle-character": "Bike / Character",
    "ui-font": "Font / UI Edge",
    "source-review": "Source Review",
    "candidate-hold": "Candidate Hold",
}
LABEL_TO_PROFILE = {label: profile_id for profile_id, label in PROFILE_LABELS.items()}
BACKEND_LABELS = {
    "ncnn": "NCNN / Vulkan",
    "pytorch": "PyTorch / Spandrel",
}
LABEL_TO_BACKEND = {label: backend_id for backend_id, label in BACKEND_LABELS.items()}


def settings_path() -> Path:
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return local_app_data / "OpenXG2" / "texture_upscale_studio" / "settings.json"


def checkerboard_preview(path: Path, size: tuple[int, int], pixelated: bool) -> Image.Image:
    with Image.open(path) as stream:
        stream.load()
        source = stream.convert("RGBA")
    sample = source.copy()
    sample.thumbnail(
        size,
        Image.Resampling.NEAREST if pixelated else Image.Resampling.LANCZOS,
    )
    background = Image.new("RGBA", size, (25, 30, 38, 255))
    draw = ImageDraw.Draw(background)
    cell = 12
    alternate = (42, 49, 60, 255)
    for y in range(0, size[1], cell):
        for x in range(0, size[0], cell):
            if ((x // cell) + (y // cell)) % 2:
                draw.rectangle((x, y, x + cell - 1, y + cell - 1), fill=alternate)
    background.alpha_composite(
        sample,
        ((size[0] - sample.width) // 2, (size[1] - sample.height) // 2),
    )
    return background.convert("RGB")


class UpscaleStudio:
    def __init__(
        self,
        root: tk.Tk,
        settings_file: Path,
        initial_worklist: Path | None = None,
        hidden: bool = False,
    ) -> None:
        self.root = root
        self.repo_root = application_root()
        self.profiles_path = self.repo_root / "texture_upscale_profiles.json"
        self.settings_file = settings_file.resolve()
        self.settings_error = ""
        try:
            self.settings = load_settings(self.settings_file, self.repo_root)
        except Exception as error:
            self.settings = default_settings(self.repo_root)
            self.settings_error = str(error)

        self.worklist_result = None
        self.jobs: list[TextureJob] = []
        self.jobs_by_id: dict[str, TextureJob] = {}
        self.included_ids: set[str] = set()
        self.visible_ids: list[str] = []
        self.current_profile_id = "track-environment"
        self.preview_source: Path | None = None
        self.preview_result: Path | None = None
        self.preview_photos: dict[str, ImageTk.PhotoImage] = {}
        self.review_manifest_path: Path | None = None
        self.review_manifest: dict[str, Any] = {}
        self.review_results: list[dict[str, Any]] = []
        self.visible_review_results: list[dict[str, Any]] = []
        self.review_index = -1
        self.review_photos: dict[str, ImageTk.PhotoImage] = {}
        self.review_render_after_id: str | None = None
        self.last_output_directory = self.find_latest_run_directory()
        self.last_test_pack: Path | None = None
        self.last_approved_pack: Path | None = None
        self.install_approved_pack_after_build = False
        self.worker: threading.Thread | None = None
        self.events: queue.Queue[tuple[Any, ...]] = queue.Queue()
        self.runner = LocalNcnnUpscaler(self.thread_log)

        self._configure_window(hidden)
        self._configure_style()
        self._create_variables()
        self._build_ui()
        self._load_backend_form()
        self._load_profile_form(self.current_profile_id)
        self.refresh_models()
        self.refresh_queue()
        self.root.after(80, self.poll_events)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Control-o>", lambda _event: self.import_worklist_dialog())
        self.root.bind("<Control-s>", lambda _event: self.save_settings_action())

        if self.settings_error and not hidden:
            self.root.after(
                200,
                lambda: messagebox.showwarning(
                    APP_TITLE,
                    "Saved settings could not be loaded. Defaults are active.\n\n" + self.settings_error,
                    parent=self.root,
                ),
            )
        if initial_worklist:
            if hidden:
                self.import_worklist(initial_worklist)
            else:
                self.root.after(150, lambda: self.import_worklist(initial_worklist))
        if self.last_output_directory and not hidden:
            latest_manifest = self.last_output_directory / "upscale-run.json"
            self.root.after(
                250,
                lambda: self.load_review_manifest(
                    latest_manifest,
                    quiet=True,
                    select_tab=False,
                ),
            )

    def _configure_window(self, hidden: bool) -> None:
        self.root.title(APP_TITLE)
        self.root.geometry("1480x900")
        self.root.minsize(1080, 700)
        self.root.configure(background="#10141b")
        if hidden:
            self.root.withdraw()

    def find_latest_run_directory(self) -> Path | None:
        output_root = Path(str(self.settings.get("outputRoot", "")))
        if not output_root.is_dir():
            return None
        candidates = [
            path
            for path in output_root.iterdir()
            if path.is_dir() and (path / "upscale-run.json").is_file()
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda path: (path / "upscale-run.json").stat().st_mtime)

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), background="#151b24", foreground="#e7edf5")
        style.configure("TFrame", background="#151b24")
        style.configure("Header.TFrame", background="#10141b")
        style.configure("Header.TLabel", background="#10141b", foreground="#f2f6fb", font=("Segoe UI Semibold", 16))
        style.configure("Subtle.TLabel", background="#151b24", foreground="#9aa8b8")
        style.configure("Status.TLabel", background="#10141b", foreground="#b9c6d4")
        style.configure("TLabel", background="#151b24", foreground="#e7edf5")
        style.configure("TLabelframe", background="#151b24", foreground="#c9d4df", bordercolor="#354154")
        style.configure("TLabelframe.Label", background="#151b24", foreground="#c9d4df", font=("Segoe UI Semibold", 10))
        style.configure("TButton", background="#202938", foreground="#f2f6fb", bordercolor="#42516a", padding=(10, 6))
        style.map("TButton", background=[("active", "#2a3648"), ("disabled", "#181e27")])
        style.configure("Primary.TButton", background="#21b5ca", foreground="#07181c", bordercolor="#21b5ca", font=("Segoe UI Semibold", 10))
        style.map("Primary.TButton", background=[("active", "#47c7d8"), ("disabled", "#244149")])
        style.configure("Danger.TButton", background="#41282d", foreground="#ffdadd", bordercolor="#704047")
        style.configure("Approve.TButton", background="#17624f", foreground="#effff9", bordercolor="#23866d")
        style.map("Approve.TButton", background=[("active", "#217b65"), ("disabled", "#1b302b")])
        style.configure("TEntry", fieldbackground="#0f141c", foreground="#edf2f7", insertcolor="#edf2f7", bordercolor="#3c495e")
        style.configure("TCombobox", fieldbackground="#0f141c", foreground="#edf2f7", arrowcolor="#edf2f7", bordercolor="#3c495e")
        style.map("TCombobox", fieldbackground=[("readonly", "#0f141c")], foreground=[("readonly", "#edf2f7")])
        style.configure("TSpinbox", fieldbackground="#0f141c", foreground="#edf2f7", arrowcolor="#edf2f7", bordercolor="#3c495e")
        style.configure("Treeview", background="#111720", fieldbackground="#111720", foreground="#dfe7ef", rowheight=28, bordercolor="#354154")
        style.configure("Treeview.Heading", background="#202938", foreground="#e9eef5", font=("Segoe UI Semibold", 9), padding=(6, 7))
        style.map("Treeview", background=[("selected", "#28516b")], foreground=[("selected", "#ffffff")])
        style.configure("TNotebook", background="#151b24", bordercolor="#354154")
        style.configure("TNotebook.Tab", background="#1c2430", foreground="#c8d3df", padding=(14, 8))
        style.map("TNotebook.Tab", background=[("selected", "#273344")], foreground=[("selected", "#ffffff")])
        style.configure("Horizontal.TProgressbar", troughcolor="#0d1219", background="#21b5ca")

    def _create_variables(self) -> None:
        self.worklist_label = tk.StringVar(value="No worklist loaded")
        self.queue_summary = tk.StringVar(value="0 textures / 0 included")
        self.search_var = tk.StringVar()
        self.status_filter_var = tk.StringVar(value="All statuses")
        self.category_filter_var = tk.StringVar(value="All categories")
        self.executable_var = tk.StringVar()
        self.model_directory_var = tk.StringVar()
        self.pytorch_python_var = tk.StringVar()
        self.pytorch_model_directory_var = tk.StringVar()
        self.pytorch_device_var = tk.StringVar(value="cuda")
        self.pytorch_precision_var = tk.StringVar(value="fp32")
        self.pytorch_overlap_var = tk.IntVar(value=16)
        self.output_root_var = tk.StringVar()
        self.gpu_var = tk.IntVar(value=0)
        self.threads_var = tk.StringVar(value="1:2:2")
        self.profile_choice_var = tk.StringVar(value=PROFILE_LABELS[self.current_profile_id])
        self.enabled_var = tk.BooleanVar(value=True)
        self.profile_backend_var = tk.StringVar(value=BACKEND_LABELS["ncnn"])
        self.model_var = tk.StringVar()
        self.scale_var = tk.IntVar(value=4)
        self.tile_var = tk.IntVar(value=0)
        self.minimum_input_var = tk.IntVar(value=32)
        self.maximum_dimension_var = tk.IntVar(value=2048)
        self.base_resample_var = tk.StringVar(value="lanczos")
        self.alpha_resample_var = tk.StringVar(value="lanczos")
        self.tta_var = tk.BooleanVar(value=False)
        self.preserve_alpha_var = tk.BooleanVar(value=True)
        self.ai_strength_var = tk.DoubleVar(value=80)
        self.ai_strength_label = tk.StringVar(value="80%")
        self.sharpen_var = tk.DoubleVar(value=0)
        self.sharpen_label = tk.StringVar(value="0%")
        self.sharpen_radius_var = tk.DoubleVar(value=0.8)
        self.sharpen_threshold_var = tk.IntVar(value=2)
        self.pixel_preview_var = tk.BooleanVar(value=True)
        self.progress_var = tk.DoubleVar(value=0)
        self.progress_label = tk.StringVar(value="Idle")
        self.original_info_var = tk.StringVar(value="No texture selected")
        self.result_info_var = tk.StringVar(value="No preview generated")
        self.review_filter_var = tk.StringVar(value="All reviews")
        self.review_zoom_var = tk.DoubleVar(value=100)
        self.review_zoom_label = tk.StringVar(value="100%")
        self.review_position_var = tk.StringVar(value="No generated run loaded")
        self.review_name_var = tk.StringVar(value="No texture selected")
        self.review_status_var = tk.StringVar(value="Pending")
        self.review_note_var = tk.StringVar()
        self.review_original_info_var = tk.StringVar()
        self.review_result_info_var = tk.StringVar()

    def _build_ui(self) -> None:
        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        header = ttk.Frame(self.root, style="Header.TFrame", padding=(16, 12))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(1, weight=1)
        ttk.Label(header, text=APP_TITLE, style="Header.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(header, textvariable=self.worklist_label, style="Status.TLabel").grid(row=0, column=1, padx=(20, 10), sticky="w")
        ttk.Button(header, text="Import Worklist", command=self.import_worklist_dialog).grid(row=0, column=2, padx=4)
        ttk.Button(header, text="Save Settings", command=self.save_settings_action).grid(row=0, column=3, padx=4)
        self.preview_button = ttk.Button(header, text="Preview", command=self.start_preview)
        self.preview_button.grid(row=0, column=4, padx=4)
        self.run_button = ttk.Button(header, text="Run Queue", style="Primary.TButton", command=self.start_queue)
        self.run_button.grid(row=0, column=5, padx=4)
        self.unattended_button = ttk.Button(header, text="Run Unattended", command=self.start_unattended_queue)
        self.unattended_button.grid(row=0, column=6, padx=4)
        self.cancel_button = ttk.Button(header, text="Cancel", style="Danger.TButton", command=self.cancel_work, state="disabled")
        self.cancel_button.grid(row=0, column=7, padx=(4, 0))

        main_pane = ttk.Panedwindow(self.root, orient=tk.HORIZONTAL)
        main_pane.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 8))
        queue_panel = ttk.Frame(main_pane, padding=(4, 4))
        details_panel = ttk.Frame(main_pane, padding=(4, 4))
        main_pane.add(queue_panel, weight=7)
        main_pane.add(details_panel, weight=6)
        self._build_queue_panel(queue_panel)
        self._build_details_panel(details_panel)

        status = ttk.Frame(self.root, style="Header.TFrame", padding=(14, 8))
        status.grid(row=2, column=0, sticky="ew")
        status.grid_columnconfigure(1, weight=1)
        ttk.Label(status, textvariable=self.progress_label, style="Status.TLabel").grid(row=0, column=0, padx=(0, 12), sticky="w")
        ttk.Progressbar(status, variable=self.progress_var, maximum=100).grid(row=0, column=1, sticky="ew")
        self.test_run_button = ttk.Button(status, text="Test Last Run", command=self.activate_last_run_test)
        self.test_run_button.grid(row=0, column=2, padx=(12, 4))
        self.finalize_pack_button = ttk.Button(
            status,
            text="Finalize & Install Pack",
            style="Primary.TButton",
            command=self.finalize_and_install_pack_action,
        )
        self.finalize_pack_button.grid(row=0, column=3, padx=4)
        ttk.Button(status, text="Use Original", command=self.use_original_textures).grid(row=0, column=4, padx=4)
        ttk.Button(status, text="Open Output", command=self.open_output).grid(row=0, column=5, padx=(4, 0))
        self.refresh_test_button_state()

    def _build_queue_panel(self, parent: ttk.Frame) -> None:
        parent.grid_rowconfigure(2, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        title_row = ttk.Frame(parent)
        title_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        title_row.grid_columnconfigure(0, weight=1)
        ttk.Label(title_row, text="Worklist Queue", font=("Segoe UI Semibold", 12)).grid(row=0, column=0, sticky="w")
        ttk.Label(title_row, textvariable=self.queue_summary, style="Subtle.TLabel").grid(row=0, column=1, sticky="e")

        filters = ttk.Frame(parent)
        filters.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        filters.grid_columnconfigure(0, weight=1)
        search = ttk.Entry(filters, textvariable=self.search_var)
        search.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        search.bind("<KeyRelease>", lambda _event: self.refresh_queue())
        self.category_filter = ttk.Combobox(filters, textvariable=self.category_filter_var, state="readonly", width=18)
        self.category_filter.grid(row=0, column=1, padx=3)
        self.category_filter["values"] = ("All categories",)
        self.category_filter.bind("<<ComboboxSelected>>", lambda _event: self.refresh_queue())
        status_filter = ttk.Combobox(
            filters,
            textvariable=self.status_filter_var,
            state="readonly",
            width=14,
            values=("All statuses", "pending", "queued", "done", "skip"),
        )
        status_filter.grid(row=0, column=2, padx=3)
        status_filter.bind("<<ComboboxSelected>>", lambda _event: self.refresh_queue())

        tree_frame = ttk.Frame(parent)
        tree_frame.grid(row=2, column=0, sticky="nsew")
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)
        columns = ("run", "status", "category", "name", "size", "profile", "model")
        self.queue_tree = ttk.Treeview(tree_frame, columns=columns, show="headings", selectmode="extended")
        headings = {
            "run": "Run",
            "status": "Browser",
            "category": "Category",
            "name": "Texture",
            "size": "Source",
            "profile": "Profile",
            "model": "Local model",
        }
        widths = {"run": 50, "status": 75, "category": 125, "name": 265, "size": 75, "profile": 125, "model": 180}
        for column in columns:
            self.queue_tree.heading(column, text=headings[column])
            self.queue_tree.column(column, width=widths[column], minwidth=45, stretch=column in {"name", "model"})
        self.queue_tree.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.queue_tree.yview)
        horizontal = ttk.Scrollbar(tree_frame, orient=tk.HORIZONTAL, command=self.queue_tree.xview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.queue_tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.queue_tree.bind("<<TreeviewSelect>>", self.on_queue_select)
        self.queue_tree.bind("<Double-1>", self.toggle_tree_item)
        self.queue_tree.bind("<space>", self.toggle_tree_item)

        actions = ttk.Frame(parent)
        actions.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(actions, text="Include Selected", command=lambda: self.set_selected_included(True)).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(actions, text="Exclude Selected", command=lambda: self.set_selected_included(False)).pack(side=tk.LEFT, padx=5)
        ttk.Button(actions, text="Include Queued", command=self.include_queued).pack(side=tk.LEFT, padx=5)
        ttk.Button(actions, text="Clear Included", command=self.clear_included).pack(side=tk.LEFT, padx=5)

    def _build_details_panel(self, parent: ttk.Frame) -> None:
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        notebook = ttk.Notebook(parent)
        notebook.grid(row=0, column=0, sticky="nsew")
        settings_tab = ttk.Frame(notebook, padding=14)
        preview_tab = ttk.Frame(notebook, padding=10)
        review_tab = ttk.Frame(notebook, padding=10)
        log_tab = ttk.Frame(notebook, padding=10)
        notebook.add(settings_tab, text="Settings")
        notebook.add(preview_tab, text="Preview")
        notebook.add(review_tab, text="Review")
        notebook.add(log_tab, text="Log")
        self.notebook = notebook
        self.preview_tab = preview_tab
        self.review_tab = review_tab
        self._build_settings_tab(settings_tab)
        self._build_preview_tab(preview_tab)
        self._build_review_tab(review_tab)
        self._build_log_tab(log_tab)

    def _path_row(
        self,
        parent: ttk.Frame,
        row: int,
        label: str,
        variable: tk.StringVar,
        command: Any,
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(parent, textvariable=variable).grid(row=row, column=1, sticky="ew", padx=(8, 6), pady=4)
        ttk.Button(parent, text="Browse", command=command).grid(row=row, column=2, pady=4)

    def _build_settings_tab(self, parent: ttk.Frame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        backend = ttk.Labelframe(parent, text="Local Model Backends", padding=12)
        backend.grid(row=0, column=0, sticky="ew")
        backend.grid_columnconfigure(1, weight=1)
        self._path_row(backend, 0, "NCNN executable", self.executable_var, self.browse_executable)
        self._path_row(backend, 1, "NCNN models", self.model_directory_var, self.browse_model_directory)
        self._path_row(backend, 2, "PyTorch Python", self.pytorch_python_var, self.browse_pytorch_python)
        self._path_row(backend, 3, "PyTorch models", self.pytorch_model_directory_var, self.browse_pytorch_model_directory)
        self._path_row(backend, 4, "Output root", self.output_root_var, self.browse_output_root)

        backend_controls = ttk.Frame(backend)
        backend_controls.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(5, 2))
        for column in range(5):
            backend_controls.grid_columnconfigure(column, weight=1)
        self._small_spin(backend_controls, 0, "GPU", self.gpu_var, 0, 15, 1)
        thread_frame = ttk.Frame(backend_controls)
        thread_frame.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        ttk.Label(thread_frame, text="NCNN threads", style="Subtle.TLabel").pack(anchor="w")
        ttk.Entry(thread_frame, textvariable=self.threads_var).pack(fill=tk.X, pady=(3, 0))
        device_frame = ttk.Frame(backend_controls)
        device_frame.grid(row=0, column=2, sticky="ew", padx=(8, 0))
        ttk.Label(device_frame, text="PyTorch device", style="Subtle.TLabel").pack(anchor="w")
        ttk.Combobox(
            device_frame,
            textvariable=self.pytorch_device_var,
            state="readonly",
            values=("cuda", "cpu"),
        ).pack(fill=tk.X, pady=(3, 0))
        precision_frame = ttk.Frame(backend_controls)
        precision_frame.grid(row=0, column=3, sticky="ew", padx=(8, 0))
        ttk.Label(precision_frame, text="Precision", style="Subtle.TLabel").pack(anchor="w")
        ttk.Combobox(
            precision_frame,
            textvariable=self.pytorch_precision_var,
            state="readonly",
            values=("fp32", "bf16"),
        ).pack(fill=tk.X, pady=(3, 0))
        self._small_spin(backend_controls, 4, "Tile overlap", self.pytorch_overlap_var, 0, 128, 4)

        backend_actions = ttk.Frame(backend)
        backend_actions.grid(row=6, column=1, columnspan=2, sticky="e", pady=(7, 0))
        ttk.Button(
            backend_actions,
            text="Install / Repair GPU Backend",
            command=self.setup_pytorch_backend,
        ).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(
            backend_actions,
            text="Import PyTorch Model",
            command=self.import_pytorch_model,
        ).pack(side=tk.LEFT)

        profile = ttk.Labelframe(parent, text="Category Profile", padding=12)
        profile.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        profile.grid_columnconfigure(1, weight=1)
        ttk.Label(profile, text="Profile").grid(row=0, column=0, sticky="w", pady=4)
        profile_combo = ttk.Combobox(
            profile,
            textvariable=self.profile_choice_var,
            state="readonly",
            values=tuple(PROFILE_LABELS.values()),
        )
        profile_combo.grid(row=0, column=1, sticky="ew", padx=(8, 0), pady=4)
        profile_combo.bind("<<ComboboxSelected>>", self.on_profile_change)
        ttk.Checkbutton(profile, text="Enabled for processing", variable=self.enabled_var).grid(row=1, column=1, sticky="w", padx=(8, 0), pady=4)

        ttk.Label(profile, text="Backend").grid(row=2, column=0, sticky="w", pady=4)
        profile_backend = ttk.Combobox(
            profile,
            textvariable=self.profile_backend_var,
            state="readonly",
            values=tuple(BACKEND_LABELS.values()),
        )
        profile_backend.grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=4)
        profile_backend.bind("<<ComboboxSelected>>", self.on_profile_backend_change)

        ttk.Label(profile, text="Model").grid(row=3, column=0, sticky="w", pady=4)
        self.model_combo = ttk.Combobox(profile, textvariable=self.model_var)
        self.model_combo.grid(row=3, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(profile, text="Scale").grid(row=4, column=0, sticky="w", pady=4)
        ttk.Combobox(profile, textvariable=self.scale_var, state="readonly", values=(2, 3, 4), width=8).grid(row=4, column=1, sticky="w", padx=(8, 0), pady=4)

        numeric = ttk.Frame(profile)
        numeric.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(4, 6))
        for column in range(3):
            numeric.grid_columnconfigure(column, weight=1)
        self._small_spin(numeric, 0, "Tile size", self.tile_var, 0, 2048, 32)
        self._small_spin(numeric, 1, "Minimum input", self.minimum_input_var, 1, 512, 1)
        self._small_spin(numeric, 2, "Maximum size", self.maximum_dimension_var, 64, 8192, 64)

        resample = ttk.Frame(profile)
        resample.grid(row=6, column=0, columnspan=2, sticky="ew", pady=4)
        resample.grid_columnconfigure(1, weight=1)
        resample.grid_columnconfigure(3, weight=1)
        ttk.Label(resample, text="Base resize").grid(row=0, column=0, sticky="w")
        ttk.Combobox(resample, textvariable=self.base_resample_var, state="readonly", values=("lanczos", "nearest"), width=11).grid(row=0, column=1, sticky="ew", padx=(6, 12))
        ttk.Label(resample, text="Alpha resize").grid(row=0, column=2, sticky="w")
        ttk.Combobox(resample, textvariable=self.alpha_resample_var, state="readonly", values=("lanczos", "nearest"), width=11).grid(row=0, column=3, sticky="ew", padx=(6, 0))

        toggles = ttk.Frame(profile)
        toggles.grid(row=7, column=0, columnspan=2, sticky="ew", pady=4)
        ttk.Checkbutton(toggles, text="Preserve source alpha", variable=self.preserve_alpha_var).pack(side=tk.LEFT)
        self.tta_check = ttk.Checkbutton(toggles, text="TTA", variable=self.tta_var)
        self.tta_check.pack(side=tk.LEFT, padx=(18, 0))

        self._slider_row(profile, 8, "AI mix", self.ai_strength_var, self.ai_strength_label, 0, 100, self.on_ai_slider)
        self._slider_row(profile, 9, "Post sharpen", self.sharpen_var, self.sharpen_label, 0, 300, self.on_sharpen_slider)

        sharpen = ttk.Frame(profile)
        sharpen.grid(row=10, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        sharpen.grid_columnconfigure(0, weight=1)
        sharpen.grid_columnconfigure(1, weight=1)
        self._small_spin(sharpen, 0, "Sharpen radius", self.sharpen_radius_var, 0.1, 5.0, 0.1)
        self._small_spin(sharpen, 1, "Sharpen threshold", self.sharpen_threshold_var, 0, 32, 1)

    def _small_spin(
        self,
        parent: ttk.Frame,
        column: int,
        label: str,
        variable: tk.Variable,
        start: float,
        end: float,
        increment: float,
    ) -> None:
        frame = ttk.Frame(parent)
        frame.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 8, 0))
        ttk.Label(frame, text=label, style="Subtle.TLabel").pack(anchor="w")
        ttk.Spinbox(frame, from_=start, to=end, increment=increment, textvariable=variable).pack(fill=tk.X, pady=(3, 0))

    def _slider_row(
        self,
        parent: ttk.Frame,
        row: int,
        label: str,
        variable: tk.DoubleVar,
        value_label: tk.StringVar,
        start: int,
        end: int,
        callback: Any,
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=5)
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=5)
        frame.grid_columnconfigure(0, weight=1)
        ttk.Scale(frame, from_=start, to=end, variable=variable, command=callback).grid(row=0, column=0, sticky="ew")
        ttk.Label(frame, textvariable=value_label, width=6, anchor="e").grid(row=0, column=1, padx=(8, 0))

    def _build_preview_tab(self, parent: ttk.Frame) -> None:
        parent.grid_rowconfigure(1, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        controls = ttk.Frame(parent)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Checkbutton(
            controls,
            text="Pixel preview",
            variable=self.pixel_preview_var,
            command=self.refresh_preview_images,
        ).pack(side=tk.LEFT)
        ttk.Button(controls, text="Open Preview Folder", command=self.open_preview_folder).pack(side=tk.RIGHT)

        pane = ttk.Panedwindow(parent, orient=tk.HORIZONTAL)
        pane.grid(row=1, column=0, sticky="nsew")
        original = ttk.Labelframe(pane, text="Original", padding=8)
        result = ttk.Labelframe(pane, text="Local Model Result", padding=8)
        pane.add(original, weight=1)
        pane.add(result, weight=1)
        original.grid_rowconfigure(0, weight=1)
        original.grid_columnconfigure(0, weight=1)
        result.grid_rowconfigure(0, weight=1)
        result.grid_columnconfigure(0, weight=1)
        self.original_preview_label = ttk.Label(original, anchor="center")
        self.original_preview_label.grid(row=0, column=0, sticky="nsew")
        self.result_preview_label = ttk.Label(result, anchor="center")
        self.result_preview_label.grid(row=0, column=0, sticky="nsew")
        ttk.Label(original, textvariable=self.original_info_var, style="Subtle.TLabel", anchor="center").grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(result, textvariable=self.result_info_var, style="Subtle.TLabel", anchor="center").grid(row=1, column=0, sticky="ew", pady=(8, 0))

    def _build_review_tab(self, parent: ttk.Frame) -> None:
        parent.grid_rowconfigure(2, weight=1)
        parent.grid_columnconfigure(0, weight=1)

        controls = ttk.Frame(parent)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 7))
        controls.grid_columnconfigure(3, weight=1)
        ttk.Button(controls, text="Load Run", command=self.load_review_manifest_dialog).grid(row=0, column=0, padx=(0, 5))
        review_filter = ttk.Combobox(
            controls,
            textvariable=self.review_filter_var,
            state="readonly",
            width=13,
            values=("All reviews", "Pending", "Approved", "Rejected"),
        )
        review_filter.grid(row=0, column=1, padx=5)
        review_filter.bind("<<ComboboxSelected>>", lambda _event: self.refresh_review_results())
        ttk.Label(controls, textvariable=self.review_position_var, style="Subtle.TLabel").grid(row=0, column=2, padx=(7, 12))
        zoom = ttk.Scale(
            controls,
            from_=50,
            to=400,
            variable=self.review_zoom_var,
            command=self.on_review_zoom,
        )
        zoom.grid(row=0, column=3, sticky="ew", padx=(0, 7))
        ttk.Label(controls, textvariable=self.review_zoom_label, width=5, anchor="e").grid(row=0, column=4)

        identity = ttk.Frame(parent)
        identity.grid(row=1, column=0, sticky="ew", pady=(0, 7))
        identity.grid_columnconfigure(0, weight=1)
        ttk.Label(identity, textvariable=self.review_name_var, font=("Segoe UI Semibold", 11)).grid(row=0, column=0, sticky="w")
        ttk.Label(identity, textvariable=self.review_status_var, style="Subtle.TLabel").grid(row=0, column=1, sticky="e")

        pane = ttk.Panedwindow(parent, orient=tk.HORIZONTAL)
        pane.grid(row=2, column=0, sticky="nsew")
        original = ttk.Labelframe(pane, text="Original", padding=5)
        result = ttk.Labelframe(pane, text="Upscaled", padding=5)
        pane.add(original, weight=1)
        pane.add(result, weight=1)
        self.review_original_canvas = self._make_review_canvas(
            original,
            self.review_original_info_var,
        )
        self.review_result_canvas = self._make_review_canvas(
            result,
            self.review_result_info_var,
        )

        note = ttk.Frame(parent)
        note.grid(row=3, column=0, sticky="ew", pady=(8, 6))
        note.grid_columnconfigure(1, weight=1)
        ttk.Label(note, text="Review note").grid(row=0, column=0, sticky="w", padx=(0, 8))
        note_entry = ttk.Entry(note, textvariable=self.review_note_var)
        note_entry.grid(row=0, column=1, sticky="ew")
        note_entry.bind("<Return>", lambda _event: self.save_review_note())
        ttk.Button(note, text="Save Note", command=self.save_review_note).grid(row=0, column=2, padx=(6, 0))

        actions = ttk.Frame(parent)
        actions.grid(row=4, column=0, sticky="ew")
        ttk.Button(actions, text="<", width=3, command=self.previous_review).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(actions, text=">", width=3, command=self.next_review).pack(side=tk.LEFT, padx=4)
        ttk.Button(
            actions,
            text="Pending",
            command=lambda: self.set_review_status("pending"),
        ).pack(side=tk.LEFT, padx=(12, 4))
        ttk.Button(
            actions,
            text="Reject",
            style="Danger.TButton",
            command=lambda: self.set_review_status("rejected"),
        ).pack(side=tk.LEFT, padx=4)
        ttk.Button(
            actions,
            text="Approve",
            style="Approve.TButton",
            command=lambda: self.set_review_status("approved"),
        ).pack(side=tk.LEFT, padx=4)
        ttk.Button(
            actions,
            text="Build Approved Pack",
            style="Primary.TButton",
            command=self.build_approved_pack_action,
        ).pack(side=tk.RIGHT)

    def _make_review_canvas(
        self,
        parent: ttk.Labelframe,
        info_variable: tk.StringVar,
    ) -> tk.Canvas:
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        canvas = tk.Canvas(
            parent,
            background="#0b0f15",
            highlightthickness=0,
            cursor="fleur",
        )
        canvas.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=canvas.yview)
        horizontal = ttk.Scrollbar(parent, orient=tk.HORIZONTAL, command=canvas.xview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        canvas.bind("<ButtonPress-1>", lambda event: canvas.scan_mark(event.x, event.y))
        canvas.bind("<B1-Motion>", lambda event: canvas.scan_dragto(event.x, event.y, gain=1))
        canvas.bind("<Configure>", lambda _event: self.schedule_review_render())
        ttk.Label(parent, textvariable=info_variable, style="Subtle.TLabel", anchor="center").grid(
            row=2,
            column=0,
            columnspan=2,
            sticky="ew",
            pady=(5, 0),
        )
        return canvas

    def _build_log_tab(self, parent: ttk.Frame) -> None:
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        self.log_text = tk.Text(
            parent,
            wrap="word",
            background="#0d1219",
            foreground="#d8e2ec",
            insertbackground="#ffffff",
            relief="flat",
            font=("Cascadia Mono", 9),
            padx=10,
            pady=8,
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=self.log_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scrollbar.set, state="disabled")

    def _load_backend_form(self) -> None:
        backend = self.settings["backend"]
        self.executable_var.set(str(backend["executable"]))
        self.model_directory_var.set(str(backend["modelDirectory"]))
        self.pytorch_python_var.set(str(backend["pytorchPython"]))
        self.pytorch_model_directory_var.set(str(backend["pytorchModelDirectory"]))
        self.pytorch_device_var.set(str(backend["pytorchDevice"]))
        self.pytorch_precision_var.set(str(backend["pytorchPrecision"]))
        self.pytorch_overlap_var.set(int(backend["pytorchTileOverlap"]))
        self.output_root_var.set(str(self.settings["outputRoot"]))
        self.gpu_var.set(int(backend["gpuId"]))
        self.threads_var.set(str(backend["threads"]))

    def _load_profile_form(self, profile_id: str) -> None:
        profile = self.settings["profiles"][profile_id]
        self.enabled_var.set(bool(profile["enabled"]))
        self.profile_backend_var.set(BACKEND_LABELS[str(profile["backend"])])
        self.model_var.set(str(profile["model"]))
        self.scale_var.set(int(profile["scale"]))
        self.tile_var.set(int(profile["tileSize"]))
        self.minimum_input_var.set(int(profile["minimumInput"]))
        self.maximum_dimension_var.set(int(profile["maximumDimension"]))
        self.base_resample_var.set(str(profile["baseResample"]))
        self.alpha_resample_var.set(str(profile["alphaResample"]))
        self.tta_var.set(bool(profile["tta"]))
        self.preserve_alpha_var.set(bool(profile["preserveAlpha"]))
        self.ai_strength_var.set(float(profile["aiStrength"]))
        self.ai_strength_label.set(f"{int(profile['aiStrength'])}%")
        self.sharpen_var.set(float(profile["sharpenPercent"]))
        self.sharpen_label.set(f"{int(profile['sharpenPercent'])}%")
        self.sharpen_radius_var.set(float(profile["sharpenRadius"]))
        self.sharpen_threshold_var.set(int(profile["sharpenThreshold"]))
        self._update_backend_controls()

    def commit_form(self) -> None:
        self.settings["backend"] = {
            "executable": self.executable_var.get().strip(),
            "modelDirectory": self.model_directory_var.get().strip(),
            "gpuId": int(self.gpu_var.get()),
            "threads": self.threads_var.get().strip(),
            "pytorchPython": self.pytorch_python_var.get().strip(),
            "pytorchModelDirectory": self.pytorch_model_directory_var.get().strip(),
            "pytorchDevice": self.pytorch_device_var.get(),
            "pytorchPrecision": self.pytorch_precision_var.get(),
            "pytorchTileOverlap": int(self.pytorch_overlap_var.get()),
        }
        self.settings["outputRoot"] = self.output_root_var.get().strip()
        self.settings["profiles"][self.current_profile_id] = {
            "enabled": bool(self.enabled_var.get()),
            "backend": LABEL_TO_BACKEND[self.profile_backend_var.get()],
            "model": self.model_var.get().strip(),
            "scale": int(self.scale_var.get()),
            "tileSize": int(self.tile_var.get()),
            "tta": bool(self.tta_var.get()),
            "minimumInput": int(self.minimum_input_var.get()),
            "maximumDimension": int(self.maximum_dimension_var.get()),
            "aiStrength": int(round(self.ai_strength_var.get())),
            "baseResample": self.base_resample_var.get(),
            "preserveAlpha": bool(self.preserve_alpha_var.get()),
            "alphaResample": self.alpha_resample_var.get(),
            "sharpenPercent": int(round(self.sharpen_var.get())),
            "sharpenRadius": float(self.sharpen_radius_var.get()),
            "sharpenThreshold": int(self.sharpen_threshold_var.get()),
        }
        validate_settings(self.settings)

    def on_profile_change(self, _event: tk.Event | None = None) -> None:
        previous = self.current_profile_id
        try:
            self.commit_form()
        except Exception as error:
            self.profile_choice_var.set(PROFILE_LABELS[previous])
            messagebox.showerror(APP_TITLE, str(error), parent=self.root)
            return
        self.current_profile_id = LABEL_TO_PROFILE[self.profile_choice_var.get()]
        self._load_profile_form(self.current_profile_id)
        self.refresh_models()

    def on_profile_backend_change(self, _event: tk.Event | None = None) -> None:
        if LABEL_TO_BACKEND[self.profile_backend_var.get()] == "pytorch":
            self.tta_var.set(False)
        self.model_var.set("")
        self._update_backend_controls()
        self.refresh_models()

    def _update_backend_controls(self) -> None:
        is_ncnn = LABEL_TO_BACKEND[self.profile_backend_var.get()] == "ncnn"
        self.tta_check.configure(state="normal" if is_ncnn else "disabled")

    def on_ai_slider(self, value: str) -> None:
        self.ai_strength_label.set(f"{int(round(float(value)))}%")

    def on_sharpen_slider(self, value: str) -> None:
        self.sharpen_label.set(f"{int(round(float(value)))}%")

    def browse_executable(self) -> None:
        selected = filedialog.askopenfilename(
            parent=self.root,
            title="Select local NCNN upscaler",
            filetypes=(("Executable", "*.exe"), ("All files", "*.*")),
            initialdir=str(Path(self.executable_var.get()).parent),
        )
        if selected:
            self.executable_var.set(selected)

    def browse_model_directory(self) -> None:
        selected = filedialog.askdirectory(
            parent=self.root,
            title="Select local model directory",
            initialdir=self.model_directory_var.get(),
        )
        if selected:
            self.model_directory_var.set(selected)
            self.refresh_models()

    def browse_pytorch_python(self) -> None:
        selected = filedialog.askopenfilename(
            parent=self.root,
            title="Select PyTorch runtime Python",
            filetypes=(("Python", "python.exe"), ("Executable", "*.exe"), ("All files", "*.*")),
            initialdir=str(Path(self.pytorch_python_var.get()).parent),
        )
        if selected:
            self.pytorch_python_var.set(selected)

    def browse_pytorch_model_directory(self) -> None:
        selected = filedialog.askdirectory(
            parent=self.root,
            title="Select PyTorch model directory",
            initialdir=self.pytorch_model_directory_var.get(),
        )
        if selected:
            self.pytorch_model_directory_var.set(selected)
            self.refresh_models()

    def import_pytorch_model(self) -> None:
        selected_text = filedialog.askopenfilename(
            parent=self.root,
            title="Import PyTorch upscale model",
            initialdir=str(Path.home() / "Downloads"),
            filetypes=(
                ("PyTorch models", "*.pth *.pt *.ckpt *.safetensors"),
                ("All files", "*.*"),
            ),
        )
        if not selected_text:
            return
        source = Path(selected_text).resolve()
        destination_directory = Path(self.pytorch_model_directory_var.get()).resolve()
        destination_directory.mkdir(parents=True, exist_ok=True)
        destination = destination_directory / source.name
        if destination.exists() and source != destination:
            replace = messagebox.askyesno(
                APP_TITLE,
                f"Replace the existing model?\n\n{destination.name}",
                parent=self.root,
            )
            if not replace:
                return
        if source != destination:
            shutil.copy2(source, destination)
        self.profile_backend_var.set(BACKEND_LABELS["pytorch"])
        self.tta_var.set(False)
        self.model_var.set(destination.name)
        self._update_backend_controls()
        self.refresh_models()
        self.thread_log(f"PyTorch model imported: {destination}")
        self.progress_label.set(f"Imported {destination.name}")

    def setup_pytorch_backend(self) -> None:
        script = self.repo_root / "setup_texture_pytorch_backend.ps1"
        if not script.is_file():
            messagebox.showerror(APP_TITLE, f"GPU backend setup script was not found:\n{script}", parent=self.root)
            return
        defaults = default_settings(self.repo_root)["backend"]
        self.pytorch_python_var.set(str(defaults["pytorchPython"]))
        try:
            subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script),
                ],
                cwd=script.parent,
                creationflags=subprocess.CREATE_NEW_CONSOLE if os.name == "nt" else 0,
            )
        except Exception as error:
            messagebox.showerror(APP_TITLE, str(error), parent=self.root)
            return
        messagebox.showinfo(
            APP_TITLE,
            "GPU backend setup opened in a separate window. When it reports success, "
            "restart Texture Upscale Studio before the first PyTorch preview.",
            parent=self.root,
        )

    def browse_output_root(self) -> None:
        selected = filedialog.askdirectory(
            parent=self.root,
            title="Select output root",
            initialdir=self.output_root_var.get(),
        )
        if selected:
            self.output_root_var.set(selected)

    def refresh_models(self) -> None:
        profile_backend = LABEL_TO_BACKEND[self.profile_backend_var.get()]
        if profile_backend == "pytorch":
            models = discover_pytorch_models(Path(self.pytorch_model_directory_var.get()))
        else:
            models = discover_models(Path(self.model_directory_var.get()))
        current = self.model_var.get()
        if current and current not in models:
            models.append(current)
        self.model_combo["values"] = tuple(sorted(models, key=str.lower))
        if not current and models:
            self.model_var.set(models[0])

    def save_settings_action(self, quiet: bool = False) -> bool:
        try:
            self.commit_form()
            save_settings(self.settings_file, self.settings)
            self.refresh_queue()
            self.thread_log(f"Settings saved: {self.settings_file}")
            if not quiet:
                self.progress_label.set("Settings saved")
            return True
        except Exception as error:
            if not quiet:
                messagebox.showerror(APP_TITLE, str(error), parent=self.root)
            return False

    def import_worklist_dialog(self) -> None:
        downloads = Path.home() / "Downloads"
        selected = filedialog.askopenfilename(
            parent=self.root,
            title="Import OpenXG2 texture worklist",
            initialdir=str(downloads if downloads.is_dir() else Path.home()),
            filetypes=(("OpenXG2 worklist", "*.json"), ("JSON", "*.json")),
        )
        if selected:
            self.import_worklist(Path(selected))

    def import_worklist(self, path: Path) -> None:
        try:
            result = load_worklist(path, self.profiles_path)
        except FileNotFoundError:
            selected = filedialog.askdirectory(
                parent=self.root,
                title="Select the copied full texture extraction folder",
                mustexist=True,
            )
            if not selected:
                return
            try:
                result = load_worklist(path, self.profiles_path, Path(selected))
            except Exception as error:
                messagebox.showerror(APP_TITLE, str(error), parent=self.root)
                return
        except Exception as error:
            messagebox.showerror(APP_TITLE, str(error), parent=self.root)
            return
        self.worklist_result = result
        self.jobs = result.jobs
        self.jobs_by_id = {job.id: job for job in result.jobs}
        self.included_ids = {job.id for job in result.jobs if job.work_status == "queued"}
        self.worklist_label.set(path.name)
        categories = sorted({job.category for job in self.jobs}, key=str.lower)
        self.category_filter["values"] = ("All categories", *categories)
        self.category_filter_var.set("All categories")
        self.status_filter_var.set("All statuses")
        self.search_var.set("")
        self.refresh_queue()
        if self.jobs:
            first_id = next(
                (job.id for job in self.jobs if job.id in self.included_ids),
                self.jobs[0].id,
            )
            if self.queue_tree.exists(first_id):
                self.queue_tree.selection_set(first_id)
                self.queue_tree.focus(first_id)
                self.queue_tree.see(first_id)
                self.on_queue_select()
        self.thread_log(f"Loaded worklist: {path}")
        self.thread_log(f"Resolved {len(result.jobs)} textures from {result.extract_root}")
        if result.unresolved_ids:
            self.thread_log(f"Unresolved texture IDs: {len(result.unresolved_ids)}")
            messagebox.showwarning(
                APP_TITLE,
                f"Loaded {len(result.jobs)} textures, but {len(result.unresolved_ids)} IDs could not be resolved.",
                parent=self.root,
            )

    def filtered_jobs(self) -> list[TextureJob]:
        query = self.search_var.get().strip().lower()
        category = self.category_filter_var.get()
        status = self.status_filter_var.get()
        result = []
        for job in self.jobs:
            searchable = " ".join((job.name, job.category, job.profile_id, job.runtime_hash, job.note)).lower()
            if query and query not in searchable:
                continue
            if category != "All categories" and job.category != category:
                continue
            if status != "All statuses" and job.work_status != status:
                continue
            result.append(job)
        return result

    def refresh_queue(self) -> None:
        selected = set(self.queue_tree.selection()) if hasattr(self, "queue_tree") else set()
        if not hasattr(self, "queue_tree"):
            return
        self.queue_tree.delete(*self.queue_tree.get_children())
        visible = self.filtered_jobs()
        self.visible_ids = [job.id for job in visible]
        for job in visible:
            profile = self.settings["profiles"].get(job.profile_id, {})
            self.queue_tree.insert(
                "",
                tk.END,
                iid=job.id,
                values=(
                    "Yes" if job.id in self.included_ids else "",
                    job.work_status,
                    job.category,
                    job.name,
                    f"{job.width}x{job.height}",
                    PROFILE_LABELS.get(job.profile_id, job.profile_id),
                    profile.get("model", ""),
                ),
            )
        for item_id in selected:
            if self.queue_tree.exists(item_id):
                self.queue_tree.selection_add(item_id)
        self.queue_summary.set(f"{len(self.jobs)} textures / {len(self.included_ids)} included")

    def set_selected_included(self, included: bool) -> None:
        for item_id in self.queue_tree.selection():
            if included:
                self.included_ids.add(item_id)
            else:
                self.included_ids.discard(item_id)
        self.refresh_queue()

    def toggle_tree_item(self, _event: tk.Event | None = None) -> str:
        selection = self.queue_tree.selection()
        if not selection:
            return "break"
        should_include = any(item_id not in self.included_ids for item_id in selection)
        self.set_selected_included(should_include)
        return "break"

    def include_queued(self) -> None:
        self.included_ids.update(job.id for job in self.jobs if job.work_status == "queued")
        self.refresh_queue()

    def clear_included(self) -> None:
        self.included_ids.clear()
        self.refresh_queue()

    def selected_job(self) -> TextureJob | None:
        selection = self.queue_tree.selection()
        return self.jobs_by_id.get(selection[0]) if selection else None

    def on_queue_select(self, _event: tk.Event | None = None) -> None:
        job = self.selected_job()
        if not job:
            return
        if job.profile_id in PROFILE_LABELS and job.profile_id != self.current_profile_id:
            try:
                self.commit_form()
                self.current_profile_id = job.profile_id
                self.profile_choice_var.set(PROFILE_LABELS[job.profile_id])
                self._load_profile_form(job.profile_id)
            except Exception as error:
                self.thread_log(f"Could not switch profile: {error}")
        self.preview_source = job.source_path
        self.original_info_var.set(f"{job.name} / {job.width}x{job.height} / {job.category}")
        self.render_preview(job.source_path, self.original_preview_label, "original")

    def render_preview(self, path: Path, label: ttk.Label, key: str) -> None:
        try:
            image = checkerboard_preview(path, (480, 440), self.pixel_preview_var.get())
            photo = ImageTk.PhotoImage(image)
            self.preview_photos[key] = photo
            label.configure(image=photo, text="")
        except Exception as error:
            label.configure(image="", text=str(error), anchor="center")

    def refresh_preview_images(self) -> None:
        if self.preview_source and self.preview_source.is_file():
            self.render_preview(self.preview_source, self.original_preview_label, "original")
        if self.preview_result and self.preview_result.is_file():
            self.render_preview(self.preview_result, self.result_preview_label, "result")

    def load_review_manifest_dialog(self) -> None:
        initial = self.last_output_directory or Path(self.output_root_var.get())
        selected = filedialog.askopenfilename(
            parent=self.root,
            title="Load completed upscale run",
            initialdir=str(initial if initial.is_dir() else Path.home()),
            initialfile="upscale-run.json",
            filetypes=(("OpenXG2 upscale run", "upscale-run.json"), ("JSON", "*.json")),
        )
        if selected:
            self.load_review_manifest(Path(selected))

    def load_review_manifest(
        self,
        path: Path,
        quiet: bool = False,
        select_tab: bool = True,
    ) -> bool:
        try:
            manifest_path = path.resolve()
            manifest = load_run_manifest(manifest_path)
            generated = [result for result in manifest["results"] if result.get("status") == "generated"]
            if not generated:
                raise ValueError("this upscale run has no generated textures to review")
        except Exception as error:
            if quiet:
                self.append_log(f"Could not load review run {path}: {error}")
            else:
                messagebox.showerror(APP_TITLE, f"Could not load the upscale run.\n\n{error}", parent=self.root)
            return False

        self.review_manifest_path = manifest_path
        self.review_manifest = manifest
        self.review_filter_var.set("All reviews")
        output_directory = Path(str(manifest.get("outputDirectory", manifest_path.parent)))
        if not output_directory.is_absolute():
            output_directory = manifest_path.parent / output_directory
        self.last_output_directory = output_directory.resolve()
        self.refresh_test_button_state()
        self.refresh_review_results()
        self.append_log(f"Review run: {manifest_path}")
        if select_tab:
            self.notebook.select(self.review_tab)
            self.root.after(60, self.schedule_review_render)
        return True

    def current_review_result(self) -> dict[str, Any] | None:
        if 0 <= self.review_index < len(self.visible_review_results):
            return self.visible_review_results[self.review_index]
        return None

    def refresh_review_results(self, preferred_id: str | None = None) -> None:
        current = self.current_review_result()
        if preferred_id is None and current:
            preferred_id = str(current.get("id", ""))
        self.review_results = [
            result
            for result in self.review_manifest.get("results", [])
            if result.get("status") == "generated"
        ]
        selected_filter = self.review_filter_var.get().strip().lower()
        wanted_status = "" if selected_filter == "all reviews" else selected_filter
        self.visible_review_results = [
            result
            for result in self.review_results
            if not wanted_status or result_review_status(result) == wanted_status
        ]

        if not self.visible_review_results:
            self.review_index = -1
            self.review_name_var.set("No textures match this review filter")
            self.review_status_var.set("")
            self.review_note_var.set("")
            self._update_review_position()
            self._clear_review_canvas(self.review_original_canvas, "No original selected")
            self._clear_review_canvas(self.review_result_canvas, "No upscale selected")
            self.review_original_info_var.set("")
            self.review_result_info_var.set("")
            return

        preferred_index = next(
            (
                index
                for index, result in enumerate(self.visible_review_results)
                if str(result.get("id", "")) == preferred_id
            ),
            None,
        )
        self.show_review_result(preferred_index if preferred_index is not None else 0)

    def _update_review_position(self) -> None:
        summary = summarize_reviews(self.review_results)
        if self.visible_review_results and self.review_index >= 0:
            position = f"{self.review_index + 1}/{len(self.visible_review_results)}"
        else:
            position = "0/0"
        self.review_position_var.set(
            f"{position}  |  {summary['pending']} pending  {summary['approved']} approved  {summary['rejected']} rejected"
        )

    def show_review_result(self, index: int) -> None:
        if not self.visible_review_results:
            return
        self.review_index = max(0, min(index, len(self.visible_review_results) - 1))
        result = self.visible_review_results[self.review_index]
        status = result_review_status(result)
        name = str(result.get("name", result.get("id", "Texture")))
        category = str(result.get("category", "uncategorized"))
        try:
            runtime_hash = runtime_hash_from_result(result)
        except ValueError:
            runtime_hash = ""
        identity = [name, category]
        if runtime_hash:
            identity.append(runtime_hash)
        self.review_name_var.set("  |  ".join(identity))
        self.review_status_var.set(status.upper())
        self.review_note_var.set(str(result.get("reviewNote", "")))
        self._update_review_position()
        self.root.after(20, self.render_review_pair)

    def previous_review(self) -> None:
        if self.visible_review_results:
            self.show_review_result((self.review_index - 1) % len(self.visible_review_results))

    def next_review(self) -> None:
        if self.visible_review_results:
            self.show_review_result((self.review_index + 1) % len(self.visible_review_results))

    def _review_path(self, result: dict[str, Any], field: str) -> Path:
        value = str(result.get(field, "")).strip()
        if not value:
            raise ValueError(f"review result has no {field} path")
        path = Path(value)
        if not path.is_absolute():
            if not self.review_manifest_path:
                raise ValueError("no review run is loaded")
            path = self.review_manifest_path.parent / path
        return path.resolve()

    def _clear_review_canvas(self, canvas: tk.Canvas, message: str) -> None:
        canvas.delete("all")
        width = max(160, canvas.winfo_width())
        height = max(120, canvas.winfo_height())
        canvas.create_text(
            width // 2,
            height // 2,
            text=message,
            fill="#8795a7",
            font=("Segoe UI", 10),
            anchor="center",
        )
        canvas.configure(scrollregion=(0, 0, width, height))

    def on_review_zoom(self, value: str) -> None:
        self.review_zoom_label.set(f"{int(round(float(value)))}%")
        self.schedule_review_render()

    def schedule_review_render(self) -> None:
        if self.review_render_after_id:
            try:
                self.root.after_cancel(self.review_render_after_id)
            except tk.TclError:
                pass
        self.review_render_after_id = self.root.after(80, self._run_scheduled_review_render)

    def _run_scheduled_review_render(self) -> None:
        self.review_render_after_id = None
        self.render_review_pair()

    def render_review_pair(self) -> None:
        result = self.current_review_result()
        if not result:
            return
        try:
            source = self._review_path(result, "source")
            self._render_review_canvas(
                source,
                self.review_original_canvas,
                "review-original",
                self.review_original_info_var,
            )
        except Exception as error:
            self._clear_review_canvas(self.review_original_canvas, str(error))
            self.review_original_info_var.set("")
        try:
            output = self._review_path(result, "output")
            self._render_review_canvas(
                output,
                self.review_result_canvas,
                "review-result",
                self.review_result_info_var,
            )
        except Exception as error:
            self._clear_review_canvas(self.review_result_canvas, str(error))
            self.review_result_info_var.set("")

    def _render_review_canvas(
        self,
        path: Path,
        canvas: tk.Canvas,
        key: str,
        info_variable: tk.StringVar,
    ) -> None:
        if not path.is_file():
            raise FileNotFoundError(f"Texture not found: {path}")
        with Image.open(path) as stream:
            stream.load()
            source = stream.convert("RGBA")
        viewport_width = max(160, canvas.winfo_width())
        viewport_height = max(120, canvas.winfo_height())
        fit = min(
            max(1, viewport_width - 18) / max(1, source.width),
            max(1, viewport_height - 18) / max(1, source.height),
        )
        scale = fit * max(0.5, self.review_zoom_var.get() / 100.0)
        target_width = max(1, min(8192, int(round(source.width * scale))))
        target_height = max(1, min(8192, int(round(source.height * scale))))
        resized = source.resize(
            (target_width, target_height),
            Image.Resampling.NEAREST if self.pixel_preview_var.get() else Image.Resampling.LANCZOS,
        )
        background = Image.new("RGBA", (target_width, target_height), (25, 30, 38, 255))
        draw = ImageDraw.Draw(background)
        cell = 12
        for y in range(0, target_height, cell):
            for x in range(0, target_width, cell):
                if ((x // cell) + (y // cell)) % 2:
                    draw.rectangle((x, y, x + cell - 1, y + cell - 1), fill=(42, 49, 60, 255))
        background.alpha_composite(resized)
        photo = ImageTk.PhotoImage(background.convert("RGB"))
        self.review_photos[key] = photo

        scroll_width = max(viewport_width, target_width)
        scroll_height = max(viewport_height, target_height)
        image_x = max(0, (scroll_width - target_width) // 2)
        image_y = max(0, (scroll_height - target_height) // 2)
        canvas.delete("all")
        canvas.create_image(image_x, image_y, image=photo, anchor="nw")
        canvas.configure(scrollregion=(0, 0, scroll_width, scroll_height))
        canvas.xview_moveto(max(0.0, (scroll_width - viewport_width) / 2.0 / scroll_width))
        canvas.yview_moveto(max(0.0, (scroll_height - viewport_height) / 2.0 / scroll_height))
        info_variable.set(f"{source.width}x{source.height}  |  view {target_width}x{target_height}")

    def _next_pending_review_id(self, current_id: str) -> str | None:
        if not self.review_results:
            return None
        current_index = next(
            (
                index
                for index, result in enumerate(self.review_results)
                if str(result.get("id", "")) == current_id
            ),
            -1,
        )
        ordered = self.review_results[current_index + 1 :] + self.review_results[: current_index + 1]
        next_pending = next(
            (result for result in ordered if result_review_status(result) == "pending"),
            None,
        )
        return str(next_pending.get("id", "")) if next_pending else None

    def set_review_status(self, status: str) -> None:
        result = self.current_review_result()
        if not result or not self.review_manifest_path:
            return
        result_id = str(result.get("id", ""))
        try:
            self.review_manifest = update_run_review(
                self.review_manifest_path,
                result_id,
                status,
                self.review_note_var.get(),
            )
        except Exception as error:
            messagebox.showerror(APP_TITLE, f"Could not save the review decision.\n\n{error}", parent=self.root)
            return
        self.review_results = [
            item for item in self.review_manifest["results"] if item.get("status") == "generated"
        ]
        preferred = self._next_pending_review_id(result_id) if status != "pending" else result_id
        self.refresh_review_results(preferred_id=preferred or result_id)
        self.progress_label.set(f"Texture marked {status}")
        self.append_log(f"Review {status}: {result.get('name', result_id)}")

    def save_review_note(self) -> None:
        result = self.current_review_result()
        if not result or not self.review_manifest_path:
            return
        result_id = str(result.get("id", ""))
        try:
            self.review_manifest = update_run_review(
                self.review_manifest_path,
                result_id,
                result_review_status(result),
                self.review_note_var.get(),
            )
        except Exception as error:
            messagebox.showerror(APP_TITLE, f"Could not save the review note.\n\n{error}", parent=self.root)
            return
        self.refresh_review_results(preferred_id=result_id)
        self.progress_label.set("Review note saved")

    def build_approved_pack_action(self) -> None:
        output_root = Path(self.output_root_var.get()).resolve()
        manifests = sorted(output_root.rglob("upscale-run.json")) if output_root.is_dir() else []
        if not manifests:
            self.install_approved_pack_after_build = False
            messagebox.showinfo(APP_TITLE, "No upscale runs were found in the configured output folder.", parent=self.root)
            return
        pack_root = new_approved_pack_path(self.local_openxg2_root() / "approved_texture_packs")

        def work() -> None:
            try:
                approved_manifest = build_approved_texture_pack(manifests, pack_root)
                self.events.put(("approved_pack_done", pack_root, approved_manifest))
            except Exception as error:
                self.events.put(("error", "Approved pack failed", str(error), traceback.format_exc()))
            finally:
                self.events.put(("idle",))

        self.start_worker(work, "Building approved texture pack")

    def finalize_and_install_pack_action(self) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showwarning(APP_TITLE, "Another upscale operation is already running.", parent=self.root)
            return
        self.install_approved_pack_after_build = True
        self.build_approved_pack_action()

    def refresh_test_button_state(self) -> None:
        manifest = self.last_output_directory / "upscale-run.json" if self.last_output_directory else None
        self.test_run_button.configure(state="normal" if manifest and manifest.is_file() else "disabled")
        output_root = Path(self.output_root_var.get())
        has_runs = output_root.is_dir() and any(output_root.rglob("upscale-run.json"))
        self.finalize_pack_button.configure(state="normal" if has_runs else "disabled")

    def set_busy(self, busy: bool) -> None:
        self.preview_button.configure(state="disabled" if busy else "normal")
        self.run_button.configure(state="disabled" if busy else "normal")
        self.unattended_button.configure(state="disabled" if busy else "normal")
        self.cancel_button.configure(state="normal" if busy else "disabled")
        if busy:
            self.test_run_button.configure(state="disabled")
            self.finalize_pack_button.configure(state="disabled")
        else:
            self.refresh_test_button_state()

    def start_worker(self, target: Any, name: str) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showwarning(APP_TITLE, "Another upscale operation is already running.", parent=self.root)
            return
        self.set_busy(True)
        self.progress_var.set(0)
        self.progress_label.set(name)
        self.worker = threading.Thread(target=target, name=name, daemon=True)
        self.worker.start()

    def start_preview(self) -> None:
        job = self.selected_job()
        if not job:
            messagebox.showinfo(APP_TITLE, "Select one texture from the worklist queue.", parent=self.root)
            return
        if not self.save_settings_action(quiet=True):
            messagebox.showerror(APP_TITLE, "The current settings are not valid.", parent=self.root)
            return
        profile = self.settings["profiles"][job.profile_id]
        if not profile["enabled"]:
            messagebox.showwarning(APP_TITLE, f"The {PROFILE_LABELS.get(job.profile_id, job.profile_id)} profile is disabled.", parent=self.root)
            return
        preview_directory = Path(self.settings["outputRoot"]) / "preview"
        destination = preview_directory / output_name(job, self.settings)
        settings_snapshot = copy.deepcopy(self.settings)

        def work() -> None:
            try:
                self.runner.reset_cancel()
                self.events.put(("log", f"Previewing {job.name}"))
                result = self.runner.upscale(job, destination, settings_snapshot)
                self.events.put(("preview_done", destination, result))
            except UpscaleCancelled:
                self.events.put(("cancelled",))
            except Exception as error:
                self.events.put(("error", "Preview failed", str(error), traceback.format_exc()))
            finally:
                self.events.put(("idle",))

        self.start_worker(work, "Running preview")

    def start_queue(self) -> None:
        selected = [job for job in self.jobs if job.id in self.included_ids]
        if not selected:
            messagebox.showinfo(APP_TITLE, "Include at least one texture in the queue.", parent=self.root)
            return
        if not self.save_settings_action(quiet=True):
            messagebox.showerror(APP_TITLE, "The current settings are not valid.", parent=self.root)
            return
        disabled = sorted({job.profile_id for job in selected if not self.settings["profiles"][job.profile_id]["enabled"]})
        if disabled:
            labels = ", ".join(PROFILE_LABELS.get(profile_id, profile_id) for profile_id in disabled)
            messagebox.showwarning(APP_TITLE, f"These included profiles are disabled: {labels}", parent=self.root)
            return
        output_root = Path(self.settings["outputRoot"])
        try:
            run_directory = create_run_directory(output_root)
        except Exception as error:
            messagebox.showerror(APP_TITLE, str(error), parent=self.root)
            return
        self.last_output_directory = run_directory
        settings_snapshot = copy.deepcopy(self.settings)
        worklist_path = self.worklist_result.path if self.worklist_result else None

        def progress(index: int, total: int, job: TextureJob) -> None:
            self.events.put(("progress", index, total, job.name))

        def work() -> None:
            try:
                manifest = run_queue(
                    selected,
                    run_directory,
                    settings_snapshot,
                    self.runner,
                    progress=progress,
                    worklist_path=worklist_path,
                )
                self.events.put(("queue_done", manifest))
            except UpscaleCancelled:
                self.events.put(("cancelled",))
            except Exception as error:
                self.events.put(("error", "Queue failed", str(error), traceback.format_exc()))
            finally:
                self.events.put(("idle",))

        self.start_worker(work, f"Running {len(selected)} textures")

    def start_unattended_queue(self) -> None:
        selected = [job for job in self.jobs if job.id in self.included_ids]
        if not selected:
            messagebox.showinfo(APP_TITLE, "Include at least one texture in the queue.", parent=self.root)
            return
        if not self.worklist_result:
            messagebox.showinfo(APP_TITLE, "Import a texture worklist before starting an unattended run.", parent=self.root)
            return
        if not self.save_settings_action(quiet=True):
            messagebox.showerror(APP_TITLE, "The current settings are not valid.", parent=self.root)
            return
        disabled = sorted({job.profile_id for job in selected if not self.settings["profiles"][job.profile_id]["enabled"]})
        if disabled:
            labels = ", ".join(PROFILE_LABELS.get(profile_id, profile_id) for profile_id in disabled)
            messagebox.showwarning(APP_TITLE, f"These included profiles are disabled: {labels}", parent=self.root)
            return

        try:
            run_directory = create_run_directory(Path(self.settings["outputRoot"]))
            plan_path = run_directory / "unattended-plan.json"
            plan = {
                "schema": UNATTENDED_PLAN_SCHEMA,
                "createdAtUtc": utc_now(),
                "worklist": str(self.worklist_result.path.resolve()),
                "extractRoot": str(self.worklist_result.extract_root.resolve()),
                "outputDirectory": str(run_directory.resolve()),
                "includedIds": [job.id for job in selected],
                "settings": copy.deepcopy(self.settings),
            }
            atomic_json(plan_path, plan)

            if getattr(sys, "frozen", False):
                worker = self.repo_root / "Texture Upscale Worker.exe"
                command = [str(worker), "--plan", str(plan_path)]
            else:
                worker = self.repo_root / "tools" / "texture_upscale_worker.py"
                command = [sys.executable, str(worker), "--plan", str(plan_path)]
            if not worker.is_file():
                raise FileNotFoundError(f"the unattended worker was not found: {worker}")

            creation_flags = (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
            subprocess.Popen(
                command,
                cwd=self.repo_root,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
                close_fds=True,
            )
        except Exception as error:
            messagebox.showerror(APP_TITLE, f"Could not start the unattended queue.\n\n{error}", parent=self.root)
            return

        self.last_output_directory = run_directory
        self.progress_label.set(f"Unattended worker started: {len(selected)} textures")
        self.append_log(f"Unattended plan: {plan_path}")
        self.append_log("The worker is independent from this window and checkpoints after every texture.")
        messagebox.showinfo(
            APP_TITLE,
            "The unattended worker is running in the background.\n\n"
            "You can close the Studio or disconnect from the server. Progress is saved after every texture.\n\n"
            f"Run folder:\n{run_directory}",
            parent=self.root,
        )

    def cancel_work(self) -> None:
        self.progress_label.set("Cancelling")
        self.runner.cancel()

    def thread_log(self, message: str) -> None:
        self.events.put(("log", message))

    def append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert(tk.END, message.rstrip() + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state="disabled")

    def poll_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "log":
                    self.append_log(str(event[1]))
                elif kind == "progress":
                    _, index, total, name = event
                    self.progress_var.set((int(index) - 1) * 100.0 / int(total))
                    self.progress_label.set(f"{index}/{total}  {name}")
                elif kind == "preview_done":
                    _, destination, result = event
                    self.preview_result = Path(destination)
                    self.result_info_var.set(
                        f"{result['outputWidth']}x{result['outputHeight']} / {result['model']} / AI {result['settings']['aiStrength']}%"
                    )
                    self.render_preview(self.preview_result, self.result_preview_label, "result")
                    self.notebook.select(self.preview_tab)
                    self.progress_var.set(100)
                    self.progress_label.set("Preview complete")
                    self.append_log(f"Preview: {destination}")
                elif kind == "queue_done":
                    manifest = event[1]
                    summary = manifest["summary"]
                    self.refresh_test_button_state()
                    self.progress_var.set(100 if not summary["cancelled"] else self.progress_var.get())
                    self.progress_label.set(
                        f"Generated {summary['generated']} / errors {summary['errors']}"
                    )
                    self.append_log(f"Run manifest: {manifest['outputDirectory']}\\upscale-run.json")
                    self.load_review_manifest(
                        Path(manifest["outputDirectory"]) / "upscale-run.json",
                        quiet=True,
                        select_tab=True,
                    )
                    if summary["errors"]:
                        messagebox.showwarning(
                            APP_TITLE,
                            f"The run generated {summary['generated']} textures with {summary['errors']} errors. Check the Log and manifest.",
                            parent=self.root,
                        )
                    elif not summary["cancelled"]:
                        messagebox.showinfo(
                            APP_TITLE,
                            f"Generated {summary['generated']} textures.\n\n{manifest['outputDirectory']}",
                            parent=self.root,
                        )
                elif kind == "approved_pack_done":
                    _, pack_root, approved_manifest = event
                    self.last_approved_pack = Path(pack_root)
                    summary = approved_manifest["summary"]
                    count = int(summary["replacements"])
                    self.progress_var.set(100)
                    self.progress_label.set(f"Approved pack ready: {count} textures")
                    self.append_log(f"Approved texture pack: {pack_root}")
                    self.append_log(
                        f"Approved {summary['approvedResults']} results across {summary['runManifests']} runs; "
                        f"packed {count} unique runtime textures."
                    )
                    if self.install_approved_pack_after_build:
                        self.install_approved_pack_after_build = False
                        self.activate_approved_pack(Path(pack_root), count)
                    elif messagebox.askyesno(
                        APP_TITLE,
                        f"Approved pack created with {count} textures.\n\n"
                        f"{pack_root}\n\nActivate it for the next game launch?",
                        parent=self.root,
                    ):
                        self.activate_approved_pack(Path(pack_root), count)
                elif kind == "cancelled":
                    self.progress_label.set("Cancelled")
                    self.append_log("Operation cancelled")
                elif kind == "error":
                    _, title, message, details = event
                    self.install_approved_pack_after_build = False
                    self.progress_label.set(str(title))
                    self.append_log(str(details))
                    messagebox.showerror(APP_TITLE, str(message), parent=self.root)
                elif kind == "idle":
                    self.set_busy(False)
        except queue.Empty:
            pass
        self.root.after(80, self.poll_events)

    @staticmethod
    def local_openxg2_root() -> Path:
        local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return local_app_data / "OpenXG2"

    @staticmethod
    def game_is_running() -> bool:
        try:
            completed = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq xg2pc.exe", "/FO", "CSV", "/NH"],
                check=False,
                capture_output=True,
                text=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return "xg2pc.exe" in completed.stdout.lower()
        except OSError:
            return False

    def launcher_executable(self) -> Path | None:
        program_files = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        launcher = program_files / "Steam" / "steamapps" / "common" / "Extreme-G 2" / "OpenXG2 Launcher.exe"
        return launcher if launcher.is_file() else None

    def open_launcher(self) -> None:
        launcher = self.launcher_executable()
        if launcher:
            os.startfile(launcher)
            return
        messagebox.showinfo(
            APP_TITLE,
            "The test pack is ready, but the installed OpenXG2 Launcher could not be found.",
            parent=self.root,
        )

    def activate_approved_pack(self, pack_root: Path, count: int) -> None:
        openxg2_root = self.local_openxg2_root()
        try:
            write_launcher_texture_settings(
                openxg2_root / "launcher.ini",
                "HD",
                pack_root,
            )
        except Exception as error:
            messagebox.showerror(APP_TITLE, f"Could not activate the approved pack.\n\n{error}", parent=self.root)
            return
        self.progress_label.set(f"Approved HD pack active: {count} textures")
        self.append_log(f"Launcher set to approved HD pack: {pack_root}")
        if self.game_is_running():
            messagebox.showinfo(
                APP_TITLE,
                "The approved pack is selected for the next launch. Restart Extreme-G 2 to apply it.",
                parent=self.root,
            )
        else:
            self.open_launcher()

    def activate_last_run_test(self) -> None:
        manifest_path = self.last_output_directory / "upscale-run.json" if self.last_output_directory else None
        if not manifest_path or not manifest_path.is_file():
            messagebox.showinfo(APP_TITLE, "Run a small texture queue before creating a test batch.", parent=self.root)
            return
        if self.game_is_running():
            messagebox.showwarning(
                APP_TITLE,
                "Close Extreme-G 2 before activating a texture test. Replacements are loaded when each texture is created.",
                parent=self.root,
            )
            return

        openxg2_root = self.local_openxg2_root()
        pack_root = new_test_pack_path(openxg2_root / "texture_test_packs")
        try:
            test_manifest = build_test_texture_pack(manifest_path, pack_root)
            write_launcher_texture_settings(
                openxg2_root / "launcher.ini",
                "HD",
                pack_root,
            )
        except Exception as error:
            self.append_log(traceback.format_exc())
            messagebox.showerror(APP_TITLE, f"Could not create the texture test batch.\n\n{error}", parent=self.root)
            return

        self.last_test_pack = pack_root
        count = int(test_manifest["summary"]["replacements"])
        self.progress_label.set(f"Test batch active: {count} textures")
        self.append_log(f"Sparse test pack: {pack_root}")
        self.append_log(f"Launcher set to HD test mode with {count} replacements; all other textures stay original.")
        self.open_launcher()

    def use_original_textures(self) -> None:
        openxg2_root = self.local_openxg2_root()
        try:
            write_launcher_texture_settings(
                openxg2_root / "launcher.ini",
                "Original",
                openxg2_root / "texture_pack",
            )
        except Exception as error:
            messagebox.showerror(APP_TITLE, str(error), parent=self.root)
            return
        self.progress_label.set("Original textures selected")
        self.append_log("Launcher restored to original retail textures.")
        if self.game_is_running():
            messagebox.showinfo(
                APP_TITLE,
                "Original mode is selected for the next launch. Restart the game to apply it.",
                parent=self.root,
            )
        else:
            self.open_launcher()

    def open_output(self) -> None:
        path = self.last_output_directory or Path(self.output_root_var.get())
        if path.is_dir():
            os.startfile(path)
        else:
            messagebox.showinfo(APP_TITLE, "No output directory exists yet.", parent=self.root)

    def open_preview_folder(self) -> None:
        path = Path(self.output_root_var.get()) / "preview"
        if path.is_dir():
            os.startfile(path)
        else:
            messagebox.showinfo(APP_TITLE, "No preview has been generated yet.", parent=self.root)

    def on_close(self) -> None:
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno(APP_TITLE, "An upscale operation is running. Cancel it and close?", parent=self.root):
                return
            self.runner.cancel()
        self.save_settings_action(quiet=True)
        self.root.destroy()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worklist", type=Path)
    parser.add_argument("--settings", type=Path, default=settings_path())
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument(
        "--pytorch-self-test",
        nargs=3,
        metavar=("MODEL", "INPUT", "OUTPUT"),
        help="Run one PyTorch model through the frozen Studio runtime",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.pytorch_self_test:
        model_name, input_text, output_text = args.pytorch_self_test
        output_path = Path(output_text).resolve()
        log_path = output_path.with_suffix(output_path.suffix + ".log")
        messages: list[str] = []
        try:
            settings = load_settings(args.settings, application_root())
            profile = copy.deepcopy(settings["profiles"]["track-environment"])
            profile.update(
                {
                    "backend": "pytorch",
                    "model": model_name,
                    "scale": 4,
                    "tileSize": 32,
                    "tta": False,
                }
            )
            runner = LocalNcnnUpscaler(messages.append)
            messages.append(
                runner._run_model(
                    Path(input_text).resolve(),
                    output_path,
                    settings,
                    profile,
                )
            )
            log_path.write_text("\n".join(messages) + "\n", encoding="utf-8")
            return 0
        except Exception:
            messages.append(traceback.format_exc())
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text("\n".join(messages) + "\n", encoding="utf-8")
            return 1
    root = tk.Tk()
    app = UpscaleStudio(
        root,
        args.settings,
        initial_worklist=args.worklist,
        hidden=args.self_test,
    )
    if args.self_test:
        root.update_idletasks()
        app.commit_form()
        app.refresh_models()
        root.destroy()
        print("Texture Upscale Studio GUI self-test passed.")
        return 0
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
