# abg_c4 — guide for AI assistants and developers

> **عربي:** هذا الملف مكتوب للذكاء الاصطناعي وللمبرمجين. أعطه للذكاء الاصطناعي كما هو مع طلبك، مثلاً: «اقرأ AI_GUIDE.md ثم أضف هدفاً جديداً» أو «اربط السكربت بمخزون qb-inventory».

You are helping a FiveM server owner change this resource. Read this whole file before editing anything. Keep the
owner's server working: change one thing at a time, and tell them exactly what to restart and how to test it.

## 1. What the resource does

A C4 device item (ox_inventory) that a player:
1. carries with both hands;
2. aims at a floor, wall or pole, and places;
3. arms with a timer (15–600 s).

Other players can defuse it by cutting the one correct wire out of four. At zero it explodes:
- layered GTA explosions, fire, a tall smoke column;
- if it was close to the support points of a configured target, that target falls.

Targets are real GTA map objects:
- props (water towers, a windmill, a pylon) that tip over;
- map buildings and bridges that collapse into pre-broken chunks along physics tracks baked in advance.

Everything is synced; late joiners see the current state. Fallen targets stand up again after `Config.RestoreAfter`.

## 2. Rules that must not be broken

1. **The server is the authority.** The server owns:
   - every device and its timer;
   - the correct wire, which is never sent to a client;
   - the support damage and which target falls.

   Clients only draw what they are sent and ask through `lib.callback`. Never move a decision to the client.
2. **Admin commands stay restricted** with `restricted = Config.AdminGroup` (ox_lib `lib.addCommand`). Never add a
   command, net event or callback that lets a normal player spawn devices, make targets fall or restore them.
3. **Every callback validates its input**: type checks, distance from the player's real position, limits, and item
   count before removal. Keep this for anything new.
4. **The resource folder name must stay `abg_c4`.** The inventory item calls the export `abg_c4.useItem`.
5. **Generated files are never edited by hand:**
   - `shared/prop_layout.lua`, `shared/cable_paths.lua`, `shared/structures.lua`, `shared/slods.lua`, `shared/frac/*`;
   - `client/frac/*`;
   - everything in `stream/`.

   They are written by the Python tools in `source/` (section 7).

## 3. Files

| File | Role |
|---|---|
| `fxmanifest.lua` | Load order: generated data → `config.lua` → `effects.lua` → `targets.lua` |
| `shared/config.lua` | **Settings.** Language, item, admin group, limits, timer, defusing, restore time, sounds, texts (`Config.Texts.ar` / `.en`) |
| `shared/effects.lua` | Explosion layers, fire/smoke particles, collapse dust/debris (`Config.Explosion`, `Config.Burn`, `Config.Collapse`) |
| `shared/targets.lua` | `Config.Targets`. A loop at the end fills `coords`/`heading`/`roads` of buildings from `ABG_STRUCTURES` |
| `server/main.lua` | Device state, plant/cut/pickup callbacks, detonation, the fall rules, restore timer, late-join snapshot, admin commands |
| `client/carry.lua` | Item use (`exports('useItem')`): carry animation, aim ghost, placement, timer UI, calls `abg_c4:plant` |
| `client/assembly.lua` | Builds the device from its part models (`ABG_PROP` offsets): display digits, lights, cables |
| `client/world.lua` | Devices in the world, beeps, wire cutting (mouse ray onto `ABG_CABLE_PATHS`), explosions, fire/smoke, falling props, admin cameras, snapshot on join |
| `client/structures.lua` | Buildings/bridges: spawns their collision object while standing, hides map models and plays baked chunk falls, dust, rubble, LOD swaps, traffic off on fallen roads |
| `html/index.html` | NUI that only plays the sounds in `html/sounds` |
| `stream/` | Device models; edited map collision (`struct/`); chunks (`frac/`); far block models (`slod/`); `.ytyp` files |

## 4. Data flow

```
player uses item -> client/carry.lua -> lib.callback 'abg_c4:plant' {coords, rot, seconds}
server: validate (timer range, cooldown, distance, limits, item) -> RemoveItem -> Bombs[id]
        -> TriggerClientEvent('abg_c4:bombAdd', -1, public data)          (no correct wire inside)
defuse: client/world.lua -> 'abg_c4:cut' (id, colour) -> server compares with b.correct -> 'defused' | 'wrong'
timer ends (server thread, 100 ms): detonate(b)
        for each target near: mark supports within supportRadius/supportHeight as broken
        -> evaluate(t) decides the fall (tip | sink | span) or a baked chunk scenario (frac)
        -> TriggerClientEvent('abg_c4:detonate', -1, {coords, host, falls, burns})
clients: one "host" (nearest player) creates networked explosions; every client draws fire, smoke and the falls
join / restart: client asks 'abg_c4:snapshot' -> devices, falls in progress (with elapsed time), burns
```

## 5. Fall rules (server/main.lua)

- **Props / towers (no `collapse`)**
  - Each support point is local `vec3` (x right, y forward, z up from the model origin).
  - After support damage, the convex hull of the remaining supports is checked.
  - If the centre of mass `com` is no longer inside it (with `margin`), the target tips over the nearest hull edge.
- **`collapse = 'sink'`** (buildings)
  - Falls when the centre of mass leaves the remaining supports, or when the share of lost supports reaches `critical`.
  - Drops into its footprint by `drop`, leaning `tilt` degrees towards the broken side.
- **`collapse = 'span'`** (bridges)
  - The deck turns down around the intact support furthest from the broken ones.
- **Pre-broken structures**
  - Applies when `ABG_FRAC_BAKE[structure]` exists.
  - `kind = 'zones'` (bridges): a device drops the deck zone it is on.
  - Other kinds: the rule above picks the direction, and the closest baked scenario plays.
  - `straightDown` is the share of lost supports at which the straight-down scenario wins.

## 6. Common tasks

### Change texts or language
`shared/config.lua` → `Config.Language = 'en'` or edit `Config.Texts`. Add a language by adding a table with the same
keys (`Config.Texts.fr = { ... }`).

### Use another inventory (qb-inventory, qs-inventory, ESX default…)
Only `server/main.lua` and the item definition touch the inventory:
- plant: `exports.ox_inventory:Search(src, 'count', Config.Item)` and `RemoveItem(src, Config.Item, 1)`
- pickup: `CanCarryItem` and `AddItem`
- `c4give`: `AddItem`

Replace those calls, and make the item's "use" call the client export `exports.abg_c4:useItem()`. For example, with
QBCore: on the server, `QBCore.Functions.CreateUseableItem('abg_c4', function(src) TriggerClientEvent('abg_c4:use', src) end)`;
on the client, a handler for that event that calls the same code as `exports('useItem')`. Remove `ox_inventory` from
`dependencies` in `fxmanifest.lua`.

### Police alert / dispatch / logs when a device is armed
In `server/main.lua`, callback `abg_c4:plant`, after `Bombs[id] = b` you have `src`, `data.coords`, `secs` and
`t` (the target, or nil). Call your dispatch export there. Detonation: function `detonate(b)`.

### Allow only some jobs to plant
In the `abg_c4:plant` callback (server side, before `RemoveItem`), check the player's job with your framework and
`return false, 'failed'`. Do not do this only on the client.

### Remove a target
Delete its block in `shared/targets.lua`. The structure keeps its collision and simply cannot fall any more.
The stream files can stay.

### Add a new prop target (water tower, pylon, windmill, billboard on legs…)
1. Find the map placement: model, exact position and heading of the map entity (not a point near it). The resource
   hides the map copy with `CreateModelHide` at that position.
   - In game: `GetClosestObjectOfType`, then `GetEntityCoords` and `GetEntityHeading`.
   - Or with `source/tools/scan_targets.py` (Blender + Sollumz). Heading from its quaternion is `-2 * atan2(z, w)` in degrees.
2. Measure the support points (feet) in local metres. `source/tools/legs2.py` prints the lowest vertices grouped into
   feet, the height and the average point of a model.
3. Add to `shared/targets.lua`:
   ```lua
   {
       id = 'tower_new', label = 'My water tower', model = `prop_watertower04`,
       coords = vec3(x, y, z), heading = 20.0,
       supports = { vec3(1.51, 1.51, 0.0), vec3(-1.51, 1.51, 0.0), vec3(1.51, -1.51, 0.0), vec3(-1.51, -1.51, 0.0) },
       com = vec3(0.0, 0.0, 7.5), height = 11.7, zone = 12.0,
       -- optional: lods = { `model_lod` }, supportHeight = 14.0, margin = 0.25, fallAngle = 88.0
   },
   ```
4. Test:
   - `restart abg_c4`;
   - `/c4tp tower_new`, `/c4fall tower_new`, `/c4reset tower_new`;
   - then the real way: `/c4give`, place at a foot, wait.

   Check that:
   - the falling copy starts exactly in place;
   - nothing stays standing, also from far away (LODs);
   - `/c4reset` brings it back.

### Add a new building or bridge (advanced)
Map buildings are not props: their collision lives in the area's static collision files, so hiding the model leaves
invisible walls. The pipeline (Blender 5.2 + Sollumz 2.9 Python libraries `szio`, `pymateria`; the game path is
`GAME` at the top of `source/tools/structlib.py`):
1. Add the structure to `source/tools/structures.json`:
   - `id`, `parts` (map model names), `take_above`;
   - optional `frac` settings (copy a similar existing entry).
2. `blender -b --python source/tools/structbuild.py -- source/tools/structures.json <cache dir>`
   - Cuts its collision out of the area files into `stream/struct/` (edited copies of game files, same names).
   - Writes the collision object `abg_st_<id>.ydr`, `stream/abg_c4_structs.ytyp` and `shared/structures.lua`.
3. `blender -b --python source/tools/fracbuild.py -- source/tools/structures.json <cache dir> <id>`
   - Writes the chunks to `stream/frac/` and `shared/frac/<id>.lua`.
4. `blender -b --python source/tools/fracbake.py -- source/tools/structures.json <cache dir> <id>`
   - Bakes the falls into `client/frac/<id>.lua`.
5. `blender -b --python source/tools/slodcut.py -- source/tools/structures.json <cache dir>`
   - Writes far block models without the structure (`stream/slod/`, `shared/slods.lua`).
6. Add the target to `shared/targets.lua` with `structure = '<id>'` and supports placed from the review picture
   `source/review/struct_<id>.png`.
7. Restart the **game** (stream changes are not reloaded by a resource restart), then test as above.

## 7. Known pitfalls (each one was hit and fixed during development)

- **Collision embedded in a `.ydr` is ignored unless the archetype in the `.ytyp` names a physics dictionary.** An empty
  `physics_dictionary` means the object has no collision: rays and players pass through. The tools write the model's
  own name there (`structbuild.py`, `fracbuild.py`); `source/tools/physfix.py` patches existing `.ytyp` files.
- Changing anything in `stream/` needs the game client restarted, not only `restart abg_c4`.
- Restarting the resource while a fallen structure's chunks are spawned near you can crash the client. Run
  `c4reset all`, move away, then restart.
- Vanilla interior props (`v_res_*`, `v_corp_*`) do not load outside their interiors; use `prop_*` models for effects.
- Some GTA particle effects show nothing when started looped or from far away; every effect name in `effects.lua`
  was checked in game. Test a new one with `c4fall <id>` and the `c4watch` camera before keeping it.
- The `stream/struct` files replace the game's own collision files of those areas. Another map resource that edits the
  same files conflicts with this one (only one copy can win).
- Night-light models (lit windows) cannot be swapped away (`Config.Collapse.swapNightSlods = false`).
- **Embedded textures are copied into every chunk.** `fracbuild.py` keeps at most `EMB_MAX` (512 px) of them by dropping
  the top mip levels; at full size the Vinewood bridge's 334 chunks weighed 122 MB.
- **Bridges in zones** (`bake.kind = 'zones'`): only the zones fall, everything in `fixed` stays. To make only the middle
  of a long bridge fall, give one zone in the middle and mark the ends, towers and everything well below the deck
  (`{"z": [-99, -6]}`) as fixed. Ground overlays and decals under a bridge must be excluded (`exclude`), or
  `structbuild.py` cuts the ground under it into the bridge's collision. Per target, `zonePad` widens a zone
  (a device on a centre pier then drops both spans) and `endReach` is how far from a zone a device still drops it.
- **The tools must read the map the server's game build really uses, not the base archives.** `structures.json`
  `game_dlc` names the newest online pack of the server's build (`mp2024_01` for `sv_enforceGameBuild 3258`);
  `structlib.Cache` then lays over its extracted base files, once, what that build mounts (`source/tools/mapfiles.py`):
  the patch packs that overlay base archives (patchday1ng's `id2_rd.rpf`: same file names, other polygons - its
  `ma@id2_rd_*` files are even renumbered) and the online map packs' changesets (`GROUP_MAP`: heist, lowrider, biker),
  with update.rpf's `dlc_patch/<pack>/` copies. FiveM keeps the build's own update.rpf in
  `%LOCALAPPDATA%/FiveM/FiveM.app/data/game-storage` (`update+update.rpf_<hash>`); its `dlclist.xml` says which packs count.
  An online pack's `.ymap` set replaces the area's own (`keys.json` in the cache records which file stands for which).
  Until 11 Dec the tools read the base files only: San Andreas Ave's bridge is `hei_id2_14_brga` online (the base model
  was hidden, the heist one stayed standing over the gap), and edited collision files built from base versions replaced
  the patched ones in game. A part renamed online is named so in `structures.json` (or found by `find_entity` under its
  prefix); `shared/structures.lua` then gives the base name as `alt` and the client hides both.
- **Online packs keep renamed copies of collision files** (`hei_hw1_rd_9.ybn` = `hw1_rd_9.ybn`, same polygons). Which of
  the two the game loads is not certain, so `structbuild.py` cuts every copy and streams them all; a copy's polygons go
  into the collision object only once (`copy_key`).
- **Loose props on a zone** (street lamps, electric boxes, cones) are listed in `shared/frac/<id>.lua` (`props`, with the
  chunk under each): when the zone falls they are hidden and a copy rides that chunk down. `zones` there (axis, deck,
  width, ranges) lets the client turn off the roads and walking paths over a fallen zone (navmesh blocking boxes, at most
  32 in the game), wake up cars and people left in the air over it (cars far from players run without physics and
  carried on over the gap) and put out the explosions' fires there.
- **Far models of a zone bridge**: `slodcut.py` writes a copy of each block model above it for every set of fallen zones
  (`zones` = bit mask in `shared/slods.lua`; the steel bridge has west, east and both), the triangles split at the zone
  ends. Run it after `structbuild.py` and `fracbake.py`.
- **One archetype has one texture set (txd).** A chunk cut from several map models (a bridge and the road on it) gets
  one extra model per other texture set (`abg_fr_<short>_<n>_t1`…, no collision), listed as the 7th field of its entry in
  `shared/frac/<id>.lua`; `client/structures.lua` spawns and moves them with the chunk. With one model per chunk the
  road showed a flat beige surface with dark patches (its textures were missing).
  Better, and used by the zone bridges: `frac.own_txd = {"parent": <map set>, "merge": [<other sets>]}` gives the
  structure one texture set of its own (`stream/frac/abg_fr_<short>_tx.ytd`) whose parent is the road's set
  (`gtxd.meta` at the root, `data_file 'GTXD_PARENTING_DATA'`). It holds the textures of the "merge" sets and of
  their parents that the parent's chain lacks; the chains come from the game's `gtxd.ymt`
  (`x64g.rpf/levels/gta5/generic/gtxd.rpf`, e.g. hw1_10 -> hwblockfwymp -> hollywoodrd -> citynorthrd -> globalroads).
  Every chunk is then one model (the steel bridge had 674 extra models). The build prints what it found nowhere.
- **The texture index (`txd_index.pkl` in the cache) must be rebuilt when an area is added** (`structlib.Cache.ensure`
  now drops it). A stale index made every model of the new area point at a texture set named after itself.
- **Broken edges** (`frac.break`, zone bridges): fine cells in a band around each zone edge; some of them stay as
  teeth (`teeth`), some outside the zone fall with it (`bite`), deck pieces next to what stays hang on a hinge in the
  bake (`hang`, `hang_z`), and rebar is generated on the faces between what stays and what falls (`rebar`: height range
  of the concrete, spacing, length, radius; embedded 64 px rust texture `abg_rebar_d`). `cap_parts` names the models
  whose texture a broken face takes (the concrete, not the asphalt or a decal). Each chunk entry names the zone it falls
  with (6th field, 0 = stays); `fracbake.py` uses it instead of the chunk centre.

## 8. How to test a change

1. `refresh` then `restart abg_c4` in the server console (or F8 as admin).
2. Watch the server console for `[abg_c4]` errors.
3. In game, as an admin:
   - `c4give 3`, place a device, set 15 s, step back;
   - for falls: `c4tp <id> 1`, place at the point, or `c4fall <id>` for a quick check;
   - `c4reset all` afterwards.
4. Test with a second, non-admin player that every `/c4...` command is refused.

### Collapse assets (December 2026)
Run python source/tools/finish_chunks.py after rebuilding fracture geometry. Regenerate shared distant variants with source/tools/join_slods.py and binary motion with source/tools/pack_motion.py. Run lua source/tools/test_motion.lua from the resource root. Keep the original motion Lua files for offline checks. The client reads the binary tracks on demand. Test near and distant visibility, return, reset, and collision in FiveM before rollout.

### Map contact and rail regression checks

Preserve the original output of structbuild.py before postprocessing. Run deck_collision.py in Blender with the original struct directory, the country_03 cache and an empty output directory. Merge its stream/struct files. Run prop_collision.py with that same original directory, the map cache, the port cache and a separate output directory. Its contents go into stream/struct. Both generators need the original sectors because they transfer collision from static map files to the standing objects.

Run rail_layers.py with the map cache, country_03 cache and a clean output root. Keep shared/rail.lua after joint_slods.lua in the manifest. After finish_chunks.py run separate_surfaces.py with an empty output directory, then merge those drawables into stream/frac.

Run lua source/tools/test_motion.lua and lua source/tools/test_surfaces.lua from the resource root. In Blender run source/tools/test_contacts.py with the Sollumz libraries enabled. It checks distances to rendered surfaces for exported chunk contacts. It cannot check map collisions or screen flicker. Start a fresh FiveM client after replacing map sectors. Reconnecting the same running client during development produced repeated Z_BUF_ERROR messages while reloading the map.
