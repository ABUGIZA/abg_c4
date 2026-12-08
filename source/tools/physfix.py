"""Collision objects and chunks of the structures: name a physics dictionary in their archetypes.

    blender -b --python physfix.py

The game only loads the collision embedded in a drawable (.ydr) when the archetype names a physics dictionary; with the
field empty the object stands in the world without collision (seen in game 7 Dec 2026: rays and the player went through
every abg_st_* collision object, and through the standing rest of a bridge after one zone of it fell; game props such
as prop_ld_container name one too). structbuild.py and fracbuild.py now write the model's own name there; this tool sets
it in the existing ytyp files, so the structures need not be rebuilt:
  abg_c4_structs.ytyp  every abg_st_* collision object
  abg_c4_frac.ytyp     every chunk whose .ydr has collision (the remainder pieces have none and stay as they are)"""
import os
import sys

from szio.gta5 import save_asset, try_load_asset

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import structbuild as SB  # noqa: E402

STREAM = SB.RES / "stream"


def has_bounds(name):
    f = STREAM / "frac" / (name + ".ydr")
    if not f.exists():
        return False
    return try_load_asset(str(f)).bounds is not None


def fix(ytyp, prefix, check):
    f = STREAM / (ytyp + ".ytyp")
    y = try_load_asset(str(f))
    changed, want = 0, set()
    for a in y.archetypes:
        name = str(a.name)
        if not name.startswith(prefix) or not check(name):
            continue
        want.add(name)
        if str(a.physics_dictionary) != name:
            a.physics_dictionary = name
            changed += 1
    save_asset(y, SB.TARGET, f.parent, f.stem)
    back = try_load_asset(str(f))
    ok = sum(1 for a in back.archetypes if str(a.name) in want and str(a.physics_dictionary) == str(a.name))
    print("PHYSFIX %s: %d archetypes changed; reloaded: %d of %d with collision name their physics dictionary; %d archetypes in all"
          % (ytyp, changed, ok, len(want), len(back.archetypes)))


def main():
    fix(SB.YTYP, "abg_st_", lambda n: True)
    fix("abg_c4_frac", "abg_fr_", has_bounds)


if __name__ == "__main__":
    main()
