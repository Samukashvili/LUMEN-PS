"""Write the README's icons: one 24 px grid, one line weight, greys that hold on light and dark pages.

    python docs/illustrations/icons.py
"""
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "assets" / "icons"
LINE, MARK, GOOD, BAD = "#808080", "#D08420", "#2E9E5B", "#D9534A"
fill = lambda d, c=MARK: f'<path d="{d}" fill="{c}" stroke="none"/>'
mark = lambda d, c=MARK: f'<path d="{d}" stroke="{c}"/>'
ICONS = {
    # maps
    "colour": '<path d="M12 3.500c3.600 4.200 5.750 7.200 5.750 10.250a5.750 5.750 0 0 1-11.500 0C6.250 10.700 8.400 7.700 12 3.500z"/>' + mark("M9.300 14a2.800 2.800 0 0 0 2.700 2.800"),
    "normal": '<path d="M3.500 18.500c3.500 0 4.500-6 8.500-6s5 6 8.500 6"/>' + mark("M12 9V3.500M9.800 5.500 12 3.300l2.200 2.200M6 12.500 3.200 8.800M3 11.300V8.500h2.800M18 12.500l2.800-3.700M21 11.300V8.500h-2.800"),
    "height": '<path d="M2.800 19.500 9.300 6l6.500 13.500z"/>' + mark("M20 6.500v12.500M18 8.300l2-2 2 2M18 17.200l2 2 2-2"),
    "roughness": '<circle cx="12" cy="12" r="8.500"/>' + "".join(f'<circle cx="{x}" cy="{y}" r="1.050" fill="{MARK}" stroke="none"/>' for x, y in ((12, 7.300), (15.300, 10), (12, 12), (16.200, 13.800), (13.300, 16.500), (8.700, 9.600), (8.700, 14.600))),
    "cutout": '<path d="M5 19c-2-8 3-14 14-14 0 11-6 16-14 14z" stroke-dasharray="2.600 2.700"/>' + mark("M5 19 13.500 10.500"),
    "report": '<path d="M6.500 3.500h7.500l4.500 4.500v12.500h-12zM13.800 3.700V8.200h4.500"/>' + mark("m9 14.500 2.300 2.300 4-4.500"),
    "sheet": '<rect x="3.500" y="3.500" width="17" height="17" rx="2"/><path d="M12 3.500v17M3.500 12H12"/>' + mark("M14.700 15.500c0-3 1-5 2.300-6.500 1 1.500 1.500 3.500 0 6.500z"),
    # results
    "good": f'<circle cx="12" cy="12" r="8.500" stroke="{GOOD}"/>' + mark("m8.300 12.300 2.600 2.600 4.900-5.600", GOOD),
    "usable": mark("M12 4 2.800 19.500h18.400zM12 10v4.300M12 16.900v.2"),
    "poor": f'<circle cx="12" cy="12" r="8.500" stroke="{BAD}"/>' + mark("m9 9 6 6M15 9l-6 6", BAD),
}

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, body in ICONS.items():
        (OUT / f"{name}.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" '
            f'stroke="{LINE}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{body}</svg>\n', encoding="utf-8")
    # the logo, for light and dark pages
    logo = (OUT.parents[2] / "lumenps/static/brand/lumen-ps-horizontal-dark.svg").read_text(encoding="utf-8")
    (OUT.parent / "logo-dark.svg").write_text(logo, encoding="utf-8")
    (OUT.parent / "logo-light.svg").write_text(logo.replace("#F4F0E7", "#1B1B1B").replace("#FFB454", "#F5A33B"), encoding="utf-8")
