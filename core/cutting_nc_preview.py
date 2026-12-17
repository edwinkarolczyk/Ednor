"""Read-only operator preview. Does not output drive positions or machine commands."""
from __future__ import annotations

from html import escape
from math import isfinite

from core.cutting_units import length_datum_label, normalize_length_datum, normalize_seam_edge, seam_edge_label
from core.cutting_machine_profiles import get_machine_profile

SEAM_SIDES = ("Bez oznaczenia", "Góra", "Dół", "Lewa ścianka", "Prawa ścianka")


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if isfinite(n) else None


def classify_boundary(left_cut_end, right_cut_start):
    """Classify adjacent end lines, not merely absolute angle values."""
    left, right = _number(left_cut_end), _number(right_cut_start)
    if left is None or right is None or abs(left) > 60 or abs(right) > 60:
        return "invalid"
    return "candidate" if left == right else "separate"


def _angle(value):
    n = _number(value)
    if n is None or abs(n) > 60:
        return "Nieprawidłowy"
    if n == 0:
        return "0° │"
    return f"{n:+g}° " + ("╱" if n > 0 else "╲")


def _mm(value):
    n = _number(value)
    return f"{n:g} mm" if n is not None and n > 0 else "Nieznana"


def render_nc_preview(job, groups, *, missing_count=0, machine_code=None):
    profile = get_machine_profile(machine_code)
    e = lambda value: escape(str(value or ""))
    bars = []
    for bar_no, (material, source, stock_mm, cuts) in enumerate(groups, 1):
        pieces = []
        previous = None
        for part_no, cut in enumerate(cuts, 1):
            left, right = cut.get("angle_left"), cut.get("angle_right")
            label = e(cut.get("label")) or f"Detal {part_no}"
            seam_edge = normalize_seam_edge(cut.get("seam_edge"))
            seam_line = f'<p class="part-seam">Szew detalu: {seam_edge_label(seam_edge)}</p>' if seam_edge else ""
            datum = normalize_length_datum(cut.get("length_datum"))
            has_skos = any(_number(angle) not in (None, 0) for angle in (left, right))
            basis = (f'<p class="datum">Baza długości: {length_datum_label(datum)}</p>' if datum else
                     '<p class="datum invalid">Skos: nie określono bazy długości.</p>' if has_skos else "")
            def angle_cell(value):
                status = profile.angle_status(value)
                warning = '<small class="invalid">Poza zakresem wybranej piły</small>' if status == "outside" else ""
                return f'<dd>{_angle(value)}{warning}</dd>'

            if previous is not None and not profile.rotary:
                kind = classify_boundary(previous.get("angle_right"), left)
                if kind != "invalid" and "outside" in (profile.angle_status(previous.get("angle_right")), profile.angle_status(left)):
                    kind = "outside"
                boundary = {
                    "candidate": "Możliwe wspólne cięcie: zgodna linia ukosu. Sprawdź ułożenie szwu i rzaz.",
                    "separate": "Osobne cięcia: końce mają różne linie ukosu.",
                    "invalid": "Sprawdź dane: nieprawidłowy lub brakujący kąt.",
                    "outside": "Nie oceniono wspólnego cięcia: przynajmniej jeden kąt wykracza poza zakres piły.",
                }[kind]
                css = "invalid" if kind == "outside" else kind
                pieces.append(f'<li class="boundary {css}">{boundary}</li>')
            pieces.append(f'<li><article><h3>{part_no}. {label}</h3>'
                          f'<strong>{_mm(cut.get("length_mm"))}</strong>{basis}{seam_line}<dl>'
                          f'<div><dt>Lewy koniec</dt>{angle_cell(left)}</div>'
                          f'<div><dt>Prawy koniec</dt>{angle_cell(right)}</div>'
                          '</dl></article></li>')
            previous = cut
        if not pieces:
            continue
        options = "".join(f'<option value="{i}">{side}</option>' for i, side in enumerate(SEAM_SIDES))
        bars.append(f'<section><h2>Sztanga {bar_no} · {e(material)}</h2>'
                    f'<p class="muted">{_mm(stock_mm)} · {e(source) or "Źródło nieokreślone"}</p>'
                    f'<label for="seam-{bar_no}">Szew sztangi przed zapięciem</label>'
                    f'<div class="seam"><select id="seam-{bar_no}">{options}</select>'
                    '<svg viewBox="0 0 52 42" role="img" aria-label="Przekrój profilu od strony podawania">'
                    '<rect x="7" y="6" width="38" height="30" rx="3"/>'
                    '<circle class="top" cx="26" cy="6" r="4"/><circle class="bottom" cx="26" cy="36" r="4"/>'
                    '<circle class="far" cx="7" cy="21" r="4"/><circle class="near" cx="45" cy="21" r="4"/></svg></div>'
                    '<small>Lewa i prawa: patrząc od strony podawania. Nie weryfikuje zgodności z wymaganiem szwu na detalu.</small>'
                    f'<ol>{"".join(pieces)}</ol></section>')
    if not bars:
        raise ValueError("Kalkulacja nie zawiera detali do pokazania.")
    missing = f'<p class="missing" role="alert">Niepełny rozkrój: brak {missing_count:d} detali.</p>' if missing_count else ""
    return (
        '<!doctype html><html lang="pl"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Ednor Operator – podgląd rozkroju</title><style>'
        ':root{color-scheme:dark;font:16px system-ui;background:#11141a;color:#f3f5fa}'
        '*{box-sizing:border-box}body{max-width:48rem;margin:auto;padding:1rem}'
        'h1,h2,h3,p{margin:.4rem 0} header{margin-bottom:1rem}'
        '.muted,dt,small{color:#c0c8d6}section,aside,article{border-radius:14px;padding:.9rem}'
        'section{background:#1b222e;margin:1rem 0}aside{background:#3a2a12;color:#ffe1a3}'
        'ol{list-style:none;padding:0;margin:.9rem 0 0}li{margin:.4rem 0}article{background:#252f3e}'
        'article strong{font-size:1.75rem}dl{display:grid;grid-template-columns:repeat(2,1fr);margin:.5rem 0 0;gap:.45rem}'
        'dd{margin:0;font-size:1.25rem;font-weight:bold}dd small{display:block;font-size:.8rem;margin-top:.25rem}.boundary{padding:.15rem .65rem;font-size:.925rem}'
        '.missing{background:#562629;color:#ffe1e1;padding:.8rem;border-radius:8px}.candidate{color:#a1efc2}.separate{color:#ffd689}.invalid{color:#ffb4b4}'
        '.part-seam{color:#55e5ff}.seam{display:flex;align-items:center;gap:.5rem;margin:.25rem 0}'
        'select{min-height:44px;font:inherit;max-width:78%;border-radius:8px;padding:.25rem}'
        'svg{width:3.25rem;height:2.625rem}svg rect{fill:none;stroke:#aab8c9;stroke-width:2}'
        'svg circle{display:none;fill:#ffd689}'
        '.seam:has(option[value="1"]:checked) .top,.seam:has(option[value="2"]:checked) .bottom,'
        '.seam:has(option[value="3"]:checked) .far,.seam:has(option[value="4"]:checked) .near{display:block}'
        '</style></head><body><header><p class="muted">EDNOR · OPERATOR</p>'
        f'<h1>Podgląd rozkroju</h1><p>{e(job) or "Zlecenie bez nazwy"}</p></header>'
        '<aside><strong>Podgląd, nie program maszyny</strong><br>'
        'Znaki + i − pokazują przeciwne ukosy detalu, a nie nastawę silnika. '
        f'<p><strong>{e(profile.label)}</strong><br>{e(profile.note)}</p>'
        'Długości pochodzą z kalkulacji, nie są pozycjami wózka. Oznaczenia szwu są tymczasowe na tym ekranie.'
        '</aside>' + missing + "".join(bars) + '</body></html>'
    )
