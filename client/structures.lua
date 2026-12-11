-- Map structures that collapse (buildings, bridges). Their collision was cut out of the map's own collision files
-- (stream/struct, made by source/tools/structbuild.py), so while a structure stands this client places its collision
-- object (proxy) where it is. When it collapses, the map models are hidden and local copies of them - together with
-- the collision object - move as one piece: a building drops into its own footprint and leans, a bridge deck turns
-- down at its broken end. Dust, debris, rumble and rubble come with it. All local; the server decides what falls.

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

local function setPose(e, pos, q)
    SetEntityCoordsNoOffset(e, pos.x, pos.y, pos.z, false, false, false)
    SetEntityQuaternion(e, q[1], q[2], q[3], q[4])
end

local function spawnLocal(model, pos, q)
    if not LoadModel(model) then return nil end
    local e = CreateObjectNoOffset(model, pos.x, pos.y, pos.z, false, false, false)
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

CreateThread(function()
    while not ABG_STRUCTURES do Wait(1000) end
    while true do
        local pc = GetEntityCoords(PlayerPedId())
        for sid, s in pairs(ABG_STRUCTURES) do
            local d = #(pc - s.origin)
            if not Down[sid] then
                if d < NEAR and not (Live[sid] and DoesEntityExist(Live[sid])) then
                    Live[sid] = spawnProxy(sid, s)
                elseif d > FAR and Live[sid] then
                    dropProxy(sid)
                end
            end
        end
        Wait(750)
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
    if not fx or not loadAsset(fx.asset) then return end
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
    if rec then rec.fx = rec.fx or {} rec.fx[#rec.fx + 1] = h end
    SetTimeout(life or fx.life or 6000, function() StopParticleFxLooped(h, false) end)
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
local LOD_STANDIN = `abg_empty`
local NIGHT_STANDIN = `abg_empty_t`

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
    if not Config.Collapse.swapLods or (on and not LoadModel(LOD_STANDIN)) then return end
    for _, l in ipairs(s.lods) do
        if not l.emissive then
            if on then CreateModelSwap(l.pos.x, l.pos.y, l.pos.z, 3.0, l.model, LOD_STANDIN, false)
            else RemoveModelSwap(l.pos.x, l.pos.y, l.pos.z, 3.0, l.model, LOD_STANDIN, false) end
        elseif Config.Collapse.swapNightSlods then
            -- night-light models (lit windows): a day model in their place crashed the game, so an empty night-light one
            if on then
                if LoadModel(NIGHT_STANDIN) then CreateModelSwap(l.pos.x, l.pos.y, l.pos.z, 3.0, l.model, NIGHT_STANDIN, false) end
            else
                RemoveModelSwap(l.pos.x, l.pos.y, l.pos.z, 3.0, l.model, NIGHT_STANDIN, false)
            end
        end
    end
    -- further away the game draws merged models of the whole block (SLOD, the FIB tower from ~200 m on): they are
    -- swapped for copies without the structure (shared/slods.lua, source/tools/slodcut.py)
    for _, l in ipairs(ABG_SLODS and ABG_SLODS[SID_OF[s]] or {}) do
        if not l.zones and (not l.time or Config.Collapse.swapNightSlods) then   -- (zones: a bridge's, by its fallen zones)
            if on then
                if LoadModel(l.swap) then CreateModelSwap(l.pos.x, l.pos.y, l.pos.z, 3.0, l.model, l.swap, false) end
            else
                RemoveModelSwap(l.pos.x, l.pos.y, l.pos.z, 3.0, l.model, l.swap, false)
            end
        end
    end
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
-- it). When it breaks, the map models are hidden and every chunk is placed where its piece was; the chunks of the
-- scenario the server picked then follow their baked tracks, the same for every player. Chunks keep their own
-- collision the whole time: what stays can be driven on, what fell lies in the way, a gap is a real gap.

local Frac = {}            -- structure id -> { ents = { [chunk] = entity }, played = { [scenario] = true }, rec }

local function fracData(sid) return ABG_FRAC and ABG_FRAC[sid], ABG_FRAC_TRACKS and ABG_FRAC_TRACKS[sid] end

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

-- pose of a chunk at time t (s) on its track { t, x, y, z, qx, qy, qz, qw, ... }; cur = key index cache
local function trackPose(tr, t, cur)
    local n = #tr // 8
    local i = math.max(1, math.min(cur or 1, n))
    while i < n and tr[(i) * 8 + 1] <= t do i = i + 1 end
    while i > 1 and tr[(i - 1) * 8 + 1] > t do i = i - 1 end
    local a = (i - 1) * 8
    if i >= n or t <= tr[a + 1] then
        if i >= n then a = (n - 1) * 8 end
        return vec3(tr[a + 2], tr[a + 3], tr[a + 4]), { tr[a + 5], tr[a + 6], tr[a + 7], tr[a + 8] }, i
    end
    local b = a + 8
    local u = (t - tr[a + 1]) / math.max(1e-4, tr[b + 1] - tr[a + 1])
    local p = vec3(tr[a + 2] + (tr[b + 2] - tr[a + 2]) * u, tr[a + 3] + (tr[b + 3] - tr[a + 3]) * u, tr[a + 4] + (tr[b + 4] - tr[a + 4]) * u)
    return p, slerp({ tr[a + 5], tr[a + 6], tr[a + 7], tr[a + 8] }, { tr[b + 5], tr[b + 6], tr[b + 7], tr[b + 8] }, u), i
end

-- every chunk where its piece was; the map models and the standing collision object go away
local function fracSpawn(t, s, sid)
    local st = Frac[sid]
    if st then return st end
    local fr = fracData(sid)
    st = { ents = {}, extras = {}, played = {}, rec = { pieces = {}, rubble = {}, alive = true } }
    Frac[sid] = st
    Down[sid] = st.rec
    -- all chunk models at once (one by one a big building waited a frame or more per chunk)
    for _, c in ipairs(fr.chunks) do for _, m in ipairs(chunkModels(c)) do RequestModel(m) end end
    local limit = GetGameTimer() + 8000
    while GetGameTimer() < limit do
        local all = true
        for _, c in ipairs(fr.chunks) do
            for _, m in ipairs(chunkModels(c)) do if not HasModelLoaded(m) then all = false break end end
            if not all then break end
        end
        if all then break end
        Wait(0)
    end
    dropProxy(sid)
    for i, c in ipairs(fr.chunks) do
        local w = s.origin + qrot(s.q, c[2])
        local e = spawnLocal(c[1], w, s.q)
        if e then
            SetEntityLodDist(e, t.chunkLod or 500)
            SetEntityInvincible(e, true)
            st.ents[i] = e
            st.rec.pieces[#st.rec.pieces + 1] = { e = e }
        end
        for _, m in ipairs(c[7] or {}) do
            local x = spawnLocal(m, w, s.q)
            if x then
                SetEntityLodDist(x, t.chunkLod or 500)
                SetEntityCollision(x, false, false)
                st.extras[i] = st.extras[i] or {}
                st.extras[i][#st.extras[i] + 1] = x
            end
        end
    end
    hideMap(s, true)          -- after the chunks are there: no frame without the structure
    -- rooms inside the building (MLO interiors, t.interiors = { vec3, ... }) would stay floating in the air
    -- loose map props in the building (t.hideModels = { { model, at = world vec3, r } }), every copy within r
    for _, h in ipairs(t.hideModels or {}) do CreateModelHide(h.at.x, h.at.y, h.at.z, h.r, h.model, true) end
    -- extra far models (t.swapModels = { { model, at } }): swapped for the empty model
    for _, h in ipairs(t.swapModels or {}) do
        local to = h.night and NIGHT_STANDIN or LOD_STANDIN        -- (night = a night-light model: empty night-light stand-in)
        if LoadModel(to) then CreateModelSwap(h.at.x, h.at.y, h.at.z, 3.0, h.model, to, false) end
    end
    st.interiors = {}
    for _, at in ipairs(t.interiors or {}) do
        local id = GetInteriorAtCoords(at.x, at.y, at.z)
        if id ~= 0 then
            DisableInterior(id, true)
            st.interiors[#st.interiors + 1] = id
        end
    end
    return st
end

local function fracPose(s, e, p, q)
    local w = s.origin + qrot(s.q, p)
    setPose(e, w, qmul(s.q, q))
end

local function qinv(q) return { -q[1], -q[2], -q[3], q[4] } end

-- ---------------------------------------------------------------- a bridge's fallen zone (fr.zones, fr.props)

-- the zones that come down in a scenario: those of its moving chunks
local function fallenZones(fr, sc)
    local out = {}
    for i in pairs(sc) do
        local c = type(i) == 'number' and fr.chunks[i]
        if c and (c[6] or 0) > 0 then out[c[6]] = true end
    end
    return out
end

-- is world point p over a fallen zone, from `below` m under its deck to `above` m over it?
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
        if not IsThisModelAHeli(m) and not IsThisModelAPlane(m) and NetworkHasControlOfEntity(v)
            and overZone(s, fr, zones, GetEntityCoords(v), 2.5, 5.0) then
            Citizen.InvokeNative(SET_DISABLE_SUPERDUMMY_MODE, v, true)
            SetEntityDynamic(v, true)
            ActivatePhysics(v)
            local vel = GetEntityVelocity(v)
            if vel.z > -1.0 then SetEntityVelocity(v, vel.x, vel.y, -1.0) end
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

-- loose map props on the falling chunks (lamps, electric boxes): hidden, a copy rides its chunk down
local function takeZoneProps(st, s, fr, sc)
    st.props = st.props or {}
    for i, pr in ipairs(fr.props or {}) do
        local tr = sc[pr[4]]
        if tr and not st.props[i] then
            local w = s.origin + qrot(s.q, pr[2])
            CreateModelHideExcludingScriptObjects(w.x, w.y, w.z, 0.5, pr[1], true)   -- not the copy (same model, same spot)
            local e = spawnLocal(pr[1], w, qmul(s.q, pr[3]))
            if e then
                visualOnly(e)
                SetEntityLodDist(e, 400)
                local p0, q0 = trackPose(tr, 0.0, 1)
                local iq = qinv(q0)
                st.props[i] = { e = e, ci = pr[4], at = w, model = pr[1], rp = qrot(iq, pr[2] - p0), rq = qmul(iq, pr[3]) }
            else
                st.props[i] = { at = w, model = pr[1] }
            end
        end
    end
end

-- far block models of a bridge in zones: the copy without exactly the zones that are down (shared/slods.lua,
-- zones = bit mask of them; 0 = none)
local function zoneSlods(st, sid, mask)
    st.slods = st.slods or {}
    local list = ABG_SLODS and ABG_SLODS[sid] or {}
    for _, l in ipairs(list) do
        if l.zones and st.slods[l] and l.zones ~= mask then
            RemoveModelSwap(l.pos.x, l.pos.y, l.pos.z, 3.0, l.model, l.swap, false)
            st.slods[l] = nil
        end
    end
    for _, l in ipairs(list) do
        if l.zones and l.zones == mask and not st.slods[l] and LoadModel(l.swap) then
            CreateModelSwap(l.pos.x, l.pos.y, l.pos.z, 3.0, l.model, l.swap, false)
            st.slods[l] = true
        end
    end
end

local function poseProps(st, s, ci, p, q)
    for _, pp in pairs(st.props or {}) do
        if pp.e and pp.ci == ci then fracPose(s, pp.e, p + qrot(q, pp.rp), qmul(q, pp.rq)) end
    end
end

-- f = { frac = scenario name, duration, elapsed } from the server
function fracPlay(t, f, isHost)
    local sid = t.structure
    local s = structOf(t)
    local fr, tracks = fracData(sid)
    local sc = tracks and tracks[f.frac]
    if not fr or not sc then return print(('[abg_c4] no baked fall %s for %s'):format(tostring(f.frac), sid)) end
    local st = fracSpawn(t, s, sid)
    if st.played[f.frac] then return end
    st.played[f.frac] = true
    local list = {}
    for i, tr in pairs(sc) do
        if type(i) == 'number' and st.ents[i] then list[#list + 1] = { i = i, e = st.ents[i], x = st.extras[i], tr = tr, cur = 1 } end
    end
    if fr.zones then
        local zones = fallenZones(fr, sc)
        st.zones = st.zones or {}
        for k in pairs(zones) do
            st.zones[k] = true
            zoneTraffic(st, s, fr, k, true)
        end
        takeZoneProps(st, s, fr, sc)
        st.downAt = GetGameTimer()
        local mask = 0
        for k in pairs(st.zones) do mask = mask | (1 << (k - 1)) end
        zoneSlods(st, sid, mask)
    end
    local elapsed = (f.elapsed or 0) / 1000.0
    if elapsed >= sc.dur then
        for _, c in ipairs(list) do
            local p, q = trackPose(c.tr, 1e9, c.cur)
            fracPose(s, c.e, p, q)
            for _, x in ipairs(c.x or {}) do fracPose(s, x, p, q) end
            poseProps(st, s, c.i, p, q)
        end
        return
    end
    local C = Config.Collapse
    local ds = t.dust or 1.0
    local start = GetGameTimer() - math.floor(elapsed * 1000)
    CreateThread(function()
        for _, k in ipairs({ 'burst', 'dust', 'cloud', 'linger', 'trickle' }) do if C[k] then loadAsset(C[k].asset) end end
        local done = {}
        local nextRumble = 0
        -- dust bursting off the break at the start
        for k, c in ipairs(list) do
            if k % 3 == 1 then
                local p = trackPose(c.tr, 0.0, 1)
                burst(C.dust, s.origin + qrot(s.q, p), ds * 0.8, 2500, st.rec)
            end
        end
        while Frac[sid] == st do
            local now = GetGameTimer()
            local tt = (now - start) / 1000.0
            for _, c in ipairs(list) do
                local p, q, i = trackPose(c.tr, tt, c.cur)
                c.cur = i
                fracPose(s, c.e, p, q)
                for _, x in ipairs(c.x or {}) do fracPose(s, x, p, q) end
                poseProps(st, s, c.i, p, q)
            end
            for k, im in ipairs(sc.impacts or {}) do
                if not done[k] and tt >= im[1] then
                    done[k] = true
                    local w = s.origin + qrot(s.q, vec3(im[2], im[3], im[4]))
                    local water = inWater(w)
                    if water then
                        for _, sp in ipairs(C.splash) do burst(sp, vec3(w.x, w.y, water), ds * 0.8, nil, st.rec) end
                    else
                        burst(C.burst, w, math.min(ds, 1.2))
                        burst(C.cloud, w, ds * 0.8, nil, st.rec)
                    end
                    rumble(w, isHost and k == 1, 0.7)
                end
            end
            if now >= nextRumble and tt < sc.dur * 0.6 then
                nextRumble = now + math.random(500, 900)
                rumble(s.origin, false, 0.25)
            end
            if tt >= sc.dur then break end
            Wait(0)
        end
        if Frac[sid] ~= st then return end
        for k, im in ipairs(sc.impacts or {}) do
            if k % 2 == 1 then
                local w = s.origin + qrot(s.q, vec3(im[2], im[3], im[4]))
                if not inWater(w) then burst(C.linger, w, ds, C.lingerTime, st.rec) end
            end
        end
    end)
end

function fracRestore(t)
    local sid = t.structure
    local st = Frac[sid]
    if not st then return false end
    for _, e in pairs(st.ents) do if DoesEntityExist(e) then DeleteEntity(e) end end
    for _, xs in pairs(st.extras or {}) do for _, e in ipairs(xs) do if DoesEntityExist(e) then DeleteEntity(e) end end end
    for _, id in ipairs(st.interiors or {}) do DisableInterior(id, false) end
    for _, pp in pairs(st.props or {}) do
        if pp.e and DoesEntityExist(pp.e) then DeleteEntity(pp.e) end
        RemoveModelHide(pp.at.x, pp.at.y, pp.at.z, 0.5, pp.model, false)
    end
    local s = structOf(t)
    if s and ABG_FRAC[sid] and ABG_FRAC[sid].zones then zoneTraffic(st, s, ABG_FRAC[sid], nil, false) end
    zoneSlods(st, sid, 0)
    for _, h in ipairs(t.hideModels or {}) do RemoveModelHide(h.at.x, h.at.y, h.at.z, h.r, h.model, false) end
    for _, h in ipairs(t.swapModels or {}) do RemoveModelSwap(h.at.x, h.at.y, h.at.z, 3.0, h.model, h.night and NIGHT_STANDIN or LOD_STANDIN, false) end
    for _, h in ipairs(st.rec.fx or {}) do if DoesParticleFxLoopedExist(h) then RemoveParticleFx(h, false) end end
    Frac[sid] = nil
    return true
end

function IsFracTarget(t) local fr, tr = fracData(t.structure or '') return fr ~= nil and tr ~= nil end

-- near a pre-broken structure its chunk models are kept loaded, so it can break the moment a device goes off
CreateThread(function()
    local held = {}                                   -- structure id -> true while its models are requested
    while true do
        local pc = GetEntityCoords(PlayerPedId())
        for _, t in ipairs(Config.Targets) do
            local sid = t.structure
            local fr = sid and fracData(sid)
            if fr then
                local near = #(pc - t.coords) < 300.0
                if near and not held[sid] then
                    for _, c in ipairs(fr.chunks) do for _, m in ipairs(chunkModels(c)) do RequestModel(m) end end
                    held[sid] = true
                elseif not near and held[sid] and not Frac[sid] then
                    for _, c in ipairs(fr.chunks) do for _, m in ipairs(chunkModels(c)) do SetModelAsNoLongerNeeded(m) end end
                    held[sid] = nil
                end
            end
        end
        Wait(2000)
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
    if not s then return end
    local rec = Down[t.structure]
    if fracRestore(t) then rec = nil end
    if rec then
        for _, pc in ipairs(rec.pieces) do if DoesEntityExist(pc.e) then DeleteEntity(pc.e) end end
        for _, o in ipairs(rec.rubble) do if DoesEntityExist(o) then DeleteEntity(o) end end
        for _, o in ipairs(rec.debris or {}) do if DoesEntityExist(o) then DeleteEntity(o) end end
        for _, h in ipairs(rec.fx or {}) do if DoesParticleFxLoopedExist(h) then RemoveParticleFx(h, false) end end
        for _, m in ipairs(rec.hidden or {}) do RemoveModelHide(m.pos.x, m.pos.y, m.pos.z, 0.3, m.model, false) end
    end
    Down[t.structure] = nil
    hideMap(s, false)
    roads(t, false)
    -- the proxy thread places the standing collision object again within a second
end

function IsStructureTarget(t) return structOf(t) ~= nil end

AddEventHandler('onResourceStop', function(res)
    if res ~= GetCurrentResourceName() then return end
    for sid in pairs(Live) do dropProxy(sid) end
    for _, t in ipairs(Config.Targets) do if t.structure and Down[t.structure] then StructRestore(t) end end
end)

