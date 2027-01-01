<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
  <img src="docs/assets/logo-light.svg" width="380" alt="LUMEN-PS">
</picture>

### Turn a flatbed scanner into a surface scanner

Scan something flat four times, a quarter turn apart. Get its relief, colour and outline as texture maps.

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/assets/hero-still.webp">
  <img src="docs/assets/hero.webp" alt="Scanned leaves and flower petals. A light circles over them and picks out their veins and folds.">
</picture>

*Real leaves and petals from an office scanner, lit using only the maps LUMEN-PS made.*

[Start](#start) · [Scan](#scan-something) · [Maps](#what-you-get) · [Examples](#examples) · [How it works](#how-it-works) · [Accuracy](#is-the-result-right)

</div>

## Start

You need Windows, a flatbed scanner and [Python 3.11 or newer](https://www.python.org/downloads/).

1. Download this repository (**Code**, then **Download ZIP**) and unpack it.
2. Connect the scanner and switch it on.
3. Double-click `run.bat`.

The first start installs what it needs and adds a desktop shortcut. After that the app opens in your browser in a few seconds, also without internet. Nothing is uploaded; the app only answers this computer.

No scanner at hand? Press **New scan**, drop the four leaf scans from [`examples/try-it`](examples/try-it) into the window and press **Build maps**.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/app-dark.webp">
  <img src="docs/assets/app-light.webp" alt="The app with a finished leaf. Scans are listed on the left, the leaf is relit in the middle, and quality, light and download controls are on the right.">
</picture>

## Scan something

<table>
<tr>
<td width="33%" align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/place-dark.webp"><img src="docs/assets/place-light.webp" alt="An open scanner seen from above, with a leaf on the glass"></picture></td>
<td width="33%" align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/turn-dark.webp"><img src="docs/assets/turn-light.webp" alt="The same leaf after a quarter turn on the glass"></picture></td>
<td width="33%" align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/build-dark.webp"><img src="docs/assets/build-light.webp" alt="Three cards showing the leaf as a colour map, a normal map and a height map"></picture></td>
</tr>
<tr>
<td valign="top"><b>1. Place and scan</b><br>Lay the subject on the glass and press <b>Scan 1 of 4</b>.</td>
<td valign="top"><b>2. Turn and scan again</b><br>Give it a quarter turn, same side down. Repeat until all four are done.</td>
<td valign="top"><b>3. Build maps</b><br>One subject takes one to three minutes.</td>
</tr>
</table>

You do not need to be precise. Turns may be off by many degrees, go either way round, and the subject may shift or bend a little. The app measures what really happened.

Every scan is checked as it comes in, so a repeated angle, a subject turned over, a cut-off edge or an empty glass shows up while you are still at the scanner. Subjects that lie too close together are noticed when building.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/mistakes-dark.webp">
  <img src="docs/assets/mistakes-light.webp" alt="Four mistakes. The same turn scanned twice, the subject turned over, two subjects almost touching, and a subject hanging over the edge of the glass.">
</picture>

### Eight scans for cleaner relief

Four scans are enough for most subjects. For shiny or bumpy ones, set **Number of scans** to 8 and turn the subject by an eighth each time. The extra scans average out noise and show which ones were spoiled by glare or shadow. On computed test surfaces this cut the error of the normals by about a third for matte subjects and up to half for shiny ones ([numbers](docs/how-it-works.md#four-scans-against-eight)). It takes twice as long.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/eight-dark.webp">
  <img src="docs/assets/eight-light.webp" alt="Two circles of light positions around a leaf. Four scans a quarter turn apart leave one measurement to spare. Eight scans an eighth of a turn apart leave five.">
</picture>

You can also start with four and switch to eight afterwards. The app keeps your scans and asks for the four angles in between.

### Both sides of a leaf

Turn on **Double-sided scan** under **Scanning** before building the maps. You can do this after the first four scans. Use one leaf and keep the same resolution throughout.

1. Place the front against the glass. Follow the leaf pictures for four scans, turning a quarter turn each time.
2. Flip the leaf over and keep the back against the glass for four more scans. Either side can start at any angle. Aim for a quarter turn between scans on each side.
3. Press **Build maps** once. Switch between **Front** and **Back** in Maps to check the veins at the same zoom.

Use **Import front** and **Import back** to load the two sets in either order. You can also drop files onto the matching row. To import all eight together, number the front files 1–4 and the back files 5–8. The app sorts each batch by filename and leaves the slot open if a file fails. Leave the back images as scanned.

The `front/` and `back/` folders contain separate maps with identical dimensions and cut-outs. Use the same UVs for both. The app mirrors and aligns the back and adjusts its normal directions. **Outline overlap** measures how well the two outlines fit before they share a cut-out. A symmetric leaf can fit more than one way, and bending can move individual veins. Check the tip, stem and main veins before using the material.

### Estimated leaf backlight

Enable **Leaf backlight (SSS)** under **Files** for either scanning mode. Use `backlit.png` as a linear, non-colour mask for transmission or subsurface weight. Light areas pass more light and dark veins pass less. Invert it inside the cut-out if your shader expects white for thick areas.

The estimate looks for fine veins and wider midribs in both colour and surface relief. Printed markings, folds and shadows can look like veins. A reflected-light scan does not measure physical thickness or scattering distance.

### From files

Already have scans? Drop the four or eight image files into the window. PNG or TIFF is best. JPEG works, but its compression shows up as fake texture.

> [!CAUTION]
> Hard, heavy or sharp objects can scratch or crack the glass. Never press something flat with the lid.

## What you get

| Colour | Normal | Height |
|:--:|:--:|:--:|
| ![Colour of a leaf, without shading](docs/assets/map-colour.webp) | ![Normal map of the same leaf](docs/assets/map-normal.webp) | ![Height map of the same leaf](docs/assets/map-height.webp) |
| **Roughness** | **Cut-out** | **All together, relit** |
| ![Roughness map of the same leaf](docs/assets/map-roughness.webp) | ![The leaf with its background removed](docs/assets/map-cutout.webp) | ![The leaf lit from the side using its maps](docs/assets/map-relit.webp) |

| Map&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; | Files | Contents |
|:--|:--|:--|
| <img src="docs/assets/icons/colour.svg" width="24" align="absmiddle" alt="">&nbsp;&nbsp;Colour | `albedo_srgb.png`<br>`albedo.png` | Colour without shading. 8-bit sRGB for normal use, 16-bit linear for calculations. |
| <img src="docs/assets/icons/normal.svg" width="24" align="absmiddle" alt="">&nbsp;&nbsp;Normal | `normal_gl.png`<br>`normal_dx.png` | Which way each point faces, 16-bit. Two versions, see below. |
| <img src="docs/assets/icons/height.svg" width="24" align="absmiddle" alt="">&nbsp;&nbsp;Height | `height.png`<br>`height_mm.tif` | Height, 16-bit with white closest to you, and in millimetres as 32-bit. |
| <img src="docs/assets/icons/roughness.svg" width="24" align="absmiddle" alt="">&nbsp;&nbsp;Roughness | `roughness.png` | An estimate: your base value plus very fine relief. |
| Backlit (optional) | `backlit.png` | Estimated leaf transmission, 16-bit grayscale. |
| <img src="docs/assets/icons/cutout.svg" width="24" align="absmiddle" alt="">&nbsp;&nbsp;Cut-out | `alpha.png`<br>`*_rgba.png` | The outline, and copies with the background removed. |
| <img src="docs/assets/icons/report.svg" width="24" align="absmiddle" alt="">&nbsp;&nbsp;Report | `report.txt`<br>`result.json`<br>`checks/` | How well the scans lined up, and where glare or shadow was repaired. |
| <img src="docs/assets/icons/sheet.svg" width="24" align="absmiddle" alt="">&nbsp;&nbsp;Sheet | `subject_01/`<br>`atlas/` | With several subjects on the glass: a folder for each, and one square sheet with all of them at the same scale. Leave at least 5 mm between them. |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/several-dark.webp">
  <img src="docs/assets/several-light.webp" alt="Two leaves and two petals on the glass are each found, saved in a folder of their own, and packed together on one shared sheet.">
</picture>

### Which normal map?

Both hold the same surface. Programs disagree on whether green means up or down, so pick the one yours expects. If bumps look like dents, try the other.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/normal-dark.webp">
  <img src="docs/assets/normal-light.webp" alt="Two colour keys. In normal_gl.png, for Blender, Unity and Godot, slopes facing up are green. In normal_dx.png, for Unreal Engine, slopes facing down are green. In both, slopes facing right are pink.">
</picture>

## Examples

Each subject shows its colour, its normal map and the relit result, left to right. Click a picture for its maps, free to use.

Everything on the glass is scanned at once and comes out on one sheet:

<table>
<tr>
<td width="33%" align="center"><a href="examples/dry-leaves"><img src="examples/dry-leaves/preview.webp" alt="Seven dry leaves on one sheet"><br>Seven dry leaves</a></td>
<td width="33%" align="center"><a href="examples/red-flower"><img src="examples/red-flower/preview.webp" alt="Three leaves and two red petals on one sheet"><br>Red flower, leaves and petals</a></td>
<td width="33%" align="center"><a href="examples/yellow-flower"><img src="examples/yellow-flower/preview.webp" alt="Three leaves and three yellow petals on one sheet"><br>Yellow flower, leaves and petals</a></td>
</tr>
</table>

Or one subject at a time:

<table>
<tr>
<td width="25%" align="center"><a href="examples/karalioki-leaf"><img src="examples/karalioki-leaf/preview.webp" alt=""><br>Karalioki leaf</a></td>
<td width="25%" align="center"><a href="examples/kiwi-leaf"><img src="examples/kiwi-leaf/preview.webp" alt=""><br>Kiwi leaf</a></td>
<td width="25%" align="center"><a href="examples/circuit-board"><img src="examples/circuit-board/preview.webp" alt=""><br>Circuit board</a></td>
<td width="25%" align="center"><a href="examples/napkin"><img src="examples/napkin/preview.webp" alt=""><br>Paper napkin</a></td>
</tr>
</table>

Sizes and height ranges are in the [examples folder](examples).

### Try it with our scans

The four raw scans of the karalioki leaf are in [`examples/try-it`](examples/try-it), at the full 1200 dpi. They build into maps of 3084 × 1905 px:

<a href="examples/try-it"><img src="docs/assets/try-it.webp" alt="The karalioki leaf relit, and two close-ups of 12 mm of it, relit and as a normal map. Single cells between the veins are visible."></a>

*The whole leaf, and 12 mm of it at full detail, relit and as a normal map.*

### A hard case: packing foam

A sheet of white foam from a phone box, 75 × 159 mm. It is shiny, soft enough to stretch between scans, and so thick that the lid stayed open.

<a href="examples/packing-foam"><img src="docs/assets/foam.webp" alt="The foam sheet in colour, as a normal map and relit, with a long dent across it. Two close-ups of the dent show the single foam cells and fine wrinkles."></a>

*Colour, normal map and relit, with 12 mm around the dent enlarged. 22% of the surface needed glare or shadow repair. Built with **Flatten** at 1, because light from under the open lid had bent the broad shape.*

### Pale on pale

<img src="docs/assets/brushstrokes.webp" width="300" align="right" alt="Strokes of white paint on a green ruled card, shown in colour with a band of the normal map across the middle.">

White paint on a card works too, where parts of the subject are as bright as the lid behind it. These brushstrokes were scanned by a user, who shared them in [issue 3](../../issues/3). They stay part of the subject instead of being cut out as background.

<br clear="right">

## Before and now

The engine was rewritten from scratch. These normal maps come from the same scans, at the same place. The previous version was given the correct lamp side by hand, so this is its best result:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/compare-dark.webp">
  <img src="docs/assets/compare-light.webp" alt="Three subjects, each with the normal map of the previous version and of this one, at the same place. The older maps are blotchy and speckled. The new ones are clean: every small vein of the karalioki leaf and the smooth bare board show.">
</picture>

*Karalioki leaf, dry leaf, circuit board. The board shows the smallest difference: it is rigid, so it was easy to line up before too.*

On a computed leaf whose true shape is known, normals were off by 15.6 degrees on average before, and by 0.5 now:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/known-dark.webp">
  <img src="docs/assets/known-light.webp" alt="A computed leaf surface. The true normal map, the previous version's result, which is speckled and broken up, and this version's result, which looks the same as the true one.">
</picture>

## How it works

The lamp and the sensor sit side by side on the scanner's bar. That small gap is enough for the light to arrive at an angle, so a slope facing the lamp looks a little brighter than one facing away.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/scanner-dark.webp">
  <img src="docs/assets/scanner-light.webp" alt="A scanner seen from the side, with a close-up of the moving bar. The lamp and the sensor sit side by side with a small gap between them. The lamp's light reaches the subject at an angle, while the sensor looks straight up.">
</picture>

Turning the subject moves the light around it, and comparing the scans separates the relief from the colour.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/turns-dark.webp">
  <img src="docs/assets/turns-light.webp" alt="Four scans of a leaf. On the glass the leaf turns while the lamp stays below it. Seen from the leaf, the light comes from below, the right, above and the left, and different slopes light up each time.">
</picture>

This is what the light alone changes on a real leaf:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/difference-dark.webp">
  <img src="docs/assets/difference-light.webp" alt="The same leaf four times, coloured by how much each scan differs from the average. With the light below, slopes facing down are brighter. With the light above, the same slopes are darker. Left and right are opposite in the same way.">
</picture>

*Each scan compared with the average of all four, strengthened to make it visible. Orange is brighter, blue is darker.*

From there, every build goes through the same ten steps:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/stages-dark.webp">
  <img src="docs/assets/stages-light.webp" alt="Ten stages shown on a leaf: find, pair, align, lamp, colour offset, solve, cut out, height, check, save.">
</picture>

### Finding the lamp

Scanners have their lamp on different sides, and the wrong side turns every bump into a dent. So the side is measured from the scans.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/lamp-dark.webp">
  <img src="docs/assets/lamp-light.webp" alt="Three steps. Of all lines through the leaf, only one gives a possible surface, with the lamp at one of its ends. The lid next to the leaf is darker on the side away from the lamp, which tells the end. The line is then turned a few degrees to where the light really comes from.">
</picture>

### Lining up the scans

No two turns are exact, and soft subjects bend. The app finds the turn, the position and the bending of every scan.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/aligning-dark.webp">
  <img src="docs/assets/aligning-light.webp" alt="Four stages. Find the turn by trying every angle. Shift all four scans into place together. Follow the bending on a flexible grid. Sample once, straight from the original pixels.">
</picture>

This is the difference it makes on a real leaf:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/align-dark.webp">
  <img src="docs/assets/align-light.webp" alt="The four scans averaged, enlarged. After the rough match the veins are blurred. After fine alignment even the smallest cells of the leaf are sharp.">
</picture>

*All four scans on top of each other, about 9 mm wide. Any detail that is out of place turns to blur.*

### Repairing glare and shadow

At every point the four brightness values must follow one smooth wave. Where glare or shadow spoiled a scan, they do not fit. That scan is left out and the point is solved from the other three.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/repair-dark.webp">
  <img src="docs/assets/repair-light.webp" alt="Four measurements that no wave can pass through. The first is too bright because of glare. Without it, a wave passes exactly through the other three.">
</picture>

On the normal map, wrong pixels are replaced with measured ones. Nothing is filled in from the neighbours.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/pixels-dark.webp">
  <img src="docs/assets/pixels-light.webp" alt="A small piece of a normal map, pixel by pixel. Three pixels have wrong colours, then get the right ones from three scans, then the noise around them fades while the vein stays sharp.">
</picture>

A glossy leaf shows where this matters. About a fifth of this one was repaired, mostly on its shiny ridges and folds:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/coverage-dark.webp">
  <img src="docs/assets/coverage-light.webp" alt="A glossy karalioki leaf, and the same leaf in grey with the repaired places marked in amber. They follow the fine veins and the folds.">
</picture>

### Cutting out the subject

The shadow falls on a different side in every scan, so what the scans share is the subject alone.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/shadow-dark.webp">
  <img src="docs/assets/shadow-light.webp" alt="A leaf with its shadow on the side away from the lamp. In four lined-up scans the shadow lies on four different sides. The final outline follows the leaf only.">
</picture>

The edge is placed to a fraction of a pixel, so even small subjects get a smooth outline.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/edge-dark.webp">
  <img src="docs/assets/edge-light.webp" alt="A row of pixels at the edge of a leaf, three times. First every edge pixel is filled by how much leaf it holds. A yes-or-no choice turns that into a staircase. Following the partly filled pixels gives a smooth curve in the same place.">
</picture>

### From tilt to height

The scans give the tilt of every point. Height comes from the one surface that fits all those tilts best.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/raise-dark.webp">
  <img src="docs/assets/raise-light.webp" alt="Short lines showing the tilt of single points, the same lines joined into hills, and a round trip on the surface that goes up 3, up 1, down 2 and down 1, which ends 1 too high.">
</picture>

The maths, the colour correction and the roughness estimate are in [How LUMEN-PS works](docs/how-it-works.md).

## Is the result right?

Every result is measured, not assumed. The shading in opposite scans cancels out, so the two opposite pairs must show the same picture. Any shift left between them is an alignment error, and the app shows it as **Scans agree to**. With eight scans, more such pictures are compared.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/check-dark.webp">
  <img src="docs/assets/check-light.webp" alt="Three steps. Two scans lit from opposite sides add up to a leaf without shading. Scans 1 and 3 give one such picture, scans 2 and 4 another. Laid on top of each other and enlarged, any gap between the two is an alignment error.">
</picture>

| Result | Meaning |
|:--|:--|
| <img src="docs/assets/icons/good.svg" width="24" align="absmiddle" alt="">&nbsp;&nbsp;**Good** | Typically under 0.4 px, which is 0.01 mm at 1200 dpi. |
| <img src="docs/assets/icons/usable.svg" width="24" align="absmiddle" alt="">&nbsp;&nbsp;**Usable** | Some areas are further off, or a lot of glare had to be repaired. |
| <img src="docs/assets/icons/poor.svg" width="24" align="absmiddle" alt="">&nbsp;&nbsp;**Poor** | Scan again without moving or bending the subject between turns. |

The **Check** map shows where the scans disagree with a matte surface.

Two things cannot be measured from the scans, however many there are:

- **Overall relief strength.** It depends on the angle of the scanner's lamp, taken to be 45 degrees. If everything looks too flat or too strong, change **Relief strength** once and keep it for your scanner.
- **Overall tilt.** The subject is assumed to lie level on the glass.

The side the light comes from differs between scanners, and it is measured from the scans every time. In the rare case that a subject gives no clue, the app says so and uses the side found in your earlier scans. If relief looks inside out in every program, set **Lamp side** yourself.

## What scans well

| <img src="docs/assets/icons/good.svg" width="20" align="absmiddle" alt="">&nbsp;&nbsp;Good | <img src="docs/assets/icons/usable.svg" width="20" align="absmiddle" alt="">&nbsp;&nbsp;Difficult |
|:--|:--|
| Leaves, petals, bark | Foil, coins, glossy plastic, anything wet |
| Paper, card, embossed prints | See-through materials |
| Fabric, leather | Deep objects that lift off the glass |
| Bare circuit boards | Pure white areas, which the scanner clips |

If a subject has white parts, they are kept. If it has real holes, switch on **Real holes** to cut them out.

## Will my scanner work?

It works with flatbed scanners of any brand that have a Windows (WIA) driver, including office machines that also have a paper feeder. LUMEN-PS asks the driver which resolutions and settings it offers and uses those. If several scanners are connected, choose one at the bottom of the sidebar.

What matters is the light. Thin CIS scanners, common in home printers, work because their lamp sits to one side of the sensor. It does not matter which side. A scanner that lights the glass evenly from both sides gives little or no relief.

Switch off automatic exposure and colour correction in the driver if it offers them, and use 600 or 1200 dpi. If your scanner only works with its own program, save the scans there and import the files.

So far it has been tried on a real HP LaserJet M1130/M1132. Other makes have only been simulated, so reports are welcome.

## Without the app

```powershell
.venv\Scripts\python -m lumenps build a.png b.png c.png d.png -o maps --dpi 1200
```

Give it four files a quarter turn apart or eight an eighth apart, in any order. Every setting in the app is also an option here. Add `--help` to list them.

For both sides, put the four front files first. The backlight option also works on its own.

```powershell
.venv\Scripts\python -m lumenps build f1.png f2.png f3.png f4.png b1.png b2.png b3.png b4.png --double-sided --backlit --dpi 1200 -o leaf
```

## Development

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

The accuracy tests render scans of a surface whose shape is known, then compare the finished maps with it. No scanner is needed. The pictures on this page are made by the scripts in [`docs/illustrations`](docs/illustrations).

[MIT License](LICENSE)
