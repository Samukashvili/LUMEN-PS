# Examples

Maps made with LUMEN-PS from real scans, reduced to 1536 px. Free to use under the [MIT License](../LICENSE).

| | Subject | Real size | Pixels | Height range | Result |
|:--:|:--|:--|:--|:--|:--|
| <img src="autumn-leaf/preview.webp" width="140" alt=""> | [Autumn leaf](autumn-leaf) | 42.6 × 21.3 mm | 1536 × 804 | 0.68 mm | Good, 0.19 px |
| <img src="dry-leaf/preview.webp" width="140" alt=""> | [Dry leaf](dry-leaf) | 38.8 × 21.5 mm | 1536 × 885 | 0.75 mm | Good, 0.18 px |
| <img src="kiwi-leaf/preview.webp" width="140" alt=""> | [Kiwi leaf](kiwi-leaf) | 119.1 × 114.1 mm | 1536 × 1472 | 1.83 mm | Good, 0.37 px |
| <img src="karalioki-leaf/preview.webp" width="140" alt=""> | [Karalioki leaf](karalioki-leaf) (persimmon) | 63.3 × 38.4 mm | 1536 × 949 | 1.30 mm | Usable, 0.33 px. The leaf is glossy, so 19% was repaired. |
| <img src="red-petal/preview.webp" width="140" alt=""> | [Red petal](red-petal) | 20.6 × 10.8 mm | 1069 × 607 | 0.49 mm | Good, 0.23 px |
| <img src="yellow-petal/preview.webp" width="140" alt=""> | [Yellow petal](yellow-petal) | 39.1 × 25.5 mm | 1536 × 1029 | 1.10 mm | Good, 0.34 px. Too vivid for the scanner, so its colour is a little flat. |
| <img src="circuit-board/preview.webp" width="140" alt=""> | [Circuit board](circuit-board) | 50.9 × 70.9 mm | 1115 × 1536 | 0.89 mm | Good, 0.37 px |
| <img src="green-leaf/preview.webp" width="140" alt=""> | [Green leaf](green-leaf) | 78.7 × 41.1 mm | 1536 × 821 | 0.58 mm | Good, 0.17 px |
| <img src="packing-foam/preview.webp" width="140" alt=""> | [Packing foam](packing-foam) | 74.8 × 159.0 mm | 733 × 1536 | 1.23 mm, with Flatten at 1 | Usable, 0.75 px. The foam is shiny, so 22% was repaired. |

The pixel figure is how closely the four scans agree at full resolution.

Every folder holds:

- `colour.png`: colour without shading, background removed (sRGB)
- `normal_gl.png`: normal map with green up, for Blender, Unity and Godot. For Unreal Engine, invert the green channel.
- `height.png`: 16-bit height. Black to white covers the height range above.
- `roughness.png`: estimated roughness

Load everything except the colour as non-colour data.

## Try it without a scanner

[`try-it`](try-it) holds the four raw scans of the red petal at 1200 dpi. Drop them into the app and press **Build maps**, or run this from the main folder:

```powershell
.venv\Scripts\python -m lumenps build examples/try-it/scan-1.png examples/try-it/scan-2.png examples/try-it/scan-3.png examples/try-it/scan-4.png -o petal-maps
```
