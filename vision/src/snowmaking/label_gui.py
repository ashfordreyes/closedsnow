"""
Image Labeling GUI for Snowmaking Computer Vision - ROI Version
(``snowmaking label``; ADR-0038, stage 3)

Changes from the legacy tool: ROIs come from the registry (read-only here;
drawn ROIs are saved as a draft in ``<data>/labels/roi_draft.json`` for a human
to copy into the registry), labels live under the data root, every label
records ``reviewed_by`` and ``reviewed_at``, and frames are found recursively
under ``raw/<resort>/<camera>/``.

Labels images with per-ROI categories:
- snowmaking:    Active snow guns visible in this ROI
- no_snowmaking: Clear conditions, no snowmaking activity in this ROI
- snow_in_frame: Snow visibly present on the ground in this ROI (no active guns)
- obscured:      ROI blocked by anything (rain, fog, cloud, natural snow) —
                 weather cross-reference determines the actual cause at inference time
- lens_covered:  Camera hardware problem (lens fouled, iced over, etc.)

Features:
- Interactive ROI definition tool
- Multiple ROI support for different snow gun locations
- Side-by-side view of full image and ROI crops
- Per-ROI labeling for granular classification
"""

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
from PIL import Image, ImageTk, ImageDraw
import os
import csv
import json
import sys
from pathlib import Path
from dataclasses import dataclass, asdict
from typing import List, Dict, Optional, Tuple


# =============================================================================
# Configuration: everything is resolved through snowmaking.paths (data root) and
# the registry (ROIs); nothing depends on the caller's working directory.
# =============================================================================

import datetime as _dt

from .paths import ProjectPaths
from .registry import ConfigurationRegistry

_PATHS: ProjectPaths | None = None
_REGISTRY_ROIS: list = []
_REVIEWER: str = ""
_START_FOLDER: str | None = None


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# =============================================================================
# Data Classes
# =============================================================================

@dataclass
class ROI:
    """Represents a Region of Interest"""
    name: str
    x1: int
    y1: int
    x2: int
    y2: int
    
    @property
    def coords(self) -> Tuple[int, int, int, int]:
        # Always return (left, top, right, bottom) regardless of draw direction
        return (min(self.x1, self.x2), min(self.y1, self.y2),
                max(self.x1, self.x2), max(self.y1, self.y2))
    
    @property
    def width(self) -> int:
        return self.x2 - self.x1
    
    @property
    def height(self) -> int:
        return self.y2 - self.y1
    
    def to_dict(self) -> dict:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: dict) -> 'ROI':
        return cls(**data)


@dataclass
class ROILabel:
    """Label for a specific ROI in an image"""
    roi_name: str
    label: str  # one of the five semantic choices documented above


@dataclass
class ImageLabels:
    """All labels for a single image"""
    filename: str
    roi_labels: Dict[str, str]  # roi_name -> label
    global_label: Optional[str] = None  # Optional overall image label
    # Seasonal context — added for MountainBackgroundModel support.
    # 'winter': bare deciduous trees (brown/gray branching texture)
    # 'summer': full green foliage
    # 'transition': partial foliage (spring/autumn)
    season: Optional[str] = None
    background_color: Optional[str] = None  # Free-text hint, e.g. "brown branches on snow"
    # Human review provenance (ADR-0038: only human-reviewed labels may train).
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[str] = None

    def to_dict(self) -> dict:
        d = {
            'filename': self.filename,
            'roi_labels': self.roi_labels,
            'global_label': self.global_label,
            'reviewed_by': self.reviewed_by,
            'reviewed_at': self.reviewed_at,
        }
        # Only include seasonal fields when set — keeps JSON compact for older labels
        if self.season is not None:
            d['season'] = self.season
        if self.background_color is not None:
            d['background_color'] = self.background_color
        return d

    @classmethod
    def from_dict(cls, data: dict) -> 'ImageLabels':
        return cls(
            filename=data['filename'],
            roi_labels=data.get('roi_labels', {}),
            global_label=data.get('global_label'),
            # Optional fields default to None if absent (backwards compatible)
            season=data.get('season'),
            background_color=data.get('background_color'),
            reviewed_by=data.get('reviewed_by'),
            reviewed_at=data.get('reviewed_at'),
        )


# =============================================================================
# ROI Selector Tool
# =============================================================================

class ROISelectorWindow:
    """Window for interactively selecting ROIs on an image"""
    
    def __init__(self, parent, image_path: str, existing_rois: List[ROI] = None):
        self.parent = parent
        self.window = tk.Toplevel(parent)
        self.window.title("ROI Selector - Draw rectangles to define snow gun regions")
        self.window.geometry("1400x900")
        
        self.image_path = image_path
        self.rois: List[ROI] = existing_rois or []
        self.current_rect = None
        self.start_x = None
        self.start_y = None
        self.scale_factor = 1.0
        
        # Load and display image
        self.original_image = Image.open(image_path)
        self.display_image = None
        self.photo = None
        
        self.create_widgets()
        self.load_image()
        self.draw_existing_rois()
        
        # Make modal
        self.window.transient(parent)
        self.window.grab_set()
    
    def create_widgets(self):
        # Instructions
        instructions = tk.Label(
            self.window,
            text="Click and drag to draw ROI rectangles. Right-click on ROI to delete. Close window when done.",
            font=("Arial", 11),
            bg="#f0f0f0",
            pady=10
        )
        instructions.pack(fill=tk.X)
        
        # Canvas frame with scrollbars
        canvas_frame = tk.Frame(self.window)
        canvas_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        # Canvas
        self.canvas = tk.Canvas(canvas_frame, bg="gray", cursor="crosshair")
        self.canvas.pack(fill=tk.BOTH, expand=True)
        
        # Bind mouse events
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<ButtonPress-3>", self.on_right_click)  # Right click to delete
        
        # Bottom frame with ROI list and buttons
        bottom_frame = tk.Frame(self.window, pady=10)
        bottom_frame.pack(fill=tk.X)
        
        # ROI list
        list_frame = tk.Frame(bottom_frame)
        list_frame.pack(side=tk.LEFT, padx=20)
        
        tk.Label(list_frame, text="Defined ROIs:", font=("Arial", 10, "bold")).pack(anchor="w")
        
        self.roi_listbox = tk.Listbox(list_frame, width=50, height=6)
        self.roi_listbox.pack()
        
        # Buttons
        button_frame = tk.Frame(bottom_frame)
        button_frame.pack(side=tk.RIGHT, padx=20)
        
        tk.Button(
            button_frame, text="Clear All ROIs",
            command=self.clear_all_rois,
            bg="#f44336", fg="white", font=("Arial", 10)
        ).pack(side=tk.LEFT, padx=5)
        
        tk.Button(
            button_frame, text="Save & Close",
            command=self.save_and_close,
            bg="#4CAF50", fg="white", font=("Arial", 10, "bold")
        ).pack(side=tk.LEFT, padx=5)
    
    def load_image(self):
        """Load and scale image to fit canvas"""
        # Get canvas size (approximate)
        self.window.update()
        canvas_width = self.canvas.winfo_width() or 1200
        canvas_height = self.canvas.winfo_height() or 700
        
        # Calculate scale factor
        img_width, img_height = self.original_image.size
        scale_x = canvas_width / img_width
        scale_y = canvas_height / img_height
        self.scale_factor = min(scale_x, scale_y, 1.0)  # Don't upscale
        
        # Resize image
        new_width = int(img_width * self.scale_factor)
        new_height = int(img_height * self.scale_factor)
        self.display_image = self.original_image.resize(
            (new_width, new_height), 
            Image.Resampling.LANCZOS
        )
        
        self.photo = ImageTk.PhotoImage(self.display_image)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self.photo, tags="image")
        
        # Update canvas scroll region
        self.canvas.config(scrollregion=(0, 0, new_width, new_height))
    
    def draw_existing_rois(self):
        """Draw existing ROIs on canvas"""
        self.update_roi_list()
        for roi in self.rois:
            self.draw_roi(roi)
    
    def draw_roi(self, roi: ROI, color="red"):
        """Draw a single ROI rectangle with label.

        Uses roi.coords (normalized) so that the text anchor is always placed
        at the top-left corner of the box even when the stored x1/y1/x2/y2
        are inverted (e.g. drawn right-to-left or bottom-to-top).
        """
        # Use normalized coords so text always anchors to the top-left corner.
        rx1, ry1, rx2, ry2 = roi.coords
        x1 = int(rx1 * self.scale_factor)
        y1 = int(ry1 * self.scale_factor)
        x2 = int(rx2 * self.scale_factor)
        y2 = int(ry2 * self.scale_factor)

        # Draw rectangle
        self.canvas.create_rectangle(
            x1, y1, x2, y2,
            outline=color, width=2,
            tags=f"roi_{roi.name}"
        )

        # Draw label at top-left corner of the normalized bounding box
        self.canvas.create_text(
            x1 + 5, y1 + 5,
            text=roi.name, anchor="nw",
            fill=color, font=("Arial", 10, "bold"),
            tags=f"roi_{roi.name}"
        )
    
    def on_press(self, event):
        """Start drawing rectangle"""
        self.start_x = event.x
        self.start_y = event.y
        self.current_rect = self.canvas.create_rectangle(
            self.start_x, self.start_y, self.start_x, self.start_y,
            outline="yellow", width=2, dash=(4, 4)
        )
    
    def on_drag(self, event):
        """Update rectangle while dragging"""
        if self.current_rect:
            self.canvas.coords(
                self.current_rect,
                self.start_x, self.start_y, event.x, event.y
            )
    
    def on_release(self, event):
        """Finish drawing rectangle and create ROI"""
        if self.current_rect:
            self.canvas.delete(self.current_rect)
            self.current_rect = None
            
            # Get coordinates (in original image space)
            x1 = int(min(self.start_x, event.x) / self.scale_factor)
            y1 = int(min(self.start_y, event.y) / self.scale_factor)
            x2 = int(max(self.start_x, event.x) / self.scale_factor)
            y2 = int(max(self.start_y, event.y) / self.scale_factor)
            
            # Minimum size check
            if (x2 - x1) < 20 or (y2 - y1) < 20:
                return  # Too small, ignore
            
            # Ask for ROI name
            roi_name = simpledialog.askstring(
                "ROI Name",
                "Enter a name for this ROI (e.g., 'snow_gun_1'):",
                parent=self.window
            )
            
            if roi_name:
                # Check for duplicate names
                existing_names = [r.name for r in self.rois]
                if roi_name in existing_names:
                    messagebox.showwarning("Duplicate Name", f"ROI '{roi_name}' already exists!")
                    return
                
                roi = ROI(name=roi_name, x1=x1, y1=y1, x2=x2, y2=y2)
                self.rois.append(roi)
                self.draw_roi(roi)
                self.update_roi_list()
    
    def on_right_click(self, event):
        """Delete ROI under cursor.

        Uses roi.coords (normalized) for the hit-test so that right-click
        deletion works correctly even when the stored x1/y1/x2/y2 are inverted.
        """
        # Find if click is inside any ROI
        click_x = int(event.x / self.scale_factor)
        click_y = int(event.y / self.scale_factor)

        for roi in self.rois[:]:  # Copy list to allow modification
            rx1, ry1, rx2, ry2 = roi.coords
            if rx1 <= click_x <= rx2 and ry1 <= click_y <= ry2:
                if messagebox.askyesno("Delete ROI", f"Delete ROI '{roi.name}'?"):
                    self.rois.remove(roi)
                    self.canvas.delete(f"roi_{roi.name}")
                    self.update_roi_list()
                break
    
    def update_roi_list(self):
        """Update the ROI listbox"""
        self.roi_listbox.delete(0, tk.END)
        for roi in self.rois:
            self.roi_listbox.insert(
                tk.END,
                f"{roi.name}: ({roi.x1}, {roi.y1}) to ({roi.x2}, {roi.y2})"
            )
    
    def clear_all_rois(self):
        """Clear all defined ROIs"""
        if messagebox.askyesno("Clear All", "Delete all ROIs?"):
            for roi in self.rois:
                self.canvas.delete(f"roi_{roi.name}")
            self.rois.clear()
            self.update_roi_list()
    
    def save_and_close(self):
        """Save ROIs and close window"""
        self.window.destroy()
    
    def get_rois(self) -> List[ROI]:
        """Return defined ROIs"""
        return self.rois


# =============================================================================
# Main Labeling GUI
# =============================================================================

class ImageLabelerGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Snowmaking Image Labeler - Multi-ROI Classification")
        self.root.geometry("1600x1000")

        # Data storage
        self.image_folder = None
        self.image_files = []
        self.current_index = 0
        self.labels: Dict[str, ImageLabels] = {}  # filename -> ImageLabels
        self.rois: List[ROI] = []

        # File paths — all under the data root (SNOWMAKING_DATA_DIR).
        assert _PATHS is not None, "start the labeler with snowmaking.label_gui.run()"
        _PATHS.labels_dir.mkdir(parents=True, exist_ok=True)
        self.labels_file = str(_PATHS.labels_json)
        self.csv_file = str(_PATHS.labels_csv)
        self.roi_config_file = str(_PATHS.labels_dir / "roi_draft.json")
        self.image_paths: Dict[str, str] = {}  # filename -> absolute path

        # Original webcam image dimensions — written to roi_config.json so the
        # training script can scale ROI masks to the feature map correctly.
        self.orig_img_width: Optional[int] = None
        self.orig_img_height: Optional[int] = None

        # Current ROI being labeled
        self.current_roi_index = 0

        # Key debouncing to prevent rapid-fire labeling from key repeat
        self.last_label_time = 0
        self.label_cooldown = 0.2  # 200ms cooldown between labels

        # Pending display render (debounced — cancelled/rescheduled on rapid navigation)
        self._display_pending = None

        # Season context for the current image
        # Set once per image (or batch); persists across ROI labeling within the image
        self.current_season: Optional[str] = None
        # Sticky season: chosen once by the annotator, then stamped onto every
        # image reached afterwards that has no season yet, until changed/cleared.
        self.sticky_season: Optional[str] = None
        self.sticky_background_color: Optional[str] = None
        self.current_background_color: Optional[str] = None

        # Load existing data
        self.load_rois()
        self.load_labels()

        # Create GUI
        self.create_widgets()

        # Handle window close event
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        
    def create_widgets(self):
        # Top frame - folder selection and ROI setup
        top_frame = tk.Frame(self.root, pady=10)
        top_frame.pack(fill=tk.X)
        
        tk.Button(
            top_frame, text="Select Image Folder",
            command=self.select_folder, font=("Arial", 11),
            bg="#4CAF50", fg="white", padx=15
        ).pack(side=tk.LEFT, padx=10)
        
        tk.Button(
            top_frame, text="Define ROIs",
            command=self.open_roi_selector, font=("Arial", 11),
            bg="#2196F3", fg="white", padx=15
        ).pack(side=tk.LEFT, padx=5)
        
        self.folder_label = tk.Label(
            top_frame, text="No folder selected",
            font=("Arial", 10)
        )
        self.folder_label.pack(side=tk.LEFT, padx=10)
        
        self.roi_count_label = tk.Label(
            top_frame, text=f"ROIs defined: {len(self.rois)}",
            font=("Arial", 10), fg="#2196F3"
        )
        self.roi_count_label.pack(side=tk.RIGHT, padx=10)

        # Progress frame
        progress_frame = tk.Frame(self.root, pady=5)
        progress_frame.pack(fill=tk.X)
        
        self.progress_label = tk.Label(
            progress_frame,
            text="Image 0 of 0 | Labeled: 0",
            font=("Arial", 12, "bold")
        )
        self.progress_label.pack()
        
        # Main content frame - side by side view
        content_frame = tk.Frame(self.root)
        content_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        # Left side - Full image with ROI overlays
        left_frame = tk.LabelFrame(content_frame, text="Full Image (with ROIs)", font=("Arial", 10, "bold"))
        left_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 5))
        
        self.full_image_canvas = tk.Canvas(left_frame, bg="gray", width=700, height=500)
        self.full_image_canvas.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # Right side - ROI crops
        right_frame = tk.LabelFrame(content_frame, text="ROI Crops", font=("Arial", 10, "bold"))
        right_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(5, 0))
        
        # Scrollable frame for ROI crops
        self.roi_canvas = tk.Canvas(right_frame, bg="#f0f0f0")
        roi_scrollbar = tk.Scrollbar(right_frame, orient="vertical", command=self.roi_canvas.yview)
        self.roi_scroll_frame = tk.Frame(self.roi_canvas, bg="#f0f0f0")
        
        self.roi_scroll_frame.bind(
            "<Configure>",
            lambda e: self.roi_canvas.configure(scrollregion=self.roi_canvas.bbox("all"))
        )
        
        self.roi_canvas.create_window((0, 0), window=self.roi_scroll_frame, anchor="nw")
        self.roi_canvas.configure(yscrollcommand=roi_scrollbar.set)
        
        self.roi_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        roi_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        # Filename display
        self.filename_label = tk.Label(
            self.root, text="",
            font=("Arial", 10, "italic")
        )
        self.filename_label.pack(pady=5)
        
        # Current ROI being labeled indicator
        self.current_roi_label = tk.Label(
            self.root, text="",
            font=("Arial", 11, "bold"), fg="#2196F3"
        )
        self.current_roi_label.pack(pady=5)
        
        # Labeling buttons frame
        button_frame = tk.Frame(self.root, pady=10)
        button_frame.pack()
        
        # Row 1: Main labels
        row1 = tk.Frame(button_frame)
        row1.pack(pady=5)

        tk.Button(
            row1, text="❄️ SNOWMAKING [1]",
            command=lambda: self.label_current_roi("snowmaking"),
            font=("Arial", 11, "bold"), bg="#2196F3", fg="white",
            width=18, height=2
        ).pack(side=tk.LEFT, padx=3)

        tk.Button(
            row1, text="🚫 NO SNOWMAKING [2]",
            command=lambda: self.label_current_roi("no_snowmaking"),
            font=("Arial", 11, "bold"), bg="#4CAF50", fg="white",
            width=18, height=2
        ).pack(side=tk.LEFT, padx=3)

        tk.Button(
            row1, text="❓ OBSCURED [3]",
            command=lambda: self.label_current_roi("obscured"),
            font=("Arial", 11, "bold"), bg="#FF9800", fg="white",
            width=18, height=2
        ).pack(side=tk.LEFT, padx=3)

        # Row 2: Secondary labels
        row2 = tk.Frame(button_frame)
        row2.pack(pady=5)

        tk.Button(
            row2, text="📷 LENS COVERED [4]",
            command=lambda: self.label_current_roi("lens_covered"),
            font=("Arial", 11, "bold"), bg="#f44336", fg="white",
            width=18, height=2
        ).pack(side=tk.LEFT, padx=3)

        tk.Button(
            row2, text="🌨️ SNOW IN FRAME [5]",
            command=lambda: self.label_current_roi("snow_in_frame"),
            font=("Arial", 11, "bold"), bg="#78909C", fg="white",
            width=18, height=2
        ).pack(side=tk.LEFT, padx=3)

        tk.Button(
            row2, text="⏭️ SKIP IMAGE [S]",
            command=self.skip_image,
            font=("Arial", 11, "bold"), bg="#757575", fg="white",
            width=18, height=2
        ).pack(side=tk.LEFT, padx=3)

        # Navigation frame
        nav_frame = tk.Frame(self.root, pady=10)
        nav_frame.pack()
        
        tk.Button(
            nav_frame, text="⬅️ Previous Image",
            command=self.previous_image,
            font=("Arial", 11), width=15
        ).pack(side=tk.LEFT, padx=5)
        
        tk.Button(
            nav_frame, text="⬅️ Previous ROI",
            command=self.previous_roi,
            font=("Arial", 11), width=15
        ).pack(side=tk.LEFT, padx=5)
        
        tk.Button(
            nav_frame, text="Next ROI ➡️",
            command=self.next_roi,
            font=("Arial", 11), width=15
        ).pack(side=tk.LEFT, padx=5)
        
        tk.Button(
            nav_frame, text="Next Image ➡️",
            command=self.next_image,
            font=("Arial", 11), width=15
        ).pack(side=tk.LEFT, padx=5)
        
        # Bottom frame - export and stats
        bottom_frame = tk.Frame(self.root, pady=10)
        bottom_frame.pack()
        
        tk.Button(
            bottom_frame, text="💾 Save & Export Labels",
            command=self.export_labels,
            font=("Arial", 11), bg="#4CAF50", fg="white", width=20
        ).pack(side=tk.LEFT, padx=5)
        
        tk.Button(
            bottom_frame, text="📊 Show Statistics",
            command=self.show_stats,
            font=("Arial", 11), bg="#9C27B0", fg="white", width=20
        ).pack(side=tk.LEFT, padx=5)

        # Season context frame — annotators set this once per image (or batch)
        season_frame = tk.LabelFrame(
            self.root,
            text="Season Context  (pick once — carries to following images until changed)",
            font=("Arial", 10, "bold"), pady=4
        )
        season_frame.pack(fill=tk.X, padx=10, pady=(5, 0))

        season_inner = tk.Frame(season_frame)
        season_inner.pack()

        tk.Label(season_inner, text="Season:", font=("Arial", 10)).pack(side=tk.LEFT, padx=5)

        self.season_var = tk.StringVar(value="")
        for val, text, color in [
            ('winter',     'Winter (bare brown trees)',  '#5C8DB8'),
            ('summer',     'Summer (green leaves)',      '#4CAF50'),
            ('transition', 'Transition (partial)',       '#FF9800'),
        ]:
            tk.Radiobutton(
                season_inner, text=text, variable=self.season_var, value=val,
                command=self._on_season_changed, font=("Arial", 10),
                fg=color, selectcolor="#f0f0f0"
            ).pack(side=tk.LEFT, padx=8)

        tk.Button(
            season_inner, text="Clear", command=self._clear_season,
            font=("Arial", 9), width=6
        ).pack(side=tk.LEFT, padx=5)

        self.carry_season_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            season_inner, text="Carry to next images",
            variable=self.carry_season_var, font=("Arial", 10)
        ).pack(side=tk.LEFT, padx=5)

        tk.Label(season_inner, text="  BG hint:", font=("Arial", 10)).pack(side=tk.LEFT, padx=3)
        self.bg_color_var = tk.StringVar(value="")
        tk.Entry(
            season_inner, textvariable=self.bg_color_var,
            font=("Arial", 10), width=22
        ).pack(side=tk.LEFT, padx=2)
        tk.Button(
            season_inner, text="Set", command=self._on_bg_color_set,
            font=("Arial", 9), width=4
        ).pack(side=tk.LEFT, padx=2)

        self.season_status_label = tk.Label(
            self.root, text="Season: not set",
            font=("Arial", 9, "italic"), fg="gray"
        )
        self.season_status_label.pack()

        # Keyboard shortcuts
        self.root.bind('<Left>', lambda e: self.previous_image())
        self.root.bind('<Right>', lambda e: self.next_image())
        self.root.bind('<Up>', lambda e: self.previous_roi())
        self.root.bind('<Down>', lambda e: self.next_roi())
        self.root.bind('1', lambda e: self.label_current_roi("snowmaking"))
        self.root.bind('2', lambda e: self.label_current_roi("no_snowmaking"))
        self.root.bind('3', lambda e: self.label_current_roi("obscured"))
        self.root.bind('4', lambda e: self.label_current_roi("lens_covered"))
        self.root.bind('5', lambda e: self.label_current_roi("snow_in_frame"))
        self.root.bind('s', lambda e: self.skip_image())
        self.root.bind('S', lambda e: self.skip_image())
    
    # =========================================================================
    # ROI Management
    # =========================================================================
    
    def load_rois(self):
        """ROIs come from the registry; a saved draft only applies when none are registered."""
        self.rois = [
            ROI(name=r.name, x1=r.coords[0], y1=r.coords[1], x2=r.coords[2], y2=r.coords[3])
            for r in _REGISTRY_ROIS
        ]
        if not self.rois and os.path.exists(self.roi_config_file):
            try:
                with open(self.roi_config_file, 'r') as f:
                    data = json.load(f)
                self.rois = [ROI.from_dict(r) for r in data.get('rois', [])]
            except Exception as e:
                print(f"Error loading ROI draft: {e}")
        print(f"Loaded {len(self.rois)} ROIs")

    def save_rois(self):
        """Save ROI configuration to file, including original image dimensions."""
        # Try to detect image dimensions from the first available image if not
        # already known — the training script needs these to scale ROI masks.
        if (self.orig_img_width is None or self.orig_img_height is None) and self.image_files:
            try:
                first_path = self.image_paths[self.image_files[0]]
                with Image.open(first_path) as probe:
                    self.orig_img_width, self.orig_img_height = probe.size
            except Exception:
                pass

        data = {
            'rois': [roi.to_dict() for roi in self.rois],
            'note': 'Draft only. Copy reviewed ROIs into config/registry.v1.json; the registry is the source of truth.',
        }
        if self.orig_img_width and self.orig_img_height:
            data['image_width'] = self.orig_img_width
            data['image_height'] = self.orig_img_height
        with open(self.roi_config_file, 'w') as f:
            json.dump(data, f, indent=2)
        print(f"Saved {len(self.rois)} ROIs to {self.roi_config_file}")
    
    def open_roi_selector(self):
        """Open ROI selector window"""
        if not self.image_files:
            messagebox.showwarning("No Images", "Please select an image folder first!")
            return
        
        # Use first image for ROI selection
        image_path = self.image_paths[self.image_files[0]]
        
        selector = ROISelectorWindow(self.root, image_path, self.rois.copy())
        # Capture original image size before the window closes
        self.orig_img_width, self.orig_img_height = selector.original_image.size
        self.root.wait_window(selector.window)

        # Get updated ROIs
        self.rois = selector.get_rois()
        self.save_rois()
        self.update_roi_count_label()
        
        # Refresh display
        if self.image_files:
            self.current_roi_index = 0
            self.display_image()
    
    def update_roi_count_label(self):
        """Update the ROI count display"""
        self.roi_count_label.config(text=f"ROIs defined: {len(self.rois)}")
    
    # =========================================================================
    # Image Loading and Display
    # =========================================================================
    
    def _find_resume_index(self) -> int:
        """Return the index of the last image that has at least one ROI label.

        Scans image_files in order and returns the highest index with a label
        entry so the session resumes at the furthest point reached. Returns 0
        if no images have been labeled yet.
        """
        last_labeled = 0
        for i, filename in enumerate(self.image_files):
            if filename in self.labels and self.labels[filename].roi_labels:
                last_labeled = i
        return last_labeled

    def select_folder(self):
        """Select folder containing images to label"""
        folder = filedialog.askdirectory(title="Select Image Folder")
        if folder:
            self.image_folder = folder
            self.folder_label.config(text=f"Folder: {folder}")
            self.load_images()
    
    def load_images(self):
        """Load all image files from selected folder"""
        if not self.image_folder:
            return

        extensions = ('.jpg', '.jpeg', '.png', '.gif', '.bmp')

        self.image_files = []
        self.image_paths = {}
        for dirpath, _dirs, names in sorted(os.walk(self.image_folder)):
            for file in sorted(names):
                if file.lower().endswith(extensions) and file not in self.image_paths:
                    self.image_paths[file] = os.path.join(dirpath, file)
        self.image_files = sorted(self.image_paths)

        if self.image_files:
            self.current_index = self._find_resume_index()
            self.current_roi_index = 0
            self.display_image()
            resume_msg = (
                f"Loaded {len(self.image_files)} images.\n"
                f"Resuming at image {self.current_index + 1} (last labeled)."
                if self.current_index > 0
                else f"Loaded {len(self.image_files)} images."
            )
            messagebox.showinfo("Images Loaded", resume_msg)
            
            # Prompt to define ROIs if none exist
            if not self.rois:
                if messagebox.askyesno("Define ROIs", "No ROIs defined. Would you like to define them now?"):
                    self.open_roi_selector()
        else:
            messagebox.showwarning("No Images", "No image files found in selected folder")
    
    def display_image(self):
        """Schedule a debounced display update.

        Cancels any render already pending and schedules a new one 150 ms out,
        so rapid key-repeat or quick arrow navigation only triggers one actual
        render (the last one) instead of queuing up dozens of heavy redraws.
        """
        if self._display_pending is not None:
            self.root.after_cancel(self._display_pending)
        self._display_pending = self.root.after(150, self._display_image_now)

    def _display_image_now(self):
        """Render the current image with ROI overlays and crops."""
        self._display_pending = None
        if not self.image_files:
            return

        filename = self.image_files[self.current_index]
        filepath = self.image_paths[filename]

        try:
            original = Image.open(filepath)
            self.display_full_image(original, filename)
            self.display_roi_crops(original, filename)
            self.filename_label.config(text=f"File: {filename}")
            self.update_current_roi_label()
            self.update_progress()
            self._load_season_for_current_image()
        except Exception as e:
            messagebox.showerror("Error", f"Could not load image: {e}")
    
    def display_full_image(self, image: Image.Image, filename: str):
        """Display full image with ROI rectangles overlaid"""
        # Get canvas size
        self.full_image_canvas.update()
        canvas_width = self.full_image_canvas.winfo_width()
        canvas_height = self.full_image_canvas.winfo_height()
        
        # Calculate scale
        img_width, img_height = image.size
        scale = min(canvas_width / img_width, canvas_height / img_height, 1.0)
        
        new_width = int(img_width * scale)
        new_height = int(img_height * scale)
        
        # Resize and draw ROIs
        display = image.copy()
        display = display.resize((new_width, new_height), Image.Resampling.LANCZOS)
        
        draw = ImageDraw.Draw(display)
        
        # Get labels for this image
        image_labels = self.labels.get(filename)
        
        for i, roi in enumerate(self.rois):
            # Use roi.coords so coordinates are always normalized (top-left, bottom-right)
            rx1, ry1, rx2, ry2 = roi.coords
            x1 = int(rx1 * scale)
            y1 = int(ry1 * scale)
            x2 = int(rx2 * scale)
            y2 = int(ry2 * scale)
            
            # Color based on label status and current selection
            if i == self.current_roi_index:
                color = "yellow"
                width = 3
            elif image_labels and roi.name in image_labels.roi_labels:
                label = image_labels.roi_labels[roi.name]
                color = self.get_label_color(label)
                width = 2
            else:
                color = "red"
                width = 2
            
            draw.rectangle([x1, y1, x2, y2], outline=color, width=width)
            draw.text((x1 + 3, y1 + 3), roi.name, fill=color)
        
        # Convert to PhotoImage and display
        self.full_photo = ImageTk.PhotoImage(display)
        self.full_image_canvas.delete("all")
        self.full_image_canvas.create_image(
            canvas_width // 2, canvas_height // 2,
            image=self.full_photo, anchor="center"
        )
    
    def display_roi_crops(self, image: Image.Image, filename: str):
        """Display individual ROI crops with their labels"""
        # Clear existing crops
        for widget in self.roi_scroll_frame.winfo_children():
            widget.destroy()
        
        if not self.rois:
            tk.Label(
                self.roi_scroll_frame,
                text="No ROIs defined.\nClick 'Define ROIs' to set up regions.",
                font=("Arial", 11),
                bg="#f0f0f0"
            ).pack(pady=20)
            return
        
        # Get labels for this image
        image_labels = self.labels.get(filename)
        
        # Create crop display for each ROI
        self.roi_photos = []  # Keep references
        
        for i, roi in enumerate(self.rois):
            frame = tk.Frame(
                self.roi_scroll_frame,
                bg="white" if i != self.current_roi_index else "#fff9c4",
                relief="solid",
                borderwidth=2 if i == self.current_roi_index else 1
            )
            frame.pack(fill=tk.X, padx=5, pady=5)
            
            # ROI name and status
            header_frame = tk.Frame(frame, bg=frame.cget("bg"))
            header_frame.pack(fill=tk.X)
            
            tk.Label(
                header_frame,
                text=roi.name,
                font=("Arial", 10, "bold"),
                bg=frame.cget("bg")
            ).pack(side=tk.LEFT, padx=5)
            
            # Label status
            if image_labels and roi.name in image_labels.roi_labels:
                label = image_labels.roi_labels[roi.name]
                status_color = self.get_label_color(label)
                status_text = label.upper()
            else:
                status_color = "gray"
                status_text = "UNLABELED"
            
            tk.Label(
                header_frame,
                text=status_text,
                font=("Arial", 9, "bold"),
                fg=status_color,
                bg=frame.cget("bg")
            ).pack(side=tk.RIGHT, padx=5)
            
            # Crop image
            try:
                crop = image.crop(roi.coords)
                # Resize crop to fit
                crop.thumbnail((300, 200), Image.Resampling.LANCZOS)
                photo = ImageTk.PhotoImage(crop)
                self.roi_photos.append(photo)
                
                crop_label = tk.Label(frame, image=photo, bg=frame.cget("bg"))
                crop_label.pack(padx=5, pady=5)
                
                # Make crop clickable to select this ROI
                crop_label.bind("<Button-1>", lambda e, idx=i: self.select_roi(idx))
                
            except Exception as e:
                tk.Label(
                    frame,
                    text=f"Error loading crop: {e}",
                    fg="red",
                    bg=frame.cget("bg")
                ).pack(padx=5, pady=5)
    
    def get_label_color(self, label: str) -> str:
        """Get display color for a label"""
        colors = {
            "snowmaking": "#2196F3",
            "no_snowmaking": "#4CAF50",
            "snow_in_frame": "#78909C",
            "obscured": "#FF9800",
            "lens_covered": "#f44336",
        }
        return colors.get(label, "gray")
    
    def update_current_roi_label(self):
        """Update the current ROI indicator"""
        if self.rois and 0 <= self.current_roi_index < len(self.rois):
            roi = self.rois[self.current_roi_index]
            self.current_roi_label.config(
                text=f"Labeling: {roi.name} (ROI {self.current_roi_index + 1} of {len(self.rois)})"
            )
        else:
            self.current_roi_label.config(text="No ROIs defined")
    
    def update_progress(self):
        """Update progress display"""
        # Count fully labeled images (all ROIs labeled)
        fully_labeled = 0
        for filename, image_labels in self.labels.items():
            if len(image_labels.roi_labels) == len(self.rois):
                fully_labeled += 1

        total_rois_labeled = sum(len(il.roi_labels) for il in self.labels.values())

        self.progress_label.config(
            text=f"Image {self.current_index + 1} of {len(self.image_files)} | "
                 f"Fully Labeled: {fully_labeled} | Total ROI Labels: {total_rois_labeled}"
        )

    # =========================================================================
    # Season Context Management
    # =========================================================================

    def _on_season_changed(self):
        """Called when a season radio button is selected."""
        self.current_season = self.season_var.get() or None
        self.sticky_season = self.current_season
        self._apply_season_to_current_image()
        self._update_season_status()

    def _clear_season(self):
        """Clear season selection for the current image."""
        self.season_var.set("")
        self.current_season = None
        self.sticky_season = None
        self.sticky_background_color = None
        self._apply_season_to_current_image()
        self._update_season_status()

    def _on_bg_color_set(self):
        """Called when the user clicks Set for the background colour hint."""
        self.current_background_color = self.bg_color_var.get().strip() or None
        self.sticky_background_color = self.current_background_color
        self._apply_season_to_current_image()
        self._update_season_status()

    def _apply_season_to_current_image(self):
        """Write the current season / bg_color into ImageLabels for the current image."""
        if not self.image_files:
            return
        filename = self.image_files[self.current_index]
        if filename not in self.labels:
            self.labels[filename] = ImageLabels(filename=filename, roi_labels={})
        self.labels[filename].season = self.current_season
        self.labels[filename].background_color = (
            self.current_background_color if self.current_background_color else None
        )
        self.save_labels()

    def _update_season_status(self):
        """Update the season indicator label text."""
        if self.current_season:
            bg_hint = (f"  |  BG: {self.current_background_color}"
                       if self.current_background_color else "")
            self.season_status_label.config(
                text=f"Season: {self.current_season}{bg_hint}", fg="#333333"
            )
        else:
            self.season_status_label.config(text="Season: not set", fg="gray")

    def _load_season_for_current_image(self):
        """Restore the season radio button and BG colour hint when navigating."""
        if not self.image_files:
            return
        filename = self.image_files[self.current_index]
        image_labels = self.labels.get(filename)
        if image_labels and image_labels.season:
            self.current_season = image_labels.season
            self.season_var.set(image_labels.season)
            bg_color = image_labels.background_color or ""
            self.current_background_color = bg_color or None
            self.bg_color_var.set(bg_color)
        elif self.carry_season_var.get() and self.sticky_season:
            # No season recorded yet: inherit the sticky one and persist it.
            self.current_season = self.sticky_season
            self.current_background_color = self.sticky_background_color
            self.season_var.set(self.sticky_season)
            self.bg_color_var.set(self.sticky_background_color or "")
            self._apply_season_to_current_image()
        else:
            self.current_season = None
            self.current_background_color = None
            self.season_var.set("")
            self.bg_color_var.set("")
        self._update_season_status()

    # =========================================================================
    # Labeling Functions
    # =========================================================================
    
    def label_current_roi(self, label: str):
        """Label the current ROI"""
        if not self.image_files or not self.rois:
            return

        # Debouncing: Check if enough time has passed since last label
        import time
        current_time = time.time()
        if current_time - self.last_label_time < self.label_cooldown:
            return  # Ignore this label attempt (key repeat)

        self.last_label_time = current_time

        filename = self.image_files[self.current_index]
        roi = self.rois[self.current_roi_index]

        # Get or create ImageLabels for this file
        if filename not in self.labels:
            self.labels[filename] = ImageLabels(
                filename=filename,
                roi_labels={},
                season=self.current_season,
                background_color=self.current_background_color
            )

        # Set label for this ROI, stamped with the human reviewer
        self.labels[filename].roi_labels[roi.name] = label
        self.labels[filename].reviewed_by = _REVIEWER
        self.labels[filename].reviewed_at = _utc_now()

        # Auto-save
        self.save_labels()

        # Move to next ROI or next image
        if self.current_roi_index < len(self.rois) - 1:
            self.next_roi()
        else:
            # All ROIs labeled for this image, move to next image
            self.current_roi_index = 0
            self.next_image()
    
    def select_roi(self, index: int):
        """Select a specific ROI"""
        if 0 <= index < len(self.rois):
            self.current_roi_index = index
            self.display_image()
    
    def next_roi(self):
        """Move to next ROI"""
        if self.rois and self.current_roi_index < len(self.rois) - 1:
            self.current_roi_index += 1
            self.display_image()
    
    def previous_roi(self):
        """Move to previous ROI"""
        if self.rois and self.current_roi_index > 0:
            self.current_roi_index -= 1
            self.display_image()
    
    def skip_image(self):
        """Skip current image"""
        self.current_roi_index = 0
        self.next_image()
    
    def next_image(self):
        """Move to next image"""
        if self.image_files and self.current_index < len(self.image_files) - 1:
            self.current_index += 1
            self.current_roi_index = 0
            self.display_image()
        else:
            messagebox.showinfo("End", "This is the last image")
    
    def previous_image(self):
        """Move to previous image"""
        if self.image_files and self.current_index > 0:
            self.current_index -= 1
            self.current_roi_index = 0
            self.display_image()
        else:
            messagebox.showinfo("Start", "This is the first image")
    
    # =========================================================================
    # Save/Load Functions
    # =========================================================================
    
    def save_labels(self):
        """Save labels to JSON and CSV in the project root directory."""
        data = {
            filename: il.to_dict()
            for filename, il in self.labels.items()
        }
        with open(self.labels_file, 'w') as f:
            json.dump(data, f, indent=2)

        roi_lookup = {roi.name: roi for roi in self.rois}
        with open(self.csv_file, 'w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow([
                'filename', 'roi_name', 'label', 'x1', 'y1', 'x2', 'y2',
                'season', 'background_color'
            ])
            for filename, image_labels in sorted(self.labels.items()):
                for roi_name, label in image_labels.roi_labels.items():
                    roi = roi_lookup.get(roi_name)
                    if roi:
                        writer.writerow([
                            filename, roi_name, label,
                            roi.x1, roi.y1, roi.x2, roi.y2,
                            image_labels.season or '',
                            image_labels.background_color or ''
                        ])
    
    def load_labels(self):
        """Load existing labels from file"""
        if os.path.exists(self.labels_file):
            try:
                with open(self.labels_file, 'r') as f:
                    data = json.load(f)
                    self.labels = {
                        filename: ImageLabels.from_dict(il_data)
                        for filename, il_data in data.items()
                    }
                print(f"Loaded labels for {len(self.labels)} images")
            except Exception as e:
                print(f"Error loading labels: {e}")
                self.labels = {}
    
    def export_labels(self):
        """Force-save labels and ROI config, then confirm paths to the user."""
        if not self.labels:
            messagebox.showwarning("No Labels", "No labels to export")
            return

        self.save_labels()
        self.save_rois()

        messagebox.showinfo(
            "Saved",
            f"Labels written to:\n"
            f"  {self.labels_file}\n"
            f"  {self.csv_file}\n"
            f"  {self.roi_config_file}"
        )
    
    def show_stats(self):
        """Show labeling statistics"""
        if not self.labels:
            messagebox.showinfo("Statistics", "No labels yet")
            return
        
        # Count labels per category
        label_counts = {}
        total_roi_labels = 0
        
        for image_labels in self.labels.values():
            for roi_name, label in image_labels.roi_labels.items():
                label_counts[label] = label_counts.get(label, 0) + 1
                total_roi_labels += 1
        
        # Count fully labeled images
        fully_labeled = sum(
            1 for il in self.labels.values()
            if len(il.roi_labels) == len(self.rois)
        )

        # Count by season
        season_counts: Dict[str, int] = {}
        for image_labels in self.labels.values():
            s = image_labels.season or 'unset'
            season_counts[s] = season_counts.get(s, 0) + 1

        total_images = len(self.image_files) if self.image_files else 0
        total_possible_labels = total_images * len(self.rois)

        stats_text = f"""
Labeling Statistics:

Total Images: {total_images}
ROIs per Image: {len(self.rois)}
Total Possible Labels: {total_possible_labels}

Fully Labeled Images: {fully_labeled}
Total ROI Labels: {total_roi_labels}

Label Breakdown:
  Snowmaking:    {label_counts.get('snowmaking', 0)}
  No Snowmaking: {label_counts.get('no_snowmaking', 0)}
  Snow in Frame: {label_counts.get('snow_in_frame', 0)}
  Obscured:      {label_counts.get('obscured', 0)}
  Lens Covered:  {label_counts.get('lens_covered', 0)}

Season Breakdown (images with any labels):
  Winter (bare brown trees):  {season_counts.get('winter', 0)}
  Summer (green leaves):      {season_counts.get('summer', 0)}
  Transition (partial):       {season_counts.get('transition', 0)}
  Season not set:             {season_counts.get('unset', 0)}

Progress: {(total_roi_labels/total_possible_labels*100) if total_possible_labels > 0 else 0:.1f}%
        """

        messagebox.showinfo("Statistics", stats_text)

    def on_closing(self):
        """Handle window close event"""
        if messagebox.askokcancel("Quit", "Save labels and quit?"):
            print("Saving labels...")
            self.save_labels()
            self.save_rois()
            print("Labels saved. Closing application...")

            self.root.destroy()
            sys.exit(0)


def run(
    *,
    reviewer: str,
    camera_id: str | None = None,
    folder: str | None = None,
    root: str | None = None,
    registry_path: str | None = None,
) -> int:
    """Start the labeling GUI (desktop only; needs a display and tkinter)."""
    global _PATHS, _REGISTRY_ROIS, _REVIEWER, _START_FOLDER
    if not reviewer.strip():
        raise ValueError("--reviewer is required: labels record who reviewed them")
    _PATHS = ProjectPaths.resolve(root)
    _REVIEWER = reviewer.strip()
    registry = ConfigurationRegistry.load(Path(registry_path) if registry_path else _PATHS.registry)
    cameras = registry.cameras
    camera = cameras[camera_id] if camera_id else next(iter(cameras.values()))
    _REGISTRY_ROIS = list(camera.views[camera.active_view_id].rois)
    _START_FOLDER = folder or str(_PATHS.raw / camera.resort_id / camera.camera_id)

    root_window = tk.Tk()
    app = ImageLabelerGUI(root_window)
    if Path(_START_FOLDER).is_dir():
        app.image_folder = _START_FOLDER
        app.folder_label.config(text=f"Folder: {_START_FOLDER}")
        app.load_images()
    try:
        root_window.mainloop()
    except KeyboardInterrupt:
        app.save_labels()
    return 0
