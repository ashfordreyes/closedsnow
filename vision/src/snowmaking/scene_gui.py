"""Box labeler for whole-frame scene objects (``snowmaking label-scene``; ADR-0041, ADR-0042).

Draw one box around each individual skier.  The skier count is the number of
skier boxes on a frame you confirm.  Snowcats and debris use the same tool.

Keys
    1 / 2 / 3     choose skier / snowcat / debris
    drag          draw a box (any direction)
    right-click   delete the smallest box under the pointer
    z             undo the last box
    Enter         confirm this frame (zero boxes is a valid "no skiers") and go next
    Left / Right  previous / next frame (no confirmation)
    + / -         zoom; 0 fits the window
    Ctrl+S        save now (it also saves after every change)

All the data rules live in ``scene_labels`` (headless and tested); this file only
draws and forwards events.
"""

from __future__ import annotations

import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image, ImageTk

from .paths import ProjectPaths
from .registry import ConfigurationRegistry
from .scene_labels import (
    SCENE_CLASSES,
    FrameLabels,
    SceneLabelError,
    SceneLabelStore,
    image_to_view,
    make_box,
    view_to_image,
)

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".bmp")
CLASS_COLORS = {"skier": "#e53935", "snowcat": "#fb8c00", "debris": "#8e24aa"}
CLASS_KEYS = {"1": "skier", "2": "snowcat", "3": "debris"}
ZOOM_STEP = 1.25
MIN_SCALE, MAX_SCALE = 0.1, 8.0


def find_frames(folder: str | Path) -> dict[str, str]:
    """``{filename: path}`` for every image under ``folder`` (first one wins on a name clash)."""

    found: dict[str, str] = {}
    for dirpath, _dirs, names in sorted(os.walk(folder)):
        for name in sorted(names):
            if name.lower().endswith(IMAGE_EXTENSIONS) and name not in found:
                found[name] = os.path.join(dirpath, name)
    return dict(sorted(found.items()))


class SceneLabelerGUI:
    def __init__(self, root: tk.Tk, paths: ProjectPaths, reviewer: str):
        self.root = root
        self.reviewer = reviewer
        self.store = SceneLabelStore(paths.scene_labels_json)
        self.frames: dict[str, str] = {}
        self.names: list[str] = []
        self.index = 0
        self.image: Image.Image | None = None
        self.photo: ImageTk.PhotoImage | None = None
        self.labels: FrameLabels | None = None
        self.scale = 1.0
        self.active_class = "skier"
        self._drag_start: tuple[float, float] | None = None
        self._drag_item: int | None = None

        root.title("ClosedSnow scene labeler: skier boxes")
        root.geometry("1500x950")
        self._build()
        root.protocol("WM_DELETE_WINDOW", self._close)

    # ---- layout ----------------------------------------------------------
    def _build(self) -> None:
        top = tk.Frame(self.root, pady=6)
        top.pack(fill=tk.X)
        tk.Button(top, text="Open folder", command=self.choose_folder).pack(side=tk.LEFT, padx=6)
        self.class_buttons: dict[str, tk.Button] = {}
        for key, name in CLASS_KEYS.items():
            button = tk.Button(top, text=f"{key}  {name}", command=lambda n=name: self.set_class(n), width=12)
            button.pack(side=tk.LEFT, padx=2)
            self.class_buttons[name] = button
        tk.Button(top, text="Undo (z)", command=self.undo).pack(side=tk.LEFT, padx=10)
        tk.Button(top, text="Confirm + next (Enter)", command=self.confirm_and_next, bg="#4CAF50", fg="white").pack(
            side=tk.LEFT, padx=2
        )
        self.count_label = tk.Label(top, text="", font=("Arial", 22, "bold"))
        self.count_label.pack(side=tk.RIGHT, padx=16)

        middle = tk.Frame(self.root)
        middle.pack(fill=tk.BOTH, expand=True)
        self.canvas = tk.Canvas(middle, bg="#303030", cursor="crosshair", highlightthickness=0)
        xbar = tk.Scrollbar(middle, orient=tk.HORIZONTAL, command=self.canvas.xview)
        ybar = tk.Scrollbar(middle, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
        xbar.pack(side=tk.BOTTOM, fill=tk.X)
        ybar.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.status = tk.Label(self.root, text="Open a folder of frames.", anchor="w", pady=4)
        self.status.pack(fill=tk.X)

        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<ButtonPress-3>", self._right_click)
        for key in CLASS_KEYS:
            self.root.bind(key, lambda _e, k=key: self.set_class(CLASS_KEYS[k]))
        self.root.bind("z", lambda _e: self.undo())
        self.root.bind("<Return>", lambda _e: self.confirm_and_next())
        self.root.bind("<Left>", lambda _e: self.go(-1))
        self.root.bind("<Right>", lambda _e: self.go(1))
        self.root.bind("+", lambda _e: self.zoom(ZOOM_STEP))
        self.root.bind("=", lambda _e: self.zoom(ZOOM_STEP))
        self.root.bind("-", lambda _e: self.zoom(1 / ZOOM_STEP))
        self.root.bind("0", lambda _e: self.fit())
        self.root.bind("<Control-s>", lambda _e: self.save())
        self.set_class("skier")

    # ---- folder and frame loading ---------------------------------------
    def choose_folder(self) -> None:
        folder = filedialog.askdirectory(title="Folder of webcam frames")
        if folder:
            self.open_folder(folder)

    def open_folder(self, folder: str) -> None:
        self.frames = find_frames(folder)
        self.names = list(self.frames)
        if not self.names:
            messagebox.showwarning("No images", f"No image files under {folder}")
            return
        self.index = self.store.first_unconfirmed(self.names)
        self.show_frame()

    def show_frame(self) -> None:
        name = self.names[self.index]
        self.image = Image.open(self.frames[name])
        self.image.load()
        try:
            self.labels = self.store.frame(name, *self.image.size)
        except SceneLabelError as exc:
            messagebox.showerror("Frame size changed", str(exc))
            self.labels = None
            return
        self.fit()

    def fit(self) -> None:
        if self.image is None:
            return
        self.root.update_idletasks()
        width = max(self.canvas.winfo_width(), 200)
        height = max(self.canvas.winfo_height(), 200)
        self.scale = min(width / self.image.width, height / self.image.height, 1.0)
        self.redraw()

    def zoom(self, factor: float) -> None:
        if self.image is None:
            return
        self.scale = max(MIN_SCALE, min(MAX_SCALE, self.scale * factor))
        self.redraw()

    # ---- drawing ---------------------------------------------------------
    def redraw(self) -> None:
        if self.image is None or self.labels is None:
            return
        size = (max(1, round(self.image.width * self.scale)), max(1, round(self.image.height * self.scale)))
        self.photo = ImageTk.PhotoImage(self.image.resize(size, Image.Resampling.LANCZOS))
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self.photo)
        self.canvas.configure(scrollregion=(0, 0, *size))
        for box in self.labels.boxes:
            x1, y1 = image_to_view(box.x1, box.y1, self.scale)
            x2, y2 = image_to_view(box.x2, box.y2, self.scale)
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=CLASS_COLORS[box.cls], width=2)
        self.refresh_status()

    def refresh_status(self) -> None:
        if self.labels is None:
            return
        counts = self.labels.counts()
        self.count_label.config(text=f"Skiers: {counts['skier']}")
        state = f"confirmed by {self.labels.reviewed_by}" if self.labels.confirmed else "NOT confirmed"
        done = len(self.store.confirmed())
        self.status.config(
            text=(
                f"Frame {self.index + 1}/{len(self.names)}  {self.names[self.index]}   "
                f"skier {counts['skier']}  snowcat {counts['snowcat']}  debris {counts['debris']}   "
                f"{state}   |   {done} frames confirmed   |   drawing: {self.active_class}"
            )
        )

    def set_class(self, name: str) -> None:
        self.active_class = name
        for cls, button in self.class_buttons.items():
            button.config(relief=tk.SUNKEN if cls == name else tk.RAISED)
        self.refresh_status()

    # ---- mouse -----------------------------------------------------------
    def _canvas_point(self, event: tk.Event) -> tuple[float, float]:
        return self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)

    def _press(self, event: tk.Event) -> None:
        if self.labels is None:
            return
        self._drag_start = self._canvas_point(event)
        x, y = self._drag_start
        self._drag_item = self.canvas.create_rectangle(
            x, y, x, y, outline=CLASS_COLORS[self.active_class], width=2, dash=(4, 3)
        )

    def _drag(self, event: tk.Event) -> None:
        if self._drag_item is not None and self._drag_start is not None:
            x, y = self._canvas_point(event)
            self.canvas.coords(self._drag_item, self._drag_start[0], self._drag_start[1], x, y)

    def _release(self, event: tk.Event) -> None:
        if self._drag_item is None or self._drag_start is None or self.labels is None:
            return
        self.canvas.delete(self._drag_item)
        start, end = self._drag_start, self._canvas_point(event)
        self._drag_item = self._drag_start = None
        try:
            box = make_box(
                self.active_class,
                view_to_image(*start, self.scale),
                view_to_image(*end, self.scale),
                self.labels.image_width,
                self.labels.image_height,
            )
        except SceneLabelError:
            return  # a click or a sliver, not a box
        self.labels.add(box)
        self.save()
        self.redraw()

    def _right_click(self, event: tk.Event) -> None:
        if self.labels is None:
            return
        x, y = view_to_image(*self._canvas_point(event), self.scale)
        if self.labels.remove_at(x, y) is not None:
            self.save()
            self.redraw()

    # ---- actions ---------------------------------------------------------
    def undo(self) -> None:
        if self.labels is not None and self.labels.undo() is not None:
            self.save()
            self.redraw()

    def confirm_and_next(self) -> None:
        if self.labels is None:
            return
        self.labels.confirm(self.reviewer)
        self.save()
        if self.index + 1 < len(self.names):
            self.index += 1
            self.show_frame()
        else:
            self.refresh_status()
            messagebox.showinfo("Done", f"Last frame confirmed. {self.store.summary()}")

    def go(self, step: int) -> None:
        if not self.names:
            return
        new_index = self.index + step
        if 0 <= new_index < len(self.names):
            self.index = new_index
            self.show_frame()

    def save(self) -> None:
        try:
            self.store.save()
        except OSError as exc:
            messagebox.showerror("Could not save", str(exc))

    def _close(self) -> None:
        self.save()
        self.root.destroy()


def run(
    *,
    reviewer: str,
    camera_id: str | None = None,
    folder: str | None = None,
    root: str | None = None,
    registry_path: str | None = None,
) -> int:
    """Start the scene labeler (desktop only; needs a display and tkinter)."""

    if not reviewer.strip():
        raise ValueError("--reviewer is required: confirmed frames record who reviewed them")
    paths = ProjectPaths.resolve(root)
    start = folder
    if start is None:
        registry = ConfigurationRegistry.load(Path(registry_path) if registry_path else paths.registry)
        camera = registry.cameras[camera_id] if camera_id else next(iter(registry.cameras.values()))
        start = str(paths.raw / camera.resort_id / camera.camera_id)
    window = tk.Tk()
    app = SceneLabelerGUI(window, paths, reviewer.strip())
    if Path(start).is_dir():
        app.open_folder(start)
    window.mainloop()
    return 0
