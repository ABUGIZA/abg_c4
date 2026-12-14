-- abg_c4 - TARGETS: the map structures that C4 can bring down.
-- (Arabic: الأهداف - المباني والجسور والأبراج التي يسقطها الـ C4.)
--
-- Remove a target  : delete its { ... } block below (or put -- in front of each line). Nothing else is needed.
-- Add a prop target : see AI_GUIDE.md, section "Add a new target". Props on legs (water towers, pylons) are easy;
--                     buildings and bridges need models built by the tools in source/tools.
--
-- Fields
--   id            unique name used by the admin commands (c4tp, c4fall, c4reset)
--   label         name shown in /c4targets
--   model/coords/heading   the map prop (props only; buildings and bridges take these from shared/structures.lua)
--   supports      support points in local metres (x right, y forward, z up from the origin). A device within
--                 Config.Explosion.supportRadius (sideways) of a point destroys it.
--   com           centre of mass (local). The target falls when it is no longer inside the remaining supports.
--   height        metres, for the fall time and where it lands
--   zone          devices within this distance count as "on this target" (Config.MaxPerTarget)
--   collapse      'sink' (building drops into its footprint), 'span' (bridge deck turns down), none (tips over)
--   supportRadius / supportHeight   override the global values for this target

-- targets: real GTA map props that fall when enough of their support points are destroyed.
-- model + coords + heading come from the game's map files (see ADD_TARGET.md). supports are local offsets
-- (x right, y forward, z up, relative to the model's origin). com = centre of mass (local). height = for the fall.
-- The structure falls when the centre of mass is no longer inside the area spanned by the remaining supports.
Config.Targets = {
    {
        id = 'tower_sandy', proxy = `abg_st_tower_sandy`, label = 'Sandy Shores water tower', model = `prop_watertower04`,
        coords = vec3(1744.188, 3330.924, 40.117), heading = 20.0,
        supports = { vec3(1.51, 1.51, 0.0), vec3(-1.51, 1.51, 0.0), vec3(1.51, -1.51, 0.0), vec3(-1.51, -1.51, 0.0) },
        com = vec3(0.0, 0.0, 7.5), height = 11.7, zone = 12.0,
    },
    {
        id = 'tower_port', proxy = `abg_st_tower_port`, label = 'Port water tower', model = `prop_watertower04`,
        coords = vec3(146.703, -2626.422, 4.996), heading = -91.4,
        supports = { vec3(1.51, 1.51, 0.0), vec3(-1.51, 1.51, 0.0), vec3(1.51, -1.51, 0.0), vec3(-1.51, -1.51, 0.0) },
        com = vec3(0.0, 0.0, 7.5), height = 11.7, zone = 12.0,
    },
    {
        id = 'tower_mirror', proxy = `abg_st_tower_mirror`, label = 'Mirror Park water tower', model = `prop_watertower04`,
        coords = vec3(1005.276, -104.981, 72.871), heading = 45.0,
        supports = { vec3(1.51, 1.51, 0.0), vec3(-1.51, 1.51, 0.0), vec3(1.51, -1.51, 0.0), vec3(-1.51, -1.51, 0.0) },
        com = vec3(0.0, 0.0, 7.5), height = 11.7, zone = 12.0,
    },
    {
        id = 'tank_port', proxy = `abg_st_tank_port`, label = 'Port small water tank', model = `prop_watertower02`,
        coords = vec3(-176.421, -2645.673, 5.012), heading = 0.0,
        supports = { vec3(0.95, 0.97, 0.0), vec3(-0.96, 0.99, 0.0), vec3(0.95, -0.97, 0.0), vec3(-0.95, -0.97, 0.0) },
        com = vec3(0.0, 0.0, 6.0), height = 8.8, zone = 10.0,
    },
    {
        id = 'windmill_grapeseed', label = 'Grapeseed farm windmill', model = `prop_rural_windmill`,
        coords = vec3(2479.087, 4966.053, 43.325), heading = -74.9,
        supports = { vec3(0.6, 0.6, 0.0), vec3(-0.6, 0.6, 0.0), vec3(0.6, -0.6, 0.0), vec3(-0.6, -0.6, 0.0) },
        com = vec3(0.0, 0.0, 5.0), height = 11.2, zone = 10.0, bodyTop = 0.85,   -- a slim tower under its wheel
        lods = { `prop_rural_windmill_l1`, `prop_rural_windmill_l2` },
    },
    {
        id = 'pylon_cypress', proxy = `abg_st_pylon_cypress`, label = 'Cypress Flats power pylon', model = `prop_pylon_04`,
        coords = vec3(912.426, -2552.417, 31.329), heading = 84.6,
        supports = { vec3(-8.88, -8.92, 0.0), vec3(-8.88, -0.02, 0.0), vec3(0.0, -8.92, 0.0), vec3(0.0, -0.02, 0.0) },
        com = vec3(-4.44, -4.47, 20.0), height = 60.0, zone = 22.0, supportHeight = 14.0,
        -- its cross-arms (60-90 % of its height) reach 7.9 m each side along its x, 2.8 m along y (prop_pylon_04's mesh)
        topSize = vec2(7.9, 2.8),
        -- the two spans of power line it carries (each runs from it to the next pylon): they hung in the air after it fell
        hideModels = {
            { model = `id1_18_cablemesh127931_hvhvy`, at = vec3(985.8, -2555.4, 69.2), r = 2.0 },
            { model = `id1_18_cablemesh127924_hvhvy`, at = vec3(808.8, -2536.8, 68.6), r = 2.0 },
        },
    },

    -- buildings and bridges of the map (structure = id in shared/structures.lua: position, rotation and models come from
    -- there). supports are local to the structure (x right, y forward, z up from its origin).
    -- collapse 'sink': a building drops into its footprint when it can no longer stand (centre of mass outside the
    --   supports left, or `critical` part of them gone); drop = how far it sinks, tilt = how much it leans.
    -- collapse 'span': a bridge deck turns down at the broken support; drop = height of the deck above what is below,
    --   deckZ = height of the deck (local), overhang = deck length beyond the broken support.
    -- no collapse value: the structure tips over its remaining supports like the props above (towers).
    -- dust = size of the dust clouds (1 = a house).

    -- small building
    {
        id = 'house_sandy', label = 'Sandy Shores house', structure = 'house_sandy', collapse = 'sink',
        supports = { vec3(6.9, 8.9, -2.06), vec3(-6.9, 8.9, -2.06), vec3(6.9, -8.9, -2.06), vec3(-6.9, -8.9, -2.06) },
        com = vec3(0.0, 0.0, -0.5), height = 4.1, drop = 3.8, tilt = 6.0, critical = 0.5, zone = 16.0, supportHeight = 5.0,
        dust = 1.0,
    },
    -- medium building: the car repair garage on the north shore of the Alamo Sea
    {
        id = 'garage_alamo', label = 'Alamo Sea garage', structure = 'garage_alamo', collapse = 'sink',
        supports = { vec3(0.8, -6.8, -1.53), vec3(11.2, -6.8, -1.53), vec3(0.8, 11.8, -1.53), vec3(11.2, 11.8, -1.53) },
        com = vec3(6.0, 2.5, 1.0), height = 6.5, drop = 6.0, tilt = 6.0, critical = 0.5, zone = 18.0, supportHeight = 6.0,
        dust = 1.3,
    },
    -- big industrial building: towers, silos and conveyors of the gravel plant west of Harmony (31 m high)
    {
        id = 'plant_harmony', label = 'Harmony gravel plant', structure = 'plant_harmony', collapse = 'sink',
        supports = { vec3(-4.3, 23.1, -15.7), vec3(3.4, 9.0, -15.7), vec3(-27.2, 10.6, -15.7), vec3(-19.5, -3.5, -15.7),
                     vec3(-15.7, 16.8, -15.7), vec3(-8.1, 2.8, -15.7) },
        com = vec3(-11.9, 9.8, -5.0), height = 31.0, drop = 27.0, tilt = 8.0, critical = 0.5, zone = 34.0, supportHeight = 8.0,
        dust = 2.4,
    },
    -- tower: the 94 m radio antenna of Sandy Shores (lattice, four legs) tips over when two legs on one side are gone
    {
        id = 'antenna_sandy', label = 'Sandy Shores radio antenna', structure = 'antenna_sandy',
        supports = { vec3(-3.1, 0.9, -19.7), vec3(1.9, 4.9, -19.7), vec3(8.7, -0.1, -19.7), vec3(3.7, -4.4, -19.7) },
        com = vec3(2.8, 0.3, 10.0), height = 94.0, fallAngle = 86.0, zone = 14.0, supportHeight = 6.0, dust = 1.6,
        -- props on the mast that the structure tool did not take: the dish cluster at the top stayed floating
        -- over the fallen tower (seen 7 Dec)
        hideModels = {
            { model = `prop_telegwall_01a`, at = vec3(1869.621, 3713.655, 120.146), r = 1.0 },
            { model = `prop_gshotsensor_01`, at = vec3(1869.146, 3714.163, 115.461), r = 1.0 },
            { model = `prop_warninglight_01`, at = vec3(1872.168, 3709.858, 90.009), r = 1.0 },
            { model = `prop_warninglight_01`, at = vec3(1866.743, 3717.319, 90.009), r = 1.0 },
            { model = `prop_wall_light_02a`, at = vec3(1865.210, 3711.049, 112.799), r = 1.0 },
            { model = `prop_wall_light_02a`, at = vec3(1871.845, 3709.108, 112.799), r = 1.0 },
            { model = `prop_wall_light_02a`, at = vec3(1867.005, 3718.017, 112.806), r = 1.0 },
            -- the rest of the props on top (the dish stayed floating after the fall, 7 Dec)
            { model = `prop_satdish_s_05b`, at = vec3(1869.5, 3713.5, 112.0), r = 15.0 },
            { model = `prop_telegwall_01a`, at = vec3(1869.5, 3713.5, 112.0), r = 15.0 },
            { model = `prop_warninglight_01`, at = vec3(1869.5, 3713.5, 112.0), r = 15.0 },
            { model = `prop_wall_light_02a`, at = vec3(1869.5, 3713.5, 112.0), r = 15.0 },
        },
        swapModels = { { model = `cs4_rd_props_prop32_20_lod`, at = vec3(1869.45, 3712.13, 113.41) } },   -- far model of that dish
    },
    -- bridges
    {
        -- railway trestle over the river at the west end of the Alamo Sea: two steel towers, concrete abutments
        id = 'bridge_river', label = 'Alamo railway trestle', structure = 'bridge_river', collapse = 'span',
        supports = { vec3(-32.5, 17.8, -2.0), vec3(-10.2, 5.6, -4.9), vec3(14.1, -7.7, -11.4), vec3(32.4, -17.8, 0.0) },
        com = vec3(0.0, 0.0, 6.0), height = 22.0, drop = 16.0, deckZ = 9.5, overhang = 6.0, zone = 50.0, supportHeight = 16.0,
        dust = 1.6,
    },
    {
        -- the railway span next to it (two concrete piers)
        id = 'bridge_span', label = 'Alamo railway span', structure = 'bridge_approach', collapse = 'span',
        supports = { vec3(-14.7, 8.1, -5.5), vec3(16.0, -8.8, -5.5) },
        com = vec3(0.0, 0.0, 2.0), height = 10.0, drop = 9.0, deckZ = 4.5, overhang = 5.0, zone = 32.0, supportHeight = 9.0,
        dust = 1.2,
    },
    {
        -- small concrete road bridge over a wash (culvert)
        id = 'bridge_culvert', label = 'Concrete road bridge (wash)', structure = 'bridge_cnc', collapse = 'span',
        supports = { vec3(3.2, 0.0, -1.88), vec3(-3.2, 0.0, -1.88) },
        com = vec3(0.0, 0.0, 0.0), height = 3.8, drop = 3.0, deckZ = 1.6, overhang = 0.7, zone = 9.0, supportHeight = 5.0,
        dust = 0.8,
    },

    -- ===================== Los Santos =====================
    -- supports were placed from each structure's measured footprint (source/review/struct_ls_*.png). A long bridge
    -- with several piers drops into the river as a whole when any pier point goes (collapse 'sink', critical small):
    -- one rigid piece turning around a far support would lift its other end into the air.
    -- road = { a, b, width } along the deck (local): no AI traffic over it while it is down.

    -- small building: two-storey house on the Vespucci canals (35 m long: corners and the middle of the long walls)
    {
        id = 'ls_house_canal', label = 'Vespucci canal house', structure = 'ls_house_canal', collapse = 'sink',
        supports = { vec3(6.8, 16.5, -6.18), vec3(-6.8, 16.5, -6.18), vec3(6.8, 0.0, -6.18), vec3(-6.8, 0.0, -6.18),
                     vec3(6.8, -16.7, -6.18), vec3(-6.8, -16.7, -6.18) },
        com = vec3(0.0, -0.1, -2.0), height = 12.4, drop = 11.5, tilt = 6.0, critical = 0.5, zone = 22.0, supportHeight = 6.0,
        dust = 1.5,
    },
    -- small shop: the taco shop on Innocence Boulevard (Strawberry)
    {
        id = 'ls_tacoshop', label = 'Strawberry taco shop', structure = 'ls_tacoshop', collapse = 'sink',
        supports = { vec3(7.5, -5.1, -5.65), vec3(7.5, 5.8, -5.65), vec3(-8.1, 5.9, -5.65), vec3(-6.6, -3.4, -5.65) },
        com = vec3(0.1, 0.6, -2.0), height = 11.3, drop = 10.0, tilt = 5.0, critical = 0.5, zone = 16.0, supportHeight = 5.0,
        dust = 1.1,
    },
    -- big building: the church in Davis (42 x 48 m, steeple 23 m): corners and the middle of every wall
    {
        id = 'ls_church', label = 'Davis church', structure = 'ls_church', collapse = 'sink',
        supports = { vec3(4.0, -23.0, -11.41), vec3(11.3, -13.5, -11.41), vec3(18.5, -4.0, -11.41), vec3(6.0, 8.5, -11.41),
                     vec3(-6.6, 21.0, -11.41), vec3(-13.2, 13.0, -11.41), vec3(-19.8, 5.0, -11.41), vec3(-11.5, -7.0, -11.41) },
        com = vec3(-0.4, -0.3, -5.0), height = 22.9, drop = 21.0, tilt = 5.0, critical = 0.5, zone = 34.0, supportHeight = 6.0,
        dust = 2.2,
    },
    -- big industrial building: warehouse in El Burro Heights (41 x 71 m, 20 m high)
    {
        id = 'ls_warehouse', label = 'El Burro warehouse', structure = 'ls_warehouse', collapse = 'sink',
        supports = { vec3(12.5, -35.5, -9.38), vec3(15.6, -2.0, -9.38), vec3(18.3, 32.0, -9.38),
                     vec3(-20.5, 35.5, -9.38), vec3(-23.5, 1.5, -9.38), vec3(-26.0, -32.3, -9.38) },
        com = vec3(-4.0, 0.0, -2.0), height = 19.6, drop = 18.0, tilt = 4.0, critical = 0.5, zone = 45.0, supportHeight = 6.0,
        dust = 2.6,
    },
    -- tower: steel water tower on the hill of Murrieta Heights (six legs, tank on top, 27 m): tips over its legs
    {
        id = 'ls_watertower', label = 'Murrieta water tower', structure = 'ls_watertower',
        supports = { vec3(-4.3, 2.8, -13.39), vec3(1.2, 2.8, -13.39), vec3(6.9, 2.8, -13.39),
                     vec3(-4.3, -3.2, -13.39), vec3(1.2, -3.2, -13.39), vec3(6.9, -3.2, -13.39) },
        com = vec3(1.3, -0.2, 6.0), height = 26.8, zone = 12.0, supportHeight = 6.0, dust = 1.4,
    },
    -- small road bridge: one arch over a Vespucci canal; two points on each abutment
    {
        id = 'ls_bridge_canal', label = 'Vespucci canal bridge', structure = 'ls_bridge_canal', collapse = 'span',
        supports = { vec3(10.3, -9.6, -1.0), vec3(3.4, -13.6, -1.0), vec3(-3.8, 14.2, -1.0), vec3(-10.6, 10.2, -1.0) },
        com = vec3(0.0, 0.0, 1.5), height = 7.4, drop = 6.5, deckZ = 2.5, overhang = 5.0, zone = 24.0, supportHeight = 6.0,
        dust = 1.0, road = { vec3(8.3, -14.2, 3.4), vec3(-8.4, 14.3, 3.4), 14.0 },
        -- the abutments are at the water: a device on the road over an abutment is 5-6 m from its points (seen in game)
        supportRadius = 7.0,
    },
    -- railway truss over the Los Santos river (Cypress Flats): two river piers and the two bank ends
    {
        id = 'ls_bridge_rail', label = 'LS river railway bridge', structure = 'ls_bridge_rail', collapse = 'sink',
        supports = { vec3(17.2, -29.4, -5.0), vec3(22.0, -26.0, -5.0), vec3(0.3, -5.3, -5.0), vec3(5.1, -1.9, -5.0),
                     vec3(26.2, -37.0, -5.0), vec3(-4.0, 5.3, -5.0) },
        com = vec3(11.0, -16.0, -1.0), height = 11.0, drop = 9.0, tilt = 4.0, critical = 0.1, fallTime = 3.0, zone = 46.0,
        supportHeight = 6.0, dust = 2.0,
    },
    -- big road bridge: four lanes over the Los Santos river (190 m, four piers each 45 m wide: five points on each)
    {
        id = 'ls_bridge_river', label = 'LS river road bridge', structure = 'ls_bridge_river', collapse = 'sink',
        supports = {
            vec3(-40.2, -19.8, -1.0), vec3(-39.4, -9.7, -1.0), vec3(-38.5, 0.4, -1.0), vec3(-37.7, 10.4, -1.0), vec3(-36.8, 20.5, -1.0),
            vec3(-9.0, -22.5, -1.0), vec3(-8.2, -12.4, -1.0), vec3(-7.3, -2.4, -1.0), vec3(-6.5, 7.7, -1.0), vec3(-5.6, 17.8, -1.0),
            vec3(23.8, -25.4, -1.0), vec3(24.7, -15.3, -1.0), vec3(25.5, -5.3, -1.0), vec3(26.4, 4.8, -1.0), vec3(27.2, 14.9, -1.0),
            vec3(54.1, -28.1, -1.0), vec3(54.9, -18.0, -1.0), vec3(55.8, -7.9, -1.0), vec3(56.6, 2.2, -1.0), vec3(57.4, 12.3, -1.0),
        },
        com = vec3(9.0, -2.0, 4.0), height = 22.0, drop = 16.0, tilt = 3.0, critical = 0.04, fallTime = 4.0, zone = 60.0,
        supportHeight = 11.0, dust = 3.0, road = { vec3(76.4, -12.3, 9.0), vec3(-78.2, 8.6, 9.0), 44.0 },
    },
    -- three more bridges in pre-broken zones: only the middle comes down, the ends (piers, towers, approaches) stay.
    -- supports = admin teleport spots on the deck (c4tp <id> 1 = the middle).
    -- concrete arch over the freeway in East Vinewood: the arch between its two big piers
    {
        id = 'ls_bridge_vinewood', label = 'Vinewood freeway arch bridge', structure = 'ls_bridge_vinewood', collapse = 'span',
        supports = { vec3(10.08, -6.51, 0.0), vec3(-12.6, 8.1, 0.0), vec3(32.8, -21.2, 0.0) },
        com = vec3(10.0, -6.5, 5.0), height = 31.0, drop = 20.0, deckZ = 10.0, overhang = 5.0, zone = 45.0, supportHeight = 12.0,
        dust = 2.0, road = { vec3(-40.3, 26.0, 10.0), vec3(40.3, -26.0, 10.0), 30.0 },
    },
    -- San Andreas Avenue bridge over the Los Santos river: the arch between its two stone towers
    {
        id = 'ls_bridge_sanandreas', label = 'San Andreas Ave river bridge', structure = 'ls_bridge_sanandreas', collapse = 'span',
        supports = { vec3(-90.4, -10.4, 0.0), vec3(-128.0, -15.0, 0.0), vec3(-55.0, -5.9, 0.0) },
        com = vec3(-90.4, -10.4, 0.0), height = 45.0, drop = 20.0, deckZ = 2.0, overhang = 5.0, zone = 150.0, supportHeight = 12.0,
        dust = 2.6, road = { vec3(-269.9, -34.0, 2.0), vec3(82.3, 10.4, 2.0), 30.0 },
    },
    -- steel twin-arch bridge over the Los Santos river: each arch can fall; a device on the centre pier drops both
    {
        id = 'ls_bridge_steel', label = 'Steel arch river bridge', structure = 'ls_bridge_steel', collapse = 'span',
        supports = { vec3(-29.0, 0.0, 0.0), vec3(5.2, 0.0, 0.0), vec3(35.0, 0.0, 0.0) },
        com = vec3(0.0, 0.0, 10.0), height = 46.0, drop = 20.0, deckZ = 12.5, overhang = 5.0, zone = 70.0, supportHeight = 12.0,
        dust = 2.4, road = { vec3(-67.0, 0.0, 12.5), vec3(67.0, 0.0, 12.5), 26.0 },
        zonePad = 5.0,
    },
    -- skyscraper: the FIB tower downtown (75 x 65 m, 237 m high). Eight points at the foot of its walls: the plaza on
    -- the north, east and west sides, the lower street on the south side (heights measured from the map collision).
    -- Two neighbouring points bring it down to that side; five or more and it comes straight down.
    {
        id = 'ls_fib_tower', label = 'FIB tower (downtown)', structure = 'ls_fib_tower', collapse = 'sink',
        supports = { vec3(37.0, 0.0, -107.2), vec3(25.8, 25.8, -107.2), vec3(0.0, 32.0, -107.2), vec3(-25.3, 25.3, -107.2),
                     vec3(-37.0, 0.0, -108.5), vec3(-24.8, -24.8, -122.8), vec3(0.0, -32.0, -122.4), vec3(26.6, -26.6, -107.2) },
        com = vec3(0.0, 0.0, -10.0), height = 237.0, drop = 230.0, tilt = 3.0, critical = 0.25, straightDown = 0.6,
        zone = 60.0, supportHeight = 8.0, supportRadius = 6.0, dust = 6.0, chunkLod = 1500.0,
        -- map file built anew at a fall and a restore (client/structures.lua, reloadMaps): its window-cleaning rail
        -- (dt1_05_lad_mc02), red roof lamps and the facade trims (dt1_05_detailsc) are not reached by a live hide
        reloadMaps = { 'hei_dt1_05_strm_0' },
        interiorTypes = {
            { 'v_fib01', vec3(108.247, -753.535, 233.152) },
            { 'v_fib02', vec3(135.332, -746.367, 245.152) },
            { 'v_fib03', vec3(135.332, -746.367, 253.152) },
            { 'v_fib04', vec3(128.416, -733.208, 233.152) },
        },
        interiors = { vec3(136.0, -761.0, 234.2), vec3(136.0, -761.0, 242.2), vec3(136.0, -761.0, 250.2),
                      vec3(136.0, -761.0, 258.2), vec3(110.0, -748.0, 46.0) },
        swapModels = { { model = `dt1_05_fib_cut_lod`, at = vec3(136.004, -749.287, 153.302) } },
        hideModels = {
            -- Separate facade fixtures in hei_dt1_05_strm_0 and the skylight plug.
            { model = `dt1_05_b1_pipe`, at = vec3(156.021, -743.401, 73.277), r = 0.6 },
            { model = `dt1_05_walllightmission`, at = vec3(139.099, -720.612, 73.722), r = 0.6 },
            { model = `dt1_05_walllightmission`, at = vec3(143.765, -720.589, 73.722), r = 0.6 },
            { model = `dt1_05_walllightmission`, at = vec3(152.450, -723.779, 73.722), r = 0.6 },
            { model = `dt1_05_walllightmission`, at = vec3(161.923, -729.532, 73.722), r = 0.6 },
            { model = `dt1_05_walllightmission`, at = vec3(168.451, -738.424, 73.722), r = 0.6 },
            { model = `dt1_05_walllightmission`, at = vec3(169.385, -760.077, 73.722), r = 0.6 },
            { model = `dt1_05_walllightmission`, at = vec3(171.070, -749.143, 73.722), r = 0.6 },
            -- lamps of the same facade band and the desks and fax machines of the office floors (dt1_05_request),
            -- named by no list before (14 Dec 2026)
            { model = `prop_wall_light_03a`, at = vec3(165.620, -743.680, 76.650), r = 0.6 },
            { model = `prop_wall_light_02a`, at = vec3(143.870, -720.330, 74.750), r = 0.6 },
            { model = `prop_wall_light_02a`, at = vec3(162.090, -729.380, 74.750), r = 0.6 },
            { model = `prop_wall_light_02a`, at = vec3(171.380, -749.130, 74.750), r = 0.6 },
            { model = `prop_wall_light_02a`, at = vec3(166.370, -769.120, 74.750), r = 0.6 },
            { model = `dt1_05_deskseta_iref`, at = vec3(150.0, -748.0, 157.0), r = 90.0 },
            { model = `dt1_05_desksetb_iref`, at = vec3(150.0, -748.0, 157.0), r = 90.0 },
            { model = `prop_fax_01`, at = vec3(150.0, -748.0, 157.0), r = 90.0 },
            { model = `prop_alarm_01`, at = vec3(166.053, -759.050, 77.571), r = 0.6 },
            { model = `prop_alarm_02`, at = vec3(165.297, -739.912, 76.454), r = 0.6 },
            { model = `prop_elecbox_05a`, at = vec3(167.042, -748.045, 73.169), r = 0.6 },
            { model = `prop_elecbox_22`, at = vec3(151.141, -726.834, 73.982), r = 0.6 },
            { model = `prop_elecbox_22`, at = vec3(165.672, -767.879, 73.970), r = 0.6 },
            { model = `prop_elecbox_22`, at = vec3(167.751, -749.329, 73.982), r = 0.6 },
            { model = `prop_fib_skylight_plug`, at = vec3(139.470, -745.928, 263.119), r = 0.6 },
            { model = `v_ilev_fib_atrgl1`, at = vec3(136.0, -749.3, 263.0), r = 12.0 },
            { model = `v_ilev_fib_atrgl2`, at = vec3(136.0, -749.3, 263.0), r = 12.0 },
            { model = `v_ilev_fib_atrgl1s`, at = vec3(136.0, -749.3, 263.0), r = 12.0 },
            { model = `v_ilev_fib_atrgl2s`, at = vec3(136.0, -749.3, 263.0), r = 12.0 },
            -- roof props and extra map pieces of the tower (they stayed floating after the fall, 7 Dec)
            { model = `prop_satdish_l_01`, at = vec3(140.0, -750.0, 255.0), r = 35.0 },
            { model = `prop_solarpanel_01`, at = vec3(140.0, -750.0, 260.0), r = 35.0 },
            { model = `prop_radiomast01`, at = vec3(140.0, -750.0, 260.0), r = 35.0 },
            { model = `prop_elecbox_10`, at = vec3(140.0, -750.0, 260.0), r = 35.0 },
            { model = `prop_elecbox_17`, at = vec3(140.0, -750.0, 260.0), r = 35.0 },
            { model = `prop_elecbox_23`, at = vec3(140.0, -750.0, 260.0), r = 35.0 },
            { model = `prop_elecbox_24`, at = vec3(140.0, -750.0, 260.0), r = 35.0 },
            { model = `prop_bmu_01_b`, at = vec3(140.0, -750.0, 260.0), r = 35.0 },
            { model = `prop_roofvent_03a`, at = vec3(140.0, -750.0, 260.0), r = 35.0 },
            { model = `prop_roofvent_07a`, at = vec3(140.0, -750.0, 260.0), r = 35.0 },
            { model = `prop_wall_light_10a`, at = vec3(140.0, -750.0, 263.0), r = 35.0 },
            { model = `prop_wall_light_03a`, at = vec3(140.0, -750.0, 263.0), r = 35.0 },
            { model = `prop_wall_light_02a`, at = vec3(118.0, -760.0, 180.0), r = 75.0 },
            { model = `prop_fax_01`, at = vec3(163.0, -762.0, 170.0), r = 75.0 },
            { model = `v_ret_gc_trays`, at = vec3(163.0, -762.0, 170.0), r = 75.0 },
            { model = `dt1_05_top_dc03`, at = vec3(114.343, -758.742, 113.452), r = 2.0 },
            { model = `dt1_05_top_mc02dl`, at = vec3(135.995, -749.282, 263.854), r = 2.0 },
            { model = `dt1_05_templightfix2`, at = vec3(135.855, -749.219, 260.777), r = 2.0 },
            { model = `dt1_05_build1_repair`, at = vec3(155.357, -745.446, 249.372), r = 2.0 },
            { model = `dt1_05_build1_sd`, at = vec3(136.004, -749.287, 153.302), r = 2.0 },
            { model = `dt1_05_fib_heist_dmg`, at = vec3(136.004, -749.287, 153.302), r = 2.0 },
            { model = `dt1_05_fbi_colplug`, at = vec3(140.222, -745.96, 164.652), r = 2.0 },
            { model = `dt1_05_mission_extras`, at = vec3(140.222, -745.96, 164.652), r = 2.0 },
            { model = `dt1_05_fib_cut`, at = vec3(136.004, -749.287, 153.302), r = 2.0 },      -- lit sign and roof outline at night
        },
        -- (the far models of those roof props are found by source/tools/slodcut.py: shared/slods.lua)
    },
}

-- structures: position and heading from the map data
for _, t in ipairs(Config.Targets) do
    local s = t.structure and ABG_STRUCTURES and ABG_STRUCTURES[t.structure]
    if s then
        -- Older northern exports store the zone membership only in the bake.
        local fr = ABG_FRAC and ABG_FRAC[t.structure]
        local fb = ABG_FRAC_BAKE and ABG_FRAC_BAKE[t.structure]
        if fr and fb and fb.kind == 'zones' and not fr.zones then
            local zones = {axis = fb.axis, deck = t.deckZ, width = t.structure == 'bridge_cnc' and 9.5 or 8, list = {}}
            for k, scenario in ipairs(fb.scenarios) do
                zones.list[k] = {scenario.s0, scenario.s1}
                for _, i in ipairs(scenario.chunks) do fr.chunks[i][6] = k end
            end
            fr.zones = zones
        end
        t.coords = t.coords or s.origin
        t.heading = t.heading or s.heading
        if t.road then                     -- deck line (local) -> world, for switching AI traffic off over it
            local h = math.rad(t.heading)
            local c, sn = math.cos(h), math.sin(h)
            local function world(v) return vec3(t.coords.x + v.x * c - v.y * sn, t.coords.y + v.x * sn + v.y * c, t.coords.z + v.z) end
            t.roads = { { world(t.road[1]), world(t.road[2]), t.road[3] } }
        end
    elseif t.structure then
        print(('[abg_c4] target %s: structure %s not found in shared/structures.lua'):format(t.id, t.structure))
    end
end
