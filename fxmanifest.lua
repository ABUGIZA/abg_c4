fx_version 'cerulean'
game 'gta5'
this_is_a_map 'yes'
lua54 'yes'

name 'abg_c4'
author 'ABUGIZA'
description 'C4 device: two-hand carry, placement on any floor, wall or pole, timer set on the device, synced countdown, cable defusing, layered explosions, fire, smoke and collapsing map buildings and bridges.'
version '2.0.0'
repository 'https://github.com/ABUGIZA/abg_c4'

dependencies { 'ox_lib', 'ox_inventory', '/onesync' }

-- Files you edit: shared/config.lua (settings), shared/targets.lua (what can fall), shared/effects.lua (advanced).
-- Files marked "generated" are written by the tools in source/ - do not edit them by hand.
shared_scripts {
    '@ox_lib/init.lua',
    'shared/prop_layout.lua',   -- generated: offsets of the device parts (ABG_PROP)
    'shared/cable_paths.lua',   -- generated: points along each cable (ABG_CABLE_PATHS), for cutting them in 3D
    'shared/structures.lua',    -- generated: map buildings and bridges that can collapse (ABG_STRUCTURES)
    'shared/slods.lua',         -- generated: far block models without each structure (ABG_SLODS)
    'shared/frac/*.lua',        -- generated: pre-broken chunks of each structure and which chunks hold which (ABG_FRAC)
    'shared/config.lua',        -- settings
    'shared/effects.lua',       -- explosion, fire, smoke and collapse effects
    'shared/targets.lua',       -- the structures that can fall
}
client_scripts {
    'client/assembly.lua',      -- builds the device model from its parts
    'client/carry.lua',         -- using the item: carry, aim, place, set the timer
    'shared/joint_slods.lua',   -- combined distant geometry for adjacent collapsed sites
    'shared/rail.lua',
    'client/structures.lua',    -- buildings and bridges: collision while standing, collapse
    'client/world.lua',         -- devices in the world, wires, explosions, fire, smoke, falling props
}
server_scripts {
    'server/main.lua',          -- owns every device, timer, correct wire and target state; admin commands
}

ui_page 'html/index.html'
files {
    'client/motion/*.bin',        -- load a track file only while bringing a site into view
    'html/index.html',
    'html/sounds/*.ogg',
    'stream/abg_c4_props.ytyp',
    'stream/abg_c4_structs.ytyp',
    'stream/abg_c4_frac.ytyp',
    'stream/abg_c4_slods.ytyp',
    'stream/track/abg_c4_rail.ytyp',
    'stream/struct/abg_c4_contact.ytyp',
    'stream/struct/abg_c4_rest.ytyp',
    'stream/struct/abg_c4_floor.ytyp',
    'gtxd.meta',
}
data_file 'DLC_ITYP_REQUEST' 'stream/abg_c4_props.ytyp'     -- the device model
data_file 'DLC_ITYP_REQUEST' 'stream/abg_c4_structs.ytyp'   -- collision objects of the buildings and bridges (stream/struct)
data_file 'DLC_ITYP_REQUEST' 'stream/abg_c4_frac.ytyp'      -- chunks of the structures (stream/frac)
data_file 'DLC_ITYP_REQUEST' 'stream/abg_c4_slods.ytyp'     -- far block models without the fallen structure (stream/slod)
data_file 'GTXD_PARENTING_DATA' 'gtxd.meta'                 -- generated: each bridge's own texture set takes the rest from the map's road set
data_file 'DLC_ITYP_REQUEST' 'stream/track/abg_c4_rail.ytyp'
data_file 'DLC_ITYP_REQUEST' 'stream/struct/abg_c4_contact.ytyp'
data_file 'DLC_ITYP_REQUEST' 'stream/struct/abg_c4_rest.ytyp'      -- ground a fallen bridge leaves (source/tools/rest_ground.py)
data_file 'DLC_ITYP_REQUEST' 'stream/struct/abg_c4_floor.ytyp'     -- floor over the hole a fallen building leaves (source/tools/floor_patch.py)
