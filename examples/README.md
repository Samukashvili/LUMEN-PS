# Examples

Maps made with LUMEN-PS from real scans, reduced in size. Free to use under the [MIT License](../LICENSE).

## Whole sheets

Everything that lay on the glass together, on one set of maps. All subjects on a sheet share one height scale.

| | Sheet | On it | Pixels | Height range | Result |
|:--:|:--|:--|:--|:--|:--|
| <img src="dry-leaves/preview.webp" width="200" alt=""> | [Dry leaves](dry-leaves) | 7 leaves, 39 to 52 mm long | 2048 × 2048, 531 dpi | 0.83 mm | All good, 0.13 to 0.21 px |
| <img src="red-flower/preview.webp" width="200" alt=""> | [Red flower](red-flower) | 3 leaves, 63 to 79 mm long, and 2 petals, 17 and 21 mm | 2048 × 2048, 457 dpi | 0.67 mm | All good, 0.17 to 0.30 px |
| <img src="yellow-flower/preview.webp" width="200" alt=""> | [Yellow flower](yellow-flower) | 3 leaves, 57 to 78 mm long, and 3 petals, 35 to 39 mm | 2048 × 2048, 390 dpi | 1.28 mm | Petals good, leaves usable, 0.16 to 0.34 px. The petals are too vivid for the scanner, so their colour is a little flat. |

## Single subjects

| | Subject | Real size | Pixels | Height range | Result |
|:--:|:--|:--|:--|:--|:--|
| <img src="karalioki-leaf/preview.webp" width="140" alt=""> | [Karalioki leaf](karalioki-leaf) (persimmon) | 63.3 × 38.3 mm | 1536 × 948 | 1.30 mm | Usable, 0.33 px. The leaf is glossy, so 19% was repaired. |
| <img src="kiwi-leaf/preview.webp" width="140" alt=""> | [Kiwi leaf](kiwi-leaf) | 119.1 × 114.0 mm | 1536 × 1472 | 1.94 mm | Good, 0.37 px |
| <img src="circuit-board/preview.webp" width="140" alt=""> | [Circuit board](circuit-board) | 50.8 × 70.9 mm | 1114 × 1536 | 0.89 mm | Good, 0.37 px |
| <img src="napkin/preview.webp" width="140" alt=""> | [Paper napkin](napkin) | 166.5 × 169.0 mm | 1514 × 1536 | 1.26 mm | Good, 0.11 px at 600 dpi. 19% is pure white in the scans and stays flat. |
| <img src="packing-foam/preview.webp" width="140" alt=""> | [Packing foam](packing-foam) | 74.8 × 159.0 mm | 733 × 1536 | 1.23 mm, with Flatten at 1 | Usable, 0.75 px. The foam is shiny, so 22% was repaired. |

The pixel figure is how closely the four scans agree at full resolution.

Every folder holds:

- `colour.png`: colour without shading, background removed (sRGB). The napkin has none, because its printed design belongs to its maker.
- `normal_gl.png`: normal map with green up, for Blender, Unity and Godot. For Unreal Engine, invert the green channel.
- `height.png`: 16-bit height. Black to white covers the height range above.
- `roughness.png`: estimated roughness

Load everything except the colour as non-colour data.

## Try it without a scanner

[`try-it`](try-it) holds the four raw scans of the karalioki leaf at 1200 dpi, at full size. In the app, press **New scan**, drop all four into the window and press **Build maps**. You get maps of 3084 × 1905 px that show the small cells between the veins:

<img src="../docs/assets/try-it.webp" alt="The karalioki leaf relit, and two close-ups of 12 mm of it, relit and as a normal map. Single cells between the veins are visible.">

*The whole leaf, and 12 mm of it at full detail.*

The app rates this one **Usable** rather than Good, because the leaf is glossy and about a fifth of it needed glare repair.

You can also build it without the app. Run this from the main folder:

```powershell
.venv\Scripts\python -m lumenps build examples/try-it/scan-1.png examples/try-it/scan-2.png examples/try-it/scan-3.png examples/try-it/scan-4.png -o leaf-maps
```
