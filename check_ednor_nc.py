from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core import cutting_storage as storage
from core.cutting_nc_preview import classify_boundary, render_nc_preview
from core.cutting_models import CutItem, StockBar
from core.cutting_optimizer import optimize_cutting
from gui_cutting import CuttingFrame


class NcPreviewTests(unittest.TestCase):
    def test_adjacent_physical_lines(self):
        for left, right, expected in (
            (45, 45, "candidate"), (0, 0, "candidate"), (-60, -60, "candidate"),
            (45, 40, "separate"), (45, -45, "separate"), (45, 45.01, "separate"),
            (None, 0, "invalid"), (61, 61, "invalid"), (float("nan"), 0, "invalid"),
        ):
            with self.subTest(left=left, right=right):
                self.assertEqual(classify_boundary(left, right), expected)

    def test_call_from_gui_with_real_result(self):
        result = optimize_cutting(
            job_id="Próba <test>",
            items=[CutItem("profil", 742, 0, 45, 1, "<script>alert(1)</script>"),
                   CutItem("profil", 650, 45, 40, 1, "Drugi"),
                   CutItem("profil", 500, -45, 0, 1, "Trzeci"),
                   CutItem("brak", 500)],
            stock_bars=[StockBar("profil", 6000)],
        ).to_dict()
        class Frame:
            _last_result_dict = result
            def _display_material(self, material_id):
                return "Profil 40×30×2"
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp, "ednor-operator.html")
            with patch("gui_cutting.filedialog.asksaveasfilename", return_value=output), \
                 patch("gui_cutting.messagebox.showinfo"), \
                 patch("gui_cutting.messagebox.showerror") as error, \
                 patch.object(storage, "accept_cutting_calculation") as accept:
                CuttingFrame._export_nc_preview(Frame())
                error.assert_not_called()
                accept.assert_not_called()
            content = output.read_text(encoding="utf-8")
        for value in ("Próba &lt;test&gt;", "Profil 40×30×2", "742 mm",
                      "Możliwe wspólne cięcie", "Osobne cięcia", "Szew sztangi", "brak 1 detali"):
            self.assertIn(value, content)
        self.assertNotIn("<script", content)
        self.assertNotIn("accepted_at", result)

    def test_length_datums_survive_csv_and_optimization_without_changing_lengths(self):
        class Tree:
            values = {}
            def insert(self, _parent, _position, values):
                self.values[str(len(self.values))] = values
            def get_children(self):
                return list(self.values)
            def item(self, iid, attribute):
                assert attribute == "values"
                return self.values[iid]

        class Frame:
            tree_cuts = Tree()
            _insert_cut_row = CuttingFrame._insert_cut_row
            _cut_rows_for_csv = CuttingFrame._cut_rows_for_csv
            def _remember_last_material(self, _material):
                pass

        frame = Frame()
        with tempfile.TemporaryDirectory() as tmp:
            imported = Path(tmp, "import.csv")
            exported = Path(tmp, "export.csv")
            imported.write_text(
                "material_id,length_mm,angle_left,angle_right,qty,label,length_datum\n"
                "P,742,0,45,2,Pierwszy,long_edge\nP,650,45,0,1,Drugi,short_edge\n"
                "P,500,40,0,1,Starszy\n", encoding="utf-8"
            )
            with patch("gui_cutting.update_cutting_setting"), patch("gui_cutting.messagebox.showinfo"), \
                 patch("gui_cutting.messagebox.showerror") as error, \
                 patch("gui_cutting.filedialog.askopenfilename", return_value=imported), \
                 patch("gui_cutting.filedialog.asksaveasfilename", return_value=exported):
                CuttingFrame._import_cuts_csv(frame)
                CuttingFrame._export_cuts_csv(frame)
                error.assert_not_called()
            self.assertIn("Drugi,short_edge", exported.read_text(encoding="utf-8-sig"))
            self.assertIn("Starszy,", exported.read_text(encoding="utf-8-sig"))
        items = CuttingFrame._read_cut_items(frame)
        self.assertEqual([x.length_datum for x in items], ["long_edge", "short_edge", ""])
        self.assertEqual([x.length_mm for x in items], [742, 650, 500])
        self.assertEqual(CutItem.from_dict(items[0].to_dict()).length_datum, "long_edge")
        old = CutItem.from_dict({"material_id": "P", "length_mm": 500})
        self.assertEqual(old.length_datum, "")
        result = optimize_cutting(job_id="Bazy", items=items, stock_bars=[StockBar("P", 6000)]).to_dict()
        cuts = result["bars_used"][0]["cuts"]
        self.assertEqual([cut["length_datum"] for cut in cuts], ["long_edge", "long_edge", "short_edge", ""])
        rendered = render_nc_preview("Bazy", [("Profil", "stock", 6000, cuts)])
        self.assertEqual(rendered.count("Baza długości: Po długiej stronie"), 2)
        self.assertIn("Baza długości: Po krótkiej stronie", rendered)
        self.assertIn("Skos: nie określono bazy długości.", rendered)

    def test_empty_result_is_not_exported(self):
        with self.assertRaises(ValueError):
            render_nc_preview("Puste", [("Profil", "stock", 6000, [])])

    def test_dry_run_counts_offcuts_exactly_without_writes(self):
        stock = {"bars": [{"id": "a", "material_id": "P", "length_mm": 6000, "qty": 1}],
                 "offs": [{"id": "b", "material_id": "P", "length_mm": 2000, "qty": 1}]}
        piece = {"source": "offcut", "material_id": "P", "bar_length_mm": 2000}
        storage._validate_acceptance_available_stock({"bars_used": [piece]}, stock)
        with self.assertRaises(ValueError):
            storage._validate_acceptance_available_stock({"bars_used": [piece, piece]}, stock)
        with self.assertRaises(ValueError):
            storage._validate_acceptance_available_stock({"bars_used": [{**piece, "source": "stock"}]}, stock)
        self.assertEqual(stock["offs"][0]["qty"], 1)
        self.assertEqual(stock["bars"][0]["qty"], 1)


if __name__ == "__main__":
    unittest.main()
