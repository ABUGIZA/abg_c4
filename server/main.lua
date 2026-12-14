-- abg_c4 server: owns every device, its timer and its correct cable, and every target's state.
-- Clients only draw what they are sent. The correct cable is never sent to any client.

local Bombs = {}          -- id -> { id, owner, coords, rot, endsAt, state, cut, correct, target }
local nextId = 1
local lastPlant = {}      -- src -> os.time()
local Fallen = {}         -- target id -> { pivot, dir, angle, duration, startedAt, restoreAt }
local Broken = {}         -- target id -> { [support index] = true }
local Burns = {}          -- { coords, big, startAt, fireUntil, smokeUntil } (server ms) - fire and smoke, also for late joiners

local function now() return GetGameTimer() end

local function log(msg, ...)
    print(('[abg_c4] ' .. msg):format(...))
end

local function playerCoords(src)
    local ped = GetPlayerPed(src)
    if not ped or ped == 0 then return nil end
    return GetEntityCoords(ped)
end

local function public(b)
    return {
        id = b.id, coords = b.coords, rot = b.rot, state = b.state, cut = b.cut,
        left = b.state == 'armed' and math.max(0, b.endsAt - now()) or 0,
    }
end

-- ---------------------------------------------------------------- targets: support points and the centre-of-mass rule

local function targetBasis(t)
    local h = math.rad(t.heading or 0.0)
    return vec3(math.cos(h), math.sin(h), 0.0), vec3(-math.sin(h), math.cos(h), 0.0)
end

local function toWorld(t, o)
    local r, f = targetBasis(t)
    return t.coords + r * o.x + f * o.y + vec3(0.0, 0.0, o.z)
end

local function cross2(o, a, b) return (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x) end

local function hull2d(pts)
    table.sort(pts, function(a, b) return a.x < b.x or (a.x == b.x and a.y < b.y) end)
    if #pts < 3 then return pts end
    local lower, upper = {}, {}
    for _, p in ipairs(pts) do
        while #lower >= 2 and cross2(lower[#lower - 1], lower[#lower], p) <= 0 do lower[#lower] = nil end
        lower[#lower + 1] = p
    end
    for i = #pts, 1, -1 do
        local p = pts[i]
        while #upper >= 2 and cross2(upper[#upper - 1], upper[#upper], p) <= 0 do upper[#upper] = nil end
        upper[#upper + 1] = p
    end
    lower[#lower] = nil
    upper[#upper] = nil
    for _, p in ipairs(upper) do lower[#lower + 1] = p end
    return lower
end

local function closestOnSegment(a, b, p)
    local ab = b - a
    local l2 = ab.x * ab.x + ab.y * ab.y
    if l2 < 1e-9 then return a end
    local t = math.max(0.0, math.min(1.0, ((p.x - a.x) * ab.x + (p.y - a.y) * ab.y) / l2))
    return a + ab * t
end

-- is the centre of mass safely inside the support area? margin in metres
local function stable(hull, c, margin)
    if #hull < 3 then return false end
    for i = 1, #hull do
        local a, b = hull[i], hull[i % #hull + 1]
        local e = b - a
        local len = math.sqrt(e.x * e.x + e.y * e.y)
        if cross2(a, b, c) / len < margin then return false end
    end
    return true
end

local function nearestOnHull(hull, c)
    if #hull == 1 then return hull[1] end
    local best, bd
    for i = 1, #hull do
        local q = closestOnSegment(hull[i], hull[i % #hull + 1], c)
        local d = (q.x - c.x) ^ 2 + (q.y - c.y) ^ 2
        if not bd or d < bd then best, bd = q, d end
        if #hull == 2 then break end
    end
    return best
end

local function fallTime(t, k)
    return math.floor(math.max(2.0, math.min(9.0, (k or 0.9) * math.sqrt(t.height or 10.0))) * 1000)
end

-- how long a fall takes (ms): the target's own fallTime (seconds, in the config) or one from its height
local function fallMs(t, k)
    return t.fallTime and math.floor(t.fallTime * 1000) or fallTime(t, k)
end

local function brokenCentre(t, broken)
    local bx, by, n = 0.0, 0.0, 0
    for i, s in ipairs(t.supports) do if broken[i] then bx, by, n = bx + s.x, by + s.y, n + 1 end end
    if n == 0 then return nil end
    return vec2(bx / n, by / n), n
end

local function awayFromBlast(t, blast)
    local r, f = targetBasis(t)
    local d = vec3(t.coords.x - blast.x, t.coords.y - blast.y, 0.0)
    local dl = vec2(d.x * r.x + d.y * r.y, d.x * f.x + d.y * f.y)
    if #dl < 0.01 then dl = vec2(1.0, 0.0) end
    return dl / #dl
end

-- building: when it can no longer stand (centre of mass outside the supports left, or too many supports gone) it
-- drops into its own footprint and leans towards the destroyed side, like a real demolition
local function evaluateSink(t, broken, blast)
    local remaining, total, lost = {}, #t.supports, 0
    for i, s in ipairs(t.supports) do
        if broken[i] then lost = lost + 1 else remaining[#remaining + 1] = vec2(s.x, s.y) end
    end
    local com = vec2(t.com.x, t.com.y)
    if lost / total < (t.critical or 0.5) and stable(hull2d(remaining), com, t.margin or 0.25) then return nil end
    local bc = brokenCentre(t, broken)
    local dirL = bc and (bc - com) or vec2(0.0, 0.0)
    dirL = (#dirL > 0.01) and (dirL / #dirL) or awayFromBlast(t, blast)
    local r, f = targetBasis(t)
    local base = (t.supports[1] and t.supports[1].z) or 0.0
    local dir = r * dirL.x + f * dirL.y
    local pivot = toWorld(t, vec3(com.x, com.y, base))
    return {
        mode = 'sink', pivot = pivot, dir = vec3(dir.x, dir.y, 0.0), angle = t.tilt or 6.0,
        drop = t.drop or ((t.height or 8.0) * 0.92), duration = fallMs(t, 2.0),
        landing = pivot,
    }
end

-- bridge: every support carries the deck. A destroyed support drops the deck at that end: it turns around the
-- intact support furthest away and its broken end comes down onto the ground (or into the water) below.
local function evaluateSpan(t, broken, blast)
    local intact, lostAny = {}, false
    for i, s in ipairs(t.supports) do
        if broken[i] then lostAny = true else intact[#intact + 1] = s end
    end
    if not lostAny then return nil end
    local r, f = targetBasis(t)
    local bc = brokenCentre(t, broken)
    local drop = t.drop or 8.0
    if #intact == 0 then
        local dirL = awayFromBlast(t, blast)
        local dir = r * dirL.x + f * dirL.y
        local pivot = toWorld(t, vec3(t.com.x, t.com.y, t.supports[1].z or 0.0))
        return {
            mode = 'span', pivot = pivot, dir = vec3(dir.x, dir.y, 0.0), angle = 4.0, drop = drop,
            duration = fallMs(t, 1.0), landing = pivot - vec3(0.0, 0.0, drop),
        }
    end
    local far, fd
    for _, s in ipairs(intact) do
        local d = #(vec2(s.x, s.y) - bc)
        if not fd or d > fd then far, fd = s, d end
    end
    local dirL = bc - vec2(far.x, far.y)
    dirL = (#dirL > 0.01) and (dirL / #dirL) or vec2(1.0, 0.0)
    -- the deck's end beyond the broken support, measured along the fall direction from the pivot
    local len = fd + (t.overhang or 4.0)
    local angle = math.deg(math.asin(math.min(0.92, drop / len)))
    local dir = r * dirL.x + f * dirL.y
    local pivot = toWorld(t, vec3(far.x, far.y, t.deckZ or far.z or 0.0))
    return {
        mode = 'span', pivot = pivot, dir = vec3(dir.x, dir.y, 0.0), angle = angle, drop = t.slide or 0.6,
        duration = fallMs(t, 0.8),
        landing = pivot + vec3(dir.x, dir.y, 0.0) * len - vec3(0.0, 0.0, drop),
    }
end

-- decide whether target t falls after support damage; returns fall data (world space) or nil
local function evaluate(t, broken, blast)
    if t.collapse == 'sink' then return evaluateSink(t, broken, blast) end
    if t.collapse == 'span' then return evaluateSpan(t, broken, blast) end
    local remaining = {}
    for i, s in ipairs(t.supports) do
        if not broken[i] then remaining[#remaining + 1] = vec2(s.x, s.y) end
    end
    local com = vec2(t.com.x, t.com.y)
    local hull = hull2d(remaining)
    if stable(hull, com, t.margin or 0.25) then return nil end
    local pivotL, dirL
    if #hull == 0 then
        -- nothing left: falls away from the blast, over the edge of its feet on that side (around its base centre
        -- its front feet sank up to 2 m into the ground and the port water tower stopped at 63 degrees with its tank
        -- held up in the air by them, 14 Dec 2026)
        local r, f = targetBasis(t)
        local d = vec3(t.coords.x - blast.x, t.coords.y - blast.y, 0.0)
        local dl = vec2(d.x * r.x + d.y * r.y, d.x * f.x + d.y * f.y)
        if #dl < 0.01 then dl = vec2(1.0, 0.0) end
        dirL = dl / #dl
        local reach = 0.0
        for _, s in ipairs(t.supports) do
            reach = math.max(reach, (s.x - com.x) * dirL.x + (s.y - com.y) * dirL.y)
        end
        pivotL = com + dirL * reach
    else
        pivotL = nearestOnHull(hull, com)
        local d = com - pivotL
        if #d < 0.01 then
            -- centre of mass right on the edge: tip towards the broken side
            local bx, by, n = 0.0, 0.0, 0
            for i, s in ipairs(t.supports) do if broken[i] then bx, by, n = bx + s.x, by + s.y, n + 1 end end
            d = (n > 0) and (vec2(bx / n, by / n) - pivotL) or vec2(1.0, 0.0)
            if #d < 0.01 then d = vec2(1.0, 0.0) end
        end
        dirL = d / #d
    end
    local r, f = targetBasis(t)
    local pivot = toWorld(t, vec3(pivotL.x, pivotL.y, t.supports[1].z or 0.0))
    local dir = r * dirL.x + f * dirL.y
    return {
        mode = 'tip', pivot = pivot, dir = vec3(dir.x, dir.y, 0.0),
        angle = t.fallAngle or 88.0, drop = 0.0,
        duration = math.floor(math.max(2.0, math.min(7.0, 0.9 * math.sqrt(t.height or 10.0))) * 1000),
        landing = pivot + vec3(dir.x, dir.y, 0.0) * ((t.height or 10.0) * 0.85),
    }
end

local function targetById(id)
    for _, t in ipairs(Config.Targets) do if t.id == id then return t end end
end

-- ---------------------------------------------------------------- pre-broken structures (shared/frac/*_bake.lua)
-- Their falls were simulated beforehand; the server only picks which baked fall happens and when.
-- zones (bridges): a device drops the part of the deck it is on (the zone it is in, and the next one if it sits on
-- the border); the rest of the bridge stays. collapse / tip (buildings, towers): the support points decide whether it
-- falls, as before, and the direction picks the baked fall.

local function fracOf(t) return t.structure and ABG_FRAC_BAKE and ABG_FRAC_BAKE[t.structure] end

local function toLocal(t, p)
    local r, f = targetBasis(t)
    local d = p - t.coords
    return vec3(d.x * r.x + d.y * r.y, d.x * f.x + d.y * f.y, d.z)
end

-- the zones of a bridge a device at `coords` brings down
local function fracZones(t, fb, coords)
    local l = toLocal(t, coords)
    local box = ABG_STRUCTURES[t.structure].box
    if l.z < box[1].z - 3.0 or l.z > box[2].z + 4.0 then return {} end
    local s = l.x * fb.axis.x + l.y * fb.axis.y
    local w = -l.x * fb.axis.y + l.y * fb.axis.x
    if math.abs(w) > (t.deckHalfWidth or 30.0) then return {} end
    local pad = t.zonePad or 1.5
    local out, nearest, nd = {}, nil, nil
    for _, sc in ipairs(fb.scenarios) do
        if sc.s0 and s >= sc.s0 - pad and s <= sc.s1 + pad then out[#out + 1] = sc end
        if sc.s0 then
            local d = math.max(sc.s0 - s, s - sc.s1, 0.0)
            if not nd or d < nd then nearest, nd = sc, d end
        end
    end
    -- on an abutment or a pier next to the deck: the zone beside it goes
    if #out == 0 and nd and nd <= (t.endReach or 5.0) then out[1] = nearest end
    return out
end

-- the baked fall of a building or tower closest to the direction the support rule chose
local function fracPick(t, fb, fall, broken)
    local lost, total = 0, #t.supports
    for i in ipairs(t.supports) do if broken[i] then lost = lost + 1 end end
    local r, f = targetBasis(t)
    local dl = vec2(fall.dir.x * r.x + fall.dir.y * r.y, fall.dir.x * f.x + fall.dir.y * f.y)
    local best, bd
    for _, sc in ipairs(fb.scenarios) do
        if sc.dir then
            local centre = #(vec2(sc.dir.x, sc.dir.y)) < 0.1
            local score
            if centre then
                score = (lost / total >= (t.straightDown or 0.75)) and 10.0 or -10.0
            else
                score = sc.dir.x * dl.x + sc.dir.y * dl.y
            end
            if not bd or score > bd then best, bd = sc, score end
        end
    end
    return best
end

local function fracFall(t, sc, landingAt)
    local st = Fallen[t.id]
    if not st then
        st = { frac = {}, restoreAt = Config.RestoreAfter > 0 and (os.time() + Config.RestoreAfter) or nil }
        Fallen[t.id] = st
    end
    st.frac[sc.name] = now()
    log('target %s: baked fall %s', t.id, sc.name)
    return { id = t.id, frac = sc.name, duration = math.floor(sc.dur * 1000), elapsed = 0, landing = landingAt }
end

-- sideways only: a device at the foot of a tall target (the water tower's legs are 13 m under its centre) is still on it
local function targetNear(coords)
    for _, t in ipairs(Config.Targets) do
        if #(vec2(coords.x, coords.y) - vec2(t.coords.x, t.coords.y)) <= (t.zone or 20.0) then return t end
    end
end

local function fallForClient(id, f)
    return {
        id = id, mode = f.mode, pivot = f.pivot, dir = f.dir, angle = f.angle, drop = f.drop, duration = f.duration,
        landing = f.landing, elapsed = f.startedAt and (now() - f.startedAt) or 0,
    }
end

local function fallTarget(t, fall)
    fall.startedAt = now()
    fall.restoreAt = Config.RestoreAfter > 0 and (os.time() + Config.RestoreAfter) or nil
    Fallen[t.id] = fall
    log('target %s falls (%s)', t.id, fall.mode or 'tip')
    return fallForClient(t.id, fall)
end

local function restoreTarget(id)
    Fallen[id] = nil
    Broken[id] = nil
    TriggerClientEvent('abg_c4:targetRestore', -1, id)
    log('target %s restored', id)
end

-- ---------------------------------------------------------------- devices

local function countBy(fn)
    local n = 0
    for _, b in pairs(Bombs) do if b.state == 'armed' and fn(b) then n = n + 1 end end
    return n
end

lib.callback.register('abg_c4:plant', function(src, data)
    if type(data) ~= 'table' or type(data.coords) ~= 'vector3' or type(data.rot) ~= 'vector3' then return false, 'failed' end
    local secs = math.floor(tonumber(data.seconds) or 0)
    if secs < Config.Timer.min or secs > Config.Timer.max then return false, 'failed' end
    if (os.time() - (lastPlant[src] or 0)) < Config.PlantCooldown then return false, 'failed' end
    local pc = playerCoords(src)
    if not pc or #(pc - data.coords) > Config.PlaceDistance + 1.5 then return false, 'failed' end
    if countBy(function(b) return b.owner == src end) >= Config.MaxActivePerPlayer then return false, 'tooMany' end
    if countBy(function() return true end) >= Config.MaxActiveTotal then return false, 'tooMany' end
    local t = targetNear(data.coords)
    if t and countBy(function(b) return b.target == t.id end) >= Config.MaxPerTarget then return false, 'targetFull' end
    if exports.ox_inventory:Search(src, 'count', Config.Item) < 1 then return false, 'failed' end
    if not exports.ox_inventory:RemoveItem(src, Config.Item, 1) then return false, 'failed' end

    lastPlant[src] = os.time()
    local id = nextId
    nextId = nextId + 1
    local b = {
        id = id, owner = src, coords = data.coords, rot = data.rot, endsAt = now() + secs * 1000,
        state = 'armed', cut = {}, correct = CABLES_SERVER[math.random(#CABLES_SERVER)], target = t and t.id,
    }
    Bombs[id] = b
    TriggerClientEvent('abg_c4:bombAdd', -1, public(b))
    log('device %d armed by %d for %ds at (%.1f, %.1f, %.1f)%s', id, src, secs, data.coords.x, data.coords.y, data.coords.z,
        t and (' on target ' .. t.id) or '')
    return true
end)

lib.callback.register('abg_c4:cut', function(src, id, colour)
    local b = Bombs[tonumber(id) or -1]
    if not b or b.state ~= 'armed' or type(colour) ~= 'string' or b.cut[colour] then return 'invalid' end
    local valid = false
    for _, c in ipairs(CABLES_SERVER) do if c == colour then valid = true end end
    if not valid then return 'invalid' end
    local pc = playerCoords(src)
    if not pc or #(pc - b.coords) > Config.CutDistance + 0.5 then return 'invalid' end
    b.cut[colour] = true
    if colour == b.correct then
        b.state = 'defused'
        b.removeAt = os.time() + Config.DefusedPickupTime
        TriggerClientEvent('abg_c4:bombUpdate', -1, public(b))
        log('device %d defused by %d', b.id, src)
        return 'defused'
    end
    local left = math.max(0, b.endsAt - now())
    local newLeft = math.min(left, math.max(Config.MinTimeAfterPenalty * 1000, left * Config.WrongWirePenalty))
    b.endsAt = now() + math.floor(newLeft)
    TriggerClientEvent('abg_c4:bombUpdate', -1, public(b))
    log('device %d: wrong cable by %d, %d ms left', b.id, src, math.floor(newLeft))
    return 'wrong'
end)

lib.callback.register('abg_c4:pickup', function(src, id)
    local b = Bombs[tonumber(id) or -1]
    if not b or b.state ~= 'defused' then return false end
    local pc = playerCoords(src)
    if not pc or #(pc - b.coords) > Config.CutDistance + 0.5 then return false end
    if not exports.ox_inventory:CanCarryItem(src, Config.Item, 1) then return false end
    Bombs[b.id] = nil
    TriggerClientEvent('abg_c4:bombRemove', -1, b.id)
    exports.ox_inventory:AddItem(src, Config.Item, 1)
    return true
end)

local function hostFor(coords)
    local best, bd
    for _, p in ipairs(GetPlayers()) do
        local pc = playerCoords(tonumber(p))
        if pc then
            local d = #(pc - coords)
            if d <= Config.Explosion.hostRange and (not bd or d < bd) then best, bd = tonumber(p), d end
        end
    end
    return best
end

-- a burning spot (fire, then smoke). big = a structure fell. delay = ms until it starts.
-- landing = where a fallen structure's top hits the ground: a smaller fire and no smoke column (one column per explosion)
local function addBurn(list, coords, big, delay, landing)
    local cfg = big and Config.Burn.target or Config.Burn.plain
    local s = now() + (delay or 0)
    local burn = { coords = coords, big = big, landing = landing or nil, startAt = s, fireUntil = s + cfg.fire * 1000 }
    burn.smokeUntil = landing and burn.fireUntil or (s + cfg.smoke * 1000)
    Burns[#Burns + 1] = burn
    list[#list + 1] = burn
end

local function burnsForClient(list)
    local t, out = now(), {}
    for _, b in ipairs(list) do
        if b.smokeUntil > t then
            out[#out + 1] = {
                coords = b.coords, big = b.big, landing = b.landing,
                delay = math.max(0, b.startAt - t), fire = b.fireUntil - t, smoke = b.smokeUntil - t,
            }
        end
    end
    return out
end

-- where the top of a falling target hits the ground (same formula as the client's impact)
local function landing(ft)
    if ft.landing then return ft.landing end
    local t = targetById(ft.id)
    return ft.pivot + ft.dir * (((t and t.height) or 10.0) * 0.85)
end

local function addFallBurns(list, falls)
    for _, ft in ipairs(falls) do
        if not ft.frac or ft.landing then addBurn(list, landing(ft), true, 450 + ft.duration, true) end
    end
end

local function detonate(b)
    Bombs[b.id] = nil
    local falls, isTarget = {}, false
    for _, t in ipairs(Config.Targets) do
        local radius = t.supportRadius or Config.Explosion.supportRadius
        local fb = fracOf(t)
        if fb and fb.kind == 'zones' then
            if #(vec2(b.coords.x, b.coords.y) - vec2(t.coords.x, t.coords.y)) <= (t.zone or 20.0) + radius then
                local st = Fallen[t.id]
                for _, sc in ipairs(fracZones(t, fb, b.coords)) do
                    if not (st and st.frac[sc.name]) then
                        falls[#falls + 1] = fracFall(t, sc, nil)
                        isTarget = true
                        st = Fallen[t.id]
                    end
                end
            end
        -- sideways only: the centre of a tall building is far above its foot (the FIB tower: 107 m); every support
        -- point checks its own height below
        elseif not Fallen[t.id] and #(vec2(b.coords.x, b.coords.y) - vec2(t.coords.x, t.coords.y)) <= (t.zone or 20.0) + radius then
            local broken = Broken[t.id] or {}
            local hit = false
            for i, s in ipairs(t.supports) do
                local w = toWorld(t, s)
                local side = #(vec2(w.x, w.y) - vec2(b.coords.x, b.coords.y))
                local up = math.abs(b.coords.z - w.z)
                if not broken[i] and side <= radius and up <= (t.supportHeight or Config.Explosion.supportHeight) then
                    broken[i] = true
                    hit = true
                end
            end
            Broken[t.id] = broken
            if hit then
                isTarget = true
                local fall = evaluate(t, broken, b.coords)
                if fall and fb then
                    local sc = fracPick(t, fb, fall, broken)
                    if sc then falls[#falls + 1] = fracFall(t, sc, fall.landing) end
                elseif fall then
                    falls[#falls + 1] = fallTarget(t, fall)
                end
            end
        end
    end
    local burns = {}
    addBurn(burns, b.coords, #falls > 0, 0)
    addFallBurns(burns, falls)
    TriggerClientEvent('abg_c4:detonate', -1, {
        id = b.id, coords = b.coords, host = hostFor(b.coords), falls = falls, targetHit = isTarget,
        burns = burnsForClient(burns),
    })
    log('device %d exploded%s', b.id, #falls > 0 and (' - ' .. #falls .. ' target(s) fell') or '')
end

CreateThread(function()
    while true do
        Wait(100)
        local t = now()
        for _, b in pairs(Bombs) do
            if b.state == 'armed' and t >= b.endsAt then
                detonate(b)
            elseif b.state == 'defused' and os.time() >= (b.removeAt or 0) then
                Bombs[b.id] = nil
                TriggerClientEvent('abg_c4:bombRemove', -1, b.id)
            end
        end
        local ot = os.time()
        for id, f in pairs(Fallen) do
            if f.restoreAt and ot >= f.restoreAt then restoreTarget(id) end
        end
        for i = #Burns, 1, -1 do if t >= Burns[i].smokeUntil then table.remove(Burns, i) end end
    end
end)

-- late joiners and resource restarts: everything a client needs to draw the current world
lib.callback.register('abg_c4:snapshot', function()
    local bombs = {}
    for _, b in pairs(Bombs) do bombs[#bombs + 1] = public(b) end
    local falls = {}
    for id, f in pairs(Fallen) do
        if f.frac then
            local t = targetById(id)
            local fb = t and fracOf(t)
            for name, at in pairs(f.frac) do
                local dur = 0
                for _, sc in ipairs(fb and fb.scenarios or {}) do if sc.name == name then dur = sc.dur end end
                falls[#falls + 1] = { id = id, frac = name, duration = math.floor(dur * 1000), elapsed = now() - at }
            end
        else
            falls[#falls + 1] = fallForClient(id, f)
        end
    end
    return { bombs = bombs, falls = falls, burns = burnsForClient(Burns) }
end)

AddEventHandler('playerDropped', function()
    lastPlant[source] = nil
end)

-- ---------------------------------------------------------------- admin commands: only the ACE group Config.AdminGroup (shared/config.lua) can run them

lib.addCommand('c4give', {
    help = 'abg_c4: give C4 items',
    params = {
        { name = 'count', type = 'number', help = 'how many (default 1)', optional = true },
        { name = 'target', type = 'playerId', help = 'player id (default: you)', optional = true },
    },
    restricted = Config.AdminGroup,
}, function(src, args)
    local target = args.target or src
    local n = math.max(1, math.min(20, math.floor(args.count or 1)))
    exports.ox_inventory:AddItem(target, Config.Item, n)
    log('admin %d gave %d x %s to %d', src, n, Config.Item, target)
end)

lib.addCommand('c4targets', { help = 'abg_c4: list targets', restricted = Config.AdminGroup }, function(src)
    for _, t in ipairs(Config.Targets) do
        local s = Fallen[t.id] and 'fallen' or 'standing'
        TriggerClientEvent('chat:addMessage', src, { args = { 'abg_c4', ('%s  %s  %s  (%.0f, %.0f, %.0f)'):format(t.id, t.label, s, t.coords.x, t.coords.y, t.coords.z) } })
    end
end)

lib.addCommand('c4tp', {
    help = 'abg_c4: teleport near a target',
    params = {
        { name = 'id', type = 'string', help = 'target id' },
        { name = 'support', type = 'number', help = 'next to this support point (default 1)', optional = true },
    },
    restricted = Config.AdminGroup,
}, function(src, args)
    local t = targetById(args.id)
    if t then TriggerClientEvent('abg_c4:tpTarget', src, t.id, args.support) end
end)

lib.addCommand('c4reset', {
    help = 'abg_c4: stand a target up again', params = { { name = 'id', type = 'string', help = 'target id or all' } }, restricted = Config.AdminGroup,
}, function(_, args)
    if args.id == 'all' then
        for id in pairs(Fallen) do restoreTarget(id) end
        Broken = {}
    elseif targetById(args.id) then
        restoreTarget(args.id)
    end
end)

lib.addCommand('c4fall', {
    help = 'abg_c4: test - make a target fall now', restricted = Config.AdminGroup,
    params = {
        { name = 'id', type = 'string', help = 'target id' },
        { name = 'support', type = 'number', help = 'only this support point is destroyed (default: all, 0 = all)', optional = true },
        { name = 'clean', type = 'number', help = '1 = only the collapse: no explosion, no fire (to watch it)', optional = true },
    },
}, function(src, args)
    local t = targetById(args.id)
    if not t then return end
    local fb = fracOf(t)
    if fb and fb.kind == 'zones' then
        -- support = zone number (default: the middle one)
        local sc = fb.scenarios[math.floor(args.support or 0)] or fb.scenarios[math.ceil(#fb.scenarios / 2)]
        if Fallen[t.id] and Fallen[t.id].frac[sc.name] then return end
        local ft = fracFall(t, sc, nil)
        -- on the deck in the middle of the zone (deckZ: the deck's height over the structure's origin)
        local blast = toWorld(t, fb.axis * ((sc.s0 + sc.s1) / 2)) + vec3(0.0, 0.0, (t.deckZ or 2.5) + 0.5)
        local burns = {}
        if args.clean ~= 1 then addBurn(burns, blast, true, 0) end
        TriggerClientEvent('abg_c4:detonate', -1, {
            id = -1, coords = blast, host = hostFor(blast), falls = { ft }, targetHit = true, clean = (args.clean == 1) or nil,
            burns = burnsForClient(burns),
        })
        return
    end
    if Fallen[t.id] then return end
    local broken = {}
    local only = (args.support and args.support > 0) and args.support or nil
    for i in ipairs(t.supports) do if not only or only == i then broken[i] = true end end
    local s = t.supports[only or 1] or t.supports[1]
    local blast = toWorld(t, s) + vec3(1.0, 0.0, 0.0)
    local fall = evaluate(t, broken, blast)
    if not fall then return log('c4fall: %s still stands with support %s gone', t.id, tostring(args.support)) end
    local ft
    if fb then
        local sc = fracPick(t, fb, fall, broken)
        if not sc then return end
        ft = fracFall(t, sc, fall.landing)
    else
        ft = fallTarget(t, fall)
    end
    local burns = {}
    local clean = args.clean == 1
    if not clean then
        addBurn(burns, blast, true, 0)
        addFallBurns(burns, { ft })
    end
    TriggerClientEvent('abg_c4:detonate', -1, {
        id = -1, coords = blast, host = hostFor(blast), falls = { ft }, targetHit = true, clean = clean or nil,
        burns = burnsForClient(burns),
    })
end)

lib.addCommand('c4view', {
    help = 'abg_c4: test camera - view the newest fire/smoke from N metres (0 = off)',
    params = { { name = 'dist', type = 'number', help = 'metres' } }, restricted = Config.AdminGroup,
}, function(src, args)
    TriggerClientEvent('abg_c4:viewSmoke', src, args.dist)
end)

lib.addCommand('c4watch', {
    help = 'abg_c4: test camera - watch a target from N metres (0 = off)', restricted = Config.AdminGroup,
    params = {
        { name = 'id', type = 'string', help = 'target id' },
        { name = 'dist', type = 'number', help = 'metres (0 = off)' },
        { name = 'angle', type = 'number', help = 'degrees around the target (default 200)', optional = true },
        { name = 'up', type = 'number', help = 'height as a part of the distance (default 0.3)', optional = true },
        { name = 'along', type = 'number', help = 'look this many metres along the target (optional)', optional = true },
        { name = 'side', type = 'number', help = 'look this many metres to its right (optional)', optional = true },
        { name = 'lift', type = 'number', help = 'look this many metres higher (optional)', optional = true },
    },
}, function(src, args)
    TriggerClientEvent('abg_c4:watchTarget', src, args.id, args.dist, args.angle, args.up, args.along, args.side, args.lift)
end)

lib.addCommand('c4float', {
    help = 'abg_c4: test - list objects around a target with a gap under them (F8 console)', restricted = Config.AdminGroup,
    params = {
        { name = 'id', type = 'string', help = 'target id' },
        { name = 'radius', type = 'number', help = 'metres (default 90)', optional = true },
        { name = 'all', type = 'number', help = '1 = list every object on screen instead', optional = true },
    },
}, function(src, args)
    TriggerClientEvent('abg_c4:floatCheck', src, args.id, args.radius, args.all == 1)
end)

lib.addCommand('c4holes', {
    help = 'abg_c4: test - where under a structure the map has no collision (F8 console)', restricted = Config.AdminGroup,
    params = {
        { name = 'id', type = 'string', help = 'target id' },
        { name = 'step', type = 'number', help = 'metres between rays (default 2)', optional = true },
        { name = 'all', type = 'number', help = '1 = objects count too: only points with nothing at all under them', optional = true },
        { name = 'dump', type = 'number', help = '1 = also the height hit at every point (for source/tools/floor_patch.py)', optional = true },
    },
}, function(src, args)
    TriggerClientEvent('abg_c4:holes', src, args.id, args.step, args.all == 1, args.dump == 1)
end)

lib.addCommand('c4probe', {
    help = 'abg_c4: test - what is at a point of the screen (F8 console)', restricted = Config.AdminGroup,
    params = {
        { name = 'x', type = 'number', help = '0 (left) to 1 (right)' },
        { name = 'y', type = 'number', help = '0 (top) to 1 (bottom)' },
    },
}, function(src, args)
    TriggerClientEvent('abg_c4:probe', src, args.x, args.y)
end)

lib.addCommand('c4col', {
    help = 'abg_c4: test - the collision layers around a spot (F8 console)', restricted = Config.AdminGroup,
    params = {
        { name = 'x', type = 'number' }, { name = 'y', type = 'number' }, { name = 'z', type = 'number' },
        { name = 'r', type = 'number', help = 'half-size of the square, m' },
    },
}, function(src, args)
    TriggerClientEvent('abg_c4:collisionScan', src, args.x, args.y, args.z, args.r)
end)

lib.addCommand('c4look', { help = 'abg_c4: test camera - look at the nearest device (toggle)', restricted = Config.AdminGroup }, function(src)
    TriggerClientEvent('abg_c4:lookBomb', src)
end)

lib.addCommand('c4clear', { help = 'abg_c4: remove every device', restricted = Config.AdminGroup }, function()
    for id in pairs(Bombs) do
        Bombs[id] = nil
        TriggerClientEvent('abg_c4:bombRemove', -1, id)
    end
end)

CABLES_SERVER = { 'red', 'white', 'yellow', 'blue' }
math.randomseed(os.time())
