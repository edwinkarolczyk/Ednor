from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core import cutting_storage as storage
from core.cutting_nc_preview import classify_boundary, render_nc_preview
from core.cutting_models import CutItem, StockBar
from core.cutting_preview_geometry import strip_outlines
from core.cutting_machine_profiles import MACHINE_SETTING, get_machine_profile, machine_angle_issues
from core.cutting_optimizer import optimize_cutting
from gui_cutting import CuttingFrame, _pick_orientation_for_previous
from check_ednor_core import _patch_portable_root


class NcPreviewTests(unittest.TestCase):
    def test_screen_outlines_preserve_cut_direction_and_do_not_overlap(self):
        a, b, c = strip_outlines([(0, 100, -60, -60), (100, 201, -60, -50),
                                 (201, 202, 60, 0)], 0, 24)
        self.assertEqual(a[2], b[0])
        self.assertEqual(a[4], b[6])
        self.assertLessEqual(b[2], c[0] + 1e-8)
        self.assertLessEqual(b[4], c[6] + 1e-8)
        self.assertGreaterEqual(a[0], 0)
        self.assertLess(a[0], a[6])
        self.assertGreater(c[0], c[6])
        self.assertEqual(c[2], c[4])
        self.assertLessEqual(c[4], 202)
        self.assertLess(c[6], c[4])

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
                "material_id,length_mm,angle_left,angle_right,qty,label,length_datum,seam_edge\n"
                "P,742,0,45,2,Pierwszy,long_edge,top\nP,650,45,0,1,Drugi,short_edge,bottom\n"
                "P,500,40,0,1,Starszy\n", encoding="utf-8"
            )
            with patch("gui_cutting.update_cutting_setting"), patch("gui_cutting.messagebox.showinfo"), \
                 patch("gui_cutting.messagebox.showerror") as error, \
                 patch("gui_cutting.filedialog.askopenfilename", return_value=imported), \
                 patch("gui_cutting.filedialog.asksaveasfilename", return_value=exported):
                CuttingFrame._import_cuts_csv(frame)
                CuttingFrame._export_cuts_csv(frame)
                error.assert_not_called()
            self.assertIn("Drugi,short_edge,bottom", exported.read_text(encoding="utf-8-sig"))
            self.assertIn("Starszy,", exported.read_text(encoding="utf-8-sig"))
        items = CuttingFrame._read_cut_items(frame)
        self.assertEqual([x.length_datum for x in items], ["long_edge", "short_edge", ""])
        self.assertEqual([x.length_mm for x in items], [742, 650, 500])
        self.assertEqual([x.seam_edge for x in items], ["top", "bottom", ""])
        self.assertEqual(CutItem.from_dict(items[0].to_dict()).length_datum, "long_edge")
        old = CutItem.from_dict({"material_id": "P", "length_mm": 500})
        self.assertEqual(old.length_datum, "")
        self.assertEqual(old.seam_edge, "")
        self.assertEqual(CutItem.from_dict(items[0].to_dict()).seam_edge, "top")
        result = optimize_cutting(job_id="Bazy", items=items, stock_bars=[StockBar("P", 6000)]).to_dict()
        cuts = result["bars_used"][0]["cuts"]
        self.assertEqual([cut["length_datum"] for cut in cuts], ["long_edge", "long_edge", "short_edge", ""])
        rendered = render_nc_preview("Bazy", [("Profil", "stock", 6000, cuts)])
        self.assertEqual(rendered.count("Baza długości: Po długiej stronie"), 2)
        self.assertIn("Baza długości: Po krótkiej stronie", rendered)
        self.assertIn("Skos: nie określono bazy długości.", rendered)
        self.assertEqual([cut["seam_edge"] for cut in cuts], ["top", "top", "bottom", ""])
        self.assertEqual(rendered.count("Szew detalu: Górna krawędź na rysunku"), 2)
        self.assertIn("Szew detalu: Dolna krawędź na rysunku", rendered)
        unsecured = {"angle_left": 0, "angle_right": 45}
        self.assertTrue(_pick_orientation_for_previous(45, unsecured)["_operator_flipped"])
        self.assertFalse(_pick_orientation_for_previous(45, {**unsecured, "seam_edge": "top"}).get("_operator_flipped"))

    def test_asymmetric_limits_and_rotary_not_interchangeable(self):
        for code, within, outside in (
            ("saw_0_60", [0, 60], [-1, -60]),
            ("saw_m60_0", [-60, 0], [1, 60]),
            ("saw_m45_60", [-45, 60], [-45.01, -60]),
            ("saw_m60_45", [-60, 45], [45.01, 60]),
        ):
            with self.subTest(machine=code):
                profile = get_machine_profile(code)
                self.assertEqual([profile.angle_status(n) for n in within], ["in_range"]*2)
                self.assertEqual([profile.angle_status(n) for n in outside], ["outside"]*2)
        for code in ("laser_rotary", "plasma_rotary"):
            profile = get_machine_profile(code)
            self.assertEqual(profile.rotation_deg, 360)
            self.assertEqual(profile.angle_status(60), "not_checked")
        self.assertEqual(get_machine_profile("unknown").angle_status(45), "not_checked")

    def test_machine_selection_drives_operator_export(self):
        cuts = [
            {"length_mm": 800, "angle_left": 0, "angle_right": -60},
            {"length_mm": 750, "angle_left": -60, "angle_right": 45},
        ]
        data = {"job_id": "Test", "bars_used": [{"material_id": "P", "bar_length_mm": 6000, "cuts": cuts}]}

        class Frame:
            _last_result_dict = data
            _settings = {}
            def _display_material(self, _material):
                return "Profil"
            def _render_summary(self, result):
                self.rendered = result
            def _refresh_machine_note(self):
                pass

        frame = Frame()
        frame.var_machine_name = type("Selected", (), {"get": lambda self: "Piła −45°…+60°"})()
        with patch("gui_cutting.update_cutting_setting") as save:
            CuttingFrame._save_machine_plugin(frame)
            save.assert_called_once_with(MACHINE_SETTING, "saw_m45_60")
        self.assertIs(frame.rendered, data)
        self.assertEqual(list(machine_angle_issues(get_machine_profile("saw_m45_60"), data)),
                         [(1, 1, "prawy", -60, "outside"), (1, 2, "lewy", -60, "outside")])
        self.assertEqual(list(machine_angle_issues(get_machine_profile("saw_m60_45"), data)), [])
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "android.html")
            with patch("gui_cutting.filedialog.asksaveasfilename", return_value=out), \
                 patch("gui_cutting.messagebox.showinfo"):
                CuttingFrame._export_nc_preview(frame)
            html = out.read_text(encoding="utf-8")
        self.assertIn("Piła −45°…+60°", html)
        self.assertEqual(html.count("Poza zakresem wybranej piły"), 2)
        self.assertNotIn("Możliwe wspólne cięcie", html)
        rotary = render_nc_preview("Test", [("Profil", "stock", 6000, cuts)], machine_code="plasma_rotary")
        self.assertIn("Plazma CNC · obrotnica 360°", rotary)
        self.assertIn("nie wylicza ścieżki palnika", rotary)
        self.assertNotIn("Poza zakresem wybranej piły", rotary)
        self.assertNotIn("Możliwe wspólne cięcie", rotary)

    def test_stock_meterage_is_not_one_bar_and_correction_preserves_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            import core.ednor_paths as paths
            with patch.object(paths, "app_base_dir"):
                _patch_portable_root(Path(tmp))
                stock_id = "profil_40x30x2"
                tr = storage.save_transport({"lines": [{"material_id": stock_id,
                                                        "bar_length_mm": 6000, "qty": 6, "price_per_m": 44}]})
                original = storage.load_cutting_stock_raw()["bars"][0]
                self.assertEqual((original["length_mm"], original["qty"]), (6000, 6))
                items = [CutItem(stock_id, 500, qty=4)]
                args = dict(job_id="Próba", items=items, saw_kerf_mm=2.5)
                good = optimize_cutting(stock_bars=storage.load_stock_bars(), **args).to_dict()
                self.assertEqual(good["bars_used"][0]["bar_length_mm"], 6000)
                self.assertEqual(good["bars_used"][0]["waste_mm"], 3992.5)

                # Represents an incorrectly saved total in a single-bar field.
                bad = dict(original, length_mm=36000, qty=1)
                spent = dict(original, id="empty", length_mm=12000, qty=0)
                storage.save_cutting_stock_raw({"bars": [bad, spent], "offs": []})
                self.assertEqual([(bar.length_mm, bar.qty) for bar in storage.load_stock_bars()], [(36000, 1)])
                with self.assertRaises(ValueError):
                    storage.correct_full_stock_bar(bad, 5000)
                self.assertEqual(storage.load_cutting_stock_raw()["bars"][0], bad)
                self.assertEqual(storage.correct_full_stock_bar(bad, 6000), 6)
                repaired = storage.load_cutting_stock_raw()["bars"][0]
                self.assertEqual(repaired, original)
                self.assertEqual(storage.load_transports_raw()["transports"][0], tr)
                self.assertEqual(optimize_cutting(stock_bars=storage.load_stock_bars(), **args).to_dict(), good)
                with self.assertRaises(ValueError):
                    storage.correct_full_stock_bar(bad, 6000)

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
