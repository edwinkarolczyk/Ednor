"""Desktop smoke check. Run with a display, e.g. python check_ednor_ui.py."""
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk

from check_ednor_core import _patch_portable_root
from gui_cutting import CuttingFrame, _CutRowDialog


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
            frame = CuttingFrame(root)
            frame.pack(fill="both", expand=True)
            frame._select_tab_by_text("Rozkrój")
            root.geometry("900x650")
            root.update()
            assert frame._compact_cutting and frame._compact_right
            frame._choose_cutting_pane(0)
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
            dialog.win.destroy()
            root.geometry("1440x900")
            root.update()
            assert not frame._compact_cutting and not frame._compact_right
            assert len(frame._cutting_split.panes()) == 2 and len(frame._result_split.panes()) == 3
            assert frame.tree_cuts.selection() == (iid,)
            print("Ednor UI: 780/900/1440 px, zawijanie, panele i rysunek kąta działają.")
        finally:
            root.destroy()


if __name__ == "__main__":
    main()
