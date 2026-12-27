# Design

**Scene.** Images are being judged for colour and relief, so everything around them is true neutral grey with no tint. The image stage stays the same grey in both themes; the interface follows the system theme and can be switched.

**Colour.** Amber from the logo (`--accent`) marks the primary action, the current selection and progress. Nothing else. Green, amber-red and red text states exist only for quality and errors, and are always paired with words or an icon.

**Type.** Inter only. Sizes 12, 13, 14, 16, 20. Numbers use tabular figures. Log output is the single use of a monospace face.

**Shape.** 8 px radius on controls, 12 px on panels. Borders separate; shadows appear only on things that float (menus, dialogs, messages).

**Motion.** 120 to 200 ms, ease-out, only to show a state change. Buttons press in slightly. Nothing moves on page load. Reduced-motion removes movement and keeps fades.

**Layout.** Library on the left, one session on the right with two views: Scans and Maps. Below 900 px the library becomes its own screen.
