# Plik: gui_cutting.py
# Wersja programu: core/ednor_app.py
# Data: 2026-05-03 15:55 UTC
# Zakres: hotfix pack/grid w głównym CuttingFrame
# Zmiany:
# - header, tabs i footer używają grid() (zero pack na tym poziomie)
from __future__ import annotations

import csv
from math import isfinite, radians, tan
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinter.font import Font
from typing import Any, Dict, List, Optional

from core.cutting_models import CutItem
from core.cutting_preview_geometry import strip_outlines
from core.ednor_app import APP_VERSION, icon_path
from core.cutting_machine_profiles import (
    MACHINE_PROFILES, MACHINE_SETTING, get_machine_profile, machine_angle_issues,
)
from core.cutting_nc_preview import render_nc_preview
from core.cutting_optimizer import optimize_cutting
from core.cutting_reports import generate_cutting_report_html
from core.cutting_storage import (
    accept_cutting_calculation,
    add_remnant,
    add_stock_bar,
    correct_full_stock_bar,
    stock_split_qty,
    get_cutting_debug_paths,
    list_cutting_calculations,
    load_cutting_calculation,
    load_cutting_settings,
    load_materials,
    material_label,
    load_cutting_stock_raw,
    load_stock_bars,
    save_cutting_calculation,
    save_cut_result,
    save_cut_job,
    log_stock_move,
    update_cutting_setting,
    upsert_material,
    deactivate_material,
    build_material_display_name,
    material_size_from_dims,
    save_transport,
    next_transport_id,
    load_transports_raw,
)
from core.cutting_units import (
    LENGTH_DATUM_LABELS,
    SEAM_EDGE_LABELS,
    normalize_seam_edge,
    seam_edge_label,
    length_datum_label,
    normalize_length_datum,
    clamp_saw_angle,
    format_mm,
    parse_length_to_mm,
    validate_saw_angle,
)

APP_NAME = "Ednor"
APP_SUBTITLE = "www.ednor.pl Program i firma dla Ciebie"

STRATEGY_LABELS = {
    "balanced": "Warsztatowy balans",
    "min_waste": "Minimalny odpad",
    "min_bars": "Najmniej sztang",
    "min_cuts": "Najmniej cięć",
}

STRATEGY_BY_LABEL = {label: key for key, label in STRATEGY_LABELS.items()}


def strategy_label_to_key(value: str) -> str:
    value = str(value or "").strip()
    if value in STRATEGY_BY_LABEL:
        return STRATEGY_BY_LABEL[value]
    if value in STRATEGY_LABELS:
        return value
    return "balanced"


MAT_COLUMNS = ("display",)
CUT_COLUMNS = ("material", "length", "angle_l", "angle_r", "qty", "label", "length_datum", "seam_edge")
RESULT_COLUMNS = ("bar", "source", "cuts", "waste", "usage")
CALC_COLUMNS = ("id", "created", "status", "job", "bars", "usage")
STOCK_COLUMNS = ("kind", "material", "length", "qty", "total_mb", "price", "value", "transport", "location")
TRANSPORT_COLUMNS = ("id", "created", "supplier", "lines", "mb", "net", "gross", "cost")
TRANSPORT_LINE_COLUMNS = ("material", "length", "qty", "mb", "price", "value")
NEEDS_COLUMNS = ("material", "need", "stock", "missing", "suggestion")
OPERATOR_CHECK_COLUMNS = ("done", "bar", "cut", "material", "length", "shape", "angles", "label")

DARK_BG = "#08080A"
PANEL_BG = "#121217"
PANEL_2 = "#191920"
RED = "#B11226"
RED_HOT = "#E3263A"
TEXT = "#F2F2F2"
MUTED = "#A7A7A7"
GRID = "#303038"
GREEN = "#37B36B"
YELLOW = "#E0B84D"

DEFAULT_KERF_MM = 2.5
DEFAULT_MIN_OFFCUT_MM = 300
DEFAULT_STRATEGY = "balanced"
DEFAULT_JOB_ID = "ROZKROJ"
DEFAULT_CUT_LENGTH_MM = 1500
DEFAULT_CUT_ANGLE_LEFT = 0
DEFAULT_CUT_ANGLE_RIGHT = 0
DEFAULT_CUT_QTY = 1
DEFAULT_WINDOW_GEOMETRY = "1280x820"
DEFAULT_WINDOW_MINSIZE = (780, 560)
DEFAULT_DIALOG_MINSIZE = (520, 360)
DEFAULT_TRANSPORT_DIALOG_GEOMETRY = "980x680"
DEFAULT_MATERIAL_DIALOG_GEOMETRY = "620x520"
DEFAULT_OPERATOR_DIALOG_GEOMETRY = "1180x760"


def _fmt_num(value: Any) -> str:
    try:
        f = float(value)
        return f"{f:g}"
    except Exception:
        return str(value)


def _cut_mark(angle: float, side: str) -> str:
    """Tekstowy symbol kąta.

    0     -> |
    +45   -> /
    -45   -> \\
    """
    try:
        angle = float(angle)
    except Exception:
        angle = 0.0

    if abs(angle) < 0.001:
        return "|"
    if angle > 0:
        return "/"
    return "\\"


def _cut_text(length: Any, angle_l: Any, angle_r: Any) -> str:
    return (
        f"{_cut_mark(float(angle_l or 0), 'L')}"
        f"{format_mm(float(length or 0))}"
        f"{_cut_mark(float(angle_r or 0), 'R')}"
    )


def _operator_cut_shape(angle_l: Any, angle_r: Any) -> str:
    """Zwraca prosty symbol ukosu dla operatora.

    Przykłady:
      0 / 0      -> |---|
      45 / -45   -> /---\
      -45 / 45   -> \\---/
      45 / 45    -> /---/
    """

    return f"{_cut_mark(float(angle_l or 0), 'L')}---{_cut_mark(float(angle_r or 0), 'R')}"


def _machine_angle_value(angle: Any) -> float:
    """Kąt technologiczny do porównywania i przyszłego CNC.

    Teraz operator czyta go z karty i ustawia ręcznie.
    Później ta sama wartość może iść do eksportu maszyny.
    """

    try:
        return round(float(angle or 0), 3)
    except Exception:
        return 0.0


def _angles_compatible(a: Any, b: Any, tolerance: float = 0.001) -> bool:
    """Czy dwa sąsiednie kąty mogą tworzyć jedno wspólne cięcie."""

    return abs(_machine_angle_value(a) - _machine_angle_value(b)) <= tolerance


def _flip_cut_for_operator(cut: Dict[str, Any]) -> Dict[str, Any]:
    """Odwraca detal na potrzeby mapy operatora.

    Nie zmienia danych źródłowych optymalizacji. To jest tylko wariant
    ułożenia na mapie/kolejności cięcia.
    """

    out = dict(cut)
    out["angle_left"], out["angle_right"] = cut.get("angle_right", 0), cut.get("angle_left", 0)
    out["_operator_flipped"] = not bool(cut.get("_operator_flipped", False))
    return out


def _pick_orientation_for_previous(prev_right_angle: Any, cut: Dict[str, Any]) -> Dict[str, Any]:
    """Dobiera orientację detalu, żeby wspólny kąt pasował do poprzedniego.

    Preferencja:
    1. zostaw jak jest, jeśli lewy kąt pasuje do prawego kąta poprzedniego,
    2. odwróć detal, jeśli wtedy pasuje,
    3. zostaw jak jest i mapa pokaże `!!!`.
    """

    if prev_right_angle is None:
        return dict(cut)

    normal = dict(cut)
    if normalize_seam_edge(normal.get("seam_edge")):
        return normal  # A drawing-side requirement must not trigger an unverified flip.
    if _angles_compatible(prev_right_angle, normal.get("angle_left", 0)):
        return normal

    flipped = _flip_cut_for_operator(cut)
    if _angles_compatible(prev_right_angle, flipped.get("angle_left", 0)):
        return flipped

    return normal


def _operator_piece_shape_for_map(cut: Dict[str, Any]) -> str:
    """Skrócony symbol detalu na mapie całej sztangi."""

    left = _cut_mark(_machine_angle_value(cut.get("angle_left", 0)), "L")
    right = _cut_mark(_machine_angle_value(cut.get("angle_right", 0)), "R")
    try:
        length = float(cut.get("length_mm", 0) or 0)
    except Exception:
        length = 0

    # Prosty kompromis: dłuższy detal dostaje więcej kresek, ale bez robienia tasiemca.
    dash_count = max(3, min(10, int(round(length / 500.0)) if length else 4))
    return f"{left}{'-' * dash_count}{right}"


def _operator_join_token(left_angle: Any, right_angle: Any) -> str:
    """Łącznik między sąsiednimi detalami.

    Zgodne kąty = jedno wspólne cięcie.
    Niezgodne kąty = ostrzeżenie technologiczne, nie udajemy normalnego `/\\`.
    """

    if _angles_compatible(left_angle, right_angle):
        mark = _cut_mark(_machine_angle_value(left_angle), "R")
        if mark == "\\":
            return " \\\\ "
        if mark == "/":
            return " // "
        return " || "
    return " !!! "


def _operator_bar_map_text(bar: Dict[str, Any]) -> tuple[str, List[str], List[Dict[str, Any]]]:
    """Buduje technologiczną mapę całej sztangi.

    Zwraca:
    - tekst mapy,
    - ostrzeżenia,
    - listę detali w orientacji pokazanej na mapie
    """

    cuts = [dict(c) for c in (bar.get("cuts", []) or []) if isinstance(c, dict)]
    if not cuts:
        return "| ODPAD |", [], []

    oriented: List[Dict[str, Any]] = []
    warnings: List[str] = []
    prev_right = None
    for idx, cut in enumerate(cuts, start=1):
        chosen = _pick_orientation_for_previous(prev_right, cut)
        if prev_right is not None and not _angles_compatible(prev_right, chosen.get("angle_left", 0)):
            warnings.append(
                f"Detal {idx - 1} → {idx}: niezgodne kąty "
                f"{_machine_angle_value(prev_right):g}° / {_machine_angle_value(chosen.get('angle_left', 0)):g}°"
            )
        oriented.append(chosen)
        prev_right = chosen.get("angle_right", 0)

    parts: List[str] = ["| "]
    for idx, cut in enumerate(oriented):
        if idx > 0:
            previous = oriented[idx - 1]
            parts.append(_operator_join_token(previous.get("angle_right", 0), cut.get("angle_left", 0)))
        parts.append(_operator_piece_shape_for_map(cut))

    waste = float(bar.get("waste_mm", 0) or 0)
    if waste > 0:
        parts.append(f" | ODPAD {format_mm(waste)} |")
    else:
        parts.append(" |")

    return "".join(parts), warnings, oriented


def _apply_cutting_theme(root: tk.Misc) -> None:
    """Lokalny ciemny motyw dla modułu rozkroju.

    Nie miesza w globalnym ui_theme WM. To jest bezpieczniejsze na tym etapie.
    """
    try:
        root.configure(bg=DARK_BG)
    except Exception:
        pass

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    style.configure("Cut.TFrame", background=DARK_BG)
    style.configure("Cut.Panel.TFrame", background=PANEL_BG)
    style.configure("Cut.TLabel", background=DARK_BG, foreground=TEXT, font=("Segoe UI", 10))
    style.configure("Cut.Title.TLabel", background=DARK_BG, foreground=RED_HOT, font=("Segoe UI", 18, "bold"))
    style.configure("Cut.Subtitle.TLabel", background=PANEL_BG, foreground=TEXT, font=("Segoe UI", 12, "bold"))
    style.configure("Cut.Muted.TLabel", background=DARK_BG, foreground=MUTED, font=("Segoe UI", 9))
    style.configure("Cut.TButton", background=PANEL_2, foreground=TEXT, padding=(10, 6), borderwidth=1)
    style.map(
        "Cut.TButton",
        background=[("active", RED), ("pressed", RED_HOT)],
        foreground=[("active", TEXT), ("pressed", TEXT)],
    )
    style.configure("Cut.Red.TButton", background=RED, foreground=TEXT, padding=(12, 7), borderwidth=1)
    style.map(
        "Cut.Red.TButton",
        background=[("active", RED_HOT), ("pressed", "#ff4055")],
        foreground=[("active", TEXT), ("pressed", TEXT)],
    )
    style.configure(
        "Cut.Treeview",
        background="#0D0D11",
        fieldbackground="#0D0D11",
        foreground=TEXT,
        rowheight=30,
        bordercolor=GRID,
        lightcolor=GRID,
        darkcolor=GRID,
        font=("Segoe UI", 10),
    )
    style.configure(
        "Cut.Treeview.Heading",
        background=RED,
        foreground=TEXT,
        font=("Segoe UI", 10, "bold"),
        padding=(6, 6),
    )
    style.map(
        "Cut.Treeview",
        background=[("selected", RED)],
        foreground=[("selected", TEXT)],
    )
    style.configure(
        "Cut.TEntry",
        fieldbackground="#0D0D11",
        foreground=TEXT,
        insertcolor=TEXT,
        bordercolor=GRID,
    )
    style.configure(
        "Cut.TNotebook",
        background=DARK_BG,
        borderwidth=0,
    )
    style.configure(
        "Cut.TNotebook.Tab",
        background=PANEL_2,
        foreground=TEXT,
        padding=(11, 6),
        font=("Segoe UI", 10, "bold"),
    )
    style.map(
        "Cut.TNotebook.Tab",
        background=[("selected", RED), ("active", PANEL_BG)],
        foreground=[("selected", TEXT), ("active", TEXT)],
        expand=[("selected", (0, 0, 0, 0))],
        padding=[("selected", (11, 6)), ("!selected", (11, 6))],
    )


def _set_ednor_window_identity(win):
    win.title(f"{APP_NAME} {APP_VERSION} — Rozkrój / cięcie")
    try:
        # Keep a reference for the lifetime of the window (Tk images are objects).
        win._ednor_icon = tk.PhotoImage(master=win, file=str(icon_path("png")))
        win.iconphoto(True, win._ednor_icon)
        if win.tk.call("tk", "windowingsystem") == "win32":
            win.iconbitmap(default=str(icon_path("ico")))
    except tk.TclError:
        pass  # An optional icon should never prevent the portable app from running.


def _setup_window_geometry(root: tk.Misc) -> None:
    """Ustawia sensowny rozmiar głównego okna."""
    try:
        top = root.winfo_toplevel()
        want_w, want_h = map(int, DEFAULT_WINDOW_GEOMETRY.split("x"))
        top.geometry(f"{min(want_w, top.winfo_screenwidth())}x{min(want_h, max(560, top.winfo_screenheight() - 70))}")
        top.minsize(*DEFAULT_WINDOW_MINSIZE)
        try:
            top.state("zoomed")
        except Exception:
            pass
    except Exception:
        pass


def _wrap_toolbar(frame):
    """Keep control order but wrap it when the parent grants less width."""
    children = frame.pack_slaves()
    for child in children:
        child.pack_forget()

    def flow(_event=None):
        available = frame.winfo_width()
        if available < 2:
            return
        x, y, line_height = 0, 0, 0
        for child in children:
            w = min(available, child.winfo_reqwidth())
            if x and x + w > available:
                x, y, line_height = 0, y + line_height + 4, 0
            h = child.winfo_reqheight()
            child.place(x=x, y=y, width=w, height=h)
            x += w + 5
            line_height = max(line_height, h)
        height = y + line_height
        if int(frame.cget("height")) != height:
            frame.configure(height=height)
    frame.bind("<Configure>", flow, add="+")
    frame.after_idle(flow)
    return flow


def _draw_part_angles(canvas, left=None, right=None, length="", length_datum="", seam_edge="", *, pick_seam=False):
    """Draw the cut ends and the selected dimension reference; never a CNC path."""
    canvas.delete("all")
    width, height = canvas.winfo_width(), canvas.winfo_height()
    if width < 30 or height < 30:
        return
    if left is None or right is None:
        canvas.create_text(width / 2, height / 2, text="Zaznacz detal, żeby zobaczyć jego kąty", fill=MUTED)
        return
    try:
        l, r = (float(str(a).replace(",", ".")) for a in (left, right))
        if not all(isfinite(a) and abs(a) <= 60 for a in (l, r)):
            raise ValueError
    except (TypeError, ValueError):
        canvas.create_text(width / 2, height / 2, text="Podaj kąty od −60° do +60°", fill=MUTED)
        return

    span = min(width * .32, 235)
    center = width / 2
    y0, y1 = 27, height - 33
    half_h = (y1 - y0) / 2
    raw_l, raw_r = (half_h * tan(radians(angle)) for angle in (l, r))
    factor = min(1.0, span * .6 / max(1.0, abs(raw_l), abs(raw_r)))
    dl, dr = raw_l * factor, raw_r * factor
    xl, xr = center - span, center + span
    top = (xl + dl, y0, xr + dr, y0)
    bottom = (xl - dl, y1, xr - dr, y1)
    canvas.create_polygon(top[0], y0, top[2], y0, bottom[2], y1, bottom[0], y1,
                          fill="#252A36", outline=MUTED, tags="part_diagram")
    canvas.create_line(bottom[0], y1, top[0], y0, fill=RED_HOT, width=3, tags="angle_left")
    canvas.create_line(bottom[2], y1, top[2], y0, fill=RED_HOT, width=3, tags="angle_right")
    canvas.create_line(*top, fill=MUTED, tags="seam_pick_top")
    canvas.create_line(*bottom, fill=MUTED, tags="seam_pick_bottom")
    label = lambda angle: "0°" if angle == 0 else f"{angle:+g}°"
    canvas.create_text(xl, 10, text=f"L: {label(l)}", fill=TEXT)
    canvas.create_text(xr, 10, text=f"P: {label(r)}", fill=TEXT)

    code = normalize_length_datum(length_datum)
    def mark(line, tag):
        canvas.create_line(*line, fill=YELLOW, width=3, tags=("dimension_ref", tag))

    if code == "centerline":
        mid_y = (y0 + y1) / 2
        canvas.create_line(xl, mid_y, xr, mid_y, fill=YELLOW, width=2, dash=(5, 3),
                           tags=("dimension_ref", "dimension_axis"))
        canvas.create_text(center, y1 + 11, text=f"{length} · w osi", fill=YELLOW, tags="dimension_label")
    elif code in {"long_edge", "short_edge"}:
        if l == r:
            mark(top, "dimension_top")
            mark(bottom, "dimension_bottom")
            canvas.create_text(center, (y0 + y1) / 2,
                               text=f"{length} · obie krawędzie równe", fill=YELLOW, tags="dimension_label")
        else:
            # At the top x increases with tan(angle); compare the real ordering,
            # independent of window width or displayed length.
            short_on_top = r < l
            on_top = short_on_top == (code == "short_edge")
            line, tag = (top, "dimension_top") if on_top else (bottom, "dimension_bottom")
            mark(line, tag)
            name = "krótsza" if code == "short_edge" else "dłuższa"
            y = y0 - 10 if on_top else y1 + 10
            canvas.create_text((line[0] + line[2]) / 2, y, text=f"{length} · {name}",
                               fill=YELLOW, tags="dimension_label")
    else:
        canvas.create_text(center, (y0 + y1) / 2, text=length, fill=TEXT)
    seam = normalize_seam_edge(seam_edge)
    if seam:
        edge, inset = (top, 5) if seam == "top" else (bottom, -5)
        canvas.create_line(edge[0] + 8, edge[1] + inset, edge[2] - 8, edge[3] + inset,
                           fill="#55E5FF", width=3, dash=(7, 4), tags=("seam_mark", f"seam_{seam}"))
    legend = "Niebieska kreska: szew · schemat bez skali" if seam else "Schemat detalu · bez skali"
    if pick_seam and not seam:
        legend = "Kliknij górną lub dolną krawędź, żeby oznaczyć szew"
    canvas.create_text(center, height - 8, text=legend, fill="#55E5FF" if seam else MUTED)


def _make_tab_grid(tab: tk.Misc) -> None:
    """Przygotowuje zakładkę do skalowania na pełne okno."""
    try:
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(0, weight=1)
    except Exception:
        pass


def _setup_dialog_window(win: tk.Toplevel, geometry: str, minsize: tuple[int, int] = DEFAULT_DIALOG_MINSIZE) -> None:
    """Wspólny setup dialogów: rozmiar, skalowanie, minimalny rozmiar."""
    try:
        win.geometry(geometry)
        win.minsize(*minsize)
        win.resizable(True, True)
        win.columnconfigure(0, weight=1)
        win.rowconfigure(0, weight=1)
    except Exception:
        pass


def _operator_progress_key(bar_index: int, cut_index: int) -> str:
    """Klucz postępu operatora zapisany w JSON kalkulacji."""

    return f"bar_{int(bar_index)}_cut_{int(cut_index)}"


class CuttingFrame(ttk.Frame):
    """Panel rozkroju profili/sztang/prętów.

    Wersja 0.2:
    - czarno-czerwony motyw lokalny,
    - pełniejszy, czytelniejszy układ,
    - graficzny podgląd sztang i kątów,
    - większe kontrolki pod warsztat.
    """

    def __init__(self, master, config: Optional[Dict[str, Any]] = None):
        _apply_cutting_theme(master.winfo_toplevel())
        _setup_window_geometry(master.winfo_toplevel())
        super().__init__(master, padding=(12, 12, 12, 12), style="Cut.TFrame")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.config_obj = config or {}
        self._last_result = None
        self._last_result_dict: Optional[Dict[str, Any]] = None
        self._materials: List[Dict[str, Any]] = []
        self._material_label_to_id: Dict[str, str] = {}
        self._settings: Dict[str, Any] = load_cutting_settings()
        self.var_tablet = tk.BooleanVar(value=False)
        self._resize_after_id = None
        self._toolbar_flows = []
        self._last_cut_length_mm = float(self._settings.get("last_cut_length_mm", DEFAULT_CUT_LENGTH_MM) or DEFAULT_CUT_LENGTH_MM)
        self._last_cut_angle_left = float(self._settings.get("last_cut_angle_left", DEFAULT_CUT_ANGLE_LEFT) or DEFAULT_CUT_ANGLE_LEFT)
        self._last_cut_angle_right = float(self._settings.get("last_cut_angle_right", DEFAULT_CUT_ANGLE_RIGHT) or DEFAULT_CUT_ANGLE_RIGHT)
        self._build_ui()
        self._refresh_materials()
        self._refresh_calculations()
        self._refresh_stock_info()
        self.master = master.winfo_toplevel()
        self.master.bind("<Configure>", self._on_window_resize, add="+")
        self.bind("<Configure>", self._fit_cutting_view, add="+")

    def _build_ui(self) -> None:
        header = ttk.Frame(self, style="Cut.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        header.columnconfigure(0, weight=0)

        # 🔥 główny layout — MUSI być
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        title_box = ttk.Frame(header, style="Cut.TFrame")
        title_box.pack(side="left", padx=(0, 18))
        ttk.Label(title_box, text=f"{APP_NAME.upper()} {APP_VERSION}", style="Cut.Title.TLabel").pack(anchor="w")
        ttk.Label(title_box, text=APP_SUBTITLE, wraplength=230, style="Cut.Muted.TLabel").pack(anchor="w")

        job_box = ttk.Frame(header, style="Cut.TFrame")
        job_box.pack(side="left")
        ttk.Label(job_box, text="Zlecenie:", style="Cut.TLabel").pack(side="left")
        self.var_job = tk.StringVar(value=DEFAULT_JOB_ID)
        ttk.Entry(job_box, textvariable=self.var_job, width=24, style="Cut.TEntry").pack(side="left", padx=(5, 14))

        kerf_box = ttk.Frame(header, style="Cut.TFrame")
        kerf_box.pack(side="left")
        ttk.Label(kerf_box, text="Rzaz [mm]:", style="Cut.TLabel").pack(side="left")
        self.var_kerf = tk.StringVar(value=f"{DEFAULT_KERF_MM:g}")
        ttk.Entry(kerf_box, textvariable=self.var_kerf, width=8, style="Cut.TEntry").pack(side="left", padx=(5, 14))

        min_offcut_box = ttk.Frame(header, style="Cut.TFrame")
        min_offcut_box.pack(side="left")
        ttk.Label(min_offcut_box, text="Min. odpad [mm]:", style="Cut.TLabel").pack(side="left")
        self.var_min_offcut = tk.StringVar(value=f"{DEFAULT_MIN_OFFCUT_MM:g}")
        ttk.Entry(min_offcut_box, textvariable=self.var_min_offcut, width=9, style="Cut.TEntry").pack(side="left", padx=(5, 14))

        strategy_box = ttk.Frame(header, style="Cut.TFrame")
        strategy_box.pack(side="left")
        ttk.Label(strategy_box, text="Strategia:", style="Cut.TLabel").pack(side="left")
        self.var_strategy = tk.StringVar(value=STRATEGY_LABELS[DEFAULT_STRATEGY])
        self.cbo_strategy = ttk.Combobox(
            strategy_box,
            textvariable=self.var_strategy,
            values=list(STRATEGY_LABELS.values()),
            width=22,
            state="readonly",
        )
        self.cbo_strategy.pack(side="left", padx=(5, 14))

        ttk.Checkbutton(
            header,
            text="Tryb tablet",
            variable=self.var_tablet,
            command=self._apply_tablet_mode,
        ).pack(side="left", padx=(0, 12))

        ttk.Button(header, text="Ścieżki", command=self._show_paths, style="Cut.TButton").pack(side="right")

        self._toolbar_flows.append(_wrap_toolbar(header))

        self.tabs = ttk.Notebook(self, style="Cut.TNotebook")
        self.tabs.grid(row=1, column=0, sticky="nsew")

        tab_start = ttk.Frame(self.tabs, padding=(8, 8, 8, 8), style="Cut.TFrame")
        tab_cutting = ttk.Frame(self.tabs, padding=(10, 10, 10, 10), style="Cut.TFrame")
        tab_materials = ttk.Frame(self.tabs, padding=(10, 10, 10, 10), style="Cut.TFrame")
        tab_stock = ttk.Frame(self.tabs, padding=(10, 10, 10, 10), style="Cut.TFrame")
        tab_transports = ttk.Frame(self.tabs, padding=(10, 10, 10, 10), style="Cut.TFrame")
        tab_needs = ttk.Frame(self.tabs, padding=(10, 10, 10, 10), style="Cut.TFrame")
        tab_settings = ttk.Frame(self.tabs, padding=(10, 10, 10, 10), style="Cut.TFrame")

        tab_plugins = ttk.Frame(self.tabs, padding=(10, 10, 10, 10), style="Cut.TFrame")

        for tab in (tab_start, tab_cutting, tab_materials, tab_stock, tab_transports, tab_needs, tab_settings, tab_plugins):
            _make_tab_grid(tab)

        self.tabs.add(tab_start, text="Start")
        self.tabs.add(tab_cutting, text="Rozkrój")
        self.tabs.add(tab_materials, text="Surowce")
        self.tabs.add(tab_stock, text="Magazyn")
        self.tabs.add(tab_transports, text="Transporty")
        self.tabs.add(tab_needs, text="Zapotrzebowanie")
        self.tabs.add(tab_settings, text="Ustawienia")
        self.tabs.add(tab_plugins, text="Wtyczki")

        self._build_start_tab(tab_start)

        main = ttk.Panedwindow(tab_cutting, orient="horizontal")
        tab_cutting.rowconfigure(0, weight=0)
        tab_cutting.rowconfigure(1, weight=1)
        main.grid(row=1, column=0, sticky="nsew")
        self._compact_nav = ttk.Frame(tab_cutting, style="Cut.TFrame")
        self._compact_nav.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        self._compact_nav.grid_remove()
        self._main_choice = 0
        self._compact_cutting = False
        for i, label in enumerate(("Lista cięć", "Wynik / operator")):
            ttk.Button(self._compact_nav, text=label, command=lambda idx=i: self._choose_cutting_pane(idx),
                       style="Cut.TButton").pack(side="left")
        ttk.Button(self._compact_nav, text="Oblicz", command=self._calculate,
                   style="Cut.Red.TButton").pack(side="left", padx=5)

        left = ttk.Frame(main, padding=(0, 0, 10, 0), style="Cut.TFrame")
        right = ttk.Frame(main, padding=(10, 0, 0, 0), style="Cut.TFrame")
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        main.add(left, weight=2)
        main.add(right, weight=3)
        self._cutting_split = main
        self._cutting_panes = (left, right)

        left.rowconfigure(0, weight=0)
        left.rowconfigure(1, weight=1)
        self._left_nav = ttk.Frame(left, style="Cut.TFrame")
        self._left_nav.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        self._left_nav.grid_remove()
        self._compact_left = False
        self._left_choice = 0
        for i, label in enumerate(("Lista cięć", "Zapisane kalkulacje")):
            ttk.Button(self._left_nav, text=label, command=lambda idx=i: self._choose_left_pane(idx),
                       style="Cut.TButton").pack(side="left")
        self._toolbar_flows.append(_wrap_toolbar(self._left_nav))
        left_split = ttk.Panedwindow(left, orient="vertical")
        left_split.grid(row=1, column=0, sticky="nsew")
        left_top = ttk.Frame(left_split, style="Cut.TFrame")
        left_bottom = ttk.Frame(left_split, style="Cut.TFrame")
        left_top.columnconfigure(0, weight=1)
        left_top.rowconfigure(0, weight=0)
        left_bottom.columnconfigure(0, weight=1)
        left_bottom.rowconfigure(0, weight=0)
        left_split.add(left_top, weight=4)
        left_split.add(left_bottom, weight=1)
        self._left_split, self._left_panes = left_split, (left_top, left_bottom)

        self._build_cut_list(left_top)
        self._build_calculations(left_bottom)
        self._build_result_and_preview(right)

        self._build_materials(tab_materials)
        self._build_stock_tab(tab_stock)
        self._build_transports_tab(tab_transports)
        self._build_needs_tab(tab_needs)
        self._build_settings_tab(tab_settings)
        self._build_plugins_tab(tab_plugins)
        self._build_footer()

    def _fit_cutting_view(self, _event=None):
        width, height = self.winfo_width(), self.winfo_height()
        if min(width, height) < 2:
            return
        compact = width < 1150
        if self._compact_cutting != compact:
            self._compact_cutting = compact
            if compact:
                self._compact_nav.grid()
            else:
                self._compact_nav.grid_remove()
            self._choose_cutting_pane(self._main_choice)
        compact_left = height < 850 or compact
        if self._compact_left != compact_left:
            self._compact_left = compact_left
            if compact_left:
                self._left_nav.grid()
            else:
                self._left_nav.grid_remove()
            self._choose_left_pane(self._left_choice)
        compact_right = height < 760 or compact
        if self._compact_right != compact_right:
            self._compact_right = compact_right
            self.txt_summary.configure(height=3 if compact_right else 5)
            if compact_right:
                self._right_nav.grid()
            else:
                self._right_nav.grid_remove()
            self._choose_result_pane(self._result_choice)

    @staticmethod
    def _show_panes(split, choices, weights):
        current = tuple(map(str, split.panes()))
        if current == tuple(map(str, choices)):
            return
        for pane in current:
            split.forget(pane)
        for pane, weight in zip(choices, weights):
            split.add(pane, weight=weight)

    def _choose_cutting_pane(self, index):
        self._main_choice = index
        panes = (self._cutting_panes[index],) if self._compact_cutting else self._cutting_panes
        self._show_panes(self._cutting_split, panes, (2, 3))

    def _choose_left_pane(self, index):
        self._left_choice = index
        panes = (self._left_panes[index],) if self._compact_left else self._left_panes
        self._show_panes(self._left_split, panes, (4, 1))

    def _choose_result_pane(self, index):
        self._result_choice = index
        panes = (self._result_panes[index],) if self._compact_right else self._result_panes
        self._show_panes(self._result_split, panes, (1, 2, 2))

    def _select_tab_by_text(self, text: str) -> None:
        if not hasattr(self, "tabs"):
            return
        for tab_id in self.tabs.tabs():
            if self.tabs.tab(tab_id, "text") == text:
                self.tabs.select(tab_id)
                return

    def _build_start_tab(self, parent) -> None:
        box = ttk.Frame(parent, style="Cut.Panel.TFrame")
        box.pack(fill="both", expand=True, padx=0, pady=0)

        ttk.Label(
            box,
            text="EDNOR — pulpit",
            style="Cut.Title.TLabel",
        ).pack(anchor="w", padx=14, pady=(14, 4))

        ttk.Label(
            box,
            text="Szybki start programu. Dane dalej są portable w folderze Ednor_data obok programu.",
            style="Cut.Muted.TLabel",
        ).pack(anchor="w", padx=14, pady=(0, 14))

        actions = ttk.Frame(box, style="Cut.Panel.TFrame")
        actions.pack(anchor="w", padx=14, pady=8)

        ttk.Button(
            actions,
            text="Nowe cięcie / Rozkrój",
            command=lambda: self._select_tab_by_text("Rozkrój"),
            style="Cut.Red.TButton",
        ).grid(row=0, column=0, padx=6, pady=6, sticky="ew")

        ttk.Button(
            actions,
            text="Dodaj transport",
            command=lambda: (self._select_tab_by_text("Transporty"), self._add_transport_dialog()),
            style="Cut.Red.TButton",
        ).grid(row=0, column=1, padx=6, pady=6, sticky="ew")

        ttk.Button(
            actions,
            text="Dodaj surowiec",
            command=lambda: (self._select_tab_by_text("Surowce"), self._add_material_dialog()),
            style="Cut.TButton",
        ).grid(row=1, column=0, padx=6, pady=6, sticky="ew")

        ttk.Button(
            actions,
            text="Magazyn",
            command=lambda: self._select_tab_by_text("Magazyn"),
            style="Cut.TButton",
        ).grid(row=1, column=1, padx=6, pady=6, sticky="ew")

        ttk.Button(
            actions,
            text="Ustawienia / ścieżki",
            command=lambda: self._select_tab_by_text("Ustawienia"),
            style="Cut.TButton",
        ).grid(row=2, column=0, padx=6, pady=6, sticky="ew")

        ttk.Button(
            actions,
            text="Pokaż ścieżki danych",
            command=self._show_paths,
            style="Cut.TButton",
        ).grid(row=2, column=1, padx=6, pady=6, sticky="ew")

        for col in (0, 1):
            actions.columnconfigure(col, weight=1)

        info = tk.Text(
            box,
            height=9,
            bg="#0D0D11",
            fg=MUTED,
            insertbackground=TEXT,
            relief="flat",
            wrap="word",
            font=("Consolas", 10),
        )
        info.pack(fill="x", padx=14, pady=(16, 14))
        info.insert(
            "1.0",
            "Układ roboczy:\n"
            "  • Rozkrój — lista cięcia, wynik, podgląd, karta operatora\n"
            "  • Surowce — definicje profili/rur/prętów/płaskowników\n"
            "  • Magazyn — stan, odpady, później wartość i FIFO\n"
            "  • Transporty — przyjęcia materiału, cena/mb, dostawca\n"
            "  • Zapotrzebowanie — braki materiałowe z aktualnej listy cięć\n"
            "  • Ustawienia — VAT/netto/brutto, ścieżki portable, parametry\n",
        )
        info.configure(state="disabled")

    def _build_stock_tab(self, parent) -> None:
        top = ttk.Frame(parent, style="Cut.Panel.TFrame")
        top.pack(fill="x", pady=(0, 10))
        ttk.Label(top, text="Magazyn", style="Cut.Subtitle.TLabel").pack(side="left", padx=10, pady=8)
        ttk.Button(top, text="+ DODAJ STAN", command=self._add_stock_dialog, style="Cut.TButton").pack(side="right", padx=(6, 8))
        ttk.Button(top, text="+ DODAJ ODPAD", command=self._add_remnant_dialog, style="Cut.TButton").pack(side="right", padx=(6, 6))
        ttk.Button(top, text="Rozdziel zapisany metraż", command=self._correct_stock_geometry, style="Cut.TButton").pack(side="right")
        ttk.Button(
            top,
            text="Odśwież",
            command=lambda: (self._refresh_materials(), self._refresh_stock_info(), self._refresh_stock_table_if_exists()),
            style="Cut.TButton",
        ).pack(side="right")

        self._toolbar_flows.append(_wrap_toolbar(top))
        self.lbl_stock_summary = ttk.Label(
            parent,
            text="Stan magazynu: -",
            style="Cut.Title.TLabel",
        )
        self.lbl_stock_summary.pack(fill="x", pady=(0, 8))

        self.tree_stock = ttk.Treeview(
            parent,
            columns=STOCK_COLUMNS,
            show="headings",
            selectmode="browse",
            height=18,
            style="Cut.Treeview",
        )
        self.tree_stock.pack(fill="both", expand=True)

        labels = {
            "kind": "Typ",
            "material": "Surowiec",
            "length": "Długość 1 szt.",
            "qty": "Sztuk",
            "total_mb": "Razem mb",
            "price": "Cena/mb",
            "value": "Wartość N/B",
            "transport": "Transport / linia",
            "location": "Lokalizacja",
        }
        widths = {
            "kind": 80,
            "material": 220,
            "length": 95,
            "qty": 65,
            "total_mb": 90,
            "price": 90,
            "value": 130,
            "transport": 160,
            "location": 120,
        }
        for col in STOCK_COLUMNS:
            self.tree_stock.heading(col, text=labels[col])
            self.tree_stock.column(col, width=widths[col], anchor="w")

        self.tree_stock.tag_configure("bar", foreground=TEXT)
        self.tree_stock.tag_configure("offcut", foreground=YELLOW)
        self.tree_stock.tag_configure("check_length", foreground="#ffc65a")

    def _stock_material_name(self, material_id: str) -> str:
        material_id = str(material_id or "").strip()
        for row in getattr(self, "_materials", []):
            if str(row.get("material_id", "")).strip() == material_id:
                return str(row.get("display_name") or row.get("nazwa") or material_id)
        return material_id

    def _stock_row_values(self, row: Dict[str, Any], kind: str) -> tuple:
        material_id = str(row.get("material_id", "") or "").strip()
        length_mm = float(row.get("length_mm", 0) or 0)
        qty = int(row.get("qty", 0) or 0)
        total_mb = (length_mm * qty) / 1000.0
        price_per_m = float(row.get("price_per_m", 0) or 0)
        vat_percent = float(row.get("vat_percent", 0) or 0)
        price_mode = str(row.get("price_mode", "") or "").strip().lower()

        value = round(total_mb * price_per_m, 2)
        vat_mul = 1.0 + vat_percent / 100.0
        if price_mode == "brutto":
            gross = value
            net = round(value / vat_mul, 2) if vat_mul else value
        else:
            net = value
            gross = round(value * vat_mul, 2)

        transport_id = str(row.get("transport_id", "") or "").strip()
        line_id = str(row.get("line_id", "") or "").strip()
        transport_txt = " / ".join(part for part in (transport_id, line_id) if part) or "-"

        return (
            "Odpad" if kind == "offcut" else "Sztanga",
            self._stock_material_name(material_id),
            f"{length_mm:g} mm",
            str(qty),
            f"{total_mb:g}",
            f"{price_per_m:.2f} {price_mode or ''}".strip(),
            f"{net:.2f} / {gross:.2f}",
            transport_txt,
            str(row.get("location", "") or "-"),
        )

    def _refresh_stock_table(self) -> None:
        if not hasattr(self, "tree_stock"):
            return

        for iid in self.tree_stock.get_children():
            self.tree_stock.delete(iid)

        stock = load_cutting_stock_raw()
        self._stock_display_rows = {}
        total_mb = 0.0
        total_net = 0.0
        total_gross = 0.0

        def _calc_value(row: Dict[str, Any]) -> tuple[float, float, float]:
            length_mm = float(row.get("length_mm", 0) or 0)
            qty = int(row.get("qty", 0) or 0)
            mb = (length_mm * qty) / 1000.0
            price = float(row.get("price_per_m", 0) or 0)
            vat = float(row.get("vat_percent", 0) or 0)
            mode = str(row.get("price_mode", "") or "").strip().lower()
            value = round(mb * price, 2)
            vat_mul = 1.0 + vat / 100.0
            if mode == "brutto":
                gross = value
                net = round(value / vat_mul, 2) if vat_mul else value
            else:
                net = value
                gross = round(value * vat_mul, 2)
            return mb, net, gross

        for kind, bucket_name in (("bar", "bars"), ("offcut", "offs")):
            rows = stock.get(bucket_name, [])
            if not isinstance(rows, list):
                continue
            for idx, row in enumerate(rows):
                if not isinstance(row, dict):
                    continue
                qty = int(row.get("qty", 0) or 0)
                if qty <= 0:
                    continue
                mb, net, gross = _calc_value(row)
                total_mb += mb
                total_net += net
                total_gross += gross
                iid = f"{bucket_name}_{idx}_{str(row.get('id') or '')}"
                self._stock_display_rows[iid] = (bucket_name, dict(row))
                flagged = kind == "bar" and self._suggest_stock_length(
                    str(row.get("material_id") or ""), row.get("length_mm"), qty
                )
                self.tree_stock.insert(
                    "", "end", iid=iid,
                    values=self._stock_row_values(row, kind),
                    tags=("check_length",) if flagged else (kind,),
                )

        if hasattr(self, "lbl_stock_summary"):
            self.lbl_stock_summary.configure(
                text=f"Stan magazynu: {total_mb:g} mb | wartość netto {total_net:.2f} zł | brutto {total_gross:.2f} zł"
            )

    def _suggest_stock_length(self, material_id, length_mm, qty):
        try:
            row = self._get_material_row(material_id) or {}
            standard = float(row.get("domyslna_dlugosc_mm") or self._settings.get("default_bar_length_mm") or 6000)
            length = float(length_mm)
            if int(qty) != 1 or not isfinite(standard) or not isfinite(length) or standard <= 0 or length < 2 * standard:
                return None
            if abs(length - round(length / standard) * standard) <= .001:
                return standard
        except (ValueError, TypeError, OverflowError):
            pass
        return None

    def _correct_stock_geometry(self):
        selected = self.tree_stock.selection()
        current = self._stock_display_rows.get(selected[0]) if selected else None
        if not current or current[0] != "bars":
            messagebox.showwarning("Magazyn", "Zaznacz błędny wpis pełnej sztangi, nie odpad.", parent=self)
            return
        row = current[1]
        one = self._suggest_stock_length(row.get("material_id"), row.get("length_mm"), row.get("qty"))
        raw = simpledialog.askstring("Rozdziel zapisany metraż",
            "Podaj zmierzoną długość jednej fizycznej sztangi [mm]. Łączny metraż zostanie bez zmian.",
            initialvalue=f"{one:g}" if one else "", parent=self)
        if raw is None:
            return
        try:
            corrected_length = parse_length_to_mm(raw)
            corrected_qty = stock_split_qty(row, corrected_length)
            old_length = float(row.get("length_mm", row.get("dlugosc_mm")))
            old_qty = int(row.get("qty", row.get("ilosc")))
            question = (f"Zmień {old_qty} × {old_length:g} mm na {corrected_qty} × {corrected_length:g} mm?\n"
                        f"Razem nadal {old_qty * old_length / 1000:g} mb. Historia transportu się nie zmieni.")
            if not messagebox.askyesno("Potwierdź korektę", question, parent=self):
                return
            correct_full_stock_bar(row, corrected_length)
        except (ValueError, OSError, TypeError, OverflowError) as exc:
            messagebox.showerror("Magazyn", str(exc), parent=self)
            return
        self._refresh_materials()
        self._refresh_stock_info()
        messagebox.showinfo("Magazyn", "Zapisano korektę. Kliknij ponownie OBLICZ w Rozkroju.", parent=self)

    def _check_long_stock(self, stock, items):
        materials = {item.material_id for item in items}
        suspects = []
        for bar in stock:
            if bar.source != "stock" or bar.material_id not in materials:
                continue
            one = self._suggest_stock_length(bar.material_id, bar.length_mm, bar.qty)
            if one is not None:
                suspects.append((bar, one))
        if not suspects:
            return True
        example = "\n".join(f"{bar.material_id}: 1 × {bar.length_mm:g} mm, możliwe {round(bar.length_mm / one)} × {one:g} mm"
                            for bar, one in suspects[:5])
        question = ("Sprawdź, czy to nie łączny metraż wpisany jako długość jednej sztangi:\n\n"
                    f"{example}\n\n"
                    "Czy to rzeczywiście pojedyncze sztangi zapisanej długości?\n"
                    "Nie → przejdź do Magazynu i użyj „Rozdziel zapisany metraż”.")
        if messagebox.askyesno("Sprawdź długość sztang", question, default="no", parent=self):
            return True
        self._select_tab_by_text("Magazyn")
        target = suspects[0][0].id
        if target:
            for iid, (_, row) in self._stock_display_rows.items():
                if row.get("id") == target:
                    self.tree_stock.selection_set(iid)
                    self.tree_stock.see(iid)
                    break
        return False

    def _build_transports_tab(self, parent) -> None:
        top = ttk.Frame(parent, style="Cut.Panel.TFrame")
        top.pack(fill="x", pady=(0, 10))
        ttk.Label(top, text="Transporty", style="Cut.Subtitle.TLabel").pack(side="left", padx=10, pady=8)
        ttk.Button(top, text="+ DODAJ TRANSPORT", command=self._add_transport_dialog, style="Cut.Red.TButton").pack(side="right", padx=(6, 8))
        ttk.Button(top, text="Odśwież", command=self._refresh_transports_table, style="Cut.TButton").pack(side="right", padx=(6, 6))

        self.tree_transports = ttk.Treeview(
            parent,
            columns=TRANSPORT_COLUMNS,
            show="headings",
            selectmode="browse",
            height=10,
            style="Cut.Treeview",
        )
        self.tree_transports.pack(fill="both", expand=True, pady=(0, 10))

        transport_labels = {
            "id": "Nr",
            "created": "Data",
            "supplier": "Firma",
            "lines": "Pozycji",
            "mb": "Razem mb",
            "net": "Netto",
            "gross": "Brutto",
            "cost": "Transport",
        }
        transport_widths = {
            "id": 110,
            "created": 145,
            "supplier": 180,
            "lines": 70,
            "mb": 90,
            "net": 90,
            "gross": 90,
            "cost": 90,
        }
        for col in TRANSPORT_COLUMNS:
            self.tree_transports.heading(col, text=transport_labels[col])
            self.tree_transports.column(col, width=transport_widths[col], anchor="w")

        ttk.Label(parent, text="Pozycje transportu", style="Cut.Subtitle.TLabel").pack(anchor="w", pady=(4, 6))

        self.tree_transport_lines = ttk.Treeview(
            parent,
            columns=TRANSPORT_LINE_COLUMNS,
            show="headings",
            selectmode="browse",
            height=8,
            style="Cut.Treeview",
        )
        self.tree_transport_lines.pack(fill="both", expand=True)

        line_labels = {
            "material": "Surowiec",
            "length": "Sztanga",
            "qty": "Ilość",
            "mb": "Razem mb",
            "price": "Cena/mb",
            "value": "Netto / Brutto",
        }
        line_widths = {
            "material": 260,
            "length": 90,
            "qty": 70,
            "mb": 90,
            "price": 90,
            "value": 130,
        }
        for col in TRANSPORT_LINE_COLUMNS:
            self.tree_transport_lines.heading(col, text=line_labels[col])
            self.tree_transport_lines.column(col, width=line_widths[col], anchor="w")

        self.tree_transports.bind("<<TreeviewSelect>>", lambda _e: self._on_transport_selected())
        self._refresh_transports_table()

    def _refresh_transports_table(self) -> None:
        if not hasattr(self, "tree_transports"):
            return
        for iid in self.tree_transports.get_children():
            self.tree_transports.delete(iid)
        if hasattr(self, "tree_transport_lines"):
            for iid in self.tree_transport_lines.get_children():
                self.tree_transport_lines.delete(iid)

        data = load_transports_raw()
        transports = data.get("transports", [])
        if not isinstance(transports, list):
            transports = []
        for idx, transport in enumerate(reversed(transports)):
            if not isinstance(transport, dict):
                continue
            tid = str(transport.get("transport_id", f"TR-{idx:06d}"))
            lines = transport.get("lines", [])
            if not isinstance(lines, list):
                lines = []
            total_mb = 0.0
            total_net = 0.0
            total_gross = 0.0
            for line in lines:
                if not isinstance(line, dict):
                    continue
                total_mb += float(line.get("total_length_m", line.get("total_length_mm", 0) / 1000.0) or 0)
                total_net += float(line.get("line_total_net", 0) or 0)
                total_gross += float(line.get("line_total_gross", 0) or 0)
            iid = f"transport_{idx}_{tid}"
            self.tree_transports.insert(
                "",
                "end",
                iid=iid,
                values=(
                    tid,
                    str(transport.get("created_at", "")),
                    str(transport.get("supplier", "") or "-"),
                    str(len(lines)),
                    f"{total_mb:g}",
                    f"{total_net:.2f}",
                    f"{total_gross:.2f}",
                    f"{float(transport.get('transport_cost', 0) or 0):.2f}",
                ),
                tags=(tid,),
            )

    def _on_transport_selected(self) -> None:
        if not hasattr(self, "tree_transports") or not hasattr(self, "tree_transport_lines"):
            return
        for iid in self.tree_transport_lines.get_children():
            self.tree_transport_lines.delete(iid)
        sel = self.tree_transports.selection()
        if not sel:
            return
        values = self.tree_transports.item(sel[0], "values")
        if not values:
            return
        selected_tid = str(values[0])
        data = load_transports_raw()
        for transport in data.get("transports", []):
            if str(transport.get("transport_id", "")) != selected_tid:
                continue
            for idx, line in enumerate(transport.get("lines", []) or []):
                if not isinstance(line, dict):
                    continue
                length = float(line.get("bar_length_mm", 0) or 0)
                qty = int(line.get("qty", 0) or 0)
                total_m = float(line.get("total_length_m", (length * qty) / 1000.0) or 0)
                self.tree_transport_lines.insert(
                    "",
                    "end",
                    iid=f"{selected_tid}_line_{idx}",
                    values=(
                        str(line.get("material_display") or line.get("material_id") or "-"),
                        f"{length:g} mm",
                        str(qty),
                        f"{total_m:g}",
                        f"{float(line.get('price_per_m', 0) or 0):.2f}",
                        f"{float(line.get('line_total_net', 0) or 0):.2f} / {float(line.get('line_total_gross', 0) or 0):.2f}",
                    ),
                )
            break

    def _build_plugins_tab(self, parent) -> None:
        box = ttk.Frame(parent, padding=(12, 12), style="Cut.Panel.TFrame")
        box.grid(row=0, column=0, sticky="new")
        ttk.Label(box, text="Maszyna do rozkroju", style="Cut.Subtitle.TLabel").pack(anchor="w")
        self.var_machine_name = tk.StringVar(value=get_machine_profile(self._settings.get(MACHINE_SETTING)).label)
        selector = ttk.Combobox(box, textvariable=self.var_machine_name, width=35, state="readonly",
                                values=tuple(profile.label for profile in MACHINE_PROFILES.values()))
        selector.pack(anchor="w", pady=8)
        selector.bind("<<ComboboxSelected>>", self._save_machine_plugin)
        self.var_machine_note = tk.StringVar()
        ttk.Label(box, textvariable=self.var_machine_note, style="Cut.Muted.TLabel",
                  wraplength=560, justify="left").pack(anchor="w")
        self._refresh_machine_note()

    def _save_machine_plugin(self, _event=None) -> None:
        label = self.var_machine_name.get()
        code = next((key for key, profile in MACHINE_PROFILES.items() if profile.label == label), "")
        try:
            update_cutting_setting(MACHINE_SETTING, code)
        except OSError as exc:
            self.var_machine_name.set(get_machine_profile(self._settings.get(MACHINE_SETTING)).label)
            messagebox.showerror("Wtyczki", f"Nie udało się zapisać wyboru maszyny: {exc}")
            return
        self._settings[MACHINE_SETTING] = code
        self._refresh_machine_note()
        if self._last_result_dict:
            self._render_summary(self._last_result_dict)

    def _refresh_machine_note(self) -> None:
        profile = get_machine_profile(self._settings.get(MACHINE_SETTING))
        self.var_machine_note.set(profile.note + "\nWybrany profil zapisuje się automatycznie.")

    def _build_settings_tab(self, parent) -> None:
        top = ttk.Frame(parent, style="Cut.Panel.TFrame")
        top.pack(fill="x", pady=(0, 10))
        ttk.Label(top, text="Ustawienia", style="Cut.Subtitle.TLabel").pack(side="left", padx=10, pady=8)
        ttk.Button(top, text="Pokaż ścieżki", command=self._show_paths, style="Cut.TButton").pack(side="right", padx=(6, 8))

        form = ttk.Frame(parent, style="Cut.Panel.TFrame")
        form.pack(fill="x", pady=(0, 10))

        settings = load_cutting_settings()
        self.var_set_price_mode = tk.StringVar(value=str(settings.get("price_mode", "netto") or "netto"))
        self.var_set_vat = tk.StringVar(value=str(settings.get("vat_percent", 23) or 23))
        self.var_set_kerf = tk.StringVar(value=str(settings.get("default_kerf_mm", self.var_kerf.get() or DEFAULT_KERF_MM)))
        self.var_set_min_offcut = tk.StringVar(value=str(settings.get("default_min_offcut_mm", self.var_min_offcut.get() or DEFAULT_MIN_OFFCUT_MM)))
        self.var_set_bar_length = tk.StringVar(value=str(settings.get("default_bar_length_mm", 6000) or 6000))
        self.var_set_show_meters = tk.BooleanVar(value=bool(settings.get("show_meters_hint", True)))
        self.var_set_tablet = tk.BooleanVar(value=bool(settings.get("tablet_mode", False)))

        ttk.Label(form, text="Tryb cen", style="Cut.TLabel").grid(row=0, column=0, padx=10, pady=6, sticky="w")
        ttk.Combobox(form, textvariable=self.var_set_price_mode, values=("netto", "brutto"), width=14, state="readonly").grid(row=0, column=1, padx=10, pady=6, sticky="w")
        ttk.Label(form, text="VAT [%]", style="Cut.TLabel").grid(row=0, column=2, padx=10, pady=6, sticky="w")
        ttk.Entry(form, textvariable=self.var_set_vat, width=12, style="Cut.TEntry").grid(row=0, column=3, padx=10, pady=6, sticky="w")
        ttk.Label(form, text="Rzaz piły [mm]", style="Cut.TLabel").grid(row=1, column=0, padx=10, pady=6, sticky="w")
        ttk.Entry(form, textvariable=self.var_set_kerf, width=12, style="Cut.TEntry").grid(row=1, column=1, padx=10, pady=6, sticky="w")
        ttk.Label(form, text="Minimalny odpad [mm]", style="Cut.TLabel").grid(row=1, column=2, padx=10, pady=6, sticky="w")
        ttk.Entry(form, textvariable=self.var_set_min_offcut, width=12, style="Cut.TEntry").grid(row=1, column=3, padx=10, pady=6, sticky="w")
        ttk.Label(form, text="Domyślna długość sztangi [mm]", style="Cut.TLabel").grid(row=2, column=0, padx=10, pady=6, sticky="w")
        ttk.Entry(form, textvariable=self.var_set_bar_length, width=12, style="Cut.TEntry").grid(row=2, column=1, padx=10, pady=6, sticky="w")
        ttk.Checkbutton(form, text="Tryb tablet", variable=self.var_set_tablet).grid(row=2, column=2, padx=10, pady=6, sticky="w")
        ttk.Checkbutton(form, text="Pokazuj metry w podpowiedziach", variable=self.var_set_show_meters).grid(row=2, column=3, padx=10, pady=6, sticky="w")
        ttk.Button(form, text="ZAPISZ USTAWIENIA", command=self._save_settings_from_tab, style="Cut.Red.TButton").grid(row=3, column=0, columnspan=2, padx=10, pady=(12, 10), sticky="w")

        paths = get_cutting_debug_paths()
        path_box = tk.Text(parent, height=9, bg="#0D0D11", fg=MUTED, insertbackground=TEXT, relief="flat", wrap="word", font=("Consolas", 10))
        path_box.pack(fill="both", expand=True)
        path_box.insert("1.0", "Ścieżki portable / dane programu:\n\n" + "\n".join(f"{k}: {v}" for k, v in paths.items()))
        path_box.configure(state="disabled")

    def _save_settings_from_tab(self) -> None:
        try:
            price_mode = self.var_set_price_mode.get().strip().lower()
            if price_mode not in ("netto", "brutto"):
                price_mode = "netto"
            vat = float(str(self.var_set_vat.get()).replace(",", "."))
            kerf = float(str(self.var_set_kerf.get()).replace(",", "."))
            min_offcut = float(str(self.var_set_min_offcut.get()).replace(",", "."))
            bar_length = float(str(self.var_set_bar_length.get()).replace(",", "."))
            if vat < 0 or kerf < 0 or min_offcut < 0 or bar_length <= 0:
                raise ValueError("Nieprawidłowe wartości ustawień.")
        except Exception as exc:
            messagebox.showerror("Ustawienia", str(exc))
            return
        update_cutting_setting("price_mode", price_mode)
        update_cutting_setting("vat_percent", vat)
        update_cutting_setting("default_kerf_mm", kerf)
        update_cutting_setting("default_min_offcut_mm", min_offcut)
        update_cutting_setting("default_bar_length_mm", bar_length)
        update_cutting_setting("show_meters_hint", bool(self.var_set_show_meters.get()))
        update_cutting_setting("tablet_mode", bool(self.var_set_tablet.get()))
        self._settings = load_cutting_settings()
        self.var_kerf.set(f"{kerf:g}")
        self.var_min_offcut.set(f"{min_offcut:g}")
        self.var_tablet.set(bool(self.var_set_tablet.get()))
        self._apply_tablet_mode()
        messagebox.showinfo("Ustawienia", "Ustawienia zapisane.")

    def _build_needs_tab(self, parent) -> None:
        top = ttk.Frame(parent, style="Cut.Panel.TFrame")
        top.pack(fill="x", pady=(0, 10))
        ttk.Label(top, text="Zapotrzebowanie", style="Cut.Subtitle.TLabel").pack(side="left", padx=10, pady=8)
        ttk.Button(top, text="PRZELICZ BRAKI", command=self._refresh_needs_table, style="Cut.Red.TButton").pack(side="right", padx=(6, 8))
        self.lbl_needs_summary = ttk.Label(parent, text="Zapotrzebowanie: przelicz z aktualnej listy cięć.", style="Cut.Title.TLabel")
        self.lbl_needs_summary.pack(fill="x", pady=(0, 8))
        self.tree_needs = ttk.Treeview(parent, columns=NEEDS_COLUMNS, show="headings", selectmode="browse", height=18, style="Cut.Treeview")
        self.tree_needs.pack(fill="both", expand=True)
        labels = {"material": "Surowiec", "need": "Potrzeba", "stock": "Jest", "missing": "Brakuje", "suggestion": "Sugerowany zakup"}
        for col in NEEDS_COLUMNS:
            self.tree_needs.heading(col, text=labels[col])
            self.tree_needs.column(col, width=180, anchor="w")
        self.tree_needs.tag_configure("ok", foreground=GREEN)
        self.tree_needs.tag_configure("missing", foreground=YELLOW)

    def _calculate_needs_from_current_cuts(self) -> List[Dict[str, Any]]:
        materials_by_id = {str(m.get("material_id", "")): m for m in self._materials}
        need_mm_by_material: Dict[str, float] = {}
        for item in self._read_cut_items():
            material_id = str(item.material_id or "").strip()
            if material_id:
                need_mm_by_material[material_id] = need_mm_by_material.get(material_id, 0.0) + float(item.length_mm or 0) * int(item.qty or 1)
        default_bar_mm = float(self._settings.get("default_bar_length_mm", 6000) or 6000)
        rows: List[Dict[str, Any]] = []
        for material_id, need_mm in sorted(need_mm_by_material.items()):
            material = materials_by_id.get(material_id, {})
            stock_mb = float(material.get("stock_mb", 0) or 0)
            missing_mm = max(0.0, need_mm - (stock_mb * 1000.0))
            missing_bars = int((missing_mm + default_bar_mm - 1) // default_bar_mm) if missing_mm > 0 else 0
            rows.append({"material_id": material_id, "display": str(material.get("display_name") or material.get("nazwa") or material_id), "need_mb": need_mm / 1000.0, "stock_mb": stock_mb, "missing_mb": missing_mm / 1000.0, "suggestion": "-" if missing_bars <= 0 else f"{missing_bars} szt. po {default_bar_mm:g} mm"})
        return rows

    def _refresh_needs_table(self) -> None:
        for iid in self.tree_needs.get_children():
            self.tree_needs.delete(iid)
        rows = self._calculate_needs_from_current_cuts()
        missing_count = 0
        missing_total = 0.0
        for idx, row in enumerate(rows):
            missing = float(row.get("missing_mb", 0) or 0)
            if missing > 0:
                missing_count += 1
                missing_total += missing
            self.tree_needs.insert("", "end", iid=f"need_{idx}_{row.get('material_id')}", values=(row.get("display", "-"), f"{float(row.get('need_mb', 0) or 0):g} mb", f"{float(row.get('stock_mb', 0) or 0):g} mb", f"{missing:g} mb", row.get("suggestion", "-")), tags=("missing" if missing > 0 else "ok",))
        if not rows:
            text = "Zapotrzebowanie: lista cięć jest pusta."
        elif missing_count:
            text = f"Braki: {missing_count} surowców | razem {missing_total:g} mb do domówienia"
        else:
            text = "Braki: brak — magazyn pokrywa aktualną listę cięć."
        self.lbl_needs_summary.configure(text=text)

    def _panel_title(self, parent, text: str) -> None:
        box = ttk.Frame(parent, style="Cut.Panel.TFrame")
        box.pack(fill="x", pady=(0, 6))
        ttk.Label(box, text=text, style="Cut.Subtitle.TLabel").pack(side="left", padx=10, pady=8)

    def _build_materials(self, parent) -> None:
        top = ttk.Frame(parent, style="Cut.Panel.TFrame")
        top.pack(fill="x", pady=(0, 6))
        ttk.Label(top, text="Baza surowców", style="Cut.Subtitle.TLabel").pack(side="left", padx=10, pady=8)
        ttk.Button(top, text="+ Surowiec", command=self._add_material_dialog, style="Cut.Red.TButton").pack(side="right", padx=(6, 8))
        ttk.Button(top, text="+ TRANSPORT", command=self._add_transport_dialog, style="Cut.Red.TButton").pack(side="right", padx=(6, 6))
        ttk.Button(top, text="+ DODAJ STAN", command=self._add_stock_dialog, style="Cut.TButton").pack(side="right", padx=(6, 6))
        ttk.Button(top, text="+ DODAJ ODPAD", command=self._add_remnant_dialog, style="Cut.TButton").pack(side="right", padx=(6, 6))
        ttk.Button(top, text="Usuń", command=self._delete_selected_material, style="Cut.TButton").pack(side="right", padx=(0, 6))
        ttk.Button(top, text="Edytuj", command=self._edit_selected_material, style="Cut.TButton").pack(side="right")

        self.tree_materials = ttk.Treeview(
            parent,
            columns=MAT_COLUMNS,
            show="headings",
            selectmode="browse",
            height=6,
            style="Cut.Treeview",
        )
        self.tree_materials.pack(fill="x", expand=False, pady=(0, 10))
        self.tree_materials.heading("display", text="Surowiec")
        self.tree_materials.column("display", width=380, anchor="w")
        self.tree_materials.bind("<Double-1>", lambda _e: self._edit_selected_material())

    def _refresh_materials(self) -> None:
        self._materials = [m for m in load_materials() if bool(m.get("aktywny", True))]
        self._material_label_to_id = {material_label(m): m["material_id"] for m in self._materials}
        if hasattr(self, "tree_materials"):
            for iid in self.tree_materials.get_children():
                self.tree_materials.delete(iid)
            for m in self._materials:
                display_label = material_label(m)
                self.tree_materials.insert("", "end", iid=m["material_id"], values=(display_label,))
        self._refresh_stock_table_if_exists()


    def _add_stock_dialog(self):
        material_id = self._selected_material_id()
        if not material_id:
            messagebox.showwarning("Magazyn", "Wybierz surowiec")
            return
        self._add_stock_bar_dialog(material_id)

    def _add_remnant_dialog(self):
        sel = self.tree_materials.selection()
        if not sel:
            messagebox.showwarning("Magazyn", "Wybierz surowiec")
            return

        material_id = sel[0]

        val = simpledialog.askstring(
            "Dodaj odpad użytkowy",
            "Podaj długość odpadu w mm (np. 1200):",
            initialvalue="1200",
        )
        if not val:
            return

        try:
            mm = parse_length_to_mm(val)
            add_remnant(material_id, mm, qty=1)
        except Exception as e:
            messagebox.showerror("Błąd", str(e))
            return

        self._refresh_materials()
        self._refresh_stock_info()
        self._refresh_stock_table_if_exists()

    def _refresh_stock_table_if_exists(self) -> None:
        """Odśwież tabelę magazynu, jeśli zakładka/widok magazynu już istnieje."""
        refresh = getattr(self, "_refresh_stock_table", None)
        if callable(refresh):
            refresh()

    def _operator_steps(self, data: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Buduje listę kroków cięcia dla operatora z ostatniego wyniku.

        Nie zmienia algorytmu ani kolejności optymalizacji.
        To jest tylko czytelna karta pracy.
        """

        data = data or self._last_result_dict or {}
        steps: List[Dict[str, Any]] = []
        global_step = 1

        for bar_no, bar in enumerate(data.get("bars_used", []) or [], start=1):
            material_id = str(bar.get("material_id", "")).strip()
            source = str(bar.get("source", "")).strip()
            bar_length = float(bar.get("bar_length_mm", 0) or 0)
            waste = float(bar.get("waste_mm", 0) or 0)

            for local_step, cut in enumerate(bar.get("cuts", []) or [], start=1):
                length_mm = float(cut.get("length_mm", 0) or 0)
                angle_l = float(cut.get("angle_left", 0) or 0)
                angle_r = float(cut.get("angle_right", 0) or 0)
                label = str(cut.get("label", "") or "").strip()

                steps.append(
                    {
                        "global_step": global_step,
                        "bar_no": bar_no,
                        "local_step": local_step,
                        "material_id": material_id,
                        "material": self._display_material(material_id),
                        "source": source,
                        "bar_length_mm": bar_length,
                        "length_mm": length_mm,
                        "angle_left": angle_l,
                        "angle_right": angle_r,
                        "shape": _operator_cut_shape(angle_l, angle_r),
                        "label": label,
                        "waste_mm": waste,
                    }
                )
                global_step += 1

        return steps

    def _operator_card_text(self, data: Optional[Dict[str, Any]] = None) -> str:
        data = data or self._last_result_dict or {}
        job_id = str(data.get("job_id") or self.var_job.get() or DEFAULT_JOB_ID)
        bars = data.get("bars_used", []) or []

        lines: List[str] = []
        lines.append("EDNOR — KARTA CIĘCIA / OPERATOR")
        lines.append(f"Zlecenie: {job_id}")
        lines.append("=" * 72)
        lines.append(self._operator_progress_summary(data))
        lines.append("☑ = ucięte / ☐ = do cięcia")
        lines.append("")

        if not bars:
            lines.append("Brak obliczonego wyniku.")
            return "\n".join(lines)

        for bar_no, bar in enumerate(bars, start=1):
            material_id = str(bar.get("material_id", "")).strip()
            material = self._display_material(material_id)
            source = str(bar.get("source", "") or "").strip()
            bar_length = float(bar.get("bar_length_mm", 0) or 0)
            waste = float(bar.get("waste_mm", 0) or 0)
            map_text, map_warnings, oriented_cuts = _operator_bar_map_text(bar)

            lines.append("")
            lines.append(
                f"SZTANGA {bar_no}: {material} | {format_mm(bar_length)} | źródło: {source or '-'}"
            )
            lines.append(f"MAPA: {map_text}")
            if any(normalize_seam_edge(cut.get("seam_edge")) for cut in bar.get("cuts", [])):
                lines.append("Szew podano wg rysunku detalu. Mapa nie wyznacza ułożenia sztangi dla szwu.")
            if map_warnings:
                lines.append("UWAGA: !!! oznacza niezgodne kąty sąsiednich detali — nie robić jako jedno wspólne cięcie.")
                for warning in map_warnings:
                    lines.append(f"  - {warning}")
            lines.append("-" * 72)

            source_cuts = bar.get("cuts", []) or []
            for local_step, cut in enumerate(source_cuts, start=1):
                progress = data.get("operator_progress", {})
                if not isinstance(progress, dict):
                    progress = {}
                done_mark = "☑" if progress.get(_operator_progress_key(bar_no, local_step)) else "☐"
                length_mm = float(cut.get("length_mm", 0) or 0)
                angle_l = float(cut.get("angle_left", 0) or 0)
                angle_r = float(cut.get("angle_right", 0) or 0)
                label = str(cut.get("label", "") or "").strip()
                shape = _operator_cut_shape(angle_l, angle_r)
                oriented = oriented_cuts[local_step - 1] if local_step - 1 < len(oriented_cuts) else cut
                flip_note = " | OBRÓĆ DETAL NA MAPIE" if oriented.get("_operator_flipped") else ""
                label_txt = f" | {label}" if label else ""
                seam = normalize_seam_edge(cut.get("seam_edge"))
                seam_txt = f" | Szew: {seam_edge_label(seam)}" if seam else ""
                lines.append(
                    f"{done_mark} {local_step:>2}. {length_mm:g} mm   {shape:<5}   "
                    f"{angle_l:g}° / {angle_r:g}°{flip_note}{label_txt}{seam_txt}"
                )

            lines.append(f"ODPAD: {format_mm(waste)}")

        return "\n".join(lines)

    def _render_operator_card(self, data: Optional[Dict[str, Any]] = None) -> None:
        if not hasattr(self, "txt_operator_card"):
            return
        self.txt_operator_card.configure(state="normal")
        self.txt_operator_card.delete("1.0", "end")
        self.txt_operator_card.insert("1.0", self._operator_card_text(data))
        self.txt_operator_card.configure(state="disabled")

    def _export_operator_card_csv(self) -> None:
        if not self._last_result_dict:
            messagebox.showwarning("Karta operatora", "Najpierw oblicz albo wczytaj kalkulację.")
            return

        path = filedialog.asksaveasfilename(
            title="Eksport karty operatora CSV",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv"), ("Wszystkie pliki", "*.*")],
        )
        if not path:
            return

        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(
                    [
                        "job_id",
                        "bar_no",
                        "step_no",
                        "material",
                        "source",
                        "bar_length_mm",
                        "length_mm",
                        "shape",
                        "angle_left",
                        "angle_right",
                        "label",
                        "waste_mm",
                    ]
                )
                job_id = str(self._last_result_dict.get("job_id") or self.var_job.get() or DEFAULT_JOB_ID)
                for step in self._operator_steps(self._last_result_dict):
                    writer.writerow(
                        [
                            job_id,
                            step["bar_no"],
                            step["local_step"],
                            step["material"],
                            step["source"],
                            f'{float(step["bar_length_mm"]):g}',
                            f'{float(step["length_mm"]):g}',
                            step["shape"],
                            f'{float(step["angle_left"]):g}',
                            f'{float(step["angle_right"]):g}',
                            step["label"],
                            f'{float(step["waste_mm"]):g}',
                        ]
                    )
        except Exception as exc:
            messagebox.showerror("Karta operatora", f"Nie udało się zapisać CSV:\n{exc}")
            return

        messagebox.showinfo("Karta operatora", f"Zapisano:\n{path}")

    def _export_operator_card_html(self) -> None:
        if not self._last_result_dict:
            messagebox.showwarning("Karta operatora", "Najpierw oblicz albo wczytaj kalkulację.")
            return

        path = filedialog.asksaveasfilename(
            title="Eksport karty operatora HTML",
            defaultextension=".html",
            filetypes=[("HTML", "*.html"), ("Wszystkie pliki", "*.*")],
        )
        if not path:
            return

        text = self._operator_card_text(self._last_result_dict)
        safe = (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        html = f"""<!doctype html>
<html lang="pl">
<head>
  <meta charset="utf-8">
  <title>Ednor - Karta operatora</title>
  <style>
    body {{
      font-family: Consolas, monospace;
      margin: 24px;
      background: #fff;
      color: #111;
    }}
    pre {{
      font-size: 16px;
      line-height: 1.45;
      white-space: pre-wrap;
    }}
  </style>
</head>
<body>
<pre>{safe}</pre>
</body>
</html>
"""
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(html)
        except Exception as exc:
            messagebox.showerror("Karta operatora", f"Nie udało się zapisać HTML:\n{exc}")
            return

        messagebox.showinfo("Karta operatora", f"Zapisano:\n{path}")

    def _export_nc_preview(self) -> None:
        result = self._last_result_dict or {}
        groups = [
            (self._display_material(bar.get("material_id", "")), bar.get("source"),
             bar.get("bar_length_mm"), bar.get("cuts") or [])
            for bar in (result.get("bars_used") or [])
        ]
        try:
            html = render_nc_preview(
                result.get("job_id") or self.var_job.get(), groups,
                missing_count=len(result.get("missing") or []),
                machine_code=getattr(self, "_settings", {}).get(MACHINE_SETTING),
            )
        except ValueError as exc:
            messagebox.showwarning("Podgląd Android / Pi", str(exc))
            return
        path = filedialog.asksaveasfilename(
            title="Zapisz podgląd na Android / Raspberry Pi",
            initialfile="ednor-operator.html",
            defaultextension=".html", filetypes=[("HTML", "*.html")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(html)
        except OSError as exc:
            messagebox.showerror("Podgląd Android / Pi", str(exc))
            return
        messagebox.showinfo("Podgląd Android / Pi", f"Zapisano:\n{path}")

    def _build_cut_list(self, parent) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(2, weight=1)

        top = ttk.Frame(parent, style="Cut.Panel.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        top.columnconfigure(0, weight=1)
        ttk.Label(top, text="Lista do cięcia", style="Cut.Subtitle.TLabel").grid(row=0, column=0, sticky="w", padx=10, pady=(4, 2))

        # Własny wiersz oddziela zawijane przyciski od paska CSV.
        actions = ttk.Frame(top, style="Cut.TFrame")
        actions.grid(row=1, column=0, sticky="ew", padx=5, pady=(2, 4))
        self._cut_actions = actions
        top.bind("<Configure>", lambda _event: actions.after_idle(self._fit_cut_actions), add="+")
        ttk.Button(actions, text="+ DODAJ", command=self._add_cut_row_dialog, style="Cut.Red.TButton").pack(side="left", padx=3)
        ttk.Button(actions, text="Edytuj", command=self._edit_selected_cut, style="Cut.TButton").pack(side="left", padx=3)
        ttk.Button(actions, text="Duplikuj", command=self._duplicate_selected_cut, style="Cut.TButton").pack(side="left", padx=3)
        ttk.Button(actions, text="Sortuj ↓", command=self._sort_cuts_longest_first, style="Cut.TButton").pack(side="left", padx=3)
        ttk.Button(actions, text="Wyczyść", command=self._clear_cuts, style="Cut.TButton").pack(side="left", padx=3)
        ttk.Button(actions, text="Usuń", command=self._delete_selected_cut, style="Cut.TButton").pack(side="left", padx=3)

        self._fit_cut_actions = _wrap_toolbar(actions)
        self._toolbar_flows.append(self._fit_cut_actions)

        # Narzędzia CSV
        tools = ttk.Frame(parent, style="Cut.TFrame")
        tools.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self._cut_csv_tools = tools
        ttk.Button(tools, text="Import CSV", command=self._import_cuts_csv, style="Cut.TButton").pack(side="left", padx=(0, 6))
        ttk.Button(tools, text="Eksport CSV", command=self._export_cuts_csv, style="Cut.TButton").pack(side="left", padx=(0, 6))
        ttk.Label(
            tools,
            text="CSV: materiał, długość, kąty, ilość, opis, baza i szew",
            wraplength=320,
            style="Cut.Muted.TLabel",
        ).pack(side="left", padx=(8, 0))

        self._toolbar_flows.append(_wrap_toolbar(tools))

        self.tree_cuts = ttk.Treeview(
            parent,
            columns=CUT_COLUMNS,
            show="headings",
            selectmode="browse",
            height=7,
            style="Cut.Treeview",
        )
        self.tree_cuts.grid(row=2, column=0, sticky="nsew")

        labels = {
            "material": "Materiał ID",
            "length": "Długość",
            "angle_l": "Kąt L",
            "angle_r": "Kąt P",
            "qty": "Ilość",
            "label": "Opis",
            "length_datum": "Baza długości",
            "seam_edge": "Szew detalu",
        }
        widths = {
            "material": 170,
            "length": 85,
            "angle_l": 70,
            "angle_r": 70,
            "qty": 55,
            "label": 160,
            "length_datum": 135,
            "seam_edge": 173,
        }
        for col in CUT_COLUMNS:
            self.tree_cuts.heading(col, text=labels[col])
            self.tree_cuts.column(col, width=widths[col], anchor="w")

        scroll_x = ttk.Scrollbar(parent, orient="horizontal", command=self.tree_cuts.xview)
        scroll_x.grid(row=3, column=0, sticky="ew")
        self.tree_cuts.configure(xscrollcommand=scroll_x.set)
        self.part_angle_canvas = tk.Canvas(parent, height=96, width=1, bg=PANEL_BG, highlightthickness=0)
        self.part_angle_canvas.grid(row=4, column=0, sticky="ew", pady=(5, 0))
        self.part_angle_canvas.bind("<Configure>", self._refresh_part_angles)
        self.tree_cuts.bind("<<TreeviewSelect>>", self._refresh_part_angles, add="+")
        self.tree_cuts.bind("<Double-1>", lambda _e: self._edit_selected_cut())

    def _refresh_part_angles(self, _event=None):
        picked = self.tree_cuts.selection()
        values = self.tree_cuts.item(picked[0], "values") if picked else ()
        if len(values) >= 4:
            _draw_part_angles(self.part_angle_canvas, values[2], values[3], values[1],
                              values[6] if len(values) > 6 else "", values[7] if len(values) > 7 else "")
        else:
            _draw_part_angles(self.part_angle_canvas)

    def _build_result_and_preview(self, parent) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=1)

        self._right_nav = ttk.Frame(parent, style="Cut.TFrame")
        self._right_nav.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        self._right_nav.grid_remove()
        self._compact_right = False
        self._result_choice = 0
        for i, label in enumerate(("Wynik", "Rysunek sztang", "Karta operatora")):
            ttk.Button(self._right_nav, text=label, command=lambda idx=i: self._choose_result_pane(idx),
                       style="Cut.TButton").pack(side="left")
        self._toolbar_flows.append(_wrap_toolbar(self._right_nav))
        right_split = ttk.Panedwindow(parent, orient="vertical")
        right_split.grid(row=1, column=0, sticky="nsew")

        result_pane = ttk.Frame(right_split, style="Cut.TFrame")
        preview_pane = ttk.Frame(right_split, style="Cut.TFrame")
        operator_pane = ttk.Frame(right_split, style="Cut.TFrame")
        result_pane.columnconfigure(0, weight=1)
        result_pane.rowconfigure(1, weight=1)
        preview_pane.columnconfigure(0, weight=1)
        preview_pane.rowconfigure(0, weight=1)
        operator_pane.columnconfigure(0, weight=1)
        operator_pane.rowconfigure(0, weight=1)
        right_split.add(result_pane, weight=1)
        right_split.add(preview_pane, weight=2)
        right_split.add(operator_pane, weight=2)
        self._result_split = right_split
        self._result_panes = (result_pane, preview_pane, operator_pane)

        top = ttk.Frame(result_pane, style="Cut.Panel.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        ttk.Label(top, text="Wynik", style="Cut.Subtitle.TLabel").pack(side="left", padx=10, pady=8)

        ttk.Button(top, text="OBLICZ", command=self._calculate, style="Cut.Red.TButton").pack(side="right", padx=(6, 8))
        ttk.Button(
            top,
            text="Operator",
            command=self._open_operator_checklist_window,
            style="Cut.Red.TButton",
        ).pack(side="right", padx=(6, 6))
        ttk.Button(top, text="Zapisz wynik", command=self._save_last_result, style="Cut.TButton").pack(side="right")

        ttk.Button(top, text="Suma", command=self._open_result_summary, style="Cut.TButton").pack(side="right")
        self._toolbar_flows.append(_wrap_toolbar(top))

        self.tree_result = ttk.Treeview(
            result_pane,
            columns=RESULT_COLUMNS,
            show="headings",
            selectmode="browse",
            height=8,
            style="Cut.Treeview",
        )
        self.tree_result.grid(row=1, column=0, sticky="nsew")
        scroll_x = ttk.Scrollbar(result_pane, orient="horizontal", command=self.tree_result.xview)
        scroll_x.grid(row=2, column=0, sticky="ew")
        self.tree_result.configure(xscrollcommand=scroll_x.set)

        labels = {
            "bar": "Sztanga",
            "source": "Źródło",
            "material": "Materiał",
            "stock": "Długość [mm]",
            "cuts": "Cięcia [mm]",
            "used": "Zużyte [mm]",
            "waste": "Odpad [mm]",
            "usage": "Wykorzystanie [%]",
        }
        widths = {
            "bar": 80,
            "source": 80,
            "material": 120,
            "stock": 110,
            "cuts": 300,
            "used": 110,
            "waste": 110,
            "usage": 130,
        }
        for col in RESULT_COLUMNS:
            self.tree_result.heading(col, text=labels[col])
            anchor = "w" if col in {"material", "cuts"} else "center"
            self.tree_result.column(col, width=widths[col], anchor=anchor, stretch=(col in {"cuts", "material"}))

        self.tree_result.tag_configure("usage_good", foreground=GREEN)
        self.tree_result.tag_configure("usage_mid", foreground=YELLOW)
        self.tree_result.tag_configure("usage_bad", foreground=RED_HOT)

        preview_box = ttk.Frame(preview_pane, style="Cut.Panel.TFrame")
        preview_box.grid(row=0, column=0, sticky="nsew")
        preview_box.columnconfigure(0, weight=1)
        preview_box.rowconfigure(1, weight=1)

        ttk.Label(preview_box, text="Graficzny podgląd cięcia", style="Cut.Subtitle.TLabel").grid(row=0, column=0, sticky="w", padx=10, pady=(8, 0))

        self.canvas = tk.Canvas(
            preview_box,
            bg="#09090C",
            highlightthickness=1,
            highlightbackground=GRID,
        )
        self.canvas.grid(row=1, column=0, sticky="nsew", padx=(10, 0), pady=(8, 3))
        map_scroll = ttk.Scrollbar(preview_box, orient="vertical", command=self.canvas.yview)
        map_scroll.grid(row=1, column=1, sticky="ns", padx=(4, 8), pady=(8, 3))
        self.canvas.configure(yscrollcommand=map_scroll.set)
        self.canvas.bind("<Configure>", self._on_window_resize, add="+")
        self.var_map_detail = tk.StringVar(value="Skosy na schemacie są poglądowe. Kliknij detal, żeby zobaczyć oba kąty.")
        detail = ttk.Label(preview_box, textvariable=self.var_map_detail, style="Cut.Muted.TLabel",
                           justify="left")
        detail.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 5))
        detail.bind("<Configure>", lambda event: detail.configure(wraplength=max(80, event.width - 6)))
        self._map_font = Font(root=self.canvas, family="Segoe UI", size=9, weight="bold")

        self.txt_summary = tk.Text(
            result_pane,
            height=7,
            bg="#0D0D11",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            wrap="word",
            font=("Consolas", 10),
        )
        self.txt_summary.grid(row=3, column=0, sticky="ew", pady=(4, 0))
        summary_scroll = ttk.Scrollbar(result_pane, orient="vertical", command=self.txt_summary.yview)
        summary_scroll.grid(row=3, column=1, sticky="ns", pady=(4, 0))
        self.txt_summary.configure(yscrollcommand=summary_scroll.set)
        def fit_summary(event):
            if event.height < 210:
                self.txt_summary.grid_remove()
                summary_scroll.grid_remove()
            else:
                self.txt_summary.grid()
                summary_scroll.grid()
        result_pane.bind("<Configure>", fit_summary, add="+")



        operator_box = ttk.Frame(operator_pane, style="Cut.Panel.TFrame")
        operator_box.grid(row=0, column=0, sticky="nsew")
        operator_box.columnconfigure(0, weight=1)
        operator_box.rowconfigure(1, weight=1)

        operator_header = ttk.Frame(operator_box, style="Cut.Panel.TFrame")
        operator_header.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 0))
        ttk.Label(operator_header, text="Karta operatora", style="Cut.Subtitle.TLabel").pack(side="left")
        for label, command, style in (
            ("Otwórz", self._open_operator_checklist_window, "Cut.Red.TButton"),
            ("CSV", self._export_operator_card_csv, "Cut.TButton"),
            ("HTML", self._export_operator_card_html, "Cut.TButton"),
            ("Android / Pi", self._export_nc_preview, "Cut.TButton"),
        ):
            ttk.Button(operator_header, text=label, command=command, style=style).pack(side="left")
        self._toolbar_flows.append(_wrap_toolbar(operator_header))

        card_box = ttk.Frame(operator_box, style="Cut.TFrame")
        card_box.grid(row=1, column=0, sticky="nsew", padx=10, pady=10)
        card_box.columnconfigure(0, weight=1)
        card_box.rowconfigure(0, weight=1)
        card_scroll_y = ttk.Scrollbar(card_box, orient="vertical")
        card_scroll_x = ttk.Scrollbar(card_box, orient="horizontal")

        self.txt_operator_card = tk.Text(
            card_box,
            height=12,
            bg="#0D0D11",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            wrap="none",
            font=("Consolas", 12),
            yscrollcommand=card_scroll_y.set,
            xscrollcommand=card_scroll_x.set,
        )
        card_scroll_y.configure(command=self.txt_operator_card.yview)
        card_scroll_x.configure(command=self.txt_operator_card.xview)
        self.txt_operator_card.grid(row=0, column=0, sticky="nsew")
        card_scroll_y.grid(row=0, column=1, sticky="ns")
        card_scroll_x.grid(row=1, column=0, sticky="ew")

    def _open_result_summary(self):
        messagebox.showinfo("Podsumowanie rozkroju", self.txt_summary.get("1.0", "end").strip()
                            or "Najpierw kliknij OBLICZ.", parent=self)

    def _on_window_resize(self, _event=None) -> None:
        """Opóźnione przerysowanie preview po zmianie rozmiaru okna."""
        if self._resize_after_id:
            self.after_cancel(self._resize_after_id)
        self._resize_after_id = self.after(120, self._redraw_preview)

    def _redraw_preview(self) -> None:
        self._resize_after_id = None
        if self._last_result_dict:
            self._draw_preview(self._last_result_dict)

    def _build_calculations(self, parent) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=1)

        top = ttk.Frame(parent, style="Cut.Panel.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(10, 6))
        ttk.Label(top, text="Lista kalkulacji cięcia", style="Cut.Subtitle.TLabel").pack(side="left", padx=10, pady=8)
        ttk.Button(top, text="Odśwież", command=self._refresh_calculations, style="Cut.TButton").pack(side="right", padx=(6, 8))
        ttk.Button(top, text="Wczytaj", command=self._load_selected_calculation, style="Cut.TButton").pack(side="right")

        self.tree_calculations = ttk.Treeview(
            parent,
            columns=CALC_COLUMNS,
            show="headings",
            selectmode="browse",
            height=3,
            style="Cut.Treeview",
        )
        self.tree_calculations.grid(row=1, column=0, sticky="nsew")
        labels = {
            "id": "ID",
            "created": "Data",
            "status": "Status",
            "job": "Zlecenie",
            "bars": "Szt.",
            "usage": "%",
        }
        widths = {
            "id": 130,
            "created": 125,
            "status": 80,
            "job": 120,
            "bars": 45,
            "usage": 50,
        }
        for col in CALC_COLUMNS:
            self.tree_calculations.heading(col, text=labels[col])
            self.tree_calculations.column(col, width=widths[col], anchor="w")
        self.tree_calculations.bind("<Double-1>", lambda _e: self._load_selected_calculation())

    def _refresh_calculations(self) -> None:
        if not hasattr(self, "tree_calculations"):
            return
        for iid in self.tree_calculations.get_children():
            self.tree_calculations.delete(iid)
        for row in list_cutting_calculations():
            self.tree_calculations.insert(
                "",
                "end",
                values=(
                    row.get("calculation_id", ""),
                    row.get("created_at", ""),
                    row.get("status", ""),
                    row.get("job_id", ""),
                    row.get("bars_count", 0),
                    row.get("usage_percent", 0),
                ),
            )

    def _build_footer(self) -> None:
        footer = ttk.Frame(self, style="Cut.TFrame")
        footer.grid(row=2, column=0, sticky="ew", pady=(10, 0))

        self.var_stock_info = tk.StringVar(value="")
        ttk.Label(footer, textvariable=self.var_stock_info, wraplength=420, style="Cut.TLabel").pack(anchor="w")
        button_bar = ttk.Frame(footer, style="Cut.TFrame")
        button_bar.pack(fill="x")

        ttk.Button(
            button_bar,
            text="Akceptuj kalkulację / zdejmij stan",
            command=self._accept_last_result,
            style="Cut.Red.TButton",
        ).pack(side="right", padx=(6, 0))
        ttk.Button(
            button_bar,
            text="KARTA OPERATORA",
            command=self._open_operator_checklist_window,
            style="Cut.Red.TButton",
        ).pack(side="right", padx=(6, 0))
        ttk.Button(
            button_bar,
            text="Etykiety CSV",
            command=self._export_labels_csv,
            style="Cut.TButton",
        ).pack(side="right", padx=(6, 0))
        ttk.Button(
            button_bar,
            text="Raport HTML",
            command=self._export_html_report,
            style="Cut.TButton",
        ).pack(side="right", padx=(6, 0))
        ttk.Button(
            button_bar,
            text="Eksport CNC CSV",
            command=self._export_cnc_csv,
            style="Cut.TButton",
        ).pack(side="right", padx=(6, 0))

        ttk.Button(
            button_bar,
            text="Dodaj sztangę do stock_bars",
            command=self._add_stock_bar_dialog,
            style="Cut.Red.TButton",
        ).pack(side="right")

        ttk.Button(
            button_bar,
            text="Odśwież stan",
            command=self._refresh_stock_info,
            style="Cut.TButton",
        ).pack(side="right", padx=(0, 6))

        self._toolbar_flows.append(_wrap_toolbar(button_bar))

    def _insert_cut_row(
        self,
        material_id: str,
        length_mm: float,
        angle_left: float,
        angle_right: float,
        qty: int,
        label: str,
        length_datum: str = "",
        seam_edge: str = "",
    ) -> None:
        self.tree_cuts.insert(
            "",
            "end",
            values=(
                material_id,
                format_mm(float(length_mm)),
                f"{clamp_saw_angle(float(angle_left)):g}",
                f"{clamp_saw_angle(float(angle_right)):g}",
                str(int(qty)),
                label,
                length_datum_label(length_datum),
                seam_edge_label(seam_edge),
            ),
        )
        if material_id:
            self._remember_last_material(material_id)

        self._last_cut_length_mm = float(length_mm)
        self._last_cut_angle_left = float(angle_left)
        self._last_cut_angle_right = float(angle_right)
        update_cutting_setting("last_cut_length_mm", self._last_cut_length_mm)
        update_cutting_setting("last_cut_angle_left", self._last_cut_angle_left)
        update_cutting_setting("last_cut_angle_right", self._last_cut_angle_right)

    def _remember_last_material(self, material_id: str) -> None:
        material_id = str(material_id or "").strip()
        if not material_id:
            return
        self._settings["last_material_id"] = material_id
        update_cutting_setting("last_material_id", material_id)

    def _sort_cuts_longest_first(self) -> None:
        """Sortuje listę cięć malejąco po długości, zachowując wartości wierszy."""
        rows = []
        for iid in self.tree_cuts.get_children():
            values = self.tree_cuts.item(iid, "values")
            try:
                length = parse_length_to_mm(str(values[1]))
            except Exception:
                length = 0.0
            rows.append((length, values))

        if not rows:
            return

        rows.sort(key=lambda row: row[0], reverse=True)

        for iid in self.tree_cuts.get_children():
            self.tree_cuts.delete(iid)

        for _length, values in rows:
            self.tree_cuts.insert("", "end", values=values)

    def _required_material_mm(self, items: List[CutItem]) -> Dict[str, float]:
        required: Dict[str, float] = {}
        for item in items:
            required[item.material_id] = required.get(item.material_id, 0.0) + float(item.length_mm) * int(item.qty)
        return required

    def _available_material_mm(self) -> Dict[str, float]:
        available: Dict[str, float] = {}
        for bar in load_stock_bars():
            available[bar.material_id] = available.get(bar.material_id, 0.0) + float(bar.length_mm) * int(bar.qty)
        return available

    def _warn_if_stock_shortage(self, items: List[CutItem]) -> bool:
        """Prosta walidacja przed obliczeniem: długość wymagana vs dostępna.

        To nie zastępuje optymalizatora, ale szybko łapie oczywiste braki.
        """
        required = self._required_material_mm(items)
        available = self._available_material_mm()
        shortages = []
        ok_lines = []

        for material_id, req_mm in sorted(required.items()):
            av_mm = available.get(material_id, 0.0)
            display = self._display_material(material_id)
            if av_mm + 0.001 < req_mm:
                shortages.append(f"- {display}: potrzeba {format_mm(req_mm)}, dostępne {format_mm(av_mm)}")
            else:
                ok_lines.append(f"- {display}: potrzeba {format_mm(req_mm)}, dostępne {format_mm(av_mm)}")

        if not shortages:
            return True

        msg = (
            "Wykryto możliwy brak materiału:\n\n"
            + "\n".join(shortages)
            + "\n\nTo jest kontrola orientacyjna. Optymalizator i tak może próbować liczyć.\n"
            "Kontynuować obliczenie?"
        )
        return messagebox.askyesno("Brak materiału", msg)

    def _apply_tablet_mode(self) -> None:
        style = ttk.Style(self.winfo_toplevel())
        if self.var_tablet.get():
            style.configure("Cut.Treeview", rowheight=42, font=("Segoe UI", 14))
            style.configure("Cut.Treeview.Heading", font=("Segoe UI", 13, "bold"), padding=(8, 8))
            style.configure("Cut.TButton", font=("Segoe UI", 13), padding=(14, 9))
            style.configure("Cut.Red.TButton", font=("Segoe UI", 13, "bold"), padding=(16, 10))
            style.configure("Cut.TLabel", font=("Segoe UI", 12))
        else:
            style.configure("Cut.Treeview", rowheight=30, font=("Segoe UI", 10))
            style.configure("Cut.Treeview.Heading", font=("Segoe UI", 10, "bold"), padding=(6, 6))
            style.configure("Cut.TButton", font=("Segoe UI", 10), padding=(10, 6))
            style.configure("Cut.Red.TButton", font=("Segoe UI", 10, "bold"), padding=(12, 7))
            style.configure("Cut.TLabel", font=("Segoe UI", 10))
        for flow in self._toolbar_flows:
            self.after_idle(flow)

    def _selected_material_id(self) -> str:
        sel = getattr(self, "tree_materials", None).selection() if hasattr(self, "tree_materials") else []
        if sel and hasattr(self, "_material_label_to_id"):
            return sel[0]
        last_mid = str(self._settings.get("last_material_id", "")).strip()
        if last_mid:
            return last_mid
        return self._materials[0]["material_id"] if self._materials else ""

    def _get_material_row(self, material_id: str) -> Optional[Dict[str, Any]]:
        for row in self._materials:
            if str(row.get("material_id", "")).strip() == material_id:
                return row
        return None

    def _add_material_dialog(self) -> None:
        dialog = _MaterialDialog(self)
        self.wait_window(dialog.win)
        if dialog.result:
            try:
                upsert_material(dialog.result)
            except Exception as exc:
                messagebox.showerror("Surowiec", f"Nie udało się zapisać surowca:\n{exc}")
                return
            self._refresh_materials()
            self._refresh_stock_info()

    def _edit_selected_material(self) -> None:
        material_id = self._selected_material_id()
        row = self._get_material_row(material_id)
        if not row:
            return
        dialog = _MaterialDialog(self, row)
        self.wait_window(dialog.win)
        if dialog.result:
            try:
                upsert_material(dialog.result)
            except Exception as exc:
                messagebox.showerror("Surowiec", f"Nie udało się zapisać surowca:\n{exc}")
                return
            self._refresh_materials()
            self._refresh_stock_info()

    def _delete_selected_material(self) -> None:
        material_id = self._selected_material_id()
        if not material_id:
            messagebox.showwarning("Surowiec", "Wybierz surowiec do usunięcia.")
            return
        row = self._get_material_row(material_id)
        label = str(row.get("display_name") or row.get("nazwa") or material_id) if row else material_id
        ok = messagebox.askyesno(
            "Usuń surowiec",
            f"Ukryć surowiec z listy?\n\n{label}\n\nHistoria transportów i kalkulacji zostanie zachowana.",
        )
        if not ok:
            return
        try:
            deactivate_material(material_id)
        except Exception as exc:
            messagebox.showerror("Surowiec", f"Nie udało się usunąć surowca:\n{exc}")
            return
        self._refresh_materials()
        self._refresh_stock_info()

    def _add_transport_dialog(self) -> None:
        self._refresh_materials()
        if not self._materials:
            messagebox.showwarning("Transport", "Najpierw dodaj przynajmniej jeden surowiec.")
            return
        dialog = _TransportDialog(self)
        self.wait_window(dialog.win)
        if not dialog.result:
            return
        transport = save_transport(dialog.result)
        self._refresh_materials()
        self._refresh_stock_info()
        self._refresh_stock_table_if_exists()
        self._refresh_transports_table_if_exists()
        messagebox.showinfo("Transport", f"Zapisano transport:\n{transport.get('transport_id')}")

    def _refresh_transports_table_if_exists(self) -> None:
        refresh = getattr(self, "_refresh_transports_table", None)
        if callable(refresh):
            refresh()

    def _read_cut_items(self) -> List[CutItem]:
        items: List[CutItem] = []
        for iid in self.tree_cuts.get_children():
            values = self.tree_cuts.item(iid, "values")
            try:
                items.append(
                    CutItem(
                        material_id=str(values[0]).strip(),
                        length_mm=parse_length_to_mm(str(values[1])),
                        angle_left=validate_saw_angle(float(str(values[2]).replace(",", "."))),
                        angle_right=validate_saw_angle(float(str(values[3]).replace(",", "."))),
                        qty=int(values[4]),
                        label=str(values[5]).strip(),
                        length_datum=normalize_length_datum(values[6] if len(values) > 6 else ""),
                        seam_edge=normalize_seam_edge(values[7] if len(values) > 7 else ""),
                    )
                )
            except Exception:
                continue
        return items

    def _validate_angles_or_warn(self, items: List[CutItem]) -> bool:
        for item in items:
            validate_saw_angle(item.angle_left)
            validate_saw_angle(item.angle_right)
        return True

    def _calculate(self) -> None:
        items = self._read_cut_items()
        if not items:
            messagebox.showwarning("Rozkrój", "Brak poprawnych pozycji do cięcia.")
            return

        try:
            self._validate_angles_or_warn(items)
        except Exception as exc:
            messagebox.showerror("Rozkrój", f"{exc}\n\nPiła obsługuje tylko kąty -60° do 60°.")
            return

        if not self._warn_if_stock_shortage(items):
            return

        stock = load_stock_bars()
        if not stock:
            messagebox.showwarning(
                "Rozkrój",
                "Brak sztang/odpadów w data/magazyn/stock_bars.json.\n"
                "Dodaj sztangę przyciskiem na dole.",
            )
            return
        if not self._check_long_stock(stock, items):
            return

        try:
            saw_kerf = float(self.var_kerf.get().replace(",", "."))
            min_offcut = float(self.var_min_offcut.get().replace(",", "."))
        except Exception:
            messagebox.showerror("Rozkrój", "Rzaz i minimalny odpad muszą być liczbami.")
            return

        strategy_key = strategy_label_to_key(self.var_strategy.get())
        result = optimize_cutting(
            job_id=self.var_job.get().strip() or DEFAULT_JOB_ID,
            items=items,
            stock_bars=stock,
            saw_kerf_mm=saw_kerf,
            min_reusable_offcut_mm=min_offcut,
            strategy=strategy_key,
        )
        self._last_result = result
        self._last_result_dict = result.to_dict()
        self._render_result(self._last_result_dict)
        if self._compact_cutting:
            self._choose_cutting_pane(1)
            self._choose_result_pane(0)
        calc_id = self.var_job.get().strip() or f"KALK-{int(__import__('time').time())}"
        self._last_result_dict["status"] = "draft"
        self._last_result_dict["calculation_id"] = calc_id

        payload = {
            "job_id": self.var_job.get().strip() or DEFAULT_JOB_ID,
            "saw_kerf_mm": saw_kerf,
            "min_reusable_offcut_mm": min_offcut,
            "strategy": strategy_key,
            "items": [item.to_dict() for item in items],
        }
        try:
            save_cut_job(payload["job_id"], payload)
            save_cutting_calculation(payload["job_id"], payload, self._last_result_dict)
            self._refresh_calculations()
        except Exception:
            pass

    def _render_result(self, data: Dict[str, Any]) -> None:
        for iid in self.tree_result.get_children():
            self.tree_result.delete(iid)

        def _usage_tag(value: float) -> str:
            if value >= 85:
                return "usage_good"
            if value >= 70:
                return "usage_mid"
            return "usage_bad"

        for idx, bar in enumerate(data.get("bars_used", []), start=1):
            cuts_txt = self._bar_cuts_text(bar)
            used = float(bar.get("used_mm", 0) or 0)
            length = float(bar.get("bar_length_mm", 0) or 0)
            usage_val = (used / length * 100) if length else 0.0
            usage = f"{usage_val:.1f}%" if length else "-"
            self.tree_result.insert(
                "",
                "end",
                values=(
                    f'{idx}. {bar.get("material_id", "")} / {format_mm(length)}',
                    bar.get("source", ""),
                    cuts_txt,
                    format_mm(float(bar.get("waste_mm", 0) or 0)),
                    usage,
                ),
                tags=(_usage_tag(usage_val),),
            )

        self.var_map_detail.set("Skosy na schemacie są poglądowe. Kliknij detal, żeby zobaczyć oba kąty.")
        self._draw_preview(data)
        self._render_operator_card(data)
        self._render_summary(data)

    def _bar_cuts_text(self, bar: Dict[str, Any]) -> str:
        cuts = bar.get("cuts", [])
        chunks = []
        for cut in cuts:
            chunks.append(
                _cut_text(
                    cut.get("length_mm", 0),
                    cut.get("angle_left", 0),
                    cut.get("angle_right", 0),
                )
            )
        waste = float(bar.get("waste_mm", 0) or 0)
        if waste > 0:
            chunks.append(f"odpad {format_mm(waste)}")
        return " -- ".join(chunks)

    def _render_summary(self, data: Dict[str, Any]) -> None:
        summary = data.get("summary", {})
        missing = data.get("missing", [])
        strategy = strategy_label_to_key(str(data.get("strategy") or self.var_strategy.get() or "balanced"))
        strategy_txt = STRATEGY_LABELS.get(strategy, strategy)
        lines = [
            "PODSUMOWANIE",
            "------------",
            f"Strategia:            {strategy_txt}",
            f"Sztang użytych:       {summary.get('bars_count', 0)}",
            f"Materiał łącznie:     {format_mm(float(summary.get('total_length_mm', 0) or 0))}",
            f"Zużycie:              {format_mm(float(summary.get('total_used_mm', 0) or 0))}",
            f"Odpad:                {format_mm(float(summary.get('total_waste_mm', 0) or 0))}",
            f"Wykorzystanie:        {summary.get('usage_percent', 0)}%",
        ]
        profile = get_machine_profile(self._settings.get(MACHINE_SETTING))
        if profile.saw_limits or profile.rotary:
            lines.insert(2, f"Podgląd maszyny: {profile.label}")
        if profile.rotary:
            lines.insert(3, "Obrotnica: podgląd detali, bez sprawdzania skosów i generowania ścieżki.")
        elif profile.saw_limits:
            issues = list(machine_angle_issues(profile, data))
            lines.insert(3, f"Kontrola kątów: {len(issues)} ostrzeżeń. To nie jest zatwierdzenie wykonalności.")
            for bar_no, part_no, side, angle, status in issues[:8]:
                problem = f"{angle}° poza zakresem" if status == "outside" else "nieprawidłowy kąt"
                lines.append(f"Sztanga {bar_no} · detal {part_no} · {side}: {problem}.")
            if len(issues) > 8:
                lines.append("Pełna lista ostrzeżeń w podglądzie Android / Pi.")
        if missing:
            lines.append("")
            lines.append("BRAKI")
            lines.append("-----")
            for row in missing:
                lines.append(
                    f"- {row.get('material_id')} / {format_mm(float(row.get('length_mm', 0) or 0))} / {row.get('label', '')}"
                )

        self.txt_summary.configure(state="normal")
        self.txt_summary.delete("1.0", "end")
        self.txt_summary.insert("1.0", "\n".join(lines))
        self.txt_summary.configure(state="disabled")

    def _draw_preview(self, data: Dict[str, Any]) -> None:
        canvas = self.canvas
        canvas.delete("all")
        bars = data.get("bars_used") or []
        width = max(60, canvas.winfo_width())
        left, right = 12, 12
        usable_w = width - left - right
        font = self._map_font
        line_height = font.metrics("linespace")
        row_h = max(83, 3 * line_height + 22)
        needed_height = 10 + max(1, len(bars)) * row_h
        canvas.configure(scrollregion=(0, 0, width, needed_height))
        if not bars:
            canvas.create_text(12, 14, text="Brak wyniku. Kliknij OBLICZ.", anchor="nw", fill=MUTED)
            return
        kerf = max(0.0, float(data.get("saw_kerf_mm", 0) or 0))

        def signed_angle(angle):
            return "0°" if angle == 0 else f"{angle:+g}°".replace("-", "−")

        def fitted(text, room):
            if font.measure(text) <= room:
                return text
            if font.measure("…") > room:
                return ""
            while text and font.measure(text + "…") > room:
                text = text[:-1]
            return text + "…"

        for idx, bar in enumerate(bars, 1):
            bar_len = float(bar.get("bar_length_mm", 0) or 0)
            if bar_len <= 0:
                continue
            y = 11 + (idx - 1) * row_h
            x0, x1 = left, width - right
            bar_y0 = y + max(23, line_height + 5)
            bar_y1 = bar_y0 + max(26, line_height + 3)
            material = str(bar.get("material_id", ""))
            title = f"Sztanga {idx} · {material} · {bar_len:g} mm"
            usage = float(bar.get("used_mm", 0) or 0) / bar_len * 100
            percent = f"{usage:.1f}%"
            canvas.create_text(x0, y + 6, anchor="w", fill=TEXT, font=font,
                               text=fitted(title, usable_w - font.measure(percent) - 12), tags="bar_label")
            canvas.create_text(x1, y + 6, anchor="e", fill=GREEN if usage >= 80 else YELLOW,
                               font=font, text=percent, tags="bar_usage")
            canvas.create_rectangle(x0, bar_y0, x1, bar_y1, fill="#25252F", outline=GRID)
            cursor = x0
            cuts = bar.get("cuts") or []
            segments, part_rows = [], []
            for part_no, cut in enumerate(cuts, 1):
                length = float(cut.get("length_mm", 0) or 0)
                if length <= 0 or cursor >= x1:
                    continue
                seg_end = min(x1, cursor + usable_w * length / bar_len)
                edge_left = float(cut.get("angle_left", 0) or 0)
                edge_right = float(cut.get("angle_right", 0) or 0)
                segments.append((cursor, seg_end, edge_left, edge_right))
                part_rows.append((part_no, cut, length))
                cursor = seg_end
                if part_no < len(cuts):
                    cursor += usable_w * kerf / bar_len

            outlines = strip_outlines(segments, bar_y0, bar_y1)
            for (start, end, edge_left, edge_right), (part_no, cut, length), outline in zip(segments, part_rows, outlines):
                span = end - start
                center = (start + end) / 2
                angle_left, angle_right = signed_angle(edge_left), signed_angle(edge_right)
                length_txt = f"{length:g} mm"
                angles = f"L/P {angle_left}" if edge_left == edge_right else f"L {angle_left} · P {angle_right}"
                tag = f"map_{idx}_{part_no}"
                canvas.create_polygon(*outline, fill="#391A22", outline=RED, width=1, tags=(tag, "map_part"))
                if font.measure(length_txt) + 10 <= span:
                    canvas.create_text(center, (bar_y0 + bar_y1) / 2, text=length_txt, fill=TEXT,
                                       font=font, tags=(tag, "map_length"))
                if font.measure(angles) + 10 <= span:
                    canvas.create_text(center, bar_y1 + max(13, line_height // 2 + 5), text=angles, fill="#FFD4D7",
                                       font=font, tags=(tag, "map_angle"))
                datum = normalize_length_datum(cut.get("length_datum"))
                description = f"Sztanga {idx} · detal {part_no} · {length_txt} · L {angle_left} · P {angle_right}"
                if datum:
                    description += f" · {length_datum_label(datum)}"
                if normalize_seam_edge(cut.get("seam_edge")):
                    description += f' · Szew: {seam_edge_label(cut.get("seam_edge"))}'
                canvas.tag_bind(tag, "<Button-1>", lambda _event, msg=description: self.var_map_detail.set(msg))

            waste = float(bar.get("waste_mm", 0) or 0)
            if waste > 0 and cursor < x1:
                waste_label = f"Odpad {waste:g} mm"
                if font.measure(waste_label) + 10 <= x1 - cursor:
                    canvas.create_text((cursor + x1) / 2, (bar_y0 + bar_y1) / 2, text=waste_label,
                                       font=font, fill=YELLOW, tags=(f"map_unused_{idx}", "map_waste"))
                canvas.create_rectangle(cursor, bar_y0, x1, bar_y1, outline=GRID, tags=(f"map_unused_{idx}", "map_waste"))
                canvas.tag_bind(f"map_unused_{idx}", "<Button-1>",
                                lambda _event, msg=f"Sztanga {idx} · {waste_label}": self.var_map_detail.set(msg))

    def _save_last_result(self) -> None:
        if self._last_result is None:
            messagebox.showwarning("Rozkrój", "Najpierw kliknij OBLICZ.")
            return
        data = self._last_result.to_dict()
        try:
            path = save_cut_result(data.get("job_id", "ROZKROJ"), data)
        except Exception as exc:
            messagebox.showerror("Rozkrój", f"Nie udało się zapisać wyniku:\n{exc}")
            return
        messagebox.showinfo("Rozkrój", f"Zapisano wynik:\n{path}")

    def _refresh_stock_info(self) -> None:
        stock = load_stock_bars()
        by_mat: Dict[str, int] = {}
        by_len: Dict[str, List[str]] = {}
        for bar in stock:
            by_mat[bar.material_id] = by_mat.get(bar.material_id, 0) + int(bar.qty)
            by_len.setdefault(bar.material_id, []).append(f"{format_mm(bar.length_mm)} x{bar.qty}")

        if not by_mat:
            self.var_stock_info.set("Brak danych stock_bars.json — dodaj pierwszą sztangę.")
            return

        chunks = []
        for mat in sorted(by_mat):
            chunks.append(f"{mat}: {', '.join(by_len.get(mat, []))}")
        self.var_stock_info.set("STAN: " + " | ".join(chunks))

    def _display_material(self, material_id: str) -> str:
        """Czytelna nazwa surowca bez technicznego ID, jeśli istnieje w bazie."""
        for row in getattr(self, "_materials", []):
            if str(row.get("material_id", "")).strip() == str(material_id).strip():
                return str(row.get("display_name") or row.get("nazwa") or material_id)
        return str(material_id)

    def _delete_selected_cut(self) -> None:
        sel = self.tree_cuts.selection()
        if not sel:
            return
        self.tree_cuts.delete(sel[0])

    def _clear_cuts(self) -> None:
        if not self.tree_cuts.get_children():
            return
        if messagebox.askyesno("Wyczyść listę", "Na pewno wyczyścić całą listę cięć?"):
            for iid in self.tree_cuts.get_children():
                self.tree_cuts.delete(iid)
            messagebox.showinfo("Wyczyść listę", "Lista cięć została wyczyszczona.")

    def _duplicate_selected_cut(self) -> None:
        sel = self.tree_cuts.selection()
        if not sel:
            messagebox.showinfo("Rozkrój", "Zaznacz pozycję do zduplikowania.")
            return
        values = list(self.tree_cuts.item(sel[0], "values"))
        if not values:
            return
        self.tree_cuts.insert("", "end", values=values)
        self._remember_last_material(str(values[0]))

    def _cut_rows_for_csv(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for iid in self.tree_cuts.get_children():
            values = self.tree_cuts.item(iid, "values")
            if not values:
                continue
            try:
                rows.append(
                    {
                        "material_id": str(values[0]).strip(),
                        "length_mm": f"{parse_length_to_mm(str(values[1])):g}",
                        "angle_left": str(values[2]),
                        "angle_right": str(values[3]),
                        "qty": str(values[4]),
                        "label": str(values[5]) if len(values) > 5 else "",
                        "length_datum": normalize_length_datum(values[6] if len(values) > 6 else ""),
                        "seam_edge": normalize_seam_edge(values[7] if len(values) > 7 else ""),
                    }
                )
            except Exception:
                continue
        return rows

    def _import_cuts_csv(self) -> None:
        path = filedialog.askopenfilename(
            title="Import listy cięć CSV",
            filetypes=[("CSV", "*.csv"), ("Wszystkie pliki", "*.*")],
        )
        if not path:
            return
        imported = 0
        try:
            with open(path, "r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                for row in reader:
                    material_id = str(row.get("material_id") or row.get("material") or "").strip()
                    length_raw = row.get("length_mm") or row.get("length") or row.get("dlugosc") or ""
                    angle_l = row.get("angle_left") or row.get("angle_l") or row.get("kat_l") or 0
                    angle_r = row.get("angle_right") or row.get("angle_r") or row.get("kat_p") or 0
                    qty = row.get("qty") or row.get("ilosc") or 1
                    label = row.get("label") or row.get("opis") or ""
                    length_mm = parse_length_to_mm(str(length_raw))
                    a_l = validate_saw_angle(float(str(angle_l).replace(",", ".")))
                    a_r = validate_saw_angle(float(str(angle_r).replace(",", ".")))
                    self._insert_cut_row(material_id, length_mm, a_l, a_r, int(qty), str(label),
                                         row.get("length_datum") or "", row.get("seam_edge") or "")
                    imported += 1
        except Exception as exc:
            messagebox.showerror("Import CSV", f"Nie udało się zaimportować CSV:\n{exc}")
            return
        messagebox.showinfo("Import CSV", f"Zaimportowano pozycji: {imported}")

    def _export_cuts_csv(self) -> None:
        rows = self._cut_rows_for_csv()
        if not rows:
            messagebox.showinfo("Eksport CSV", "Brak pozycji do eksportu.")
            return
        path = filedialog.asksaveasfilename(
            title="Eksport listy cięć CSV",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=["material_id", "length_mm", "angle_left", "angle_right", "qty", "label", "length_datum", "seam_edge"],
                )
                writer.writeheader()
                writer.writerows(rows)
        except Exception as exc:
            messagebox.showerror("Eksport CSV", f"Nie udało się zapisać CSV:\n{exc}")
            return
        messagebox.showinfo("Eksport CSV", f"Zapisano:\n{path}")


    def _export_cnc_csv(self) -> None:
        if not self._last_result_dict:
            messagebox.showwarning("Eksport CNC CSV", "Najpierw oblicz albo wczytaj kalkulację.")
            return

        path = filedialog.asksaveasfilename(
            title="Eksport CNC CSV",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv"), ("Wszystkie pliki", "*.*")],
        )
        if not path:
            return

        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["job_id","bar_no","material_id","bar_source","bar_length_mm","length_mm","angle_left","angle_right","qty","label"])
                for bar_no, bar in enumerate(self._last_result_dict.get("bars_used", []), start=1):
                    for cut in bar.get("cuts", []):
                        writer.writerow([self.var_job.get(),bar_no,bar.get("material_id", ""),bar.get("source", ""),bar.get("bar_length_mm", ""),cut.get("length_mm", ""),float(cut.get("angle_left", 0) or 0),float(cut.get("angle_right", 0) or 0),1,cut.get("label", "")])
        except Exception as exc:
            messagebox.showerror("Eksport CNC CSV", f"Nie udało się zapisać CNC CSV:\n{exc}")
            return

        messagebox.showinfo("Eksport CNC CSV", f"Zapisano:\n{path}")

    def _edit_selected_cut(self) -> None:
        sel = self.tree_cuts.selection()
        if not sel:
            return
        values = self.tree_cuts.item(sel[0], "values")
        raw_length = str(values[1])
        raw_mm = raw_length.split("mm", 1)[0].strip()
        try:
            length_mm = float(raw_mm)
        except Exception:
            messagebox.showerror("Błąd", f"Nieprawidłowa długość:\n{values[1]}")
            return

        data = {
            "material_id": values[0],
            "length_mm": length_mm,
            "angle_left": values[2],
            "angle_right": values[3],
            "qty": values[4],
            "label": values[5],
            "length_datum": values[6] if len(values) > 6 else "",
            "seam_edge": values[7] if len(values) > 7 else "",
        }
        dialog = _CutRowDialog(self, data)
        self.wait_window(dialog.win)
        if dialog.result:
            self.tree_cuts.item(
                sel[0],
                values=(
                    dialog.result["material_id"],
                    format_mm(dialog.result["length_mm"]),
                    f'{dialog.result["angle_left"]:g}',
                    f'{dialog.result["angle_right"]:g}',
                    str(int(dialog.result["qty"])),
                    dialog.result["label"],
                    length_datum_label(dialog.result["length_datum"]),
                    seam_edge_label(dialog.result["seam_edge"]),
                ),
            )
            self._remember_last_material(dialog.result["material_id"])
            self._refresh_part_angles()

    def _add_cut_row_dialog(self) -> None:
        dialog = _CutRowDialog(self, {"material_id": self._selected_material_id()})
        self.wait_window(dialog.win)
        if dialog.result:
            self._insert_cut_row(**dialog.result)

    def _add_stock_bar_dialog(self, material_id=None) -> None:
        material_id = material_id or self._selected_material_id()
        row = self._get_material_row(material_id) or {}
        dialog = _StockBarDialog(self, material_id=material_id,
                                 name=row.get("nazwa", ""),
                                 length_mm=row.get("domyslna_dlugosc_mm") or self._settings.get("default_bar_length_mm") or 6000)
        self.wait_window(dialog.win)
        if not dialog.result:
            return
        try:
            add_stock_bar(**dialog.result)
        except Exception as exc:
            messagebox.showerror("Rozkrój", f"Nie udało się dodać sztangi:\n{exc}")
            return
        self._refresh_stock_info()
        self._refresh_materials()
        self._refresh_stock_table_if_exists()

    def _accept_last_result(self) -> None:
        if not self._last_result_dict:
            messagebox.showwarning("Rozkrój", "Najpierw oblicz albo wczytaj kalkulację.")
            return
        if self._last_result_dict.get("accepted_at"):
            messagebox.showinfo("Rozkrój", "Ta kalkulacja jest już zaakceptowana.")
            return
        job_id = self._last_result_dict.get("calculation_id") or self._last_result_dict.get("job_id") or self.var_job.get()
        if not messagebox.askyesno(
            "Akceptuj kalkulację",
            "Zaakceptować kalkulację i zmniejszyć stan surowców w magazynie?\n\n"
            "Tej operacji na razie nie cofamy automatycznie.",
        ):
            return
        try:
            accept_cutting_calculation(job_id, self._last_result_dict)
        except Exception as exc:
            messagebox.showerror("Rozkrój", f"Nie udało się zaakceptować kalkulacji:\n{exc}")
            return
        messagebox.showinfo("Rozkrój", "Zaakceptowano kalkulację. Magazyn i odpady zaktualizowane przez core.")
        self._render_result(self._last_result_dict)
        self._refresh_stock_info()
        self._refresh_materials()
        self._refresh_calculations()

    def _export_labels_csv(self) -> None:
        if not self._last_result_dict:
            messagebox.showwarning("Etykiety CSV", "Najpierw oblicz albo wczytaj kalkulację.")
            return

        path = filedialog.asksaveasfilename(
            title="Eksport etykiet CSV",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv"), ("Wszystkie pliki", "*.*")],
        )
        if not path:
            return

        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["job", "material", "length_mm", "angle_left", "angle_right", "label"])
                for bar in self._last_result_dict.get("bars_used", []):
                    for cut in bar.get("cuts", []):
                        writer.writerow(
                            [
                                self.var_job.get(),
                                bar.get("material_id", ""),
                                cut.get("length_mm", ""),
                                cut.get("angle_left", ""),
                                cut.get("angle_right", ""),
                                cut.get("label", ""),
                            ]
                        )
        except Exception as exc:
            messagebox.showerror("Etykiety CSV", f"Nie udało się zapisać etykiet:\n{exc}")
            return

        messagebox.showinfo("Etykiety CSV", f"Zapisano:\n{path}")

    def _export_html_report(self) -> None:
        if not self._last_result_dict:
            messagebox.showwarning("Raport HTML", "Najpierw oblicz albo wczytaj kalkulację.")
            return

        path = filedialog.asksaveasfilename(
            title="Eksport raportu HTML",
            defaultextension=".html",
            filetypes=[("HTML", "*.html"), ("Wszystkie pliki", "*.*")],
        )
        if not path:
            return

        try:
            html = generate_cutting_report_html(self._last_result_dict)
            with open(path, "w", encoding="utf-8") as f:
                f.write(html)
        except Exception as exc:
            messagebox.showerror("Raport HTML", f"Nie udało się zapisać raportu:\n{exc}")
            return

        messagebox.showinfo("Raport HTML", f"Zapisano:\n{path}")

    def _operator_progress_dict(self) -> Dict[str, bool]:
        if not self._last_result_dict:
            return {}
        progress = self._last_result_dict.setdefault("operator_progress", {})
        if not isinstance(progress, dict):
            progress = {}
            self._last_result_dict["operator_progress"] = progress
        return progress

    def _save_operator_progress(self) -> None:
        if not self._last_result_dict:
            return
        job_id = str(self._last_result_dict.get("job_id") or self.var_job.get() or DEFAULT_JOB_ID).strip()
        if not job_id:
            job_id = DEFAULT_JOB_ID
        try:
            save_cut_result(job_id, self._last_result_dict)
        except Exception:
            pass

    def _operator_progress_summary(self, data: Optional[Dict[str, Any]] = None) -> str:
        data = data or self._last_result_dict or {}
        progress = data.get("operator_progress", {})
        if not isinstance(progress, dict):
            progress = {}
        total = 0
        for bar in data.get("bars_used", []) or []:
            total += len(bar.get("cuts", []) or [])
        done = sum(1 for value in progress.values() if bool(value))
        return f"Postęp operatora: {done} / {total} ucięte"

    def _open_operator_checklist_window(self) -> None:
        if not self._last_result_dict:
            messagebox.showwarning("Karta operatora", "Najpierw oblicz rozkrój.")
            return
        _OperatorChecklistWindow(self)

    def _load_selected_calculation(self) -> None:
        sel = self.tree_calculations.selection()
        if not sel:
            return
        values = self.tree_calculations.item(sel[0], "values")
        calc_id = str(values[0]).strip()
        data = load_cutting_calculation(calc_id)
        result = data.get("result") if isinstance(data.get("result"), dict) else {}
        job = data.get("job") if isinstance(data.get("job"), dict) else {}
        if not result:
            return
        self.var_job.set(str(job.get("job_id") or result.get("job_id") or calc_id))
        if result.get("strategy"):
            key = strategy_label_to_key(str(result.get("strategy")))
            self.var_strategy.set(STRATEGY_LABELS.get(key, key))
        self._last_result_dict = result
        self._render_result(result)
        self._render_operator_card(result)

    def _show_paths(self) -> None:
        paths = get_cutting_debug_paths()
        messagebox.showinfo(
            "Ścieżki rozkroju",
            "\n".join([f"{key}: {value}" for key, value in paths.items()]),
        )


class _MaterialDialog:
    def __init__(self, parent, row: Optional[Dict[str, Any]] = None):
        row = row or {}
        self.result = None
        self.win = tk.Toplevel(parent)
        self.win.title("Surowiec")
        self.win.transient(parent.winfo_toplevel())
        self.win.grab_set()
        _apply_cutting_theme(self.win)
        _setup_dialog_window(self.win, DEFAULT_MATERIAL_DIALOG_GEOMETRY, (560, 460))

        self._material_id = str(row.get("material_id", "")).strip()
        self.v_typ = tk.StringVar(value=str(row.get("typ", "profil") or "profil"))

        wymiary = row.get("wymiary") if isinstance(row.get("wymiary"), dict) else {}
        rozmiar = str(row.get("rozmiar", "") or "").strip()
        parsed = self._parse_existing_dims(str(row.get("typ", "profil")), rozmiar)

        self.v_a = tk.StringVar(value=str(wymiary.get("a", parsed.get("a", "")) or ""))
        self.v_b = tk.StringVar(value=str(wymiary.get("b", parsed.get("b", "")) or ""))
        self.v_c = tk.StringVar(value=str(wymiary.get("c", parsed.get("c", "")) or ""))
        self.v_len = tk.StringVar(value=format_mm(float(row.get("domyslna_dlugosc_mm", 6000) or 6000)))
        self.v_active = tk.BooleanVar(value=bool(row.get("aktywny", True)))
        self.v_uwagi = tk.StringVar(value=str(row.get("uwagi", "")))
        self.v_preview = tk.StringVar(value="")
        self.v_hint = tk.StringVar(value="")

        ttk.Label(self.win, text="Rodzaj surowca", style="Cut.TLabel").grid(row=0, column=0, padx=10, pady=6, sticky="w")
        self.cbo_typ = ttk.Combobox(
            self.win,
            textvariable=self.v_typ,
            values=("profil", "rura", "pręt", "płaskownik"),
            width=34,
        )
        self.cbo_typ.grid(row=0, column=1, padx=10, pady=6, sticky="ew")
        ttk.Label(
            self.win,
            text="Możesz wpisać własny rodzaj, np. kątownik.",
            style="Cut.Muted.TLabel",
        ).grid(row=1, column=1, padx=10, pady=(0, 6), sticky="w")

        ttk.Label(self.win, text="Wymiary", style="Cut.Subtitle.TLabel").grid(
            row=2, column=0, columnspan=2, padx=10, pady=(10, 4), sticky="w"
        )

        self.lbl_a = ttk.Label(self.win, text="A", style="Cut.TLabel")
        self.lbl_a.grid(row=3, column=0, padx=10, pady=6, sticky="w")
        ttk.Entry(self.win, textvariable=self.v_a, width=36, style="Cut.TEntry").grid(row=3, column=1, padx=10, pady=6, sticky="ew")

        self.lbl_b = ttk.Label(self.win, text="B", style="Cut.TLabel")
        self.lbl_b.grid(row=4, column=0, padx=10, pady=6, sticky="w")
        ttk.Entry(self.win, textvariable=self.v_b, width=36, style="Cut.TEntry").grid(row=4, column=1, padx=10, pady=6, sticky="ew")

        self.lbl_c = ttk.Label(self.win, text="C / ścianka", style="Cut.TLabel")
        self.lbl_c.grid(row=5, column=0, padx=10, pady=6, sticky="w")
        ttk.Entry(self.win, textvariable=self.v_c, width=36, style="Cut.TEntry").grid(row=5, column=1, padx=10, pady=6, sticky="ew")

        ttk.Label(self.win, textvariable=self.v_hint, style="Cut.Muted.TLabel").grid(
            row=6, column=0, columnspan=2, padx=10, pady=(0, 8), sticky="w"
        )

        ttk.Label(self.win, text="Podgląd surowca", style="Cut.TLabel").grid(row=7, column=0, padx=10, pady=6, sticky="w")
        ttk.Label(self.win, textvariable=self.v_preview, style="Cut.Title.TLabel").grid(row=7, column=1, padx=10, pady=6, sticky="w")

        ttk.Label(self.win, text="Domyślna długość sztangi [mm]", style="Cut.TLabel").grid(row=8, column=0, padx=10, pady=6, sticky="w")
        ttk.Entry(self.win, textvariable=self.v_len, width=36, style="Cut.TEntry").grid(row=8, column=1, padx=10, pady=6, sticky="ew")

        ttk.Label(self.win, text="Uwagi do surowca", style="Cut.TLabel").grid(row=9, column=0, padx=10, pady=6, sticky="w")
        ttk.Entry(self.win, textvariable=self.v_uwagi, width=36, style="Cut.TEntry").grid(row=9, column=1, padx=10, pady=6, sticky="ew")

        ttk.Checkbutton(self.win, text="Aktywny", variable=self.v_active).grid(row=10, column=1, sticky="w", padx=10)

        for var in (self.v_typ, self.v_a, self.v_b, self.v_c):
            var.trace_add("write", lambda *_: self._update_preview())
        self.cbo_typ.bind("<<ComboboxSelected>>", lambda _e: self._update_preview())
        self._update_preview()

        btns = ttk.Frame(self.win, style="Cut.TFrame")
        btns.grid(row=11, column=0, columnspan=2, pady=(10, 10))
        ttk.Button(btns, text="OK", command=self._ok, style="Cut.Red.TButton").pack(side="left", padx=5)
        ttk.Button(btns, text="Anuluj", command=self.win.destroy, style="Cut.TButton").pack(side="left", padx=5)
        self.win.columnconfigure(1, weight=1)

    def _parse_existing_dims(self, typ: str, rozmiar: str) -> Dict[str, str]:
        typ_norm = str(typ or "").strip().lower()
        text = str(rozmiar or "").strip().lower().replace(" ", "")
        out = {"a": "", "b": "", "c": ""}
        if not text:
            return out

        if typ_norm == "rura":
            text = text.replace("fi", "")
            parts = [p for p in text.split("x") if p]
            if len(parts) >= 1:
                out["a"] = parts[0]
            if len(parts) >= 2:
                out["b"] = parts[1]
            return out

        if typ_norm in ("pret", "pręt"):
            out["a"] = text.replace("fi", "")
            return out

        parts = [p for p in text.split("x") if p]
        if len(parts) >= 1:
            out["a"] = parts[0]
        if len(parts) >= 2:
            out["b"] = parts[1]
        if len(parts) >= 3:
            out["c"] = parts[2]
        return out

    def _dimension_payload(self) -> Dict[str, str]:
        return {
            "a": self.v_a.get().strip(),
            "b": self.v_b.get().strip(),
            "c": self.v_c.get().strip(),
        }

    def _current_size(self) -> str:
        dims = self._dimension_payload()
        return material_size_from_dims(
            self.v_typ.get().strip(),
            dims.get("a", ""),
            dims.get("b", ""),
            dims.get("c", ""),
        )

    def _update_preview(self) -> None:
        typ = self.v_typ.get().strip()
        typ_norm = typ.lower()

        if typ_norm in ("profil", "profil zamknięty", "profil_zamkniety"):
            self.lbl_a.configure(text="A / szerokość profilu")
            self.lbl_b.configure(text="B / wysokość profilu")
            self.lbl_c.configure(text="C / ścianka")
            self.v_hint.set("Profil: A x B x C, np. 40 x 30 x 2")
        elif typ_norm == "rura":
            self.lbl_a.configure(text="A / średnica fi")
            self.lbl_b.configure(text="B / ścianka")
            self.lbl_c.configure(text="C / nieużywane")
            self.v_hint.set("Rura: fi A x B, np. fi30 x 2")
        elif typ_norm in ("pret", "pręt"):
            self.lbl_a.configure(text="A / średnica fi")
            self.lbl_b.configure(text="B / nieużywane")
            self.lbl_c.configure(text="C / nieużywane")
            self.v_hint.set("Pręt: fi A, np. fi12")
        elif typ_norm in ("plaskownik", "płaskownik"):
            self.lbl_a.configure(text="A / szerokość")
            self.lbl_b.configure(text="B / grubość")
            self.lbl_c.configure(text="C / nieużywane")
            self.v_hint.set("Płaskownik: A x B, np. 50 x 5")
        else:
            self.lbl_a.configure(text="A / wymiar 1")
            self.lbl_b.configure(text="B / wymiar 2")
            self.lbl_c.configure(text="C / wymiar 3")
            self.v_hint.set("Własny rodzaj: wpisz potrzebne wymiary A/B/C.")

        size = self._current_size()
        self.v_preview.set(build_material_display_name(typ, size) if size else typ)

    def _ok(self) -> None:
        try:
            typ = self.v_typ.get().strip()
            dims = self._dimension_payload()
            rozmiar = self._current_size()
            display = build_material_display_name(typ, rozmiar)
            if not typ:
                raise ValueError("Rodzaj surowca jest wymagany.")
            if not rozmiar:
                raise ValueError("Wymiary surowca są wymagane.")
            self.result = {
                "material_id": self._material_id,
                "typ": typ,
                "display_name": display,
                "nazwa": display,
                "rozmiar": rozmiar,
                "wymiary": dims,
                "domyslna_dlugosc_mm": parse_length_to_mm(self.v_len.get()),
                "aktywny": bool(self.v_active.get()),
                "uwagi": self.v_uwagi.get().strip(),
            }
        except Exception as exc:
            messagebox.showerror("Surowiec", str(exc))
            return
        self.win.destroy()


class _TransportDialog:
    def __init__(self, parent):
        self.parent = parent
        self.result = None
        self.lines: List[Dict[str, Any]] = []

        self.win = tk.Toplevel(parent)
        self.win.title("Dodaj transport")
        self.win.transient(parent.winfo_toplevel())
        self.win.grab_set()
        _apply_cutting_theme(self.win)
        _setup_dialog_window(self.win, DEFAULT_TRANSPORT_DIALOG_GEOMETRY, (880, 600))

        self.v_transport_id = tk.StringVar(value=next_transport_id())
        self.v_supplier = tk.StringVar(value="")
        self.v_transport_cost = tk.StringVar(value="0")
        self.v_price_mode = tk.StringVar(value=str(parent._settings.get("price_mode", "netto") or "netto"))
        self.v_vat = tk.StringVar(value=str(parent._settings.get("vat_percent", 23) or 23))

        self._material_by_label: Dict[str, Dict[str, Any]] = {}
        self._typ_values = sorted(
            {
                str(m.get("typ", "")).strip()
                for m in parent._materials
                if str(m.get("typ", "")).strip()
            }
        )

        ttk.Label(
            self.win,
            text="Transport / przyjęcie materiału",
            style="Cut.Title.TLabel",
        ).grid(row=0, column=0, columnspan=4, padx=10, pady=(10, 12), sticky="w")

        ttk.Label(self.win, text="Nr transportu", style="Cut.TLabel").grid(
            row=1, column=0, padx=10, pady=6, sticky="w"
        )
        ttk.Entry(
            self.win,
            textvariable=self.v_transport_id,
            width=18,
            style="Cut.TEntry",
            state="readonly",
        ).grid(row=1, column=1, padx=10, pady=6, sticky="w")

        ttk.Label(self.win, text="Firma / dostawca", style="Cut.TLabel").grid(
            row=1, column=2, padx=10, pady=6, sticky="w"
        )
        ttk.Entry(self.win, textvariable=self.v_supplier, width=28, style="Cut.TEntry").grid(
            row=1, column=3, padx=10, pady=6, sticky="ew"
        )

        ttk.Label(self.win, text="Koszt transportu [zł]", style="Cut.TLabel").grid(
            row=2, column=0, padx=10, pady=6, sticky="w"
        )
        ttk.Entry(
            self.win,
            textvariable=self.v_transport_cost,
            width=18,
            style="Cut.TEntry",
        ).grid(row=2, column=1, padx=10, pady=6, sticky="w")

        ttk.Label(self.win, text="Ceny", style="Cut.TLabel").grid(
            row=2, column=2, padx=10, pady=6, sticky="w"
        )
        ttk.Combobox(
            self.win,
            textvariable=self.v_price_mode,
            values=("netto", "brutto"),
            width=10,
            state="readonly",
        ).grid(row=2, column=3, padx=10, pady=6, sticky="w")

        ttk.Label(self.win, text="VAT [%]", style="Cut.TLabel").grid(
            row=3, column=0, padx=10, pady=6, sticky="w"
        )
        ttk.Entry(self.win, textvariable=self.v_vat, width=18, style="Cut.TEntry").grid(
            row=3, column=1, padx=10, pady=6, sticky="w"
        )

        add_box = ttk.Frame(self.win, style="Cut.Panel.TFrame")
        add_box.grid(row=4, column=0, columnspan=4, padx=10, pady=(12, 8), sticky="ew")

        self.v_typ = tk.StringVar(value=self._typ_values[0] if self._typ_values else "")
        self.v_material = tk.StringVar(value="")
        self.v_length = tk.StringVar(value="6000")
        self.v_qty = tk.StringVar(value="1")
        self.v_price = tk.StringVar(value="0")
        self.v_preview = tk.StringVar(value="")

        ttk.Label(add_box, text="Rodzaj", style="Cut.TLabel").grid(
            row=0, column=0, padx=8, pady=6, sticky="w"
        )
        self.cbo_typ = ttk.Combobox(
            add_box,
            textvariable=self.v_typ,
            values=self._typ_values,
            width=14,
            state="readonly",
        )
        self.cbo_typ.grid(row=0, column=1, padx=8, pady=6, sticky="w")

        ttk.Label(add_box, text="Wymiar / surowiec", style="Cut.TLabel").grid(
            row=0, column=2, padx=8, pady=6, sticky="w"
        )
        self.cbo_material = ttk.Combobox(
            add_box,
            textvariable=self.v_material,
            values=(),
            width=34,
            state="readonly",
        )
        self.cbo_material.grid(row=0, column=3, padx=8, pady=6, sticky="ew")

        def _safe_open_material_combo(_event):
            try:
                self.cbo_material.after(10, lambda: self.cbo_material.event_generate("<Alt-Down>"))
            except Exception:
                pass

        self.cbo_material.bind("<Button-1>", _safe_open_material_combo)

        ttk.Label(add_box, text="Długość lagi [mm]", style="Cut.TLabel").grid(
            row=1, column=0, padx=8, pady=6, sticky="w"
        )
        ttk.Entry(add_box, textvariable=self.v_length, width=14, style="Cut.TEntry").grid(
            row=1, column=1, padx=8, pady=6, sticky="w"
        )

        ttk.Label(add_box, text="Ilość lag", style="Cut.TLabel").grid(
            row=1, column=2, padx=8, pady=6, sticky="w"
        )
        ttk.Entry(add_box, textvariable=self.v_qty, width=10, style="Cut.TEntry").grid(
            row=1, column=3, padx=8, pady=6, sticky="w"
        )

        ttk.Label(add_box, text="Cena za metr", style="Cut.TLabel").grid(
            row=2, column=0, padx=8, pady=6, sticky="w"
        )
        ttk.Entry(add_box, textvariable=self.v_price, width=14, style="Cut.TEntry").grid(
            row=2, column=1, padx=8, pady=6, sticky="w"
        )
        ttk.Label(add_box, textvariable=self.v_preview, style="Cut.Muted.TLabel").grid(
            row=2, column=2, columnspan=2, padx=8, pady=6, sticky="w"
        )

        ttk.Button(
            add_box,
            text="+ Dodaj pozycję",
            command=self._add_line,
            style="Cut.Red.TButton",
        ).grid(row=3, column=0, columnspan=2, padx=8, pady=(8, 10), sticky="w")
        ttk.Button(
            add_box,
            text="Usuń pozycję",
            command=self._delete_selected_line,
            style="Cut.TButton",
        ).grid(row=3, column=2, padx=8, pady=(8, 10), sticky="w")

        self.tree = ttk.Treeview(
            self.win,
            columns=("material", "length", "qty", "total", "price", "value"),
            show="headings",
            height=9,
            style="Cut.Treeview",
        )
        self.tree.grid(row=5, column=0, columnspan=4, padx=10, pady=8, sticky="nsew")

        labels = {
            "material": "Surowiec",
            "length": "Laga",
            "qty": "Ilość",
            "total": "Razem",
            "price": "Cena/mb",
            "value": "Wartość",
        }
        widths = {
            "material": 220,
            "length": 95,
            "qty": 70,
            "total": 110,
            "price": 90,
            "value": 100,
        }
        for col in ("material", "length", "qty", "total", "price", "value"):
            self.tree.heading(col, text=labels[col])
            self.tree.column(col, width=widths[col], anchor="w")

        self.v_summary = tk.StringVar(value="Razem: 0 mb | netto 0 zł | brutto 0 zł")
        ttk.Label(self.win, textvariable=self.v_summary, style="Cut.Title.TLabel").grid(
            row=6, column=0, columnspan=4, padx=10, pady=(6, 10), sticky="w"
        )

        buttons = ttk.Frame(self.win, style="Cut.TFrame")
        buttons.grid(row=7, column=0, columnspan=4, pady=(8, 12))
        ttk.Button(
            buttons,
            text="ZAPISZ TRANSPORT",
            command=self._ok,
            style="Cut.Red.TButton",
        ).pack(side="left", padx=5)
        ttk.Button(buttons, text="Anuluj", command=self.win.destroy, style="Cut.TButton").pack(
            side="left", padx=5
        )

        self.cbo_typ.bind("<<ComboboxSelected>>", lambda _e: self._refresh_material_options())
        for var in (self.v_length, self.v_qty, self.v_price):
            var.trace_add("write", lambda *_: self._update_line_preview())

        self._refresh_material_options()
        self._update_line_preview()
        self.win.columnconfigure(3, weight=1)
        self.win.rowconfigure(5, weight=1)

    def _refresh_material_options(self) -> None:
        typ = self.v_typ.get().strip()
        labels: List[str] = []
        self._material_by_label = {}
        for m in self.parent._materials:
            if str(m.get("typ", "")).strip() != typ:
                continue
            label = str(m.get("display_name") or m.get("nazwa") or m.get("material_id"))
            labels.append(label)
            self._material_by_label[label] = m
        self.cbo_material.configure(values=labels)
        self.v_material.set(labels[0] if labels else "")
        self._update_line_preview()

    def _numbers(self) -> tuple[float, int, float]:
        length = parse_length_to_mm(self.v_length.get())
        qty = int(self.v_qty.get() or 0)
        price = float(str(self.v_price.get() or "0").replace(",", "."))
        return length, qty, price

    def _update_line_preview(self) -> None:
        try:
            length, qty, price = self._numbers()
            total_mm = length * qty
            total_m = total_mm / 1000.0
            value = total_m * price
            self.v_preview.set(f"{length:g} mm × {qty} = {total_mm:g} mm ({total_m:g} mb) | {value:.2f} zł")
        except Exception:
            self.v_preview.set("")

    def _line_totals_for_display(self, total_m: float, price: float) -> tuple[float, float]:
        mode = self.v_price_mode.get().strip().lower()
        try:
            vat = float(str(self.v_vat.get() or "0").replace(",", "."))
        except Exception:
            vat = 0.0
        value = round(total_m * price, 2)
        if mode == "brutto":
            gross = value
            net = round(value / (1.0 + vat / 100.0), 2) if vat else value
        else:
            net = value
            gross = round(value * (1.0 + vat / 100.0), 2)
        return net, gross

    def _add_line(self) -> None:
        material_label_txt = self.v_material.get().strip()
        material = self._material_by_label.get(material_label_txt)
        if not material:
            messagebox.showwarning("Transport", "Wybierz surowiec z listy.")
            return
        try:
            length, qty, price = self._numbers()
            if length <= 0:
                raise ValueError("Długość lagi musi być > 0.")
            if qty <= 0:
                raise ValueError("Ilość lag musi być > 0.")
            if price < 0:
                raise ValueError("Cena za metr nie może być ujemna.")
        except Exception as exc:
            messagebox.showerror("Transport", str(exc))
            return

        total_mm = length * qty
        total_m = total_mm / 1000.0
        net, gross = self._line_totals_for_display(total_m, price)
        line = {
            "material_id": material.get("material_id"),
            "material_display": material_label_txt,
            "bar_length_mm": length,
            "qty": qty,
            "price_per_m": price,
            "total_length_mm": total_mm,
            "total_length_m": total_m,
            "line_total_net": net,
            "line_total_gross": gross,
        }
        self.lines.append(line)
        self.tree.insert(
            "",
            "end",
            values=(
                material_label_txt,
                f"{length:g} mm",
                str(qty),
                f"{total_m:g} mb",
                f"{price:.2f}",
                f"{net:.2f} / {gross:.2f}",
            ),
        )
        self._refresh_summary()

    def _delete_selected_line(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        all_iids = list(self.tree.get_children())
        idx = all_iids.index(sel[0])
        self.tree.delete(sel[0])
        if 0 <= idx < len(self.lines):
            self.lines.pop(idx)
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        total_m = sum(float(line.get("total_length_m", 0) or 0) for line in self.lines)
        net = sum(float(line.get("line_total_net", 0) or 0) for line in self.lines)
        gross = sum(float(line.get("line_total_gross", 0) or 0) for line in self.lines)
        try:
            transport_cost = float(str(self.v_transport_cost.get() or "0").replace(",", "."))
        except Exception:
            transport_cost = 0.0
        self.v_summary.set(
            f"Razem: {total_m:g} mb | netto {net:.2f} zł | brutto {gross:.2f} zł | transport {transport_cost:.2f} zł"
        )

    def _ok(self) -> None:
        if not self.lines:
            messagebox.showwarning("Transport", "Dodaj przynajmniej jedną pozycję transportu.")
            return
        try:
            transport_cost = float(str(self.v_transport_cost.get() or "0").replace(",", "."))
            vat = float(str(self.v_vat.get() or "23").replace(",", "."))
        except Exception:
            messagebox.showerror("Transport", "Koszt transportu i VAT muszą być liczbami.")
            return

        self.result = {
            "supplier": self.v_supplier.get().strip(),
            "transport_cost": transport_cost,
            "price_mode": self.v_price_mode.get().strip().lower() or "netto",
            "vat_percent": vat,
            "lines": list(self.lines),
        }
        update_cutting_setting("price_mode", self.result["price_mode"])
        update_cutting_setting("vat_percent", vat)
        self.win.destroy()


class _OperatorChecklistWindow:
    """Duże okno operatora: mapa sztang + checklista wykonanych cięć."""

    def __init__(self, parent: CuttingFrame):
        self.parent = parent
        self.result = parent._last_result_dict or {}
        self.progress = self.result.setdefault("operator_progress", {})
        if not isinstance(self.progress, dict):
            self.progress = {}
            self.result["operator_progress"] = self.progress

        self.win = tk.Toplevel(parent)
        self.win.title("Karta operatora / mapa cięcia")
        self.win.transient(parent.winfo_toplevel())
        _apply_cutting_theme(self.win)
        _setup_dialog_window(self.win, DEFAULT_OPERATOR_DIALOG_GEOMETRY, (980, 640))
        self.win.rowconfigure(0, weight=1)

        root = ttk.Frame(self.win, padding=(10, 10, 10, 10), style="Cut.TFrame")
        root.grid(row=0, column=0, sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)
        self.lbl_progress = ttk.Label(root, text="Postęp: -", style="Cut.Subtitle.TLabel")
        self.lbl_progress.grid(row=0, column=0, sticky="e", pady=(0, 8))

        split = ttk.Panedwindow(root, orient="vertical")
        split.grid(row=2, column=0, sticky="nsew")

        map_frame = ttk.Frame(split, style="Cut.Panel.TFrame")
        map_frame.columnconfigure(0, weight=1)
        map_frame.rowconfigure(1, weight=1)
        list_frame = ttk.Frame(split, style="Cut.TFrame")
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(1, weight=1)
        split.add(map_frame, weight=1)
        split.add(list_frame, weight=3)

        ttk.Label(map_frame, text="MAPA SZTANG", style="Cut.Subtitle.TLabel").grid(row=0, column=0, sticky="w", padx=10, pady=(8, 4))
        map_scroll_y = ttk.Scrollbar(map_frame, orient="vertical")
        map_scroll_x = ttk.Scrollbar(map_frame, orient="horizontal")
        self.txt_map = tk.Text(
            map_frame, height=7, bg="#0D0D11", fg=TEXT, insertbackground=TEXT, relief="flat", wrap="none", font=("Consolas", 12),
            yscrollcommand=map_scroll_y.set, xscrollcommand=map_scroll_x.set
        )
        map_scroll_y.configure(command=self.txt_map.yview)
        map_scroll_x.configure(command=self.txt_map.xview)
        self.txt_map.grid(row=1, column=0, sticky="nsew", padx=(10, 0), pady=(0, 0))
        map_scroll_y.grid(row=1, column=1, sticky="ns", padx=(0, 10), pady=(0, 0))
        map_scroll_x.grid(row=2, column=0, sticky="ew", padx=(10, 0), pady=(0, 10))

        ttk.Label(list_frame, text="LISTA CIĘĆ — dwuklik przełącza ucięte / nieucięte", style="Cut.Subtitle.TLabel").grid(row=0, column=0, sticky="w", pady=(4, 6))
        tree_box = ttk.Frame(list_frame, style="Cut.TFrame")
        tree_box.grid(row=1, column=0, sticky="nsew")
        tree_box.columnconfigure(0, weight=1)
        tree_box.rowconfigure(0, weight=1)
        tree_scroll_y = ttk.Scrollbar(tree_box, orient="vertical")
        tree_scroll_x = ttk.Scrollbar(tree_box, orient="horizontal")
        self.tree = ttk.Treeview(
            tree_box, columns=OPERATOR_CHECK_COLUMNS, show="headings", selectmode="extended", height=14, style="Cut.Treeview",
            yscrollcommand=tree_scroll_y.set, xscrollcommand=tree_scroll_x.set
        )
        tree_scroll_y.configure(command=self.tree.yview)
        tree_scroll_x.configure(command=self.tree.xview)
        self.tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll_y.grid(row=0, column=1, sticky="ns")
        tree_scroll_x.grid(row=1, column=0, sticky="ew")
        for col, lbl in {"done":"Ucięte","bar":"Sztanga","cut":"Nr","material":"Surowiec","length":"Długość","shape":"Kształt","angles":"Kąty","label":"Opis"}.items():
            self.tree.heading(col, text=lbl)
        # 🔥 NOWE - pewne sterowanie
        self.tree.bind("<ButtonRelease-1>", self._on_tree_click)
        self.tree.bind("<Double-1>", self._on_tree_double_click)
        self.tree.bind("<space>", self._on_space_toggle)
        hint = ttk.Label(
            list_frame,
            text="Uwaga: checklista nie zdejmuje materiału z magazynu. Magazyn schodzi dopiero przez AKCEPTUJ.",
            style="Cut.Muted.TLabel",
        )
        hint.grid(row=2, column=0, sticky="w", pady=(8, 0))
        self._refresh()

    def _iter_cuts(self):
        for bar_index, bar in enumerate(self.result.get("bars_used", []) or [], start=1):
            material = self.parent._display_material(str(bar.get("material_id", "")))
            map_text, warnings, _oriented = _operator_bar_map_text(bar)
            for cut_index, cut in enumerate(bar.get("cuts", []) or [], start=1):
                yield bar_index, cut_index, cut, material, map_text, warnings

    def _refresh(self) -> None:
        self._refresh_map()
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        total = 0
        done = 0
        for bar_index, cut_index, cut, material, _map_text, _warnings in self._iter_cuts():
            key = _operator_progress_key(bar_index, cut_index)
            is_done = bool(self.progress.get(key))
            total += 1
            done += 1 if is_done else 0
            left = float(cut.get("angle_left", 0) or 0)
            right = float(cut.get("angle_right", 0) or 0)
            self.tree.insert("", "end", iid=key, values=("☑" if is_done else "☐", str(bar_index), str(cut_index), material, format_mm(float(cut.get("length_mm", 0) or 0)), _operator_cut_shape(left, right), f"L={left:g}° / P={right:g}°", str(cut.get("label", "") or "")))
        self.lbl_progress.configure(text=f"Postęp: {done} / {total} ucięte")

    def _refresh_map(self) -> None:
        self.txt_map.configure(state="normal")
        self.txt_map.delete("1.0", "end")
        lines: List[str] = []
        for bar_index, bar in enumerate(self.result.get("bars_used", []) or [], start=1):
            material = self.parent._display_material(str(bar.get("material_id", "")))
            length = float(bar.get("bar_length_mm", 0) or 0)
            map_text, warnings, _oriented = _operator_bar_map_text(bar)
            lines.append(f"SZTANGA {bar_index}: {material} / {format_mm(length)}")
            lines.append(f"MAPA: {map_text}")
            for warning in warnings:
                lines.append(f"  - {warning}")
            lines.append("")
        self.txt_map.insert("1.0", "\n".join(lines) if lines else "Brak danych. Najpierw oblicz rozkrój.")
        self.txt_map.configure(state="disabled")

    # ==========================================
    # 🔥 HARD FIX - klik działa zawsze
    # ==========================================
    def _on_tree_click(self, event):
        row_id = self.tree.identify_row(event.y)
        col = self.tree.identify_column(event.x)

        if not row_id:
            return

        # klik tylko w kolumnę "Ucięte"
        if col == "#1":
            self._toggle_key(row_id)
            return "break"

    def _on_tree_double_click(self, event):
        row_id = self.tree.identify_row(event.y)
        if not row_id:
            return

        self._toggle_key(row_id)
        return "break"

    def _on_space_toggle(self, event):
        keys = self._selected_keys()
        for key in keys:
            self._toggle_key(key)
        return "break"

    def _selected_keys(self) -> List[str]:
        return [str(iid) for iid in self.tree.selection()]

    def _toggle_key(self, key: str):
        current = bool(self.progress.get(key))
        self.progress[key] = not current
        self._save()
        self._refresh()

    def _save(self) -> None:
        self.parent._last_result_dict = self.result
        self.parent._save_operator_progress()

    def _toggle_selected(self) -> None:
        keys = self._selected_keys()
        if not keys:
            return
        for key in keys:
            self._toggle_key(key)


class _CutRowDialog:
    def __init__(self, parent, row: Optional[Dict[str, Any]] = None):
        row = row or {}
        self.result = None
        self.win = tk.Toplevel(parent)
        self.win.title("Dodaj pozycję cięcia")
        self.win.transient(parent.winfo_toplevel())
        self.win.grab_set()
        _apply_cutting_theme(self.win)
        _setup_dialog_window(self.win, "620x565", (560, 520))

        self.parent = parent
        last_len = float(getattr(parent, "_last_cut_length_mm", DEFAULT_CUT_LENGTH_MM) or DEFAULT_CUT_LENGTH_MM)
        last_ang_l = float(getattr(parent, "_last_cut_angle_left", DEFAULT_CUT_ANGLE_LEFT) or DEFAULT_CUT_ANGLE_LEFT)
        last_ang_r = float(getattr(parent, "_last_cut_angle_right", DEFAULT_CUT_ANGLE_RIGHT) or DEFAULT_CUT_ANGLE_RIGHT)
        self.v_material = tk.StringVar(value=str(row.get("material_id", parent._selected_material_id() if hasattr(parent, "_selected_material_id") else "")))
        self.v_length = tk.StringVar(value=str(_fmt_num(row.get("length_mm", last_len))))
        self.v_angle_l = tk.StringVar(value=str(_fmt_num(row.get("angle_left", last_ang_l))))
        self.v_angle_r = tk.StringVar(value=str(_fmt_num(row.get("angle_right", last_ang_r))))
        self.v_qty = tk.StringVar(value=str(row.get("qty", "1")))
        self.v_label = tk.StringVar(value=str(row.get("label", "")))
        self.v_length_datum = tk.StringVar(value=length_datum_label(row.get("length_datum")))
        self.v_seam_edge = tk.StringVar(value=seam_edge_label(row.get("seam_edge")))

        def _open_combobox_safely(combo: ttk.Combobox) -> None:
            """Bezpiecznie otwiera listę ttk.Combobox bez generowania eventów klawiatury.

            Nie używamy event_generate("<Down>") ani event_generate("<Alt-Down>"),
            bo na Windows/Tk potrafi to wywołać cichy błąd bez tracebacka.
            """
            try:
                combo.tk.call("ttk::combobox::Post", str(combo))
            except Exception:
                pass

        material_values = []
        if hasattr(parent, "_materials"):
            material_values = [material_label(m) for m in parent._materials]
        self._label_to_id = parent._material_label_to_id if hasattr(parent, "_material_label_to_id") else {}

        ttk.Label(self.win, text="Surowiec", style="Cut.TLabel").grid(row=0, column=0, padx=10, pady=6, sticky="w")
        material_pick = ttk.Frame(self.win, style="Cut.TFrame")
        material_pick.grid(row=0, column=1, padx=10, pady=6, sticky="ew")
        material_pick.columnconfigure(0, weight=1)
        self.cbo_material = ttk.Combobox(
            material_pick,
            values=material_values,
            width=42,
            state="readonly",
        )
        self.cbo_material.set(self.v_material.get())
        self.cbo_material.grid(row=0, column=0, sticky="ew")
        for label, mid in self._label_to_id.items():
            if mid == self.v_material.get():
                self.cbo_material.set(label)
                break
        # Nie bindować FocusIn/Button-1 do event_generate.
        # Native readonly combobox jest stabilniejszy; dodatkowy przycisk tylko otwiera listę.
        ttk.Button(
            material_pick,
            text="▼",
            width=3,
            command=lambda: _open_combobox_safely(self.cbo_material),
            style="Cut.TButton",
        ).grid(row=0, column=1, padx=(4, 0), sticky="e")

        fields = [
            ("Długość [mm]", self.v_length),
            ("Kąt L [-60 do 60°]", self.v_angle_l),
            ("Kąt P [-60 do 60°]", self.v_angle_r),
            ("Ilość", self.v_qty),
            ("Opis", self.v_label),
        ]
        for idx, (label, var) in enumerate(fields, start=1):
            ttk.Label(self.win, text=label, style="Cut.TLabel").grid(row=idx, column=0, padx=10, pady=6, sticky="w")
            ttk.Entry(self.win, textvariable=var, width=30, style="Cut.TEntry").grid(row=idx, column=1, padx=10, pady=6, sticky="ew")

        datum_row = len(fields) + 1
        ttk.Label(self.win, text="Baza długości", style="Cut.TLabel").grid(row=datum_row, column=0, padx=10, pady=6, sticky="w")
        ttk.Combobox(self.win, textvariable=self.v_length_datum, values=tuple(LENGTH_DATUM_LABELS.values()),
                     state="readonly").grid(row=datum_row, column=1, padx=10, pady=6, sticky="ew")

        ttk.Label(self.win, text="Szew detalu", style="Cut.TLabel").grid(row=datum_row + 1, column=0, padx=10, pady=4, sticky="w")
        ttk.Combobox(self.win, textvariable=self.v_seam_edge, values=tuple(SEAM_EDGE_LABELS.values()),
                     state="readonly").grid(row=datum_row + 1, column=1, padx=10, pady=4, sticky="ew")
        angle_preview = tk.Canvas(self.win, height=96, width=1, bg=PANEL_BG, highlightthickness=0)
        angle_preview.grid(row=datum_row + 2, column=0, columnspan=2, padx=10, sticky="ew")

        def refresh_angle_preview(*_args):
            try:
                length = parse_length_to_mm(self.v_length.get().strip() or str(last_len))
                display_length = f"{length:g} mm" if isfinite(length) and length > 0 else "—"
            except ValueError:
                display_length = "—"
            _draw_part_angles(angle_preview, self.v_angle_l.get().strip() or last_ang_l,
                              self.v_angle_r.get().strip() or last_ang_r,
                              display_length, self.v_length_datum.get(), self.v_seam_edge.get(), pick_seam=True)

        def select_seam(event):
            for edge in ("top", "bottom"):
                coords = angle_preview.coords(f"seam_pick_{edge}")
                if coords:
                    x0, y, x1, _ = coords
                    if x0 - 4 <= event.x <= x1 + 4 and abs(event.y - y) <= 9:
                        code = "" if normalize_seam_edge(self.v_seam_edge.get()) == edge else edge
                        self.v_seam_edge.set(seam_edge_label(code))
                        break

        angle_preview.bind("<Configure>", refresh_angle_preview)
        angle_preview.bind("<Button-1>", select_seam)
        for variable in (self.v_angle_l, self.v_angle_r, self.v_length, self.v_length_datum, self.v_seam_edge):
            variable.trace_add("write", refresh_angle_preview)

        btns = ttk.Frame(self.win, style="Cut.TFrame")
        btns.grid(row=datum_row + 3, column=0, columnspan=2, pady=(10, 10))
        ttk.Button(btns, text="OK", command=self._ok, style="Cut.Red.TButton").pack(side="left", padx=5)
        ttk.Button(btns, text="Anuluj", command=self.win.destroy, style="Cut.TButton").pack(side="left", padx=5)
        ttk.Label(
            self.win,
            text=(
                "Podpowiedź: długość i kąty startują z ostatnio dodanej pozycji. "
                "Możesz zostawić puste, wtedy zostaną użyte ostatnie wartości."
            ),
            style="Cut.Muted.TLabel",
            wraplength=420,
        ).grid(row=datum_row + 4, column=0, columnspan=2, padx=10, pady=(0, 10), sticky="w")

    def _ok(self) -> None:
        try:
            material = self.cbo_material.get().strip()
            material = self._label_to_id.get(material, material)
            length_raw = self.v_length.get().strip()
            angle_l_raw = self.v_angle_l.get().strip()
            angle_r_raw = self.v_angle_r.get().strip()

            last_len = float(getattr(self.parent, "_last_cut_length_mm", DEFAULT_CUT_LENGTH_MM) or DEFAULT_CUT_LENGTH_MM)
            last_ang_l = float(getattr(self.parent, "_last_cut_angle_left", DEFAULT_CUT_ANGLE_LEFT) or DEFAULT_CUT_ANGLE_LEFT)
            last_ang_r = float(getattr(self.parent, "_last_cut_angle_right", DEFAULT_CUT_ANGLE_RIGHT) or DEFAULT_CUT_ANGLE_RIGHT)
            self.result = {
                "material_id": material,
                "length_mm": parse_length_to_mm(length_raw) if length_raw else last_len,
                "angle_left": validate_saw_angle(float(angle_l_raw.replace(",", "."))) if angle_l_raw else last_ang_l,
                "angle_right": validate_saw_angle(float(angle_r_raw.replace(",", "."))) if angle_r_raw else last_ang_r,
                "qty": int(self.v_qty.get()),
                "label": self.v_label.get().strip(),
                "length_datum": normalize_length_datum(self.v_length_datum.get()),
                "seam_edge": normalize_seam_edge(self.v_seam_edge.get()),
            }
        except Exception:
            messagebox.showerror("Rozkrój", "Sprawdź liczby w formularzu.")
            return
        self.win.destroy()


class _StockBarDialog:
    def __init__(self, parent, *, material_id="", name="", length_mm=6000):
        self.result = None
        self.win = tk.Toplevel(parent)
        self.win.title("Dodaj sztangę")
        self.win.transient(parent.winfo_toplevel())
        self.win.grab_set()
        _apply_cutting_theme(self.win)

        self.v_material = tk.StringVar(value=str(material_id or ""))
        self.v_name = tk.StringVar(value=str(name or ""))
        self.v_length = tk.StringVar(value=f"{float(length_mm):g}")
        self.v_qty = tk.StringVar(value="1")
        self.v_location = tk.StringVar(value="")

        fields = [
            ("Materiał ID", self.v_material),
            ("Nazwa", self.v_name),
            ("Długość jednej sztangi [mm]", self.v_length),
            ("Liczba sztang", self.v_qty),
            ("Lokalizacja", self.v_location),
        ]
        for row, (label, var) in enumerate(fields):
            ttk.Label(self.win, text=label, style="Cut.TLabel").grid(row=row, column=0, padx=10, pady=6, sticky="w")
            ttk.Entry(self.win, textvariable=var, width=32, style="Cut.TEntry").grid(row=row, column=1, padx=10, pady=6, sticky="ew")

        total = tk.StringVar(value="")
        def refresh_total(*_args):
            try:
                length, qty = parse_length_to_mm(self.v_length.get()), int(self.v_qty.get())
                total.set(f"Łączny stan: {qty} × {length:g} mm = {qty * length / 1000:g} mb" if length > 0 and qty > 0 else "")
            except ValueError:
                total.set("")
        self.v_length.trace_add("write", refresh_total)
        self.v_qty.trace_add("write", refresh_total)
        refresh_total()
        ttk.Label(self.win, textvariable=total, style="Cut.Muted.TLabel").grid(row=len(fields), column=0, columnspan=2, padx=10)
        btns = ttk.Frame(self.win, style="Cut.TFrame")
        btns.grid(row=len(fields) + 1, column=0, columnspan=2, pady=(10, 10))
        ttk.Button(btns, text="OK", command=self._ok, style="Cut.Red.TButton").pack(side="left", padx=5)
        ttk.Button(btns, text="Anuluj", command=self.win.destroy, style="Cut.TButton").pack(side="left", padx=5)

    def _ok(self) -> None:
        try:
            self.result = {
                "material_id": self.v_material.get().strip(),
                "name": self.v_name.get().strip(),
                "length_mm": parse_length_to_mm(self.v_length.get()),
                "qty": int(self.v_qty.get()),
                "location": self.v_location.get().strip(),
            }
        except Exception:
            messagebox.showerror("Rozkrój", "Sprawdź liczby w formularzu.")
            return
        self.win.destroy()


class CuttingWindow:
    def __init__(self, master, config: Optional[Dict[str, Any]] = None):
        self.win = tk.Toplevel(master)
        _set_ednor_window_identity(self.win)
        self.win.geometry("1400x850")
        self.win.minsize(1100, 700)
        _apply_cutting_theme(self.win)

        try:
            self.win.state("zoomed")
        except Exception:
            try:
                self.win.attributes("-zoomed", True)
            except Exception:
                pass

        frame = CuttingFrame(self.win, config=config or {})
        frame.pack(fill="both", expand=True)
        self.win.transient(master)


def open_window(parent, config=None, *args, **kwargs):
    return CuttingWindow(parent, config=config or {})


def open_panel_cutting(parent, root=None, app=None, notebook=None, *args, **kwargs):
    """Publiczne API podobne do innych modułów WM."""
    cfg = kwargs.get("config")
    if not isinstance(cfg, dict):
        maybe = getattr(parent, "config", None)
        cfg = maybe if isinstance(maybe, dict) else {}

    container = kwargs.get("container") or notebook
    if container is None:
        for name in ("content", "main_frame", "body", "container"):
            maybe = getattr(parent, name, None)
            if maybe is not None:
                container = maybe
                break
    if container is None:
        container = parent

    try:
        if hasattr(container, "add") and hasattr(container, "tabs"):
            frame = CuttingFrame(container, config=cfg)
            container.add(frame, text=f"{APP_NAME} — Rozkrój")
            container.select(frame)
            return frame
    except Exception:
        pass

    old = getattr(parent, "_cutting_embed", None)
    if isinstance(old, tk.Widget) and old.winfo_exists():
        try:
            old.destroy()
        except Exception:
            pass

    frame = CuttingFrame(container, config=cfg)
    frame.pack(fill="both", expand=True)
    parent._cutting_embed = frame
    return frame


if __name__ == "__main__":
    root = tk.Tk()
    _set_ednor_window_identity(root)
    _setup_window_geometry(root)
    _apply_cutting_theme(root)
    frame = CuttingFrame(root)
    frame.pack(fill="both", expand=True)
    root.mainloop()
