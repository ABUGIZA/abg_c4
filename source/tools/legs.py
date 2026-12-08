"""Measure the bottom 'feet' of target models: extract the drawable from the game archives and cluster the lowest vertices."""
import glob, os, json, sys
from pymateria.rpf7 import PackFile, PackFileEntryArchive
from szio.gta5 import try_load_asset

G = r"C:\Program Files\Rockstar Games\Grand Theft Auto V Legacy"
HERE = os.path.dirname(os.path.abspath(__file__))
WANT = {"prop_watertower04", "prop_watertower02", "prop_rural_windmill", "prop_windmill_01", "prop_pylon_04"}
tmpdir = os.path.join(HERE, "idx", "legs")
os.makedirs(tmpdir, exist_ok=True)
got = {}


def walk(pf, depth=0):
    for e in pf.entries:
        p = str(e.path).lower()
        if isinstance(e, PackFileEntryArchive):
            if depth < 5:
                try:
                    walk(e.archive, depth + 1)
                except Exception:
                    pass
        else:
            base = os.path.basename(p)
            stem, ext = os.path.splitext(base)
            if stem in WANT and ext in (".ydr", ".yft") and stem not in got:
                out = os.path.join(tmpdir, base)
                with open(out, "wb") as fh:
                    e.export(fh)
                got[stem] = out
                print("EXTRACT", stem, ext, flush=True)


for p in sorted(glob.glob(G + r"\x64*.rpf")):
    if len(got) == len(WANT):
        break
    try:
        walk(PackFile.import_rpf(p, os.path.basename(p)))
    except Exception as ex:
        print("FAIL", p, repr(ex)[:80])

res = {}
for stem, path in got.items():
    try:
        a = try_load_asset(path)
    except Exception as ex:
        print("LOADFAIL", stem, repr(ex)[:200]); continue
    print("TYPE", stem, type(a).__name__, [n for n in dir(a) if not n.startswith("_")][:40], flush=True)
    res[stem] = repr(a)[:300]
json.dump(res, open(os.path.join(HERE, "idx", "legs.json"), "w"), indent=1)
print("LEGS_DONE")
