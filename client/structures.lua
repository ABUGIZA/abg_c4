-- Standing collision belongs to the local proxy. A collapse owns its map
-- replacements until restore, independently of the near chunk entities.
local stopping = false
local Live = {}           -- structure id -> collision object while standing (near this player)
local Down = {}           -- structure id -> { pieces, proxy, rubble, fx } while collapsed
local NEAR, FAR = 350.0, 420.0
local fracPlay, fracRestore   -- pre-broken structures (further down)

-- ---------------------------------------------------------------- quaternions { x, y, z, w }
local function qmul(a, b)
    return {
        a[4] * b[1] + a[1] * b[4] + a[2] * b[3] - a[3] * b[2],
        a[4] * b[2] - a[1] * b[3] + a[2] * b[4] + a[3] * b[1],
        a[4] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[4],
        a[4] * b[4] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3],
    }
end

local function qaxis(k, ang)
    local s = math.sin(ang / 2)
    return { k.x * s, k.y * s, k.z * s, math.cos(ang / 2) }
end

local function qrot(q, v)
    local x, y, z, w = q[1], q[2], q[3], q[4]
    local tx = 2 * (y * v.z - z * v.y)
    local ty = 2 * (z * v.x - x * v.z)
    local tz = 2 * (x * v.y - y * v.x)
    return vec3(v.x + w * tx + (y * tz - z * ty), v.y + w * ty + (z * tx - x * tz), v.z + w * tz + (x * ty - y * tx))
end

-- Air under an object: the distance from its lowest part down to what the game's collision finds (map, objects),
-- measured from a grid of points over the underside of its box. <= 0 when it rests on or is sunk into something,
-- math.huge when nothing is found within 40 m (then it is usually buried or under water).
-- Third result: it rests only off to one side of its middle, with more than 2 m of air under the middle - a piece
-- that would tip off (seen 13 Dec 2026: ls_bridge_steel piece 278 held 23 m up by one corner on the centre pier).
-- flags: what counts as under it (default 1 | 16: the map and objects; 1 = the map only).
function ABG_AirGap(e, flags)
    flags = flags or (1 | 16)
    local mn, mx = GetModelDimensions(GetEntityModel(e))
    local pts, low = {}, math.huge
    for ix = 0, 3 do for iy = 0, 3 do for iz = 0, 3 do
        local lx, ly = mn.x + (mx.x - mn.x) * ix / 3, mn.y + (mx.y - mn.y) * iy / 3
        local w = GetOffsetFromEntityInWorldCoords(e, lx, ly, mn.z + (mx.z - mn.z) * iz / 3)
        pts[#pts + 1] = { w = w, x = lx, y = ly }
        if w.z < low then low = w.z end
    end end end
    local gap, sx0, sx1, sy0, sy1 = math.huge, math.huge, -math.huge, math.huge, -math.huge
    for _, pt in ipairs(pts) do
        local w = pt.w
        if w.z < low + 0.6 then
            -- from just above the underside, so something already touching reads <= 0
            local h = StartExpensiveSynchronousShapeTestLosProbe(w.x, w.y, w.z + 0.5, w.x, w.y, w.z - 40.0, flags, e, 7)
            local _, hit, at = GetShapeTestResult(h)
            if hit == 1 or hit == true then
                local g = w.z - at.z
                gap = math.min(gap, g)
                if g <= 0.3 then
                    sx0, sx1, sy0, sy1 = math.min(sx0, pt.x), math.max(sx1, pt.x), math.min(sy0, pt.y), math.max(sy1, pt.y)
                end
            end
        end
    end
    local tips = false
    if sx0 <= sx1 and (sx0 > 0.3 or sx1 < -0.3 or sy0 > 0.3 or sy1 < -0.3) then
        -- the middle (the piece's own origin) is outside what holds it up: how much air is under the middle?
        local c = GetEntityCoords(e)      -- from its own height: ground rising under the middle (a slope) is found too
        local h = StartExpensiveSynchronousShapeTestLosProbe(c.x, c.y, math.max(c.z, low + 0.5), c.x, c.y, low - 40.0, flags, e, 7)
        local _, hit, at = GetShapeTestResult(h)
        tips = not (hit == 1 or hit == true) or low - at.z > 2.0
    end
    return gap, #(mx - mn), tips
end

local function setPose(e, pos, q)
    SetEntityCoordsNoOffset(e, pos.x, pos.y, pos.z, false, false, false)
    SetEntityQuaternion(e, q[1], q[2], q[3], q[4])
end

local function spawnLocal(model, pos, q)
    if not LoadModel(model) then return nil end
    local e = CreateObjectNoOffset(model, pos.x, pos.y, pos.z, false, false, false)
    if e == 0 then
        SetModelAsNoLongerNeeded(model)
        return nil
    end
    SetEntityQuaternion(e, q[1], q[2], q[3], q[4])
    FreezeEntityPosition(e, true)
    SetModelAsNoLongerNeeded(model)
    return e
end

-- a moving copy of a map model only shows: no collision of its own (the collision object carries that) and no
-- breaking, or its breakable parts snap off when it sinks into the ground and stay standing there
local function visualOnly(e)
    SetEntityCollision(e, false, false)
    SetDisableBreaking(e, true)
    SetDisableFragDamage(e, true)
    SetEntityInvincible(e, true)
end

local function structOf(t) return t and t.structure and ABG_STRUCTURES and ABG_STRUCTURES[t.structure] end
local SID_OF = {}
for sid, st in pairs(ABG_STRUCTURES or {}) do SID_OF[st] = sid end

-- ---------------------------------------------------------------- collision objects while standing

local function spawnProxy(sid, s)
    local e = spawnLocal(s.proxy, s.origin, s.q)
    if e then SetEntityLodDist(e, 500) end
    return e
end

local function dropProxy(sid)
    local e = Live[sid]
    if e and DoesEntityExist(e) then DeleteEntity(e) end
    Live[sid] = nil
end

-- A map prop can carry collision in a separate static sector. Keep
-- exactly one local contact object at the current visible pose.
local proxySites = {}
for sid,s in pairs(ABG_STRUCTURES) do proxySites[sid] = s end
function SetPropContact(t, state, entity)
    if not t.proxy then return end
    dropProxy(t.id)
    if state == 'moving' then
        proxySites[t.id] = nil
    elseif state == 'landed' then
        proxySites[t.id] = {proxy=t.proxy,origin=GetEntityCoords(entity),q={GetEntityQuaternion(entity)}}
    else
        proxySites[t.id] = {proxy=t.proxy,origin=t.coords,q=qaxis(vec3(0,0,1),math.rad(t.heading))}
    end
end
for _,t in ipairs(Config.Targets) do SetPropContact(t,'standing') end

CreateThread(function()
    while true do
        local pc = GetEntityCoords(PlayerPedId())
        for sid, s in pairs(proxySites) do
            local d = #(pc - s.origin)
            if not Down[sid] then
                if d < NEAR and not (Live[sid] and DoesEntityExist(Live[sid])) then
                    local e = spawnProxy(sid, s)
                    if stopping or proxySites[sid] ~= s or Down[sid] or Live[sid] then
                        if e then DeleteEntity(e) end
                    else
                        Live[sid] = e
                    end
                elseif d > FAR and Live[sid] then
                    dropProxy(sid)
                end
            end
        end
        Wait(400)
    end
end)
-- ---------------------------------------------------------------- effects

local function loadAsset(asset)
    if HasNamedPtfxAssetLoaded(asset) then return true end
    RequestNamedPtfxAsset(asset)
    local t = GetGameTimer() + 3000
    while not HasNamedPtfxAssetLoaded(asset) and GetGameTimer() < t do Wait(0) end
    return HasNamedPtfxAssetLoaded(asset)
end

-- GTA's dust and smoke particles are looped effects (a one-shot call of them shows nothing - checked in game), so a
-- puff is a looped effect that is stopped after `life` ms and then fades out. fx = { asset, name, scale, life,
-- colour = { r, g, b }, alpha }. rec (optional) keeps the handle, so a restore can remove it at once.
function AbgFxPuff(fx, p, scale, life, rec)
    if not fx or not loadAsset(fx.asset) or (rec and rec.alive == false) then return end
    UseParticleFxAssetNextCall(fx.asset)
    if fx.once then                -- the few real one-shot effects (a quick burst)
        StartParticleFxNonLoopedAtCoord(fx.name, p.x, p.y, p.z, 0.0, 0.0, math.random() * 360.0, (fx.scale or 1.0) * (scale or 1.0), false, false, false)
        return
    end
    local h = StartParticleFxLoopedAtCoord(fx.name, p.x, p.y, p.z, 0.0, 0.0, math.random() * 360.0,
        (fx.scale or 1.0) * (scale or 1.0), false, false, false, false)
    if not h or h == 0 then return end
    SetParticleFxLoopedFarClipDist(h, fx.far or 1500.0)
    if fx.colour then SetParticleFxLoopedColour(h, fx.colour[1], fx.colour[2], fx.colour[3], false) end
    if fx.alpha then SetParticleFxLoopedAlpha(h, fx.alpha) end
    if rec then rec.fx = rec.fx or {} rec.fx[h] = h end
    SetTimeout(life or fx.life or 6000, function()
        if rec and (not rec.alive or not rec.fx[h]) then return end
        if rec then rec.fx[h] = nil end
        StopParticleFxLooped(h, false)
    end)
    return h
end
local burst = AbgFxPuff

-- ground below a point: the first surface under `from` (default: 4 m above the point)
local function groundAt(p, from)
    local ok, z = GetGroundZFor_3dCoord(p.x, p.y, from or (p.z + 4.0), false)
    -- started under the ground (a river bank higher than the bed a bridge stands in): look again from higher up
    if not ok and from then ok, z = GetGroundZFor_3dCoord(p.x, p.y, from + 30.0, false) end
    return ok and z or p.z
end

local function inWater(p)
    local ok, wz = GetWaterHeightNoWaves(p.x, p.y, p.z + 8.0)
    if ok and wz > groundAt(p, p.z + 12.0) then return wz end
end

-- points around the footprint of a structure (world), at ground level (probed from just above the base, so a roof
-- or deck is not taken for the ground)
local function ringPoints(s, n, out)
    local lo, hi = s.box[1], s.box[2]
    local pts = {}
    for i = 1, n do
        local a = (i - 1) / n * math.pi * 2
        local l = vec3(((lo.x + hi.x) / 2) + math.cos(a) * (hi.x - lo.x) * 0.5 * (out or 1.0),
            ((lo.y + hi.y) / 2) + math.sin(a) * (hi.y - lo.y) * 0.5 * (out or 1.0), 0.0)
        local w = s.origin + qrot(s.q, l)
        pts[#pts + 1] = vec3(w.x, w.y, groundAt(w, s.base + 1.5))
    end
    return pts
end

-- points along a line a..b at ground level (where a tower or a deck lands)
local function linePoints(a, b, n)
    local pts = {}
    for i = 1, n do
        local p = a + (b - a) * ((i - 0.5) / n)
        pts[#pts + 1] = vec3(p.x, p.y, groundAt(p, math.max(a.z, b.z) + 3.0))
    end
    return pts
end

-- does a loose prop really stand on the structure or hang off its wall? Its box alone also catches props on the
-- ground around a bridge or a slanted building, so a ray goes down from the prop and one towards the structure:
-- either has to meet the structure's collision object first (the map's own collision of it was cut out).
local function onStructure(o, pos, proxy, s)
    local function ray(x2, y2, z2)
        local h = StartExpensiveSynchronousShapeTestLosProbe(pos.x, pos.y, pos.z + 0.5, x2, y2, z2, 17, o, 7)
        local _, hit, at, _, ent = GetShapeTestResult(h)
        return (hit == true or hit == 1), at, ent
    end
    local hit, at, ent = ray(pos.x, pos.y, pos.z - 3.0)
    if hit and ent == proxy then return true end                -- stands on it (roof, deck)
    if hit and pos.z + 0.5 - at.z < 1.3 then return false end    -- stands on the ground or something else
    local d = vec3(s.origin.x - pos.x, s.origin.y - pos.y, 0.0)  -- hangs in the air: off a wall of it?
    if #d < 0.1 then return true end
    d = d / #d * 2.5
    hit, at, ent = ray(pos.x + d.x, pos.y + d.y, pos.z + 0.5)
    return hit and ent == proxy
end

-- loose map props standing on the structure (dishes, vents, air conditioners, lamps): GTA's own objects, not part
-- of the structure's models. They are hidden and local copies of them move with the structure. proxy = the standing
-- collision object when it has been there a while (its collision is loaded); without it the box alone decides.
local function takeLoose(s, rec, proxy)
    rec.hidden = rec.hidden or {}
    local lo, hi = s.box[1], s.box[2]
    local inv = { -s.q[1], -s.q[2], -s.q[3], s.q[4] }
    for _, o in ipairs(GetGamePool('CObject')) do
        if DoesEntityExist(o) and not IsEntityAMissionEntity(o) and not IsEntityAttached(o) then
            local pos = GetEntityCoords(o)
            local l = qrot(inv, pos - s.origin)
            local function inside(m) return l.x > lo.x - m and l.x < hi.x + m and l.y > lo.y - m and l.y < hi.y + m and l.z < hi.z + 1.0 end
            -- on the structure, or hanging off its walls (awnings, signs, lamps) higher up
            if ((inside(0.5) and pos.z > s.base + 0.6) or (inside(2.5) and pos.z > s.base + 1.8))
                and (not proxy or onStructure(o, pos, proxy, s)) then
                local model = GetEntityModel(o)
                local qx, qy, qz, qw = GetEntityQuaternion(o)
                CreateModelHide(pos.x, pos.y, pos.z, 0.3, model, true)
                rec.hidden[#rec.hidden + 1] = { pos = pos, model = model }
                local e = spawnLocal(model, pos, { qx, qy, qz, qw })
                if e then
                    visualOnly(e)
                    rec.pieces[#rec.pieces + 1] = { e = e, pos = pos, q = { qx, qy, qz, qw } }
                end
            end
        end
    end
end

local function rumble(p, isHost, strength)
    local dist = #(GetEntityCoords(PlayerPedId()) - p)
    if isHost then AddExplosion(p.x, p.y, p.z, Config.Collapse.rumbleType, 0.0, true, true, 0.0) end
    if dist < 260.0 then ShakeGameplayCam('LARGE_EXPLOSION_SHAKE', (strength or 0.5) * (1.0 - dist / 260.0)) end
end

-- pts (optional): where to put it (a deck's landing line); otherwise around and over a building's footprint
local function rubbleAround(s, rec, count, pts)
    local C = Config.Collapse
    if not pts then
        local lo, hi = s.box[1], s.box[2]
        local area = (hi.x - lo.x) * (hi.y - lo.y)
        local n = math.min(16, math.floor(count * math.max(1.0, math.sqrt(area / 150.0))))
        pts = ringPoints(s, math.ceil(n / 2), 0.8)
        for _ = 1, math.floor(n / 2) do            -- the rest scattered over the footprint
            local l = vec3(lo.x + (0.2 + math.random() * 0.6) * (hi.x - lo.x), lo.y + (0.2 + math.random() * 0.6) * (hi.y - lo.y), 0.0)
            local w = s.origin + qrot(s.q, l)
            pts[#pts + 1] = vec3(w.x, w.y, groundAt(w, s.base + 1.5))
        end
    end
    for i, p in ipairs(pts) do
        local m = C.rubble[(i - 1) % #C.rubble + 1]
        if IsModelInCdimage(m) and LoadModel(m) then
            local o = CreateObjectNoOffset(m, p.x, p.y, p.z - 0.15, false, false, false)
            SetEntityHeading(o, math.random() * 360.0)
            SetEntityLodDist(o, 400)               -- some of these are interior models that fade out after 30 m
            FreezeEntityPosition(o, true)
            rec.rubble[#rec.rubble + 1] = o
            SetModelAsNoLongerNeeded(m)
        end
    end
end

-- chunks of the structure breaking off its top edge and tumbling down (physical, local, removed after a while)
local function throwDebris(s, rec, n, p)
    local D = Config.Collapse.debris
    local lo, hi = s.box[1], s.box[2]
    for _ = 1, n do
        local m = D.models[math.random(#D.models)]
        if IsModelInCdimage(m) and LoadModel(m) then
            local l = vec3(lo.x + math.random() * (hi.x - lo.x), lo.y + math.random() * (hi.y - lo.y), hi.z * (1.0 - (p or 0.0)) + 0.5)
            local w = s.origin + qrot(s.q, l)
            local o = CreateObjectNoOffset(m, w.x, w.y, w.z, false, false, false)
            SetEntityDynamic(o, true)
            ActivatePhysics(o)
            local out = vec3(w.x - s.origin.x, w.y - s.origin.y, 0.0)
            out = #out > 0.1 and (out / #out) or vec3(1.0, 0.0, 0.0)
            SetEntityVelocity(o, out.x * (2.0 + math.random() * 4.0), out.y * (2.0 + math.random() * 4.0), 1.0 + math.random() * 3.0)
            SetModelAsNoLongerNeeded(m)
            rec.debris = rec.debris or {}
            rec.debris[#rec.debris + 1] = o
            SetTimeout(D.life * 1000, function() if DoesEntityExist(o) then DeleteEntity(o) end end)
        end
    end
end

-- ---------------------------------------------------------------- collapse

-- far models (LOD, drawn from roughly 100 m on): CreateModelHide does not reach them (checked in game), a model swap
-- does - so while a structure is down they are swapped for an empty building model of this resource (abg_empty:
-- draws nothing, no collision; a prop as stand-in crashed the game).
-- The swaps are made to survive a map reload (CreateModelSwap's last argument, bSurviveMapReload): made without it,
-- a swap is lost when its far model streams out and back in, and the standing structure is drawn again from ~100 m
-- (seen 13 Dec 2026: ls_bridge_rail whole from 110-300 m over its own rubble, bridge_river's rails across its spans).
local LOD_STANDIN = `abg_empty`
local NIGHT_STANDIN = `abg_empty_t`

-- One owner per map swap, including SLODs shared by several sites. Never
-- expose the original between two variants while the second is streaming.
local masks, active, revision = {}, {}, 0
local refreshing = false
local function wantedSwaps()
    local out = {}
    for sid, mask in pairs(masks) do
        for _, l in ipairs(ABG_SLODS[sid] or {}) do
            if (not l.time or Config.Collapse.swapNightSlods) and (not l.zones or l.zones == mask) then
                local joint = ABG_SHARED_BLOCKS[l.model]
                local model = l.swap
                if joint then
                    local key = {}
                    for i,id in ipairs(joint.ids) do key[i] = masks[id] or 0 end
                    model = joint.variants[table.concat(key, '_')] or model
                end
                local k = tostring(l.model)..':'..tostring(l.pos)
                out[k] = { pos = l.pos, model = l.model, swap = model }
            end
        end
    end
    return out
end

local function clearSwap(k,l)
    local p = l.pos
    RemoveModelSwap(p.x,p.y,p.z,3.0,l.model,l.swap,false)
    active[k] = nil
end

local function updateBlocks(sid, mask)
    if not Config.Collapse.swapLods or masks[sid] == mask then return end
    masks[sid] = mask
    revision = revision + 1
    local desired = wantedSwaps()
    for k,l in pairs(active) do if not desired[k] then clearSwap(k,l) end end
    if stopping or refreshing or not next(desired) then return end
    refreshing = true
    CreateThread(function()
        while true do
            local current, missing = revision, false
            desired = wantedSwaps()
            local requests = {}
            for k,l in pairs(desired) do
                if not active[k] or active[k].swap ~= l.swap then
                    requests[l.swap] = true
                    RequestModel(l.swap)
                end
            end
            for k,l in pairs(desired) do
                if current ~= revision then break end
                if not active[k] or active[k].swap ~= l.swap then
                    if LoadModel(l.swap) then
                        if current ~= revision then break end
                        if active[k] then clearSwap(k,active[k]) end
                        local p = l.pos
                        CreateModelSwap(p.x,p.y,p.z,3.0,l.model,l.swap,true)
                        active[k] = l

                    else
                        missing = true
                    end
                end
            end
            for model in pairs(requests) do SetModelAsNoLongerNeeded(model) end
            if revision == current and not missing then break end
            Wait(missing and 3000 or 0)
        end
        refreshing = false
    end)
end

-- ---------------------------------------------------------------- map files built anew
-- A live CreateModelHide/Swap does not reach some map entities that are already drawn: the FIB tower's animated
-- window-cleaning rail (dt1_05_lad_mc02) and its red roof lamps (prop_wall_light_10a, drawn without becoming live
-- objects) stayed in the air when it fell with a camera near (14 Dec 2026), while a hide made before they load works.
-- So the map files a target names (t.reloadMaps) are unloaded and loaded again once its hides and swaps are in place
-- (the block swaps load first): their entities are built anew under them. The same after a restore (built visible
-- again) and once when this resource starts (one a previous run left hidden). Their other entities are gone for a
-- moment. (Moving the entities away with FiveM's UpdateMapdataEntity hid them too, but the game crashed later: it
-- adds to the map file's own data on every call.)
local mapUnloaded, reloadSeq = {}, {}
AddEventHandler('mapDataUnloaded', function(h) mapUnloaded[h] = GetGameTimer() end)

local function reloadMaps(t)
    if not t.reloadMaps then return end
    local seq = (reloadSeq[t.id] or 0) + 1
    reloadSeq[t.id] = seq
    CreateThread(function()
        local limit = GetGameTimer() + 8000
        while refreshing and GetGameTimer() < limit do Wait(100) end
        Wait(0)
        if reloadSeq[t.id] ~= seq or stopping then return end
        local start = GetGameTimer()
        for _, name in ipairs(t.reloadMaps) do RemoveIpl(name) end
        -- wait for the unload (a map file not loaded now sends none: then 1.5 s)
        local pending = #t.reloadMaps
        while pending > 0 and GetGameTimer() < start + 1500 do
            Wait(0)
            pending = 0
            for _, name in ipairs(t.reloadMaps) do
                if (mapUnloaded[GetHashKey(name)] or 0) < start then pending = pending + 1 end
            end
        end
        for _, name in ipairs(t.reloadMaps) do RequestIpl(name) end
        if Config.Debug then print(('[abg_c4] %s: map files built anew (%d not unloaded)'):format(t.id, pending)) end
    end)
end

local function hideMap(s, on)
    for _, p in ipairs(s.parts) do
        -- p.alt: the base model of a part an online map pack renamed (hei_id2_14_brga): hidden too, in case both stand
        if on then
            CreateModelHide(p.pos.x, p.pos.y, p.pos.z, 1.0, p.model, true)
            if p.alt then CreateModelHide(p.pos.x, p.pos.y, p.pos.z, 1.0, p.alt, true) end
        else
            RemoveModelHide(p.pos.x, p.pos.y, p.pos.z, 1.0, p.model, false)
            if p.alt then RemoveModelHide(p.pos.x, p.pos.y, p.pos.z, 1.0, p.alt, false) end
        end
    end
    if not on then updateBlocks(SID_OF[s],nil) end
    if not Config.Collapse.swapLods then return end
    for _,l in ipairs(s.lods) do
        if not l.emissive or Config.Collapse.swapNightSlods then
            local fn = on and CreateModelSwap or RemoveModelSwap
            -- last argument: CreateModelSwap's bSurviveMapReload (see LOD_STANDIN), RemoveModelSwap's bLazy
            fn(l.pos.x,l.pos.y,l.pos.z,3.0,l.model,l.emissive and NIGHT_STANDIN or LOD_STANDIN,on)
        end
    end
    if on and not (ABG_FRAC[SID_OF[s]] and ABG_FRAC[SID_OF[s]].zones) then updateBlocks(SID_OF[s],1) end
end

-- no more AI traffic over a fallen bridge (t.roads = { { a, b, width }, ... } in world coordinates)
local function roads(t, off)
    for _, r in ipairs(t.roads or {}) do
        local a, b = r[1], r[2]
        if off then
            SetRoadsInAngledArea(a.x, a.y, a.z, b.x, b.y, b.z, r[3], false, false, false)
            SetPedPathsInArea(math.min(a.x, b.x) - r[3], math.min(a.y, b.y) - r[3], math.min(a.z, b.z) - 2.0,
                math.max(a.x, b.x) + r[3], math.max(a.y, b.y) + r[3], math.max(a.z, b.z) + 2.0, false, false)
        else
            SetRoadsBackToOriginalInAngledArea(a.x, a.y, a.z, b.x, b.y, b.z, r[3], false)
            SetPedPathsBackToOriginal(math.min(a.x, b.x) - r[3], math.min(a.y, b.y) - r[3], math.min(a.z, b.z) - 2.0,
                math.max(a.x, b.x) + r[3], math.max(a.y, b.y) + r[3], math.max(a.z, b.z) + 2.0, false)
        end
    end
end

-- f = { mode, pivot, dir, angle, drop, duration, elapsed, landing } (from the server)
function StructCollapse(t, f, isHost)
    local s = structOf(t)
    if s and f.frac then return fracPlay(t, f, isHost) end
    if not s or Down[t.structure] then return end
    local C = Config.Collapse
    local ds = t.dust or 1.0                        -- size of the dust clouds for this structure
    local rec = { pieces = {}, rubble = {}, alive = true }
    Down[t.structure] = rec
    hideMap(s, true)
    roads(t, true)
    for _, p in ipairs(s.parts) do
        local e = not p.hide and spawnLocal(p.model, p.pos, p.q)   -- hide = only hidden (mixed with ground details)
        if e then
            SetEntityLodDist(e, 1500)
            visualOnly(e)
            rec.pieces[#rec.pieces + 1] = { e = e, pos = p.pos, q = p.q }
        end
    end
    local proxy = Live[t.structure]
    Live[t.structure] = nil
    if proxy and DoesEntityExist(proxy) then
        takeLoose(s, rec, proxy)
    else
        takeLoose(s, rec)
        proxy = spawnProxy(t.structure, s)
    end
    if proxy then rec.pieces[#rec.pieces + 1] = { e = proxy, pos = s.origin, q = s.q } end

    local axis = vec3(-f.dir.y, f.dir.x, 0.0)
    local pivot = f.pivot
    local sink = f.mode == 'sink'
    local function pose(p)
        -- a short hesitation (the structure shudders), then it gives way faster and faster
        local hold = sink and 0.3 or 0.08
        local k = math.max(0.0, (p - hold) / (1.0 - hold))
        local e = k * k
        local R = qaxis(axis, math.rad(f.angle) * (sink and math.min(1.0, e * 1.4) or e))
        local down = vec3(0.0, 0.0, -(f.drop or 0.0) * e)
        local j = vec3(0.0, 0.0, 0.0)
        if p < 1.0 and (sink or p < hold) then
            local a = (sink and 0.06 or 0.03) * (1.0 - k * 0.5)
            j = vec3((math.random() - 0.5) * a, (math.random() - 0.5) * a, (math.random() - 0.5) * a * 0.5)
        end
        for _, pc in ipairs(rec.pieces) do
            if DoesEntityExist(pc.e) then
                local pos = pivot + qrot(R, pc.pos - pivot) + down + j
                setPose(pc.e, pos, qmul(R, pc.q))
            end
        end
    end

    local elapsed = f.elapsed or 0
    if elapsed >= f.duration then
        pose(1.0)
        rubbleAround(s, rec, C.rubbleCount)
        return
    end
    local start = GetGameTimer() - elapsed
    CreateThread(function()
        for _, k in ipairs({ 'burst', 'dust', 'cloud', 'linger', 'trickle' }) do if C[k] then loadAsset(C[k].asset) end end
        local hold = sink and 0.3 or 0.08
        local nextRumble, nextDebris, gave = 0, 0, false
        local L = f.landing or pivot
        local water = f.landing and inWater(f.landing)
        -- where the dust comes from: around the footprint of a building, at the break and along the landing of a
        -- tower or a deck
        local base, land
        if sink then
            base = ringPoints(s, math.floor(C.dustPoints * math.max(1.0, ds)), 1.1)
            land = ringPoints(s, C.dustPoints + 2, 1.3)
        else
            local pg = vec3(pivot.x, pivot.y, groundAt(pivot, pivot.z + 2.0))
            base = { pg, pg + vec3(f.dir.y * 3.0, -f.dir.x * 3.0, 0.0), pg - vec3(f.dir.y * 3.0, -f.dir.x * 3.0, 0.0) }
            land = linePoints(pivot, L, math.max(3, math.floor(#(L - pivot) / 12.0)))
        end
        -- the particles take a second or two to build up, so they start with the first crack: dust trickles off the
        -- top edge, dark dust bursts out at the base and a lighter cloud starts to build
        local left = math.floor(f.duration * (1.0 - math.min(1.0, elapsed / f.duration)))
        if C.trickle then
            for _, tp in ipairs(ringPoints(s, 4, 0.9)) do
                burst(C.trickle, vec3(tp.x, tp.y, s.base + (s.box[2].z - s.box[1].z) * 0.9), ds, math.floor(f.duration * hold) + 600, rec)
            end
        end
        -- the quick dark puff is a solid dome: on a big structure, many big ones blanket the whole block in flat grey
        -- (seen at the Davis church), so it stays house-sized and only every other point gets one
        local bs = math.min(ds, 1.2)
        for i, bp in ipairs(base) do
            if i % 2 == 1 or ds <= 1.2 then burst(C.burst, bp, bs) end
            burst(C.dust, bp, ds, left + 2500, rec)
        end
        for i, bp in ipairs(base) do if i % 2 == 0 then burst(C.cloud, bp, ds * 0.7, left + 6000, rec) end end
        while Down[t.structure] == rec do
            local now = GetGameTimer()
            local p = math.min(1.0, (now - start) / f.duration)
            pose(p)
            if now >= nextRumble then
                nextRumble = now + math.random(500, 900)
                rumble(L, isHost, sink and 0.35 or 0.25)
            end
            if not gave and p >= 0.6 then
                -- the main mass comes down: a second burst of dust at the base
                gave = true
                for i, bp in ipairs(base) do if i % 2 == 1 then burst(C.dust, bp, ds * 1.2, math.floor(f.duration * 0.4) + 3000, rec) end end
            end
            if sink and p > 0.15 and p < 0.9 and now >= nextDebris then
                nextDebris = now + 700
                throwDebris(s, rec, 2, p)
            end
            if p >= 1.0 then break end
            Wait(0)
        end
        if Down[t.structure] ~= rec then return end
        -- impact: a big cloud rolls out (or the water bursts up), the ground shakes, rubble stays
        rumble(L, isHost, 0.9)
        if isHost then AddExplosion(L.x, L.y, L.z, C.impactType, 0.0, true, true, 0.0) end
        if water then
            for _, w in ipairs(C.splash) do burst(w, vec3(L.x, L.y, water), ds, nil, rec) end
        end
        for i, lp in ipairs(land) do
            if i % 2 == 0 or ds <= 1.2 then burst(C.burst, lp, bs * 1.2) end
            burst(C.cloud, lp, ds, nil, rec)
        end
        local centre = sink and s.origin or L
        local cg = vec3(centre.x, centre.y, groundAt(centre, (sink and s.base or centre.z) + 3.0))
        if not water then
            burst(C.dust, cg, ds * 1.4, 3500, rec)
            burst(C.cloud, cg, ds * 1.3, nil, rec)
        end
        throwDebris(s, rec, sink and 6 or 4, 0.85)
        if sink then
            rubbleAround(s, rec, C.rubbleCount)
        else                                       -- a tower or a deck: where it came down and at the break
            local pts = {}
            for _, p in ipairs(land) do if not water or groundAt(p, p.z + 3.0) > water then pts[#pts + 1] = p end end
            for _, p in ipairs(base) do pts[#pts + 1] = p end
            rubbleAround(s, rec, C.rubbleCount, pts)
        end
        -- dust keeps drifting off the ruin for a while
        for i, lp in ipairs(land) do if i % 2 == 1 then burst(C.linger, lp, ds, C.lingerTime, rec) end end
    end)
end

-- ---------------------------------------------------------------- pre-broken structures (shared/frac, client/frac)
-- The structure is cut into chunks that fit together exactly (source/tools/fracbuild.py); its falls were simulated
-- with real rigid body physics (source/tools/fracbake.py: gravity, chunk against chunk and against the ground around
-- it). The map swaps remain in place even when near geometry is unloaded.
-- A streamed scene is disposable. The current session owns all its delayed
-- operations (docs/tlaplus/Collapse.tla, Publish).
local Frac = {}
-- Little-endian ABG2 (source/tools/pack_motion.py). Read a single
-- scenario, keeping frame data packed until sampled by the renderer.
local function readMotion(sid, name)
    local key = name:gsub('%+', 'pos'):gsub('%-', 'neg')
    local file = 'client/motion/'..sid..'_'..key..'.bin'
    local data = LoadResourceFile(GetCurrentResourceName(), file)
    assert(data, 'missing '..file)
    local magic,dur,hits,count,pos = string.unpack('<c4fI2I2',data)
    assert(magic=='ABG2' and dur>0 and count>0, file)
    local sc = {dur=dur, impacts={}}
    for i=1,hits do
        local t,x,y,z
        t,x,y,z,pos = string.unpack('<ffff',data,pos)
        sc.impacts[i] = {t,x,y,z}
    end
    for _=1,count do
        local ci,n
        ci,n,pos = string.unpack('<I2I2',data,pos)
        assert(n>0 and ABG_FRAC[sid].chunks[ci] and not sc[ci], file)
        sc[ci] = data:sub(pos,pos+32*n-1)
        pos = pos+32*n
    end
    assert(pos==#data+1, file)
    return sc
end

-- every model of a chunk: its own, then its other texture sets (c[7], drawn by extra models without collision that
-- move with it; one archetype has only one texture set)
local function chunkModels(c)
    local out = { c[1] }
    for _, m in ipairs(c[7] or {}) do out[#out + 1] = m end
    return out
end

local function slerp(a, b, u)
    local d = a[1] * b[1] + a[2] * b[2] + a[3] * b[3] + a[4] * b[4]
    local bb = b
    if d < 0.0 then d = -d; bb = { -b[1], -b[2], -b[3], -b[4] } end
    local k0, k1
    if d > 0.9995 then
        k0, k1 = 1.0 - u, u
    else
        local th = math.acos(d)
        local s = math.sin(th)
        k0, k1 = math.sin((1.0 - u) * th) / s, math.sin(u * th) / s
    end
    local q = { a[1] * k0 + bb[1] * k1, a[2] * k0 + bb[2] * k1, a[3] * k0 + bb[3] * k1, a[4] * k0 + bb[4] * k1 }
    local l = math.sqrt(q[1] * q[1] + q[2] * q[2] + q[3] * q[3] + q[4] * q[4])
    return { q[1] / l, q[2] / l, q[3] / l, q[4] / l }
end

local function trackPose(tr, t, cur)
    local n = #tr // 32
    local i = t >= 1e8 and n or cur
    while i < n and string.unpack('<f',tr,i*32+1) <= t do i = i+1 end
    local time,x,y,z,a,b,c,d,pos = string.unpack('<ffffffff',tr,(i-1)*32+1)
    local q = {a,b,c,d}
    if i == n or t <= time then return vec3(x,y,z),q,i end
    local nextT,nx,ny,nz,na,nb,nc,nd = string.unpack('<ffffffff',tr,pos)
    local u = (t-time)/math.max(1e-5,nextT-time)
    return vec3(x+(nx-x)*u,y+(ny-y)*u,z+(nz-z)*u),slerp(q,{na,nb,nc,nd},u),i
end

local function fracPose(s, e, p, q)
    local w = s.origin + qrot(s.q, p)
    setPose(e, w, qmul(s.q, q))
end

-- is world point p over a fallen zone, from `below` m under its deck to `above` m over it?
local function qinv(q) return { -q[1], -q[2], -q[3], q[4] } end
local function overZone(s, fr, zones, p, below, above)
    local Z = fr.zones
    local l = qrot(qinv(s.q), p - s.origin)
    if l.z < Z.deck - below or l.z > Z.deck + above then return false end
    if math.abs(-l.x * Z.axis.y + l.y * Z.axis.x) > Z.width / 2 + 1.0 then return false end
    local sv = l.x * Z.axis.x + l.y * Z.axis.y
    for k in pairs(zones) do
        local r = Z.list[k]
        if r and sv >= r[1] and sv <= r[2] then return true end
    end
    return false
end

-- Start the ground probe underneath the missing deck, including rails.
function CollapseSurfaceCeiling(point)
    for _,st in pairs(Frac) do
        if st.fr.zones and overZone(st.s,st.fr,st.zones,point,1.5,4.0) then
            return st.s.origin.z + st.fr.zones.deck - 1.6
        end
    end
end

-- Occlusion volumes supplied by other map packs can still mask the
-- skyline through the FIB void. Only bypass them when looking at it.
CreateThread(function()
    while true do
        local st = Frac.ls_fib_tower
        if st and st.hidden then
            local p = st.s.origin
            local d = #(GetFinalRenderedCamCoord()-p)
            if d < 1500 and (d < 135 or IsSphereVisible(p.x,p.y,p.z,126.0)) then
                DisableOcclusionThisFrame()
            end
            Wait(d < 1500 and 0 or 250)
        else
            Wait(250)
        end
    end
end)

-- points along zone k at deck height (world), every `step` m
local function zonePoints(s, fr, k, step)
    local Z = fr.zones
    local r = Z.list[k]
    local n = math.max(1, math.ceil((r[2] - r[1]) / step))
    local pts = {}
    for i = 0, n do
        local sv = r[1] + (r[2] - r[1]) * i / n
        pts[#pts + 1] = s.origin + qrot(s.q, vec3(Z.axis.x * sv, Z.axis.y * sv, Z.deck))
    end
    return pts
end

-- no cars and no walkers over a fallen zone: road nodes off, walking paths off, navmesh blocked (people kept walking
-- in the air over the gap, cars without physics far from a player drove across it - seen 11 Dec)
local function zoneTraffic(st, s, fr, k, off)
    local Z = fr.zones
    st.blocks = st.blocks or {}
    if off then
        if st.trafficOff and st.trafficOff[k] then return end
        st.trafficOff = st.trafficOff or {}
        st.trafficOff[k] = true
        local p = zonePoints(s, fr, k, 1e9)
        local a, b = p[1], p[#p]
        SetRoadsInAngledArea(a.x, a.y, a.z - 4.0, b.x, b.y, b.z + 6.0, Z.width + 4.0, false, false, false)
        local lo = vec3(math.min(a.x, b.x) - Z.width / 2, math.min(a.y, b.y) - Z.width / 2, math.min(a.z, b.z) - 3.0)
        local hi = vec3(math.max(a.x, b.x) + Z.width / 2, math.max(a.y, b.y) + Z.width / 2, math.max(a.z, b.z) + 4.0)
        SetPedPathsInArea(lo.x, lo.y, lo.z, hi.x, hi.y, hi.z, false, 0)
        local dir = qrot(s.q, Z.axis)
        local heading = math.deg(math.atan(-dir.x, dir.y))
        local pts = zonePoints(s, fr, k, 16.0)
        for i = 1, #pts - 1 do
            local c = (pts[i] + pts[i + 1]) / 2
            local h = AddNavmeshBlockingObject(c.x, c.y, c.z, Z.width + 2.0, #(pts[i + 1] - pts[i]) + 1.0, 8.0, heading, false, 7)
            if h and h ~= 0 then st.blocks[#st.blocks + 1] = h end
        end
    else
        for kk in pairs(st.trafficOff or {}) do
            local p = zonePoints(s, fr, kk, 1e9)
            local a, b = p[1], p[#p]
            SetRoadsBackToOriginalInAngledArea(a.x, a.y, a.z - 4.0, b.x, b.y, b.z + 6.0, Z.width + 4.0, false)
            local lo = vec3(math.min(a.x, b.x) - Z.width / 2, math.min(a.y, b.y) - Z.width / 2, math.min(a.z, b.z) - 3.0)
            local hi = vec3(math.max(a.x, b.x) + Z.width / 2, math.max(a.y, b.y) + Z.width / 2, math.max(a.z, b.z) + 4.0)
            SetPedPathsBackToOriginal(lo.x, lo.y, lo.z, hi.x, hi.y, hi.z, false)
        end
        for _, h in ipairs(st.blocks) do if DoesNavmeshBlockingObjectExist(h) then RemoveNavmeshBlockingObject(h) end end
        st.blocks, st.trafficOff = {}, nil
    end
end

-- cars and people left in the air over a fallen zone fall: a car far from the players runs without physics on its
-- road ("superdummy") and a walker far away on the navmesh, both carry on over the gap without it
local SET_DISABLE_SUPERDUMMY_MODE = 0xB088E9A47AE6EDD5
local function dropFromZone(s, fr, zones)
    for _, v in ipairs(GetGamePool('CVehicle')) do
        local m = GetEntityModel(v)
        local driver = GetPedInVehicleSeat(v,-1)
        if driver ~= 0 and not IsPedAPlayer(driver) and not IsThisModelAHeli(m) and not IsThisModelAPlane(m) and NetworkHasControlOfEntity(v)
            and overZone(s, fr, zones, GetEntityCoords(v), 2.5, 5.0) then
            Citizen.InvokeNative(SET_DISABLE_SUPERDUMMY_MODE, v, true)
            SetEntityDynamic(v, true)
            ActivatePhysics(v)
        end
    end
    for _, p in ipairs(GetGamePool('CPed')) do
        if not IsPedAPlayer(p) and not IsPedInAnyVehicle(p, false) and not IsPedRagdoll(p) and NetworkHasControlOfEntity(p)
            and overZone(s, fr, zones, GetEntityCoords(p), 2.5, 4.0) then
            SetPedToRagdoll(p, 3000, 5000, 0, false, false, false)
        end
    end
end

-- fires the explosions lit on the deck burn on where it was: put out (the device's own fire follows the floor down,
-- client/world.lua)
local function fireOutOverZone(s, fr, zones)
    for k in pairs(zones) do
        for _, p in ipairs(zonePoints(s, fr, k, 10.0)) do StopFireInRange(p.x, p.y, p.z + 1.0, fr.zones.width / 2 + 3.0) end
    end
end

-- What a structure leaves standing when it falls, built by source/tools/rest_ground.py: abg_st_<sid>_rest, the
-- collision of the ground the map still draws there (its collision was in the structure's collision object, dropped
-- with the fall: under ls_bridge_river's bed a player fell out of the world, 13 Dec 2026). Spawned with the fallen
-- scene, removed with it.
-- And abg_st_<sid>_floor (source/tools/floor_patch.py): a drawn floor over the footprint of a structure that stood on a
-- hole of the map's ground (the church, the culvert, the taco shop, the FIB tower: grey sky showed through the ground).
-- Looked up when first needed, not when this script starts: after "restart abg_c4" with players in, the script starts
-- before the resource's models are mounted, and a check then finds none of them (seen 13 Dec 2026: no ground under
-- ls_bridge_river after a restart, the player fell out of the world on its west bank). Not kept while none is found.
local GROUND_MODELS = {}
local function groundModels(sid)
    if GROUND_MODELS[sid] then return GROUND_MODELS[sid] end
    local list = {}
    for _, kind in ipairs({ 'rest', 'floor' }) do
        local m = GetHashKey(('abg_st_%s_%s'):format(sid, kind))
        if IsModelInCdimage(m) then list[#list + 1] = m end
    end
    if #list > 0 then GROUND_MODELS[sid] = list end
    return list
end

local function spawnGround(st)
    st.ground = st.ground or {}
    for _,m in ipairs(groundModels(st.sid)) do
        local e = spawnLocal(m, st.s.origin, st.s.q)
        if e then
            SetEntityLodDist(e, 500)
            st.ground[#st.ground+1] = e
        end
    end
end

local function removeEntities(st)
    for _,e in ipairs(st.ground or {}) do if DoesEntityExist(e) then DeleteEntity(e) end end
    st.ground = {}
    for _,group in pairs(st.groups) do
        for _,p in pairs(group.props or {}) do if DoesEntityExist(p.e) then DeleteEntity(p.e) end end
        for _,e in ipairs(group) do if DoesEntityExist(e) then DeleteEntity(e) end end
    end
    st.groups, st.played, st.ready, st.rest = {}, {}, false, {}
    st.scene = st.scene + 1
end

local function setDetail(e, on)
    SetEntityVisible(e, on, false)
    SetEntityCollision(e, on, false)
end

local function range(st)
    local p = st.target.coords
    return math.min(#(GetEntityCoords(PlayerPedId())-p), #(GetFinalRenderedCamCoord()-p))
end

local function move(st, ci, p, q)
    local group = st.groups[ci]
    for _,e in ipairs(group) do fracPose(st.s,e,p,q) end
    for _,pr in pairs(group.props or {}) do
        fracPose(st.s, pr.e, p + qrot(q,pr.offset), qmul(q,pr.rot))
    end
end

-- A baked fall can leave a piece resting on air: what it landed on in the bake (the ground, the map beside the
-- structure, another piece) is not exactly where it is in the game. Once a fall is over, each moved piece with
-- nothing within 25 cm under it is lowered onto what the game's own collision finds below it, lowest piece first
-- so one can land on another lowered before it. (Seen 13 Dec 2026: girders 4-7 m above a pier of bridge_river.)
local SETTLE_GAP, LEFT_GAP, ZONE_MARGIN = 0.25, 1.0, 12.0

-- Inside the part of a structure that fell (its whole box, or for a bridge the fallen zones and 12 m either side)?
local function inFallen(st, w)
    local s, q = st.s, st.s.q
    local l = qrot({ -q[1], -q[2], -q[3], q[4] }, w - s.origin)
    local lo, hi = s.box[1], s.box[2]
    if l.x < lo.x - 1.0 or l.y < lo.y - 1.0 or l.z < lo.z - 1.0 or l.x > hi.x + 1.0 or l.y > hi.y + 1.0 or l.z > hi.z + 1.0 then
        return false
    end
    local z = st.fr.zones
    if not z then return true end
    local a = l.x * z.axis.x + l.y * z.axis.y
    for k in pairs(st.zones) do
        local r = z.list[k]
        if r and a > r[1] - ZONE_MARGIN and a < r[2] + ZONE_MARGIN then return true end
    end
    return false
end

-- Pieces that did not fall and are still held up: from what holds (a piece outside the part that fell or in a zone
-- still standing, a piece on the ground, one resting on the map itself), on through the cut faces the pieces share
-- (the support graph of fracbuild.py). A piece is held once its faces with held pieces add up to HOLD_AREA m2: a
-- piece joined to what stands by a sliver only, or only to pieces that fell, is not. (Seen 13 Dec 2026: without this
-- the sweep below hid the stumps of ls_bridge_vinewood's arch on its piers and the deck slabs of ls_bridge_river's
-- west approach, held by 3-7 m2 faces each, because there is air under them - and opened holes in the ground there.)
local HOLD_AREA = 1.0
local function heldPieces(st, moved)
    local fr = st.fr
    if not st.faces then
        st.faces = {}
        for _, ct in ipairs(fr.contacts or {}) do
            local a, b, area = ct[1], ct[2], ct[3]
            st.faces[a] = st.faces[a] or {}
            st.faces[b] = st.faces[b] or {}
            table.insert(st.faces[a], { b, area })
            table.insert(st.faces[b], { a, area })
        end
    end
    local held, open, n = {}, {}, 0
    for ci, group in pairs(st.groups) do
        local e, c = group[1], fr.chunks[ci]
        if not moved[ci] and c and DoesEntityExist(e) and IsEntityVisible(e) then
            if not inFallen(st, GetEntityCoords(e)) or (fr.zones and (c[6] or 0) ~= 0) or (c[4] & 2) ~= 0
                or ABG_AirGap(e, 1) <= LEFT_GAP then
                held[ci] = true
            else
                open[#open + 1] = ci
            end
            n = n + 1
            if n % 20 == 0 then Wait(0) end
        end
    end
    repeat
        local changed = false
        for k = #open, 1, -1 do
            local ci, area = open[k], 0.0
            for _, f in ipairs(st.faces[ci] or {}) do
                if held[f[1]] then area = area + f[2] end
            end
            if area >= HOLD_AREA then
                held[ci], changed = true, true
                table.remove(open, k)
            end
        end
    until not changed
    return held
end

-- What a fall leaves in the air: map objects fixed on the structure that its hide lists miss (lamps, boxes, signs,
-- seen floating 11-19 m up over bridge_river on 13 Dec 2026), and fixed pieces beside a fallen zone no longer held
-- (heldPieces). Anything of those visible inside the fallen part with more than 1 m of air under it is hidden; the map
-- objects come back with the structure (fracRestore).
local function sweepLeftovers(st, scene)
    local mine, moved = {}, {}
    for ci, group in pairs(st.groups) do
        for _, e in ipairs(group) do mine[e] = ci end
        for _, pr in pairs(group.props or {}) do mine[pr.e] = ci end
    end
    for _, sc in ipairs(ABG_FRAC_BAKE[st.sid].scenarios) do
        if st.jobs[sc.name] then for _, ci in ipairs(sc.chunks) do moved[ci] = true end end
    end
    local zoneOf = {}
    for ci, c in ipairs(st.fr.chunks) do zoneOf[ci] = c[6] end
    local held = heldPieces(st, moved)
    if not (st.rec.alive and scene == st.scene) then return end
    st.swept = st.swept or {}
    local list = {}
    for _, e in ipairs(GetGamePool('CObject')) do
        if IsEntityVisible(e) and inFallen(st, GetEntityCoords(e)) then
            local ci = mine[e]
            -- ours: only fixed pieces no longer held (moved ones were just settled; a standing zone's pieces hold each
            -- other up)
            if (ci and not moved[ci] and not held[ci] and (not st.fr.zones or (zoneOf[ci] or 0) == 0))
                or (not ci and not IsEntityAMissionEntity(e)) then
                list[#list + 1] = { e = e, ci = ci, z = GetEntityCoords(e).z }
            end
        end
    end
    -- lowest first, and again until nothing changes: a piece resting on one that is hidden is then left in the air
    table.sort(list, function(a, b) return a.z < b.z end)
    local any = false
    for _ = 1, 4 do
        local changed = false
        for n, c in ipairs(list) do
            if not (st.rec.alive and scene == st.scene) then return end
            if not c.done and DoesEntityExist(c.e) then
                local gap = ABG_AirGap(c.e)
                if gap > LEFT_GAP and gap < math.huge then
                    c.done, changed, any = true, true, true
                    local p, m = GetEntityCoords(c.e), GetEntityModel(c.e)
                    if c.ci then
                        for _, x in ipairs(st.groups[c.ci]) do setDetail(x, false) end
                        for _, pr in pairs(st.groups[c.ci].props or {}) do SetEntityVisible(pr.e, false, false) end
                    else
                        CreateModelHideExcludingScriptObjects(p.x, p.y, p.z, 0.25, m, true)
                        st.swept[#st.swept + 1] = { p = p, m = m }
                    end
                    if Config.Debug then print(('[abg_c4] %s: hid %s %d, %.2f m of air under it'):format(st.sid, c.ci and 'piece' or 'map object', c.ci or m, gap)) end
                end
            end
            if n % 20 == 0 then Wait(0) end
        end
        if not changed then break end
        Wait(0)
    end
    return any
end

local function settleScene(st, rest, scene)
    Wait(0)                                         -- collision just switched on for the rubble: let the world see it
    table.sort(rest, function(a, b) return a.p.z < b.p.z end)
    for n, r in ipairs(rest) do
        if not (st.rec.alive and scene == st.scene and st.groups[r.i]) then return end
        local e = st.groups[r.i][1]
        if DoesEntityExist(e) and not r.hidden then
            local gap, _, tips = ABG_AirGap(e)
            if gap > SETTLE_GAP and gap < math.huge then
                r.p = r.p - vec3(0.0, 0.0, gap - 0.05)      -- kept: a later pass starts from where it is now
                move(st, r.i, r.p, r.q)
                if Config.Debug then print(('[abg_c4] settle %s chunk %d down %.2f m'):format(st.sid, r.i, gap - 0.05)) end
                gap, _, tips = ABG_AirGap(e)
            end
            if tips then
                -- held up by an edge or a corner only: it would tip off, so it goes (lowering it would cut into
                -- what holds that corner)
                r.hidden = true
                for _, x in ipairs(st.groups[r.i]) do setDetail(x, false) end
                for _, pr in pairs(st.groups[r.i].props or {}) do SetEntityVisible(pr.e, false, false) end
                if Config.Debug then print(('[abg_c4] settle %s chunk %d hidden: it would tip off'):format(st.sid, r.i)) end
            end
        end
        if n % 6 == 0 then Wait(0) end
    end
    Wait(0)
    return sweepLeftovers(st, scene)
end

-- Every fallen zone's pieces, again each time another zone has finished falling: a piece that came to rest on a
-- neighbouring zone still standing (or still falling) is left in the air once that zone has gone too (seen 13 Dec
-- 2026: ls_bridge_steel piece 643, 14 m over the channel after both spans fell 1.5 s apart). One pass at a time.
-- What the sweep hides may have held a fallen piece up (seen 13 Dec 2026: ls_bridge_vinewood piece 347 left 15.9 m
-- over the freeway): then the pieces are settled once more, a few times at most.
local function settleAll(st, scene)
    if st.settling == scene then st.settleAgain = true return end
    st.settling = scene
    local passes = 0
    repeat
        st.settleAgain = false
        local list = {}
        for _, r in pairs(st.rest) do list[#list + 1] = r end
        if settleScene(st, list, scene) and passes < 3 then st.settleAgain = true end
        passes = passes + 1
    until not st.settleAgain or not (st.rec.alive and scene == st.scene)
    if st.settling == scene then st.settling = nil end
end

local function restingPoses(moving)
    local rest = {}
    for _, c in ipairs(moving) do
        local p, q = trackPose(c.tr, 1e9, 1)
        rest[#rest + 1] = { i = c.i, p = p, q = q }
    end
    return rest
end

local function applyFall(st, job, sc)
    local scene, s = st.scene, st.s
    local moving = {}
    for i,tr in pairs(sc) do
        if type(i) == 'number' then
            local group = st.groups[i]
            local e = group[1]
            -- Kinematic pieces must not push vehicles or present a wall
            -- between samples. Only the resting rubble is solid.
            SetEntityCollision(e, false, false)
            moving[#moving+1] = { i=i, tr=tr, e=e, key=1 }
        end
    end
    local elapsed = (GetGameTimer()-job.start)/1000
    if elapsed >= sc.dur then
        for _,c in ipairs(moving) do
            local p,q = trackPose(c.tr, 1e9, 1)
            move(st,c.i,p,q)
            SetEntityCollision(c.e,true,true)
        end
        st.rest = st.rest or {}
        for _, r in ipairs(restingPoses(moving)) do st.rest[r.i] = r end
        settleAll(st, scene)
        return
    end
    local all = restingPoses(moving)
    local C = Config.Collapse
    local ds = math.min(st.target.dust or 1.0, 2.5)
    local function alive() return st.rec.alive and scene == st.scene end
    local function animate(t)
        for i=#moving,1,-1 do
            local c = moving[i]
            local p,q,k = trackPose(c.tr,t,c.key)
            c.key = k
            move(st,c.i,p,q)
            if t >= sc.dur or k*32 >= #c.tr then
                SetEntityCollision(c.e,true,true)
                table.remove(moving,i)
            end
        end
    end
    animate(elapsed)
    CreateThread(function()
        local done, nextRumble = {}, 0
        for _,k in ipairs({'burst','dust','cloud','linger'}) do
            if not alive() then return end
            if C[k] then loadAsset(C[k].asset) end
        end
        if GetGameTimer()-job.start < 750 then
            for i=1,#moving,math.max(3,math.ceil(#moving/16)) do
                if not alive() then return end
                burst(C.dust,GetEntityCoords(moving[i].e),ds*.8,2500,st.rec)
            end
        end
        while alive() do
            local now = GetGameTimer()
            local tt = (now-job.start)/1000
            animate(tt)
            for k,im in ipairs(sc.impacts or {}) do
                if not done[k] and tt >= im[1] then
                    done[k] = true
                    if tt-im[1] < 0.4 and alive() then
                        local w = s.origin + qrot(s.q,vec3(im[2],im[3],im[4]))
                        local water = inWater(w)
                        if water then
                            for _,sp in ipairs(C.splash) do burst(sp,vec3(w.x,w.y,water),ds*.8,nil,st.rec) end
                        else
                            burst(C.burst,w,math.min(ds,1.2),nil,st.rec)
                            burst(C.cloud,w,ds*.8,nil,st.rec)
                        end
                        rumble(w,job.host and k==1,.7)
                    end
                end
            end
            if now >= nextRumble and tt < sc.dur*.6 then
                nextRumble = now + math.random(500,900)
                rumble(s.origin,false,.25)
            end
            if tt >= sc.dur then break end
            Wait(0)
        end
        if alive() then
            st.rest = st.rest or {}
            for _, r in ipairs(all) do st.rest[r.i] = r end
            settleAll(st, scene)
            for k,im in ipairs(sc.impacts or {}) do
                if k%2 == 1 then
                    local w = s.origin + qrot(s.q,vec3(im[2],im[3],im[4]))
                    if not inWater(w) then burst(C.linger,w,ds,C.lingerTime,st.rec) end
                end
            end
        end
    end)
end

-- Hide static props even on a distant client. Their local counterparts
-- are only created in the near scene and never carry physics.
local function addProps(st)
    for _,pr in pairs(st.props) do
        local group = st.groups[pr.ci]
        if not group.props then group.props = {} end
        if not group.props[pr.index] and not HasModelLoaded(pr.model) then RequestModel(pr.model) end
        if not group.props[pr.index] and HasModelLoaded(pr.model) then
            local e = spawnLocal(pr.model,pr.at,pr.q)
            if e then
                visualOnly(e)
                SetEntityLodDist(e,400)
                group.props[pr.index] = {e=e,offset=pr.offset,rot=pr.rot}
                local p = GetEntityCoords(group[1])
                local q = {GetEntityQuaternion(group[1])}
                setPose(e,p+qrot(q,pr.offset),qmul(q,pr.rot))
            end
        end
    end
end

local function buildScene(st)
    local fr,s = st.fr,st.s
    local required = {}
    for i,c in ipairs(fr.chunks) do
        if not st.groups[i] then
            for _,m in ipairs(chunkModels(c)) do required[m] = true RequestModel(m) end
        end
    end
    for _,pr in pairs(st.props) do RequestModel(pr.model) end
    local deadline = GetGameTimer()+8000
    local function release()
        for m in pairs(required) do SetModelAsNoLongerNeeded(m) end
        for _,pr in pairs(st.props) do SetModelAsNoLongerNeeded(pr.model) end
    end
    while st.rec.alive do
        local waiting
        for m in pairs(required) do
            if not HasModelLoaded(m) then waiting = m break end
        end
        if not waiting then break end
        if GetGameTimer()>deadline then
            print(('[abg_c4] %s missing chunk %s, retrying'):format(st.sid,waiting))
            release()
            return false
        end
        Wait(0)
    end
    for i,c in ipairs(fr.chunks) do
        if not st.rec.alive then release() return false end
        local w = s.origin + qrot(s.q,c[2])
        local group = {}
        st.groups[i] = group
        for _,m in ipairs(chunkModels(c)) do
            if not HasModelLoaded(m) then release() return false end
            local e = spawnLocal(m,w,s.q)
            if not e then release() return false end
            group[#group+1] = e
            setDetail(e,false)
            SetEntityLodDist(e,st.target.chunkLod or 500)
            SetEntityInvincible(e,true)
        end
        if i%48 == 0 then Wait(0) end
    end
    if not st.rec.alive or range(st)>st.distance+150 then release() return false end
    dropProxy(st.sid)
    spawnGround(st)
    local moving = {}
    for _,sc in ipairs(ABG_FRAC_BAKE[st.sid].scenarios) do
        if st.jobs[sc.name] then
            for _,ci in ipairs(sc.chunks) do moving[ci] = true end
        end
    end
    for ci,group in pairs(st.groups) do
        if moving[ci] then SetEntityVisible(group[1],true,false)
        else setDetail(group[1],true) end
        for j=2,#group do SetEntityVisible(group[j],true,false) end
    end
    addProps(st)
    release()
    st.ready = true
    return true
end

local function suppressInteriors(st)
    local function suppress(id)
        if not id or id == 0 or st.interiors[id] or IsInteriorDisabled(id) then return end
        DisableInterior(id,true)
        st.interiors[id] = true
    end
    for _,entry in ipairs(st.target.interiorTypes or {}) do
        local p = entry[2]
        suppress(GetInteriorAtCoordsWithType(p.x,p.y,p.z,entry[1]))
    end
    for _,at in ipairs(st.target.interiors or {}) do
        suppress(GetInteriorAtCoords(at.x,at.y,at.z))
    end
end

local function hideOriginal(st)
    if st.hidden then return end
    st.hidden = true
    local t = st.target
    hideMap(st.s,true)
    for _,h in ipairs(t.hideModels or {}) do CreateModelHide(h.at.x,h.at.y,h.at.z,h.r,h.model,true) end
    for _,h in ipairs(t.swapModels or {}) do
        CreateModelSwap(h.at.x,h.at.y,h.at.z,3.0,h.model,h.night and NIGHT_STANDIN or LOD_STANDIN,true)
    end
    suppressInteriors(st)
    reloadMaps(t)
end

local function reconcile(st)
    if st.loading or not st.rec.alive then return end
    local d = range(st)
    if d > st.distance + (st.ready and 150 or 0) then
        hideOriginal(st)
        dropProxy(st.sid)
        if st.ready then removeEntities(st) end
        return
    end
    if st.ready and not st.dirty then return end
    st.loading = true
    CreateThread(function()
        if not st.ready and not buildScene(st) then
            removeEntities(st)
            st.loading = false
            return
        end
        if not st.rec.alive then return end
        hideOriginal(st)
        addProps(st)
        for name,job in pairs(st.jobs) do
            if not st.played[name] then
                local ok,sc = pcall(readMotion,st.sid,name)
                if not ok then
                    print('[abg_c4] '..tostring(sc))
                    st.loading = false
                    return
                end
                st.played[name] = true
                applyFall(st,job,sc)
            end
        end
        st.dirty, st.loading = false, false
    end)
end

function fracPlay(t,f,isHost)
    local sid,s = t.structure,structOf(t)
    local fr,meta = ABG_FRAC[sid],ABG_FRAC_BAKE[sid]
    local scenario
    for _,sc in ipairs(meta.scenarios) do if sc.name == f.frac then scenario = sc break end end
    if not scenario then return print('[abg_c4] unknown scene '..tostring(f.frac)) end
    local st = Frac[sid]
    if not st then
        st = {sid=sid, s=s, fr=fr, target=t, groups={}, props={}, played={}, jobs={}, interiors={},
            zones={}, scene=0, rec={alive=true}, distance=math.max(650,t.chunkLod or 500)}
        Frac[sid], Down[sid] = st,st.rec
    end
    if st.jobs[f.frac] then return end
    st.jobs[f.frac] = {start=GetGameTimer()-(f.elapsed or 0), host=isHost}
    st.dirty = true
    if fr.zones then
        local moved = {}
        for _,ci in ipairs(scenario.chunks) do
            moved[ci] = true
            local k = fr.chunks[ci][6]
            if k and k>0 and not st.zones[k] then
                st.zones[k] = true
                zoneTraffic(st,s,fr,k,true)
            end
        end
        for i,pr in ipairs(fr.props or {}) do
            local ci = pr[4]
            if moved[ci] and not st.props[i] then
                local w = s.origin + qrot(s.q,pr[2])
                CreateModelHideExcludingScriptObjects(w.x,w.y,w.z,.5,pr[1],true)
                st.props[i] = {index=i,ci=ci,model=pr[1],at=w,q=qmul(s.q,pr[3]),
                    offset=pr[2]-fr.chunks[ci][2],rot=pr[3]}
                if st.ready then RequestModel(pr[1]) end
            end
        end
        st.downAt = GetGameTimer()
        local mask = 0
        for k in pairs(st.zones) do mask = mask | (1 << (k-1)) end
        updateBlocks(sid,mask)
    end
    reconcile(st)
end

function fracRestore(t)
    local st = Frac[t.structure]
    if not st then return false end
    st.rec.alive = false
    Frac[st.sid] = nil
    removeEntities(st)
    for id in pairs(st.interiors) do DisableInterior(id,false) end
    for _,p in pairs(st.props) do RemoveModelHide(p.at.x,p.at.y,p.at.z,.5,p.model,false) end
    for _,w in ipairs(st.swept or {}) do RemoveModelHide(w.p.x,w.p.y,w.p.z,.25,w.m,false) end
    if st.fr.zones then zoneTraffic(st,st.s,st.fr,nil,false) end
    if st.hidden then
        for _,h in ipairs(t.hideModels or {}) do RemoveModelHide(h.at.x,h.at.y,h.at.z,h.r,h.model,false) end
        for _,h in ipairs(t.swapModels or {}) do RemoveModelSwap(h.at.x,h.at.y,h.at.z,3.0,h.model,h.night and NIGHT_STANDIN or LOD_STANDIN,false) end
    end
    for h in pairs(st.rec.fx or {}) do if DoesParticleFxLoopedExist(h) then RemoveParticleFx(h,false) end end
    return true
end

function IsFracTarget(t)
    return t.structure and ABG_FRAC[t.structure] ~= nil and ABG_FRAC_BAKE[t.structure] ~= nil
end

CreateThread(function()
    for _, t in ipairs(Config.Targets) do reloadMaps(t) end   -- (see reloadMaps: one a previous run left hidden)
    LoadModel(LOD_STANDIN)
    LoadModel(NIGHT_STANDIN)
    while true do
        for _,st in pairs(Frac) do
            reconcile(st)
            if st.ready then
                addProps(st)
                suppressInteriors(st)
            end
        end
        Wait(next(Frac) and 350 or 1000)
    end
end)
-- while a bridge zone is down and this player is near: what is left in the air over it falls (every second), and
-- for the first 90 s the explosions' fires there are put out
CreateThread(function()
    while true do
        local pc = GetEntityCoords(PlayerPedId())
        local any = false
        for sid, st in pairs(Frac) do
            local fr = ABG_FRAC and ABG_FRAC[sid]
            local s = ABG_STRUCTURES and ABG_STRUCTURES[sid]
            if fr and fr.zones and s and st.zones and next(st.zones) and #(pc - s.origin) < 300.0 then
                any = true
                dropFromZone(s, fr, st.zones)
                if GetGameTimer() - (st.downAt or 0) < 90000 then fireOutOverZone(s, fr, st.zones) end
            end
        end
        Wait(any and 1000 or 3000)
    end
end)

function StructRestore(t)
    local s = structOf(t)
    if not s or not Down[t.structure] then return end
    local rec = Down[t.structure]
    local fractured = fracRestore(t)
    if fractured then rec = nil end
    if rec then
        rec.alive = false
        for _, pc in ipairs(rec.pieces) do if DoesEntityExist(pc.e) then DeleteEntity(pc.e) end end
        for _, o in ipairs(rec.rubble) do if DoesEntityExist(o) then DeleteEntity(o) end end
        for _, o in ipairs(rec.debris or {}) do if DoesEntityExist(o) then DeleteEntity(o) end end
        for _, h in pairs(rec.fx or {}) do if DoesParticleFxLoopedExist(h) then RemoveParticleFx(h, false) end end
        for _, m in ipairs(rec.hidden or {}) do RemoveModelHide(m.pos.x, m.pos.y, m.pos.z, 0.3, m.model, false) end
    end
    Down[t.structure] = nil
    hideMap(s, false)
    reloadMaps(t)
    if not fractured then roads(t, false) end
    -- Restore the standing floor in the same frame if still in memory.
    if rec == nil and #(GetEntityCoords(PlayerPedId())-s.origin)<NEAR and
        not Live[t.structure] and HasModelLoaded(s.proxy) and not stopping then
        Live[t.structure] = spawnProxy(t.structure,s)
    end
end

function IsStructureTarget(t) return structOf(t) ~= nil end

AddEventHandler('onResourceStop', function(res)
    if res ~= GetCurrentResourceName() then return end
    stopping = true
    for sid in pairs(Live) do dropProxy(sid) end
    for _, t in ipairs(Config.Targets) do if t.structure and Down[t.structure] then StructRestore(t) end end
end)
