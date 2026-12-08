"""Find map placements of candidate target props in every ymap of the game (run inside Blender: szio + pymateria)."""
import glob, os, json, sys, time
from pymateria.rpf7 import PackFile, PackFileEntryArchive
from szio.gta5 import try_load_asset

G = r"C:\Program Files\Rockstar Games\Grand Theft Auto V Legacy"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "idx", "targets.json")
NAMES = ["prop_watertower01", "prop_watertower02", "prop_watertower03", "prop_watertower04", "prop_radiomast01", "prop_radiomast02",
         "prop_pylon_01", "prop_pylon_02", "prop_pylon_03", "prop_pylon_04", "prop_windmill_01", "prop_rural_windmill"]


def joaat(s):
    h = 0
    for c in s.lower().encode():
        h = (h + c) & 0xFFFFFFFF
        h = (h + (h << 10)) & 0xFFFFFFFF
        h ^= h >> 6
    h = (h + (h << 3)) & 0xFFFFFFFF
    h ^= h >> 11
    h = (h + (h << 15)) & 0xFFFFFFFF
    return h


HASH = {joaat(n): n for n in NAMES}
found, nmaps, nerr = [], 0, 0
tmp = os.path.join(os.path.dirname(OUT), "t.ymap")


def name_of(a):
    s = str(a).lower()
    if s in NAMES:
        return s
    try:
        h = int(a) & 0xFFFFFFFF
        return HASH.get(h)
    except Exception:
        pass
    if s.startswith("hash_"):
        try:
            return HASH.get(int(s[5:], 16))
        except Exception:
            return None
    return None


def walk(pf, prefix, depth=0):
    global nmaps, nerr
    for e in pf.entries:
        p = str(e.path).lower()
        if isinstance(e, PackFileEntryArchive):
            if depth < 5:
                try:
                    walk(e.archive, prefix + "/" + p, depth + 1)
                except Exception:
                    pass
        elif p.endswith(".ymap"):
            try:
                with open(tmp, "wb") as fh:
                    e.export(fh)
                a = try_load_asset(tmp)
                nmaps += 1
                for ent in (a.entities or []):
                    n = name_of(ent.archetype_name)
                    if n:
                        found.append(dict(name=n, ymap=p, rpf=prefix, pos=[round(float(x), 3) for x in ent.position],
                                          rot=[round(float(x), 5) for x in ent.rotation], lod=float(getattr(ent, "lod_dist", 0) or 0)))
            except Exception as ex:
                nerr += 1
                if nerr < 4:
                    print("ERR", p, repr(ex)[:160], flush=True)


t0 = time.time()
files = sorted(glob.glob(G + r"\x64*.rpf")) + [G + r"\update\update.rpf"]
for i, p in enumerate(files):
    try:
        walk(PackFile.import_rpf(p, os.path.basename(p)), os.path.basename(p))
    except Exception as ex:
        print("FAIL", p, repr(ex)[:80], flush=True)
    json.dump(found, open(OUT, "w"), indent=0)
    print("PROG", i + 1, len(files), "maps", nmaps, "found", len(found), "t", int(time.time() - t0), flush=True)
print("SCAN_DONE", len(found))
