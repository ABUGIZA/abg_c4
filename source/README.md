# source/ — build tools (not needed to run the resource)

> **عربي:** هذا المجلد للمطورين فقط. السيرفر لا يحتاجه، وتقدر تحذفه من سيرفرك. فيه أدوات Python تبني مجسم الجهاز والمباني القابلة للانهيار.

The server never loads anything from here. These scripts produced the device model and the collapsing structures.
They are kept so developers (or an AI) can rebuild or extend them. See `../AI_GUIDE.md`, section 6.

Needs:
- Blender 5.2 with the Sollumz 2.9 add-on (its Python libraries `szio` and `pymateria` are used directly);
- system Python with numpy and Pillow for the texture painters;
- a legitimate GTA V install (path in `tools/structlib.py`, `tools/legs.py`, `tools/scan_targets.py`).

| Script | What it builds |
|---|---|
| `prop_tex.py` → `prop_build.py` | The device model `stream/abg_prop*.ydr`, its textures `abg_prop_tx.ytd`, `abg_c4_props.ytyp`, `shared/prop_layout.lua` (shape in `prop_model.py`, materials in `prop_mats.py`, `prop_shade.py`, `texlib.py`) |
| `tools/cable_paths.py` | `shared/cable_paths.lua` (points along each wire, for cutting with the mouse) |
| `tools/structures.json` | List of map structures and their chunk / bake settings |
| `tools/structbuild.py` | Cuts each structure's collision out of the map: `stream/struct/`, `abg_c4_structs.ytyp`, `shared/structures.lua` |
| `tools/fracbuild.py` | Pre-broken chunks: `stream/frac/`, `abg_c4_frac.ytyp`, `shared/frac/<id>.lua` |
| `tools/fracbake.py` | Physics-baked falls: `client/frac/<id>.lua` |
| `tools/slodcut.py` | Far block models without the structure: `stream/slod/`, `shared/slods.lua` |
| `tools/physfix.py` | Sets the physics dictionary in existing `.ytyp` files (without it embedded collision is ignored) |
| `tools/fracview.py` | Review picture of a structure's chunks |
| `tools/scan_targets.py`, `tools/legs.py`, `tools/legs2.py` | Find map props and measure their feet (support points) |

Run a Blender script: `blender -b --python <script> -- <arguments>` (arguments are listed at the top of each script).
