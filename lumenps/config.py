"""Processing options: one flat, validated set of settings.

Every option has a type, a default, limits and a plain-language description.
The web UI builds its settings panel from :func:`schema`, so the server and the
interface cannot drift apart.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields, field

from .errors import LumenError


def opt(default, label, help, *, choices=None, lo=None, hi=None, step=None, unit="", group="basic"):
    return field(default=default, metadata=dict(
        label=label, help=help, choices=choices, lo=lo, hi=hi, step=step, unit=unit, group=group))


@dataclass
class Options:
    objects: str = opt("auto", "Subjects", "Auto finds every separate item on the glass. "
                       "Single treats everything as one piece.",
                       choices=["auto", "single"])
    lamp_side: str = opt("auto", "Lamp side", "Which edge of the scan the light comes from. "
                         "Auto measures it from the scans.",
                         choices=["auto", "bottom", "top", "left", "right"])
    relief: float = opt(1.0, "Relief strength", "Scales surface slope. 1.0 assumes the lamp sits at "
                        "45 degrees. Raise it if relief looks too flat, lower it if too strong.",
                        lo=0.1, hi=4.0, step=0.05)
    flatten: float = opt(0.0, "Flatten", "Removes broad curl and bowing while keeping detail. "
                         "0 keeps the full shape.", lo=0.0, hi=1.0, step=0.05)
    elastic: bool = opt(True, "Follow bending", "Corrects small stretching and bending between "
                        "scans. Turn off only for perfectly rigid subjects.")
    clean: float = opt(0.6, "Noise cleanup", "Removes shading that no real surface could cause, "
                       "such as sensor noise. 0 keeps the raw measurement.",
                       lo=0.0, hi=1.0, step=0.05)
    highlights: bool = opt(True, "Repair glare and shadows", "Rebuilds pixels where one scan is "
                           "spoiled by glare or a cast shadow.")
    roughness: float = opt(0.55, "Base roughness", "Starting roughness of the material. Fine relief "
                           "is added on top.", lo=0.05, hi=1.0, step=0.05)
    holes: bool = opt(False, "Real holes", "Cuts out places where the lid shows through the subject. "
                      "Leave off if the subject has white parts.")
    output_scale: float = opt(1.0, "Output size", "Size of the saved maps relative to the scan.",
                              choices=[1.0, 0.5, 0.25], group="output")
    margin_mm: float = opt(1.0, "Margin", "Empty space kept around the subject.",
                           lo=0.0, hi=20.0, step=0.5, unit="mm", group="output")
    cutout: bool = opt(True, "Cut out the subject", "Saves transparent copies with the background "
                       "removed.", group="output")
    backlit: bool = opt(False, "Leaf backlight (SSS)", "Estimate how much light passes through a leaf. "
                        "Veins look darker and thin areas lighter.", group="output")
    atlas: str = opt("4096", "Shared sheet", "Also packs all subjects onto one square texture, at the "
                     "same scale. Used when a scan holds several.",
                     choices=["off", "2048", "4096", "8192"], unit="px", group="output")

    @classmethod
    def from_dict(cls, data: dict | None):
        """Build options from user input; unknown keys are ignored, bad values rejected."""
        out = cls()
        for f in fields(cls):
            if not data or f.name not in data or data[f.name] is None:
                continue
            v, m = data[f.name], f.metadata
            kind = type(f.default)
            try:
                if kind is bool:
                    if not isinstance(v, bool):
                        raise ValueError
                elif kind is float:
                    if isinstance(v, bool):
                        raise ValueError
                    v = float(v)
                else:
                    v = str(v)
            except (TypeError, ValueError):
                raise LumenError(f"{m['label']}: {v!r} is not a valid value.") from None
            if m["choices"] and v not in m["choices"]:
                raise LumenError(f"{m['label']} must be one of {', '.join(map(str, m['choices']))}.")
            if m["lo"] is not None and not (m["lo"] <= v <= m["hi"]):
                raise LumenError(f"{m['label']} must be between {m['lo']} and {m['hi']}.")
            setattr(out, f.name, v)
        return out

    def to_dict(self):
        return asdict(self)


def schema():
    return [dict(name=f.name, default=f.default, type=type(f.default).__name__, **f.metadata)
            for f in fields(Options)]
