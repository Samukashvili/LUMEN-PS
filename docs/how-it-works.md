# How LUMEN-PS works

## The idea

The lamp and the sensor of a flatbed scanner ride on the same bar, side by side. The gap between them is small, but it is enough: the sensor looks straight up, while the light always arrives at an angle, from the same side.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/scanner-dark.webp">
  <img src="assets/scanner-light.webp" alt="A scanner seen from the side, with a close-up of the moving bar. The lamp and the sensor sit side by side with a small gap between them. The lamp's light reaches the subject at an angle, while the sensor looks straight up.">
</picture>

So a slope facing the lamp comes out brighter than one facing away. One scan cannot separate that from the subject's own colour.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/light-dark.webp">
  <img src="assets/light-light.webp" alt="Side view of a slope on the glass, with the lamp below to the left and the sensor straight below. Facing the lamp, the slope looks brighter than its real colour. After half a turn it faces away and looks darker.">
</picture>

Turning the subject changes where the light comes from while the colour stays the same.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/turns-dark.webp">
  <img src="assets/turns-light.webp" alt="Four scans of a leaf. On the glass the leaf turns while the lamp stays below it. Seen from the leaf, the light comes from below, the right, above and the left, and different slopes light up each time.">
</picture>

This is what the light alone changes on a real leaf:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/difference-dark.webp">
  <img src="assets/difference-light.webp" alt="The same leaf four times, coloured by how much each scan differs from the average. With the light below, slopes facing down are brighter. With the light above, the same slopes are darker. Left and right are opposite in the same way.">
</picture>

*Each scan compared with the average of all four, strengthened to make it visible. Orange is brighter, blue is darker. Opposite lights give opposite pictures.*

Follow one point through the four scans and its brightness rises and falls as the light goes round. For a matte surface that is always the same wave:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/wave-dark.webp">
  <img src="assets/wave-light.webp" alt="Brightness against light direction for one point. Four measured dots lie on a smooth wave, brightest with the light at the top and darkest with it at the bottom. A dashed line halfway marks the real colour.">
</picture>

*Four real measurements from one point on a [dry leaf](../examples/dry-leaves), and the wave fitted to them.*

```
I = c + a cos(az) + b sin(az)
```

`az` is the direction of the light. The middle of the wave, `c`, is the colour without shading. Where the wave peaks tells which way the point leans, and how tall it is tells how steeply: the slope is `tan(e) * (a, b) / c`, where `e` is the height of the lamp above the glass. Three unknowns and four scans leave one spare equation, which is used to find glare and shadow. With eight scans there are five.

## Scanning

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/scan-dark.webp">
  <img src="assets/scan-light.webp" alt="A quick coarse look at the whole glass finds the leaf. Only that part is then scanned in full detail. The finished scan is checked at once: turned by 90 degrees, right side down, nothing cut off.">
</picture>

The number of scans is a choice. Four is the default, and eight gives cleaner relief for twice the scanning:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/eight-dark.webp">
  <img src="assets/eight-light.webp" alt="Two circles of light positions around a leaf. Four scans a quarter turn apart leave one measurement to spare. Eight scans an eighth of a turn apart leave five.">
</picture>

The check compares every new scan with scan 1, so most mistakes show up while the subject is still on the glass. The rest are caught when building. A repeated turn or a flipped subject would give a wrong surface, so no maps are built from them.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/mistakes-dark.webp">
  <img src="assets/mistakes-light.webp" alt="Four mistakes. The same turn scanned twice, the subject turned over, two subjects almost touching, and a subject hanging over the edge of the glass.">
</picture>

## Steps

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/stages-dark.webp">
  <img src="assets/stages-light.webp" alt="Ten stages shown on a leaf: find, pair, align, lamp, colour offset, solve, cut out, height, check, save.">
</picture>

| Step | Code | What happens |
|:--|:--|:--|
| Find | `segment.py` | Fits the brightness of the empty lid, then marks what differs in colour, tone or texture. A lid resting on the glass also serves as white. A thick subject holds it up, which makes it dark and uneven, so the scanner's own white is used then. |
| Pair | `pipeline.py` | With several subjects, matches each one across the scans by trying every angle. |
| Align | `registration.py` | Tests the full circle for the turn, so none is assumed. Fine detail such as strands or veins then settles it, because a plain rectangle also fits upside down. Position and bending are refined from coarse to fine, using all scans together, and the result is compared with where the fine detail matches. A scan that fits the mirror image of the others better, or repeats an angle, is pointed out but still used. |
| Lamp | `lamp.py` | Measures which edge the light comes from, and how far off straight it is. |
| Colour offset | `pipeline.py` | The sensor reads red, green and blue at slightly different moments. The offset is measured and removed. |
| Solve | `solve.py` | Gets colour and slope per pixel, and leaves out scans spoiled by glare or shadow. A colour channel at the scanner's limit has lost its shading, so relief there comes from the other channels. |
| Cut out | `pipeline.py` | Places the outline where the picture is half subject, half lid, without the shadow. |
| Height | `height.py` | Turns slopes into height inside the outline, and removes shading that no real surface could cause. |
| Check | `verify.py` | Measures the alignment that is left, and whether the scans show the same detail at all. |
| Save | `export.py`, `atlas.py` | Writes the maps and the shared sheet. |

## Finding the lamp

Some scanners have their lamp above the sensor, some below, and an image can be saved turned. Getting it wrong turns every bump into a dent, so the direction is measured from the scans.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/lamp-dark.webp">
  <img src="assets/lamp-light.webp" alt="Three steps. Of all lines through the leaf, only one gives a possible surface, with the lamp at one of its ends. The lid next to the leaf is darker on the side away from the lamp, which tells the end. The line is then turned a few degrees to where the light really comes from.">
</picture>

1. **The line.** Turning the assumed light by the wrong angle gives slopes that no real surface can have, because a walk in a circle would not end at its starting height. Only one line fits. It cannot tell its two ends apart: light from the other end explains the scans just as well with everything inside out.
2. **The end.** A subject casts a faint shadow on the lid, on the side away from the lamp. Every spot of lid close to the outline is compared with itself in the other scans, so stains and uneven light do not matter. All spots vote, and the app takes a side only when the votes are clear.
3. **The skew.** The light is rarely exactly square to the image. On the scanner this was developed with it is off by one to four degrees, depending on the subject, and this is corrected.

If there is no visible shadow, the side found in earlier scans from the same scanner is used and the result says so.

This was tested on real scans changed into what other scanners would record: turned by half a turn or a quarter turn, or mirrored, which puts the lamp on another edge. Six sessions with 17 subjects between them were built as they are and in three changed forms. The lamp was found on the correct edge every time, and the surfaces matched the originals to about one degree on average.

## Finding the outline

The shadow must not end up in the outline. It gives itself away: once the scans are lined up, it lies on a different side in each of them, while the subject stays put.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/shadow-dark.webp">
  <img src="assets/shadow-light.webp" alt="A leaf with its shadow on the side away from the lamp. In four lined-up scans the shadow lies on four different sides. The final outline follows the leaf only.">
</picture>

The edge itself rarely runs along the pixel grid, so many pixels are part subject and part lid. How much of each is measured from its brightness, and the outline is placed to a fraction of a pixel. It is then evened out over about 0.05 mm, which removes scanner noise. Hairs and tips too thin for that keep their own edge.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/edge-dark.webp">
  <img src="assets/edge-light.webp" alt="A row of pixels at the edge of a leaf, three times. First every edge pixel is filled by how much leaf it holds. A yes-or-no choice turns that into a staircase. Following the partly filled pixels gives a smooth curve in the same place.">
</picture>

## Aligning without erasing the relief

Matching the scans by brightness would bend the picture until the shading agreed, and the shading is what we want to measure. So the fine alignment never compares two scans directly. It fits the formula above to all of them and moves them until what the formula *cannot* explain is smallest. Real shading is explained by the formula, so it does not pull on the alignment. Misplaced detail is not, so it does.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/shading-dark.webp">
  <img src="assets/shading-light.webp" alt="Two ways to line up scans. Matching the brightness bends the leaf out of shape, because the light differs in every scan. LUMEN-PS fits the wave to all four scans and only moves detail that does not follow it.">
</picture>

It works in four stages:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/aligning-dark.webp">
  <img src="assets/aligning-light.webp" alt="Four stages. Find the turn by trying every angle. Shift all four scans into place together. Follow the bending on a flexible grid. Sample once, straight from the original pixels.">
</picture>

A leaf has veins and tones to hold on to. An evenly white sheet of foam or paper has none, and could slide by several millimetres without looking any worse. Its fine grain still matches in only one place. So if a scan ends up more than a millimetre from there, it is put back and refined from that position.

On real scans, this is what the fine alignment gains over the rough match:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/align-dark.webp">
  <img src="assets/align-light.webp" alt="The four scans averaged, enlarged. After the rough match the veins are blurred. After fine alignment even the smallest cells of the leaf are sharp.">
</picture>

*All four scans on top of each other, about 9 mm wide. Any detail that is out of place turns to blur.*

Every scan is sampled once, straight from the original pixels, so detail is not softened by repeated resampling.

## Lining up the colours

Many small scanners light up red, green and blue one after another while the bar keeps moving. Each colour lands a fraction of a pixel away from the next, which leaves thin coloured edges and would soften the relief.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/colours-dark.webp">
  <img src="assets/colours-light.webp" alt="Red, green and blue strips of light follow each other as the bar moves. A dark line in the scan gets coloured edges. With the offset removed, the line is neutral and sharp.">
</picture>

The picture is exaggerated. The real offset is measured on the subject itself, for every build.

## Repairing glare and shadow

The wave needs three measurements and there are four, so the scans can contradict each other. When they do, one of them is usually spoiled. Glare can only add light and a shadow can only take it away, so the suspects are the brightest and the darkest scan. The spoiled one is left out and the point is solved from the other three.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/repair-dark.webp">
  <img src="assets/repair-light.webp" alt="Four measurements that no wave can pass through. The first is too bright because of glare. Without it, a wave passes exactly through the other three.">
</picture>

With eight scans, up to three can be spoiled at the same point and still be found. Each scan is tested against what the others predict. The ones that do not fit are left out only if the rest then agree clearly better.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/outvoted-dark.webp">
  <img src="assets/outvoted-light.webp" alt="Two examples. With four scans and two of them spoiled, the fitted wave is far from the real one. With eight scans and three spoiled, the wave passes through the other five and the odd ones are left out.">
</picture>

On the normal map this replaces wrong pixels with measured ones. Nothing is filled in from the neighbours. Afterwards the whole map is checked as a surface, and shading that no real surface could cause, such as sensor noise, is reduced.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/pixels-dark.webp">
  <img src="assets/pixels-light.webp" alt="A small piece of a normal map, pixel by pixel. Three pixels have wrong colours, then get the right ones from three scans, then the noise around them fades while the vein stays sharp.">
</picture>

A glossy leaf shows where this matters. About a fifth of this one was solved from three scans, mostly on its shiny ridges and folds:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/coverage-dark.webp">
  <img src="assets/coverage-light.webp" alt="A glossy karalioki leaf, and the same leaf in grey with the repaired places marked in amber. They follow the fine veins and the folds.">
</picture>

The app saves a map of the repaired places with every result, as `checks/repaired.png`.

## From tilt to height

Solving gives the tilt of every point. Height comes from finding the one surface whose slopes fit all those tilts best.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/raise-dark.webp">
  <img src="assets/raise-light.webp" alt="Short lines showing the tilt of single points, the same lines joined into hills, and a round trip on the surface that goes up 3, up 1, down 2 and down 1, which ends 1 too high.">
</picture>

This also exposes errors. On a real surface, walking in a circle always brings you back to the height you started from. Shading that breaks this rule cannot come from relief. **Noise cleanup** sets how much of it is removed.

## Checking the result

How well the scans line up can be measured without knowing the true surface. Scans with opposite light have opposite shading, so adding them leaves a picture without any. There are two such pairs, and both must show the same picture.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/check-dark.webp">
  <img src="assets/check-light.webp" alt="Three steps. Two scans lit from opposite sides add up to a leaf without shading. Scans 1 and 3 give one such picture, scans 2 and 4 another. Laid on top of each other and enlarged, any gap between the two is an alignment error.">
</picture>

The app shows the shift that is left as **Scans agree to**. If the turns were not exact quarters, the scans are weighted so that the shading still cancels. Eight scans allow three such comparisons instead of one, and the result combines them.

## Roughness

Roughness is estimated, not measured. It starts from the value you choose and rises where the surface is covered in relief too fine to see one by one, because that scatters light in the same way.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/rough-dark.webp">
  <img src="assets/rough-light.webp" alt="An even grey made by the base value, very fine relief that scatters light in all directions, and a roughness map that is lighter where that relief is.">
</picture>

## Several subjects at once

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/several-dark.webp">
  <img src="assets/several-light.webp" alt="Two leaves and two petals on the glass are each found, saved in a folder of their own, and packed together on one shared sheet.">
</picture>

Each subject is followed through the scans on its own, so they do not have to turn by the same amount.

## Compared with the previous version

To measure accuracy, the true shape has to be known. So these four scans were computed from an invented leaf surface, with the turns, bending and noise of real scanning, and given to both versions:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/known-dark.webp">
  <img src="assets/known-light.webp" alt="A computed leaf surface. The true normal map, the previous version's result, which is speckled and broken up, and this version's result, which looks the same as the true one.">
</picture>

The same comparison on real scans is in the [README](../README.md#before-and-now). Both comparisons use the last commit before the rewrite, `14e778f`. It guessed the lamp side wrong on these scans, which turned bumps into dents, so it was given the right side by hand. The pictures show its best result.

## Four scans against eight

The same kind of computed scans show what the extra four are worth. The number is how far the finished normals are from the true ones, on average:

| Surface | Four scans | Eight scans |
|:--|--:|--:|
| Matte | 0.60° | 0.39° |
| Matte, noisy scanner | 0.98° | 0.67° |
| Slightly shiny | 2.33° | 1.36° |
| Shiny | 4.06° | 2.07° |

These are computed scans, not real ones. How much a real subject gains depends on the scanner and on how shiny the subject is.

## What is assumed

- **Lamp height is 45 degrees.** Any other angle explains the scans equally well with stronger or weaker relief, so it cannot be calculated from them. **Relief strength** is the correction.
- **The subject lies level.** A tilt looks the same as uneven exposure, so the best-fitting plane is made flat.
- **The surface is matte.** Mild glare is repaired. A mirror finish is not measurable this way.
- **Roughness is an estimate.** Lights at one height do not show enough of a highlight to measure it. The map is the base value you choose, raised where relief is too fine to see individually.

## Direction conventions

Image rows run down. Normals use x right, y up and z towards the viewer. Light angles are measured counter-clockwise from the right, so a lamp at the bottom edge of the image is at 270 degrees. `tests/synthetic.py` renders its scans from slopes without using any of the engine's angles, so a mistake in a sign or direction cannot cancel out in the tests.

## App

`server.py` answers only this computer and refuses requests from other sites. Scanning and building run in a separate process (`jobs.py`), so they can be cancelled at any moment. New files replace old ones only once they are complete. `library.py` keeps one folder per subject in `sessions/`. The interface in `static/` is plain JavaScript without a build step, and its settings panel is generated from `config.py`.
