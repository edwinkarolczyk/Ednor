"""Built-in preview profiles; no movement or controller integration."""
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class MachineProfile:
    label: str
    saw_limits: tuple[int, int] | None = None
    rotation_deg: int | None = None

    @property
    def rotary(self) -> bool:
        return self.rotation_deg is not None

    def angle_status(self, value) -> str:
        # Signed angle from the part drawing, not a CNC or motor coordinate.
        if isinstance(value, bool):
            return "invalid"
        try:
            angle = float(value)
        except (ValueError, TypeError, OverflowError):
            return "invalid"
        if not isfinite(angle) or not -60 <= angle <= 60:
            return "invalid"
        if self.saw_limits is None:
            return "not_checked"
        low, high = self.saw_limits
        return "in_range" if low <= angle <= high else "outside"

    @property
    def note(self) -> str:
        if self.rotary:
            return ("360° oznacza obrót profilu wokół osi, nie zakres skosu głowicy. "
                    "Podgląd nie sprawdza skosów ani nie wylicza ścieżki palnika.")
        if self.saw_limits:
            return ("Zakres sprawdzany dla znaków z rysunku. Zgodność zakresu nie potwierdza "
                    "ułożenia szwu ani wykonalności kompletnego cięcia.")
        return "Bez sprawdzania kątów dla konkretnej maszyny."


MACHINE_PROFILES = {
    "": MachineProfile("Bez wyboru maszyny"),
    "saw_0_60": MachineProfile("Piła 0°…+60°", (0, 60)),
    "saw_m60_0": MachineProfile("Piła −60°…0°", (-60, 0)),
    "saw_m45_60": MachineProfile("Piła −45°…+60°", (-45, 60)),
    "saw_m60_45": MachineProfile("Piła −60°…+45°", (-60, 45)),
    "laser_rotary": MachineProfile("Laser CNC · obrotnica 360°", rotation_deg=360),
    "plasma_rotary": MachineProfile("Plazma CNC · obrotnica 360°", rotation_deg=360),
}
MACHINE_SETTING = "machine_plugin"


def get_machine_profile(code: str | None) -> MachineProfile:
    return MACHINE_PROFILES.get(str(code or ""), MACHINE_PROFILES[""])


def machine_angle_issues(profile: MachineProfile, data: dict):
    """Report exact part/side without changing the order or stock."""
    if profile.saw_limits is None:
        return
    for bar_no, bar in enumerate(data.get("bars_used") or [], 1):
        for part_no, cut in enumerate(bar.get("cuts") or [], 1):
            for side, field in (("lewy", "angle_left"), ("prawy", "angle_right")):
                angle = cut.get(field)
                status = profile.angle_status(angle)
                if status in {"invalid", "outside"}:
                    yield bar_no, part_no, side, angle, status
