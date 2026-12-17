"""Desktop smoke check. Run with a display, e.g. python check_ednor_ui.py."""
from pathlib import Path
import os
from unittest.mock import patch
from tempfile import TemporaryDirectory
import tkinter as tk

from check_ednor_core import _patch_portable_root
from gui_cutting import CuttingFrame, _CutRowDialog
from core.cutting_storage import add_stock_bar, load_cutting_stock_raw, load_stock_bars
from core.cutting_models import CutItem


def assert_visible(widget, root):
    assert widget.winfo_ismapped(), str(widget)
    x = widget.winfo_rootx() - root.winfo_rootx()
    y = widget.winfo_rooty() - root.winfo_rooty()
    assert x >= 0 and x + widget.winfo_width() <= root.winfo_width(), (str(widget), x)
    assert y >= 0 and y + widget.winfo_height() <= root.winfo_height(), (str(widget), y)


def footer_buttons(frame):
    return [w for panel in frame.winfo_children() for bar in panel.winfo_children()
            for w in bar.winfo_children() if w.winfo_class() == "TButton"
            and w.cget("text") in {"Odśwież stan", "Akceptuj kalkulację / zdejmij stan", "Raport HTML", "Eksport CNC CSV"}]


def main():
    with TemporaryDirectory() as tmp:
        _patch_portable_root(Path(tmp))
        root = tk.Tk()
        try:
            if os.environ.get('EDNOR_TK_SCALING'):
                root.tk.call('tk', 'scaling', float(os.environ['EDNOR_TK_SCALING']))
            frame = CuttingFrame(root)
            frame.pack(fill="both", expand=True)
            frame._select_tab_by_text("Rozkrój")
            root.geometry("900x650")
            root.update()
            assert frame._compact_cutting and frame._compact_right
            frame._choose_cutting_pane(0)
            root.update()
            for button in frame._cut_actions.winfo_children():
                assert_visible(button, root)
                bottom = button.winfo_rooty() + button.winfo_height()
                assert bottom <= frame._cut_csv_tools.winfo_rooty(), (str(button), bottom)
            frame._insert_cut_row("profil_40x30x2", 1500, 45, 0, 2, "Test")
            iid = frame.tree_cuts.get_children()[0]
            frame.tree_cuts.selection_set(iid)
            root.update()
            canvas = frame.part_angle_canvas
            assert_visible(canvas, root)
            lx0, _, lx1, _ = canvas.coords("angle_left")
            rx0, _, rx1, _ = canvas.coords("angle_right")
            assert lx1 > lx0 and rx1 == rx0
            assert any("45°" in canvas.itemcget(i, "text")
                       for i in canvas.find_all() if canvas.type(i) == "text")
            buttons = footer_buttons(frame)
            assert len(buttons) == 4
            for w in buttons:
                assert_visible(w, root)
            root.geometry("780x600")
            root.update()
            assert len({w.winfo_y() for w in buttons}) > 1
            for w in buttons:
                assert_visible(w, root)
            frame._choose_cutting_pane(1)
            for i, widget in enumerate((frame.tree_result, frame.canvas, frame.txt_operator_card)):
                frame._choose_result_pane(i)
                root.update()
                assert_visible(widget, root)
            frame._choose_result_pane(1)
            root.update()
            cuts = [{"length_mm": 1500, "angle_left": -60, "angle_right": -60} for _ in range(3)]
            bars = [{"material_id": "profil_40x30x2", "bar_length_mm": 6000, "used_mm": 4505,
                     "waste_mm": 1495, "cuts": cuts} for _ in range(2)]
            frame._draw_preview({"bars_used": bars, "saw_kerf_mm": 2.5})
            map_canvas = frame.canvas
            angle_items = map_canvas.find_withtag("map_angle")
            assert len(angle_items) == 6 and all(map_canvas.itemcget(i, "text") == "L/P −60°" for i in angle_items)
            text_items = [i for tag in ("bar_label", "bar_usage", "map_length", "map_angle", "map_waste")
                          for i in map_canvas.find_withtag(tag) if map_canvas.type(i) == "text"]
            boxes = [map_canvas.bbox(i) for i in text_items]
            for i, (x0, y0, x1, y1) in enumerate(boxes):
                assert 0 <= x0 < x1 <= map_canvas.winfo_width()
                assert all(not (x0 < bx1 and x1 > bx0 and y0 < by1 and y1 > by0)
                           for bx0, by0, bx1, by1 in boxes[i+1:])
            cuts[1] = {"length_mm": 1500, "angle_left": -50, "angle_right": -60}
            cuts[2] = {"length_mm": 100, "angle_left": -45, "angle_right": 0}
            frame._draw_preview({"bars_used": bars, "saw_kerf_mm": 2.5})
            assert "L −50° · P −60°" in [map_canvas.itemcget(i, "text") for i in map_canvas.find_withtag("map_angle")]
            tiny, = map_canvas.find_withtag("map_1_3")
            assert map_canvas.type(tiny) == "polygon"
            coords = map_canvas.coords(tiny)
            assert coords[0] < coords[6]  # negative left skew, exactly as in the detail editor
            assert coords[2] == coords[4]  # right edge is perpendicular
            x0, x1 = min(coords[::2]), max(coords[::2])
            y0, y1 = min(coords[1::2]), max(coords[1::2])
            map_canvas.event_generate("<Motion>", x=int((x0+x1)/2), y=int((y0+y1)/2))
            root.update()
            map_canvas.event_generate("<Button-1>", x=int((x0+x1)/2), y=int((y0+y1)/2))
            root.update()
            assert "100 mm · L −45° · P 0°" in frame.var_map_detail.get()
            frame._choose_cutting_pane(0)
            root.update()
            assert frame.tree_cuts.selection() == (iid,)
            dialog = _CutRowDialog(frame, {"material_id": "profil_40x30x2", "angle_left": 45, "angle_right": 0})
            root.update()
            dc, = [w for w in dialog.win.winfo_children() if isinstance(w, tk.Canvas)]
            dialog.v_angle_l.set("-45")
            root.update()
            x0, _, x1, _ = dc.coords("angle_left")
            assert x1 < x0
            dialog.v_angle_l.set("-50")
            dialog.v_angle_r.set("-60")
            dialog.v_length.set("1500")
            for label, top, bottom, axis in (
                ("Po krótkiej stronie", True, False, False),
                ("Po długiej stronie", False, True, False),
                ("W osi profilu", False, False, True),
                ("Nie określono", False, False, False),
            ):
                dialog.v_length_datum.set(label)
                root.update()
                assert tuple(bool(dc.find_withtag(t)) for t in
                             ("dimension_top", "dimension_bottom", "dimension_axis")) == (top, bottom, axis)
                if top or bottom or axis:
                    assert "1500 mm" in dc.itemcget("dimension_label", "text")
            dialog.v_length_datum.set("Po krótkiej stronie")
            dialog.v_angle_r.set("-40")
            assert not dc.find_withtag("dimension_top") and dc.find_withtag("dimension_bottom")
            dialog.v_angle_r.set("-50")
            assert dc.find_withtag("dimension_top") and dc.find_withtag("dimension_bottom")
            assert dialog.v_seam_edge.get() == "Bez znaczenia"
            x0, y, x1, _ = dc.coords("seam_pick_bottom")
            dc.event_generate("<Button-1>", x=int((x0+x1)/2), y=int(y))
            root.update()
            assert dialog.v_seam_edge.get() == "Dolna krawędź na rysunku"
            assert dc.find_withtag("seam_bottom") and dc.find_withtag("dimension_top")
            dialog._ok()
            assert dialog.result["seam_edge"] == "bottom" and dialog.result["length_datum"] == "short_edge"
            root.geometry("1440x900")
            root.update()
            assert not frame._compact_cutting and not frame._compact_right
            assert len(frame._cutting_split.panes()) == 2 and len(frame._result_split.panes()) == 3
            assert frame.tree_cuts.selection() == (iid,)
            stock_id = "profil_40x30x2"
            add_stock_bar(material_id=stock_id, length_mm=36000, qty=1)
            frame._refresh_materials()
            with patch("gui_cutting.messagebox.askyesno", return_value=False) as confirm:
                assert not frame._check_long_stock(load_stock_bars(), [CutItem(stock_id, 500, qty=4)])
                assert "6 × 6000 mm" in confirm.call_args.args[1]
            assert frame.tabs.tab(frame.tabs.select(), "text") == "Magazyn"
            assert frame.tree_stock.selection()
            with patch("gui_cutting.simpledialog.askstring", return_value="6000"), \
                 patch("gui_cutting.messagebox.askyesno", return_value=True), \
                 patch("gui_cutting.messagebox.showinfo"), \
                 patch("gui_cutting.messagebox.showerror") as errors:
                frame._correct_stock_geometry()
                errors.assert_not_called()
            row = load_cutting_stock_raw()["bars"][0]
            assert (row["length_mm"], row["qty"]) == (6000, 6)
            print("Ednor UI: 780/900/1440 px, paski akcji, rysunki i korekta metrażu działają.")
        finally:
            root.destroy()


if __name__ == "__main__":
    main()
