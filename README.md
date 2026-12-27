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

[Start](#start) · [Scan](#scan-something) · [Maps](#what-you-get) · [Examples](#examples) · [How it works](docs/how-it-works.md)

</div>

## Start

You need Windows, a flatbed scanner and [Python 3.11 or newer](https://www.python.org/downloads/).

1. Download this repository (**Code**, then **Download ZIP**) and unpack it.
2. Connect the scanner and switch it on.
3. Double-click `run.bat`.

The first start installs what it needs and adds a desktop shortcut. After that the app opens in your browser in a few seconds, also without internet. Nothing is uploaded; the app only answers this computer.

No scanner at hand? Drop the four files from [`examples/try-it`](examples/try-it) into the window and press **Build maps**.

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

Each picture shows the colour, the normal map and the relit result, left to right. Click one for its maps, free to use.

<table>
<tr>
<td width="25%" align="center"><a href="examples/autumn-leaf"><img src="examples/autumn-leaf/preview.webp" alt=""><br>Autumn leaf</a></td>
<td width="25%" align="center"><a href="examples/red-petal"><img src="examples/red-petal/preview.webp" alt=""><br>Red petal</a></td>
<td width="25%" align="center"><a href="examples/kiwi-leaf"><img src="examples/kiwi-leaf/preview.webp" alt=""><br>Kiwi leaf</a></td>
<td width="25%" align="center"><a href="examples/yellow-petal"><img src="examples/yellow-petal/preview.webp" alt=""><br>Yellow petal</a></td>
</tr>
<tr>
<td width="25%" align="center"><a href="examples/dry-leaf"><img src="examples/dry-leaf/preview.webp" alt=""><br>Dry leaf</a></td>
<td width="25%" align="center"><a href="examples/karalioki-leaf"><img src="examples/karalioki-leaf/preview.webp" alt=""><br>Karalioki leaf</a></td>
<td width="25%" align="center"><a href="examples/circuit-board"><img src="examples/circuit-board/preview.webp" alt=""><br>Circuit board</a></td>
<td width="25%" align="center"><a href="examples/green-leaf"><img src="examples/green-leaf/preview.webp" alt=""><br>Green leaf</a></td>
</tr>
</table>

Sizes and height ranges are in the [examples folder](examples).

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

*Karalioki leaf, autumn leaf, circuit board. The board shows the smallest difference: it is rigid, so it was easy to line up before too.*

On a computed leaf whose true shape is known, normals were off by 15.6 degrees on average before, and by 0.5 now. [See that comparison](docs/how-it-works.md#compared-with-the-previous-version).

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

Finding the lamp, lining the scans up, repairing glare and the maths are in [How LUMEN-PS works](docs/how-it-works.md).

## Without the app

```powershell
.venv\Scripts\python -m lumenps build a.png b.png c.png d.png -o maps --dpi 1200
```

Give it four files a quarter turn apart or eight an eighth apart, in any order. Every setting in the app is also an option here. Add `--help` to list them.

## Development

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

The accuracy tests render scans of a surface whose shape is known, then compare the finished maps with it. No scanner is needed. The pictures on this page are made by the scripts in [`docs/illustrations`](docs/illustrations).

[MIT License](LICENSE)
