-- abg_c4 - ADVANCED: explosion, fire, smoke and collapse effects.
-- You do not need to touch this file. Every value works as it is; change one at a time and restart the resource.
-- (Arabic: ملف متقدم للمؤثرات - الانفجار والنار والدخان والانهيار. لا يلزم تعديله.)
-- All effects are GTA V's own explosions and particles, so no extra files are downloaded by players.

-- explosion layers (GTA explosion types, so GTA's own explosion sounds). Only one nearby client creates them; they are networked.
Config.Explosion = {
    hostRange = 400.0,                 -- the nearest player within this range creates the explosions
    supportRadius = 4.5,               -- a structure support point this close (sideways) to a device is destroyed
    supportHeight = 8.0,               -- ...if the device is also within this height of it (a target may override)
    layers = {                         -- { type, delay ms, height offset, damage scale, camera shake }
        { 2, 0, 0.1, 1.0, 1.0 },       -- EXP_TAG_STICKYBOMB
        { 7, 140, 0.6, 1.0, 1.4 },     -- EXP_TAG_CAR
        { 31, 320, 1.4, 1.0, 2.0 },    -- EXP_TAG_TANKER (big fireball)
    },
    flash = { range = 40.0, intensity = 12.0, time = 260 },
    shakeRange = 220.0,
    debris = { count = 6, life = 15, models = { `ng_proc_brick_01a`, `ng_proc_brick_01b`, `prop_rock_4_c`, `prop_rock_4_d` } },
    rubble = { `prop_ld_rubble_01`, `prop_ld_rubble_02` },   -- piles left where a structure lands (local, removed on restore)
}

-- fire and smoke after every explosion: GTA's own particle effects, drawn by every client at the same spot.
-- Smoke-only plumes follow the actual surface. The second layer is near detail.
-- 13 Dec: flames 0.29/0.19 were lost under the fallen pieces next to the 4.4/2.6 smoke (seen from 12-25 m):
-- flames raised, smoke lowered.
Config.Burn = {
    smoke = {
        { asset = 'scr_agencyheistb', name = 'scr_agency3b_blding_smoke', scale = 3.4, offset = vec3(0.0, 0.0, 0.15) },
        { asset = 'scr_agencyheistb', name = 'scr_agency3b_blding_smoke', scale = 1.9, offset = vec3(1.1, -0.8, 0.2), nearOnly = 850.0 },
        { asset = 'scr_agencyheistb', name = 'scr_agency3b_blding_smoke', scale = 7.2, offset = vec3(0.0, 0.0, 9.0), farOnly = 1200.0 },
    },
    fire = {
        { asset = 'core', name = 'ent_ray_ch2_farm_fire_u_l', scale = 0.8, offset = vec3(0.4, 0.3, 0.0), life = 1.0 },
        { asset = 'des_trailerpark', name = 'ent_ray_trailerpark_fires', scale = 0.55, offset = vec3(-1.2, 0.8, 0.0), life = 0.45 },
    },
    plain = { fire = 75, smoke = 180, size = 1.0 },       -- seconds; size multiplies every scale and offset
    target = { fire = 180, smoke = 420, size = 1.35 },    -- a structure fell
    glow = { range = 11.0, intensity = 1.8 },             -- steady light on nearby rubble
    sound = { file = 'fire.ogg', range = 45.0, volume = 0.75 },   -- real recorded fire loop (CREDITS.md)
    smokeDistance = 6000.0,            -- the smoke is drawn up to this distance (maximum requested range)
    fireDistance = 400.0,              -- flames, glow and fire sound only this close
    maxDrawn = 6,                      -- at most this many burning spots drawn at once per player (nearest first)
}

-- collapse of buildings and bridges (client/structures.lua): GTA's own destruction effects (each one checked in game)
Config.Collapse = {
    -- GTA particles that really show (checked in game; they are looped effects, each puff is stopped after `life` ms).
    -- colour tints the effect (multiplies its own colour), alpha makes it thinner.
    burst = { asset = 'scr_fm_mp_missioncreator', name = 'scr_mp_dust_cloud', scale = 3.0, once = true },              -- quick dark puff (shows at once)
    dust = { asset = 'core', name = 'ent_amb_foundry_dust', scale = 1.8, life = 6000 },                               -- dark dust bursting out at the base (builds in ~2 s)
    cloud = { asset = 'core', name = 'exp_grd_bzgas_smoke', scale = 2.0, life = 14000, colour = { 0.92, 0.82, 0.66 } }, -- light sandy cloud rolling out
    linger = { asset = 'core', name = 'exp_grd_bzgas_smoke', scale = 1.4, colour = { 0.85, 0.76, 0.62 }, alpha = 0.5 }, -- dust drifting off the ruin
    trickle = { asset = 'core', name = 'ent_amb_foundry_dust', scale = 0.5 },                                          -- dust falling off the top edge as it shudders
    splash = {                                                                                                          -- a deck falling into water
        { asset = 'des_train_crash', name = 'ent_ray_train_debris_water_splash', scale = 1.0, life = 4000 },
        { asset = 'des_train_crash', name = 'ent_ray_train_water_plume', scale = 1.0, life = 4000 },
    },
    -- chunks thrown off the top edge (physical, removed after `life` s); models missing from the game are skipped
    debris = { count = 14, life = 20, models = { `ng_proc_brick_01a`, `ng_proc_brick_01b`, `prop_rock_5_smash1`, `prop_rock_5_smash2`,
        `prop_rock_5_smash3`, `prop_byard_sleeper01`, `prop_cons_plyboard_01`, `prop_scaffold_pole`, `prop_ld_rubble_03`, `prop_ld_rubble_04` } },
    dustPoints = 6, lingerTime = 45000,
    swapLods = true,   -- hide the far models (LOD) of a fallen structure by a model swap (false = they stay visible from ~100 m)
    swapNightSlods = false,   -- night-light models (lit windows, lit signs): tested 7 Dec, the game ignores swaps of them (no crash, no effect)
    rumbleType = 26, impactType = 16,  -- invisible, harmless GTA explosions (EXP_TAG_TRAIN, EXP_TAG_SHIP_DESTROY): their sound
    -- low rubble heaps left on the ground (v_ilev_fib_debris was dropped: in town it stood up like a dark door frame)
    rubble = { `prop_ld_rubble_01`, `prop_ld_rubble_02`, `prop_ld_rubble_03`, `prop_ld_rubble_04` },
    rubbleCount = 5,
}
