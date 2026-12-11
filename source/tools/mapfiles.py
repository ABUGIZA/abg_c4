"""The map as the game really runs it on the server's build (FiveM), not the 2013 base archives alone:

  1. the base archives (x64*.rpf, extracted by structlib.Cache);
  2. the patches that overlay them at startup (patchday packs: same-named files replace the base ones);
  3. the online map packs (heist, lowrider, biker, ...): their GROUP_MAP changesets, run when the online map loads -
     new models and collision (often renamed: hei_id2_14_brga), and whole new .ymap sets that replace the area's
     own (the base _metadata archive is invalidated); update.rpf's dlc_patch/<pack>/ holds newer copies of them.

Only the packs of the server's build count: FiveM keeps the update.rpf of each build it ran in its game-storage
folder; its DLC list (common/data/dlclist.xml) names the packs of that build.

Why: the tools read the base files only until 11 Dec 2026. San Andreas Ave's bridge is hei_id2_14_brga online - the
base model was hidden, the heist one stayed standing with its railings over the gap - and road collision files
built from base versions replaced patched ones in the game (one of them, renumbered by the patch, covers another
part of the map)."""
import io
import os
import re
import glob

from pymateria.rpf7 import PackFile, PackFileEntryArchive


def entry(pf, path):
    """Entry at `path` (nested archives allowed: "x64/levels/gta5/_citye/indust_02/id2_14.rpf/x.ydr")."""
    parts = path.replace("\\", "/").lower().strip("/").split("/")

    def find(pf, parts):
        for e in pf.entries:
            p = str(e.path).replace("\\", "/").lower()
            for k in range(len(parts), 0, -1):
                if p == "/".join(parts[:k]):
                    if k == len(parts):
                        return e
                    if isinstance(e, PackFileEntryArchive):
                        return find(e.archive, parts[k:])
        return None
    return find(pf, parts)


def text(e):
    b = io.BytesIO()
    e.export(b)
    return b.getvalue().decode("utf-8", "replace")


def find_update(game, last_pack):
    """(path, pack list, opened archive) of the update.rpf whose DLC list ends with the online pack `last_pack` (the
    newest one of the server's build, e.g. "mp2024_01" for build 3258): FiveM's copy for that build, or the game's own
    when the game is that build."""
    cands = sorted(glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "FiveM", "FiveM.app", "data", "game-storage",
                                          "update+update.rpf_*")))
    cands.append(os.path.join(game, "update", "update.rpf"))
    best = None
    for c in cands:
        try:
            pf = PackFile.import_rpf(c, "update.rpf")
        except Exception:
            continue
        e = entry(pf, "common/data/dlclist.xml")
        packs = [p.lower() for p in re.findall(r"dlcpacks:/([^/<]+)/", text(e))] if e is not None else []
        if last_pack not in packs:
            continue
        later = [p for p in packs[packs.index(last_pack) + 1:] if p.startswith("mp") and not p.startswith(last_pack)]
        if not later and (best is None or len(packs) < len(best[1])):
            best = (c, packs, pf)
    if best is None:
        raise SystemExit("no update.rpf whose DLC list ends with %s (run the server's game build in FiveM once)" % last_pack)
    return best


def _groups(setup):
    """changeset name -> its group in setup2.xml (GROUP_MAP, GROUP_STARTUP, GROUP_ON_DEMAND, GROUP_UPDATE_...)"""
    out = {}
    for m in re.finditer(r"<NameHash>([^<]+)</NameHash>\s*<ContentChangeSets>(.*?)</ContentChangeSets>", setup, re.S):
        for cs in re.findall(r"<Item>([^<]+)</Item>", m.group(2)):
            out[cs.strip().lower()] = m.group(1).strip().upper()
    return out


def _changesets(content):
    """changeset name -> (files to invalidate, files to enable), lower case"""
    out = {}
    for m in re.finditer(r"<changeSetName>([^<]+)</changeSetName>(.*?)(?=<changeSetName>|</contentChangeSets>)", content, re.S):
        body = m.group(2)

        def items(tag):
            s = re.search(r"<%s>(.*?)</%s>" % (tag, tag), body, re.S)
            return [x.strip().lower() for x in re.findall(r"<Item>([^<]+)</Item>", s.group(1))] if s else []
        out[m.group(1).strip().lower()] = (items("filesToInvalidate"), items("filesToEnable"))
    return out


def layers(game, update, regions):
    """Archives that change the map areas `regions` (folder names like "indust_02") on top of the base ones, in the
    order the game applies them: [dict(pack, phase, top, inner, region, area, meta_replace)]. top/inner: the archive
    file on disk and the area archive's path inside it (update.rpf's dlc_patch copy when there is one)."""
    upd_path, packs, upd = update
    regions = [r.lower() for r in regions]
    out = []
    for idx, pk in enumerate(packs):
        f = os.path.join(game, "update", "x64", "dlcpacks", pk, "dlc.rpf")
        if not os.path.exists(f):
            continue
        pf = PackFile.import_rpf(f, "dlc.rpf")
        ce, se = entry(pf, "content.xml"), entry(pf, "setup2.xml")
        if ce is None:
            continue
        content, setup = text(ce), (text(se) if se is not None else "")
        content, setup = re.sub(r"<!--.*?-->", "", content, flags=re.S), re.sub(r"<!--.*?-->", "", setup, flags=re.S)
        if not any("/%s/" % r in content.lower() for r in regions):
            continue
        order = re.search(r"<order value=\"(\d+)\"", setup)
        order = int(order.group(1)) if order else 0
        dev = (re.search(r"<deviceName>([^<]+)<", setup) or re.search(r"(dlc[^:/\s<]*):/", content)).group(1).strip().lower()
        groups, csets = _groups(setup), _changesets(content)
        mounts = {}                                            # extra folder mounts: "platform:/patch_1/" -> "dlc_x:/%platform%/"
        me = entry(pf, "common/data/extrafoldermount.xml")
        if me is not None:
            for m in re.finditer(r"<path>([^<]+)</path>\s*<mountAs>([^<]+)</mountAs>", text(me), re.S):
                mounts[m.group(2).strip().lower()] = m.group(1).strip().lower()
        for m in re.finditer(r"<Item>(.*?)</Item>", content, re.S):
            body = m.group(1)
            fn = re.search(r"<filename>([^<]+)</filename>", body)
            if not fn or not fn.group(1).lower().endswith(".rpf") or "/levels/" not in fn.group(1).lower():
                continue
            name = fn.group(1).strip().lower()
            parts = name.split("/")
            region = next((r for r in regions if r in parts), None)
            if region is None:
                continue
            flag = lambda k: re.search(r"<%s value=\"true\"" % k, body, re.I) is not None   # noqa: E731
            by = [cs for cs, (inv, en) in csets.items() if name in en]
            grp = [groups.get(cs, "") for cs in by]
            if any(g == "GROUP_MAP" for g in grp):
                phase = 2
            elif any(g and g != "GROUP_ON_DEMAND" for g in grp) or (not by and not flag("disabled")):
                phase = 1
            elif not by and flag("persistent") and any(name.startswith(m) for m in mounts):
                phase = 1                                      # patch files under an extra folder mount (platform:/patch_1/)
            else:
                continue                                       # never mounted (on demand only, or nothing enables it)
            path = name
            for mount_as, real in mounts.items():
                if path.startswith(mount_as):
                    path = real + path[len(mount_as):]
            if not path.startswith(dev + ":/"):
                continue
            inner = "x64/" + path[len(dev) + 2:].replace("%platform%/", "")
            area = os.path.basename(inner)[:-4]
            base_path = "platform:/" + inner[len("x64/"):]
            meta_replace = phase == 2 and area.endswith("_metadata") and any(
                base_path in inv for cs, (inv, en) in csets.items() if cs in by)
            dp = "dlc_patch/%s/%s" % (pk, inner)
            if entry(upd, dp) is not None:
                top, src = upd_path, dp
            else:
                top, src = f, inner
            out.append(dict(pack=pk, phase=phase, order=order, idx=idx, top=top, inner=src, region=region, area=area,
                            meta_replace=meta_replace))
    out.sort(key=lambda L: (L["phase"], L["order"], L["idx"]))
    return out
