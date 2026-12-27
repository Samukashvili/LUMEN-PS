"""Run the engine on one subject and keep what it normally throws away: the four
lined-up scans, and the same scans after the rough match only.

    python docs/illustrations/aligned.py sessions/<id> 8 <work folder>
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lumenps import pipeline as P  # noqa: E402


class Keeper(P.Pipeline):
    pick = 1

    def match_subjects(self):
        found = super().match_subjects()
        return [found[self.pick - 1]]

    def _tile(self, warps, shape, scale, rows, extra=(0, 0, 0)):
        self.used, self.kept = (warps, shape, scale, extra), self.images
        return super()._tile(warps, shape, scale, rows, extra)


def main(session, subject, work):
    session, work = Path(session), Path(work)
    kept = {}
    register = P.register

    def spy(images, masks, initial, **kw):
        kept["rough"] = [P.Warp(np.asarray(a, float), None, images[0].shape) for a in initial]
        return register(images, masks, initial, **kw)
    P.register = spy
    Keeper.pick = int(subject)
    k = Keeper([session / f"scans/k{i}.png" for i in range(4)], work / "maps", dpis=[1200] * 4,
               log=print)
    done = k.run()
    k.images = k.kept
    warps, shape, scale, extra = k.used
    full = (shape[0] // 256 * 256, shape[1])
    for name, w in (("fine", warps), ("rough", kept["rough"])):
        rows = [k._tile(w, shape, scale, (y, min(shape[0], y + 256)), extra)[0]
                for y in range(0, shape[0], 256)]
        np.save(work / f"{name}.npy", np.concatenate(rows, 1).astype(np.float16))
    lamp = P.lamp.SIDES[k.lamp["side"]] + k.lamp["skew"]
    turns = done["subjects"][0]["turns"]
    (work / "lights.json").write_text(json.dumps(dict(azimuths=[lamp + t for t in turns])))
    print("lights", [lamp + t for t in turns], full)


if __name__ == "__main__":
    main(*sys.argv[1:4])
