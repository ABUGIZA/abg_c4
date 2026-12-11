-- Armed devices, explosions, smoke and falling targets as this client sees them.
-- The server sends positions, remaining times and results; everything here is drawn locally.

local Bombs = {}          -- id -> { data, endsAt (local ms), dev, zone, nextBeep }
local Fallen = {}         -- target id -> { obj, rubble = {} }
local Burns = {}          -- burning spots: { id, coords, size, startAt, fireLen, fireEnd, smokeEnd (local ms), smokeFx, fireFx, heat }
local busyCut = false
local myServerId = GetPlayerServerId(PlayerId())

local function targetById(id)
    for _, t in ipairs(Config.Targets) do if t.id == id then return t end end
end

local function fmt(ms)
    local s = math.max(0, math.ceil(ms / 1000))
    return ('%02d:%02d'):format(math.min(99, s // 60), s % 60)
end

local function pedCoords() return GetEntityCoords(PlayerPedId()) end

-- ---------------------------------------------------------------- devices

local function removeVisual(b)
    if b.dev then b.dev:delete() end
    b.dev = nil
end

local function spawnVisual(b)
    b.dev = Assembly.new(b.data.coords, b.data.rot, { cut = b.data.cut })
    if not b.dev then return end
    b.dev:setLights(b.data.state == 'armed')
end

-- ---------------------------------------------------------------- wires: cut on the device itself (no menu)
-- Near a device: E. The player kneels, the view goes close to the wires, the mouse points at a cable (it gets an
-- outline), left click brings a pair of pliers to that cable and cuts it. The server decides what the cut does.

local PLIERS = { `prop_tool_pliers`, `prop_cs_scissors` }
local KNEEL = { dict = 'amb@medic@standing@kneel@base', clip = 'base' }
local PICKUP = { dict = 'pickup_object', clip = 'pickup_low', time = 900 }
local hintShown

local function showHint(text)
    if text == hintShown then return end
    if text then lib.showTextUI(text, { position = 'right-center' }) else lib.hideTextUI() end
    hintShown = text
end

local function loadDict(dict)
    RequestAnimDict(dict)
    local t = GetGameTimer() + 3000
    while not HasAnimDictLoaded(dict) and GetGameTimer() < t do Wait(0) end
    return HasAnimDictLoaded(dict)
end

-- distance on screen (corrected for the aspect ratio) from point p to the segment a-b
local function segDist(px, py, ax, ay, bx, by, ar)
    px, ax, bx = px * ar, ax * ar, bx * ar
    local dx, dy = bx - ax, by - ay
    local l2 = dx * dx + dy * dy
    local t = l2 > 0 and math.max(0.0, math.min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2)) or 0.0
    local qx, qy = ax + dx * t - px, ay + dy * t - py
    return math.sqrt(qx * qx + qy * qy)
end

-- the intact cable drawn under the mouse pointer (its real path on the model, projected to the screen)
local function cableUnderCursor(b, cx, cy)
    local ar = GetAspectRatio(false)
    local best, bd
    for _, c in ipairs(CABLES) do
        if not b.data.cut[c] then
            local prev
            for _, lp in ipairs(ABG_CABLE_PATHS[c]) do
                local w = GetOffsetFromEntityInWorldCoords(b.dev.body, lp.x, lp.y, lp.z)
                local ok, sx, sy = GetScreenCoordFromWorldCoord(w.x, w.y, w.z)
                local cur = ok and { sx, sy } or nil
                if cur and prev then
                    local d = segDist(cx, cy, prev[1], prev[2], cur[1], cur[2], ar)
                    if not bd or d < bd then best, bd = c, d end
                end
                prev = cur
            end
        end
    end
    if bd and bd < 0.03 then return best end
end

local function outline(b, colour, on)
    local e = b.dev and colour and b.dev.parts[colour]
    if e and DoesEntityExist(e) then SetEntityDrawOutline(e, on) end
end

-- the pliers come in from the side, close on the cable's middle, then go away. returns the server's answer
local function pliersCut(b, colour)
    local body = b.dev.body
    local mid = ABG_PROP.cables[colour].pos
    local model
    for _, m in ipairs(PLIERS) do if IsModelInCdimage(m) then model = m; break end end
    local obj
    if model and LoadModel(model) then
        local p0 = GetOffsetFromEntityInWorldCoords(body, mid.x + 0.16, mid.y - 0.10, mid.z + 0.14)
        obj = CreateObjectNoOffset(model, p0.x, p0.y, p0.z, false, false, false)
        SetEntityCollision(obj, false, false)
        SetModelAsNoLongerNeeded(model)
        local r = GetEntityRotation(body, 2)
        SetEntityRotation(obj, r.x, r.y, r.z + 60.0, 2, true)
    end
    local function moveTo(lp, ms)
        if not obj then Wait(ms) return end
        local from = GetEntityCoords(obj)
        local to = GetOffsetFromEntityInWorldCoords(body, lp.x, lp.y, lp.z)
        local t0 = GetGameTimer()
        while GetGameTimer() - t0 < ms do
            local k = (GetGameTimer() - t0) / ms
            k = k * k * (3.0 - 2.0 * k)
            local p = from + (to - from) * k
            SetEntityCoordsNoOffset(obj, p.x, p.y, p.z, false, false, false)
            Wait(0)
        end
    end
    moveTo(vec3(mid.x, mid.y, mid.z + 0.012), math.floor(Config.CutTime * 0.65))
    Wait(math.floor(Config.CutTime * 0.15))
    PlayLocalSound('snip.ogg', 0.8)
    local res = lib.callback.await('abg_c4:cut', false, b.data.id, colour)
    Wait(math.floor(Config.CutTime * 0.1))
    moveTo(vec3(mid.x + 0.20, mid.y - 0.14, mid.z + 0.18), math.floor(Config.CutTime * 0.4))
    if obj and DoesEntityExist(obj) then DeleteEntity(obj) end
    return res
end

local function defuse(b)
    if busyCut or not b.dev then return end
    busyCut = true
    showHint(nil)
    local ped = PlayerPedId()
    local c = GetEntityCoords(b.dev.body)
    TaskTurnPedToFaceCoord(ped, c.x, c.y, c.z, 500)
    Wait(500)
    if loadDict(KNEEL.dict) then TaskPlayAnim(ped, KNEEL.dict, KNEEL.clip, 3.0, -3.0, -1, 1, 0.0, false, false, false) end
    SetEntityDrawOutlineColor(255, 255, 255, 255)
    SetEntityDrawOutlineShader(1)
    local v = CLOSE_VIEWS.wires
    local cam = EntityCam(b.dev.body, v[1], v[2], v[3])
    local hovered, cutting, shownName
    while true do
        DisableAllControlActions(0)
        SetMouseCursorActiveThisFrame()
        SetEntityLocallyInvisible(ped)                       -- the close view sits where the player's arms are
        if Bombs[b.data.id] ~= b or not b.dev or b.data.state ~= 'armed' or IsEntityDead(ped) then break end
        if not cutting then
            local h = cableUnderCursor(b, GetDisabledControlNormal(0, 239), GetDisabledControlNormal(0, 240))
            if h ~= hovered then
                outline(b, hovered, false)
                hovered = h
                outline(b, hovered, true)
            end
            local name = hovered and Config.Text.cableNames[hovered] or nil
            if name ~= shownName then
                lib.showTextUI((name and (name .. '  \n') or '') .. Config.Text.defuseHelp, { position = 'right-center' })
                shownName = name
            end
            -- (released too: a very short click can press and release within one frame and the press is missed)
            if hovered and (IsDisabledControlJustPressed(0, 24) or IsDisabledControlJustReleased(0, 24)) then
                cutting = true
                local colour = hovered
                outline(b, colour, false)
                CreateThread(function()
                    local res = pliersCut(b, colour)
                    if res == 'defused' then
                        lib.notify({ description = Config.Text.defused, type = 'success' })
                    elseif res == 'wrong' then
                        lib.notify({ description = Config.Text.wrong, type = 'error' })
                    end
                    hovered, cutting = nil, false
                end)
            elseif IsDisabledControlJustPressed(0, 194) or IsDisabledControlJustPressed(0, 202) or IsDisabledControlJustPressed(0, 25) then
                break                                        -- Backspace / Esc / right click: back
            end
        end
        Wait(0)
    end
    -- the player stays hidden as long as the close view (and its ease back) is on screen: after the device was
    -- defused the loop above ends at once, and the kneeling arm showed up in front of the camera (seen in game)
    local function keepHidden(ms, cond)
        local t = GetGameTimer() + ms
        while (cond and cond()) or (not cond and GetGameTimer() < t) do
            DisableAllControlActions(0)
            SetEntityLocallyInvisible(ped)
            Wait(0)
        end
    end
    keepHidden(0, function() return cutting end)
    outline(b, hovered, false)
    lib.hideTextUI()
    hintShown = nil
    if b.data.state == 'defused' then keepHidden(600) end
    EndCam(cam, true)
    keepHidden(400)
    StopAnimTask(ped, KNEEL.dict, KNEEL.clip, 2.0)
    busyCut = false
end

local function pickup(b)
    if busyCut then return end
    busyCut = true
    showHint(nil)
    local ped = PlayerPedId()
    local c = b.data.coords
    TaskTurnPedToFaceCoord(ped, c.x, c.y, c.z, 400)
    Wait(400)
    if loadDict(PICKUP.dict) then TaskPlayAnim(ped, PICKUP.dict, PICKUP.clip, 4.0, -4.0, PICKUP.time, 0, 0.0, false, false, false) end
    Wait(math.floor(PICKUP.time * 0.6))
    if lib.callback.await('abg_c4:pickup', false, b.data.id) then PlayLocalSound(Config.ArmSound.file, 0.4) end
    Wait(math.floor(PICKUP.time * 0.4))
    busyCut = false
end

-- the nearest device within reach: a small key hint, E looks at its wires (armed) or picks it up (defused)
CreateThread(function()
    while true do
        local sleep = 300
        local ped = PlayerPedId()
        local near
        if busyCut or C4CarryBusy() then
            hintShown = nil                                  -- that script owns the text box now
        elseif not IsPedInAnyVehicle(ped, false) and not IsEntityDead(ped) then
            local pc, nd = GetEntityCoords(ped), nil
            for _, b in pairs(Bombs) do
                if b.dev then
                    local d = #(pc - b.data.coords)
                    if d < Config.InspectDistance and (not nd or d < nd) then near, nd = b, d end
                end
            end
        end
        if near then
            sleep = 0
            showHint(near.data.state == 'armed' and Config.Text.inspect or Config.Text.pickupHint)
            if IsControlJustPressed(0, 38) then
                local b = near
                showHint(nil)
                if b.data.state == 'armed' then CreateThread(function() defuse(b) end) else CreateThread(function() pickup(b) end) end
                Wait(300)
            end
        elseif hintShown then
            showHint(nil)
        end
        Wait(sleep)
    end
end)

local function upsert(data)
    local b = Bombs[data.id]
    if not b then
        b = { data = data, nextBeep = 0 }
        Bombs[data.id] = b
    else
        local old = b.data
        b.data = data
        if b.dev then
            for _, c in ipairs(CABLES) do
                if (data.cut[c] or false) ~= (old.cut[c] or false) then b.dev:setCut(c, data.cut[c] or false) end
            end
            b.dev:setLights(data.state == 'armed')
        end
    end
    b.endsAt = GetGameTimer() + (data.left or 0)
end

RegisterNetEvent('abg_c4:bombAdd', upsert)
RegisterNetEvent('abg_c4:bombUpdate', upsert)

RegisterNetEvent('abg_c4:bombRemove', function(id)
    local b = Bombs[id]
    if b then removeVisual(b) end
    Bombs[id] = nil
end)

-- spawn/despawn by distance, digits, beeps, blinking indicator
CreateThread(function()
    while true do
        local now = GetGameTimer()
        local pc = pedCoords()
        for _, b in pairs(Bombs) do
            local d = #(pc - b.data.coords)
            if d < Config.StreamDistance and not b.dev then
                spawnVisual(b)
            elseif d > Config.StreamDistance + 15.0 and b.dev then
                removeVisual(b)
            end
            if b.dev and b.data.state == 'armed' then
                local left = b.endsAt - now
                if d < Config.DetailDistance then b.dev:setText(fmt(left)) end
                if now >= b.nextBeep then
                    local secs = left / 1000
                    local gap = (secs <= Config.Beep.fasterBelow and 250) or (secs <= Config.Beep.fastBelow and 500) or 1000
                    b.nextBeep = now + gap
                    b.blinkOff = now + math.min(140, gap // 2)
                    b.dev:blink(true)
                    if d < Config.Beep.range then
                        PlayLocalSound(Config.Beep.file, Config.Beep.volume * (1.0 - d / Config.Beep.range))
                    end
                elseif b.blinkOff and now >= b.blinkOff then
                    b.dev:blink(false)
                    b.blinkOff = nil
                end
            end
        end
        Wait(25)
    end
end)

-- ---------------------------------------------------------------- fire and smoke (Config.Burn)

local burnSeq = 0

local function loadPtfx(asset)
    if HasNamedPtfxAssetLoaded(asset) then return true end
    RequestNamedPtfxAsset(asset)
    local t = GetGameTimer() + 3000
    while not HasNamedPtfxAssetLoaded(asset) and GetGameTimer() < t do Wait(0) end
    return HasNamedPtfxAssetLoaded(asset)
end

local function startLayer(l, base, size, far)
    if not loadPtfx(l.asset) then return nil end
    local p = base + l.offset * size
    UseParticleFxAssetNextCall(l.asset)
    local fx = StartParticleFxLoopedAtCoord(l.name, p.x, p.y, p.z, 0.0, 0.0, 0.0, l.scale * size, false, false, false, false)
    if not fx or fx == 0 then return nil end
    SetParticleFxLoopedFarClipDist(fx, far)
    return fx
end

local function stopLayers(list)
    for i, fx in pairs(list) do
        StopParticleFxLooped(fx, false)
        list[i] = nil
    end
end

-- flames burn on the ground under the blast (a device on a wall or a leg sets the ground below it on fire)
local function groundUnder(c)
    local ok, z = GetGroundZFor_3dCoord(c.x, c.y, c.z + 1.0, false)
    if ok and c.z - z < 5.0 and c.z - z > -1.5 then return vec3(c.x, c.y, z) end
    return c
end

-- solid ground under the spot (terrain), or open space below it (bridge deck, roof)?
-- The smoke plume hides its own tall fire pillar about 20 m under the spot. On a slope (a canal bank, a hillside,
-- the edge of a roof) the ground beside the spot is much lower and that pillar comes out of it as a wall of flames,
-- so the spot also needs ground at about the same height all around it.
local function solidBelow(c, size)
    local h = StartExpensiveSynchronousShapeTestLosProbe(c.x, c.y, c.z - 0.6, c.x, c.y, c.z - 15.0, 1, 0, 7)
    local _, hit = GetShapeTestResult(h)
    if hit == 1 then return false end
    local r = 8.0 * (size or 1.0)
    for i = 0, 7 do
        local a = i * math.pi / 4
        local x, y = c.x + math.cos(a) * r, c.y + math.sin(a) * r
        local ok, z = GetGroundZFor_3dCoord(x, y, c.z + 3.0, false)
        -- 1.5 m: the Vespucci canal water is only 2.8 m under the road beside it (a 3 m limit missed it in game)
        if ok and c.z - z > 1.5 then return false end
    end
    return true
end

-- ground position and smoke kind need the world's collision around the spot: worked out once the player is near
local function settleBurn(b)
    if b.settled or b.dist > 300.0 then return end
    b.settled = true
    -- (once it followed a fallen floor down it stays on what the ray found - the rubble is an object the ground test
    -- does not see, and the ground under it would put the fire inside the pile)
    local c = b.dropped and b.raw or groundUnder(b.raw)
    local sink = solidBelow(c, b.size)
    if #(c - b.coords) > 0.5 or sink ~= b.sink then
        stopLayers(b.smokeFx)
        stopLayers(b.fireFx)
        b.coords, b.sink = c, sink
    end
end

-- the floor under a burning spot fell away (a bridge deck, broken chunks): the fire follows it down onto what is
-- below now - the rubble or the ground - instead of burning in the air where the deck was (seen 11 Dec, Vinewood)
local function dropBurn(b)
    local c = b.coords
    local h = StartExpensiveSynchronousShapeTestLosProbe(c.x, c.y, c.z + 0.3, c.x, c.y, c.z - 90.0, 1 + 16, 0, 7)
    local _, hit, at = GetShapeTestResult(h)
    if (hit == 1 or hit == true) and c.z - at.z > 1.5 then
        stopLayers(b.smokeFx)
        stopLayers(b.fireFx)
        b.raw = vec3(at.x, at.y, at.z + 0.1)
        b.coords, b.settled, b.dropped = b.raw, false, true
    end
end

-- b: { coords, big, delay, fire, smoke } with times in ms from now (sent by the server)
local function addBurn(b)
    burnSeq = burnSeq + 1
    local now = GetGameTimer()
    local cfg = b.big and Config.Burn.target or Config.Burn.plain
    local burn = {
        id = 'burn' .. burnSeq, raw = b.coords, coords = b.coords, sink = true, deep = 0.0,
        size = cfg.size * (b.landing and 0.75 or 1.0), noSmoke = b.landing,
        startAt = now + (b.delay or 0), fireLen = cfg.fire * 1000, fireEnd = now + b.fire, smokeEnd = now + b.smoke,
        smokeFx = {}, fireFx = {}, heat = 0.0, dist = 1e9, seed = burnSeq * 1.37,
    }
    Burns[#Burns + 1] = burn
end

-- A building that drops into its footprint takes its floor down with it (taco shop 10 m, church 21 m), and the sunk
-- pieces are objects the ground test does not see. The plume's fire pillar, hidden under the old floor, would then
-- stand out of the hole as a wall of flames for the whole smoke time. So every burning spot next to it (also one from
-- an earlier device that did not bring it down) restarts its smoke that much deeper.
local function lowerBurnsAt(t)
    if t.collapse ~= 'sink' or not t.drop or IsFracTarget(t) then return end   -- (a pre-broken one keeps its floor)
    for _, b in ipairs(Burns) do
        if b.deep < t.drop and #(b.raw - t.coords) <= (t.zone or 20.0) then
            b.deep = t.drop
            stopLayers(b.smokeFx)
        end
    end
end

local function stopBurn(b)
    stopLayers(b.smokeFx)
    stopLayers(b.fireFx)
    if b.sound then SendNUIMessage({ type = 'stop', id = b.id }) end
    b.sound, b.heat = nil, 0.0
end

-- start/stop the particles by distance and time; nearest spots first, at most Config.Burn.maxDrawn
CreateThread(function()
    local C = Config.Burn
    while true do
        local now, pc = GetGameTimer(), pedCoords()
        local active = {}
        for i = #Burns, 1, -1 do
            local b = Burns[i]
            if now >= b.smokeEnd then
                stopBurn(b)
                table.remove(Burns, i)
            elseif now >= b.startAt then
                b.dist = #(pc - b.coords)
                active[#active + 1] = b
            end
        end
        table.sort(active, function(x, y) return x.dist < y.dist end)
        for rank, b in ipairs(active) do
            -- while what fell is still coming down, look for the floor again every second, later every 5 s
            if b.dist <= 300.0 and now >= (b.nextDrop or 0) then
                b.nextDrop = now + ((now - b.startAt < 30000) and 1000 or 5000)
                dropBurn(b)
            end
            settleBurn(b)
            local near = rank <= C.maxDrawn
            local drawSmoke = near and not b.noSmoke and b.dist <= C.smokeDistance
            local drawFire = near and b.dist <= C.fireDistance
            for i, l in ipairs(b.sink and C.smoke or C.smokeRaised) do
                if drawSmoke and not b.smokeFx[i] then
                    local base = b.sink and (b.coords - vec3(0.0, 0.0, b.deep)) or b.coords
                    b.smokeFx[i] = startLayer(l, base, b.size, C.smokeDistance)
                elseif not drawSmoke and b.smokeFx[i] then
                    StopParticleFxLooped(b.smokeFx[i], false)
                    b.smokeFx[i] = nil
                end
            end
            local burning = 0
            for i, l in ipairs(C.fire) do
                local alive = now < b.fireEnd - b.fireLen * (1.0 - (l.life or 1.0))
                if alive then burning = burning + 1 end
                if drawFire and alive and not b.fireFx[i] then
                    b.fireFx[i] = startLayer(l, b.coords, b.size, C.fireDistance)
                elseif (not drawFire or not alive) and b.fireFx[i] then
                    StopParticleFxLooped(b.fireFx[i], false)
                    b.fireFx[i] = nil
                end
            end
            b.heat = drawFire and (burning / #C.fire) or 0.0
            local s = C.sound
            if b.heat > 0 and b.dist < s.range then
                local k = 1.0 - b.dist / s.range
                SendNUIMessage({ type = 'loop', id = b.id, file = s.file, volume = s.volume * (0.4 + 0.6 * b.heat) * k * k })
                b.sound = true
            elseif b.sound then
                SendNUIMessage({ type = 'stop', id = b.id })
                b.sound = nil
            end
        end
        Wait(250)
    end
end)

-- flickering orange light from the flames (lights the ground, walls and the smoke at night)
CreateThread(function()
    local g = Config.Burn.glow
    while true do
        local any = false
        local t = GetGameTimer() / 1000.0
        for _, b in ipairs(Burns) do
            if b.heat > 0 then
                any = true
                local seed = b.seed
                local f = 0.72 + 0.14 * math.sin(t * 9.1 + seed) + 0.09 * math.sin(t * 23.7 + seed * 2.0) + 0.05 * math.sin(t * 51.3)
                local c = b.coords
                DrawLightWithRange(c.x, c.y, c.z + 1.4 * b.size, 255, 118 + math.floor(30 * f), 38, g.range * b.size, g.intensity * f * (0.35 + 0.65 * b.heat))
            end
        end
        Wait(any and 0 or 300)
    end
end)

-- ---------------------------------------------------------------- explosions

local function flash(coords)
    local f = Config.Explosion.flash
    CreateThread(function()
        local stop = GetGameTimer() + f.time
        while GetGameTimer() < stop do
            local k = (stop - GetGameTimer()) / f.time
            DrawLightWithRange(coords.x, coords.y, coords.z + 1.5, 255, 170, 90, f.range, f.intensity * k)
            Wait(0)
        end
    end)
end

local function debris(coords)
    local cfg = Config.Explosion.debris
    local models = {}
    for _, m in ipairs(cfg.models) do if IsModelInCdimage(m) then models[#models + 1] = m end end
    if #models == 0 then return end
    CreateThread(function()
        local list = {}
        for i = 1, cfg.count do
            local m = models[(i - 1) % #models + 1]
            if LoadModel(m) then
                local o = CreateObject(m, coords.x, coords.y, coords.z + 0.6, false, false, false)
                SetEntityCollision(o, true, true)
                ActivatePhysics(o)
                local a = math.random() * math.pi * 2
                local sp = 6.0 + math.random() * 8.0
                SetEntityVelocity(o, math.cos(a) * sp, math.sin(a) * sp, 8.0 + math.random() * 10.0)
                list[#list + 1] = o
                SetModelAsNoLongerNeeded(m)
            end
        end
        Wait(cfg.life * 1000)
        for _, o in ipairs(list) do if DoesEntityExist(o) then DeleteEntity(o) end end
    end)
end

local function explode(d)
    local c = d.coords
    local dist = #(pedCoords() - c)
    if d.host == myServerId then
        for _, l in ipairs(Config.Explosion.layers) do
            CreateThread(function()
                Wait(l[2])
                AddExplosion(c.x, c.y, c.z + l[3], l[1], l[4], true, false, l[5])
            end)
        end
    end
    if dist < 600.0 then flash(c) end
    if dist < Config.Explosion.shakeRange then
        ShakeGameplayCam('LARGE_EXPLOSION_SHAKE', 1.4 * (1.0 - dist / Config.Explosion.shakeRange))
    end
    if dist < 120.0 then debris(c) end
end

-- ---------------------------------------------------------------- falling targets

local function rotate(v, k, a)             -- Rodrigues: rotate v around unit axis k by angle a (radians)
    local c, s = math.cos(a), math.sin(a)
    local kv = vec3(k.y * v.z - k.z * v.y, k.z * v.x - k.x * v.z, k.x * v.y - k.y * v.x)
    local kd = k.x * v.x + k.y * v.y + k.z * v.z
    return v * c + kv * s + k * (kd * (1.0 - c))
end

local function hideMap(t)
    CreateModelHide(t.coords.x, t.coords.y, t.coords.z, 4.0, t.model, true)
    for _, m in ipairs(t.lods or {}) do CreateModelHide(t.coords.x, t.coords.y, t.coords.z, 6.0, m, true) end
end

local function showMap(t)
    RemoveModelHide(t.coords.x, t.coords.y, t.coords.z, 4.0, t.model, false)
    for _, m in ipairs(t.lods or {}) do RemoveModelHide(t.coords.x, t.coords.y, t.coords.z, 6.0, m, false) end
end

local function restoreTarget(id)
    local f = Fallen[id]
    local st = targetById(id)
    if st and IsStructureTarget(st) then
        Fallen[id] = nil
        StructRestore(st)
        return
    end
    if f then
        if f.obj and DoesEntityExist(f.obj) then DeleteEntity(f.obj) end
        for _, o in ipairs(f.rubble) do if DoesEntityExist(o) then DeleteEntity(o) end end
    end
    Fallen[id] = nil
    local t = targetById(id)
    if t then showMap(t) end
end

local function impact(t, top, isHost)
    local dist = #(pedCoords() - top)
    if isHost then AddExplosion(top.x, top.y, top.z, 2, 0.0, true, true, 1.5) end
    if dist < Config.Explosion.shakeRange then ShakeGameplayCam('LARGE_EXPLOSION_SHAKE', 0.9 * (1.0 - dist / Config.Explosion.shakeRange)) end
    AbgFxPuff(Config.Collapse.dust, top, 1.0, 3000)
    AbgFxPuff(Config.Collapse.cloud, top, 0.9)
end

local function fallTarget(f, isHost)
    local t = targetById(f.id)
    if not t then return end
    if f.frac and IsStructureTarget(t) then     -- a pre-broken structure: several parts may fall one after another
        Fallen[f.id] = Fallen[f.id] or { rubble = {} }
        StructCollapse(t, f, isHost)
        return
    end
    if Fallen[f.id] then return end
    if IsStructureTarget(t) then                 -- buildings and bridges: client/structures.lua
        Fallen[f.id] = { rubble = {} }
        StructCollapse(t, f, isHost)
        return
    end
    local rec = { rubble = {} }
    Fallen[f.id] = rec
    hideMap(t)
    if not LoadModel(t.model) then return end
    local h = math.rad(t.heading or 0.0)
    local right0 = vec3(math.cos(h), math.sin(h), 0.0)
    local fwd0 = vec3(-math.sin(h), math.cos(h), 0.0)
    local up0 = vec3(0.0, 0.0, 1.0)
    local pos0 = t.coords
    rec.obj = CreateObjectNoOffset(t.model, pos0.x, pos0.y, pos0.z, false, false, false)
    SetEntityRotation(rec.obj, 0.0, 0.0, t.heading or 0.0, 2, true)
    FreezeEntityPosition(rec.obj, true)
    SetEntityLodDist(rec.obj, 1000)
    SetModelAsNoLongerNeeded(t.model)

    -- tip over the real ground under the edge (some props have their origin above the ground, e.g. pylons on slopes)
    local okG, gz = GetGroundZFor_3dCoord(f.pivot.x, f.pivot.y, f.pivot.z + 2.0, false)
    if okG and math.abs(gz - f.pivot.z) < 15.0 then f.pivot = vec3(f.pivot.x, f.pivot.y, gz) end
    local axis = vec3(-f.dir.y, f.dir.x, 0.0)
    local offset0 = pos0 - f.pivot
    local function pose(p)
        local a = math.rad(f.angle) * p
        local o = rotate(offset0, axis, a)
        local r, fw, u = rotate(right0, axis, a), rotate(fwd0, axis, a), rotate(up0, axis, a)
        local pos = f.pivot + o
        SetEntityCoordsNoOffset(rec.obj, pos.x, pos.y, pos.z, false, false, false)
        local rot = RotFromBasis(r, fw, u)
        SetEntityRotation(rec.obj, rot.x, rot.y, rot.z, 2, true)
    end
    local start = GetGameTimer() - (f.elapsed or 0)
    if (f.elapsed or 0) >= f.duration then
        pose(1.0)
    else
        CreateThread(function()
            while Fallen[f.id] == rec and rec.obj and DoesEntityExist(rec.obj) do
                local p = math.min(1.0, (GetGameTimer() - start) / f.duration)
                pose(p * p)                                       -- speeds up like a real fall
                if p >= 1.0 then break end
                Wait(0)
            end
            if Fallen[f.id] == rec then
                local top = f.pivot + f.dir * (t.height or 10.0) * 0.85
                impact(t, top, isHost)
            end
        end)
    end
    -- a couple of rubble piles where it stood
    for i, m in ipairs(Config.Explosion.rubble or {}) do
        if IsModelInCdimage(m) and LoadModel(m) then
            local p = f.pivot + f.dir * (1.5 + i * 2.0)
            local ok, z = GetGroundZFor_3dCoord(p.x, p.y, p.z + 3.0, false)
            local o = CreateObjectNoOffset(m, p.x, p.y, ok and z or p.z, false, false, false)
            FreezeEntityPosition(o, true)
            rec.rubble[#rec.rubble + 1] = o
            SetModelAsNoLongerNeeded(m)
        end
    end
end

RegisterNetEvent('abg_c4:targetRestore', restoreTarget)

RegisterNetEvent('abg_c4:detonate', function(d)
    local b = Bombs[d.id]
    if b then removeVisual(b) end
    Bombs[d.id] = nil
    if not d.clean then explode(d) end
    for _, f in ipairs(d.falls or {}) do
        CreateThread(function()
            Wait(450)
            fallTarget(f, d.host == myServerId)
        end)
    end
    for _, b in ipairs(d.burns or {}) do addBurn(b) end
    for _, f in ipairs(d.falls or {}) do
        local t = targetById(f.id)
        if t then lowerBurnsAt(t) end
    end
end)

RegisterNetEvent('abg_c4:tpTarget', function(id, support)
    local t = targetById(id)
    if not t then return end
    -- next to a support point (the first by default), 1.8 m further out from the centre (admin test helper)
    local h = math.rad(t.heading or 0.0)
    local right, fwd = vec3(math.cos(h), math.sin(h), 0.0), vec3(-math.sin(h), math.cos(h), 0.0)
    local s = t.supports[math.floor(tonumber(support) or 1)] or t.supports[1]
    local c2 = vec2(t.com.x, t.com.y)
    local out = vec2(s.x, s.y) - c2
    out = (#out > 0.01) and (out / #out) or vec2(1.0, 0.0)
    local l = vec2(s.x, s.y) + out * 1.8
    local p = t.coords + right * l.x + fwd * l.y
    local ped = PlayerPedId()
    -- the ground is searched from just above the support's foot (not from high up, where a roof or deck is found),
    -- after the collision there has loaded; frozen meanwhile so the player does not fall
    local gz = t.coords.z + (s.z or 0.0)
    local start = GetEntityCoords(ped)
    FreezeEntityPosition(ped, true)
    SetEntityCoords(ped, p.x, p.y, gz + 1.0, false, false, false, false)
    local untilT = GetGameTimer() + 4000
    repeat
        RequestCollisionAtCoord(p.x, p.y, gz)
        Wait(50)
    until HasCollisionLoadedAroundEntity(ped) or GetGameTimer() > untilT
    local ok, z = GetGroundZFor_3dCoord(p.x, p.y, gz + 3.0, false)
    -- a bridge in zones: the device goes on the deck, and the deck is the script's collision object (the ground
    -- search above ignores objects and finds the river bed - seen in game on the canal bridge). A ray from above the
    -- structure that also hits objects finds the deck over the support, once the object is there.
    local fb = t.structure and ABG_FRAC_BAKE and ABG_FRAC_BAKE[t.structure]
    local st = t.structure and ABG_STRUCTURES and ABG_STRUCTURES[t.structure]
    if fb and fb.kind == 'zones' and st then
        local q = t.coords + right * s.x + fwd * s.y
        local top = t.coords.z + st.box[2].z + 6.0
        local untilP, found = GetGameTimer() + 3000, false
        repeat
            Wait(250)
            local h = StartExpensiveSynchronousShapeTestLosProbe(q.x, q.y, top, q.x, q.y, gz - 6.0, 1 | 16, ped, 7)
            local _, hit, pos = GetShapeTestResult(h)
            if hit == 1 then p, ok, z, found = q, true, pos.z, true end
        until found or GetGameTimer() > untilP
        if not found then
            -- no deck under the point (the canal bridge's collision object does not collide - seen in game): back to
            -- where the admin stood instead of a fall through the hole in the map
            print(('[abg_c4] c4tp %s: no deck found over support %s - teleport cancelled'):format(t.id, tostring(support or 1)))
            SetEntityCoords(ped, start.x, start.y, start.z, false, false, false, false)
            FreezeEntityPosition(ped, false)
            return
        end
    end
    SetEntityCoords(ped, p.x, p.y, (ok and z or gz) + 0.05, false, false, false, false)
    SetEntityHeading(ped, GetHeadingFromVector_2d(t.coords.x - p.x, t.coords.y - p.y))
    FreezeEntityPosition(ped, false)
end)

-- admin test camera: look straight at the nearest device (toggle).
local lookCam
RegisterNetEvent('abg_c4:lookBomb', function()
    if lookCam then
        EndCam(lookCam)
        lookCam = nil
        return
    end
    local pc, best, bd = pedCoords(), nil, nil
    for _, b in pairs(Bombs) do
        local d = #(pc - b.data.coords)
        if b.dev and (not bd or d < bd) then best, bd = b, d end
    end
    if best then lookCam = EntityCam(best.dev.body, vec3(0.0, -0.75, 0.75), vec3(0.0, 0.0, 0.08), 45.0) end
end)

-- admin test camera: look at a target from `dist` metres, `ang` degrees around it (0 = back to normal)
local watchCam
RegisterNetEvent('abg_c4:watchTarget', function(id, dist, ang, up)
    if watchCam then
        EndCam(watchCam)
        ClearFocus()
        watchCam = nil
    end
    local t = targetById(id)
    if not t or not dist or dist <= 0 then return end
    local a = math.rad((t.heading or 0.0) + (ang or 200.0))
    local c = t.coords + vec3(0.0, 0.0, (t.height or 10.0) * 0.25)
    local p = c + vec3(math.cos(a) * dist, math.sin(a) * dist, dist * (up or 0.3))
    watchCam = CreateCamWithParams('DEFAULT_SCRIPTED_CAMERA', p.x, p.y, p.z, 0.0, 0.0, 0.0, 50.0, false, 2)
    PointCamAtCoord(watchCam, c.x, c.y, c.z)
    SetCamActive(watchCam, true)
    RenderScriptCams(true, false, 0, true, false)
    SetFocusPosAndVel(c.x, c.y, c.z, 0.0, 0.0, 0.0)
end)

-- admin test camera: look at the newest fire/smoke from a distance (0 = back to normal)
local viewCam
RegisterNetEvent('abg_c4:viewSmoke', function(dist)
    if viewCam then
        EndCam(viewCam)
        ClearFocus()
        viewCam = nil
    end
    local s = Burns[#Burns]
    if not s or not dist or dist <= 0 then return end
    local h = math.rad(GetGameplayCamRot(2).z)
    local back = vec3(math.sin(h), -math.cos(h), 0.0)
    local p = s.coords + back * dist + vec3(0.0, 0.0, 22.0 + dist * 0.04)
    viewCam = CreateCamWithParams('DEFAULT_SCRIPTED_CAMERA', p.x, p.y, p.z, 0.0, 0.0, 0.0, dist > 1500 and 20.0 or 50.0, false, 2)
    PointCamAtCoord(viewCam, s.coords.x, s.coords.y, s.coords.z + 12.0 + dist * 0.015)
    SetCamActive(viewCam, true)
    RenderScriptCams(true, false, 0, true, false)
    SetFocusPosAndVel(p.x, p.y, p.z, 0.0, 0.0, 0.0)
    local n = 0
    for _ in pairs(s.smokeFx) do n = n + 1 end
    print(('[abg_c4] fire/smoke view from %.0f m (%d smoke columns drawn, heat %.2f)'):format(dist, n, s.heat))
end)

-- ---------------------------------------------------------------- start-up: draw the current world (late joiners too)

CreateThread(function()
    while not NetworkIsPlayerActive(PlayerId()) do Wait(500) end
    myServerId = GetPlayerServerId(PlayerId())
    local snap = lib.callback.await('abg_c4:snapshot', false)
    if not snap then return end
    for _, b in ipairs(snap.bombs) do upsert(b) end
    for _, f in ipairs(snap.falls) do fallTarget(f, false) end
    for _, b in ipairs(snap.burns or {}) do addBurn(b) end
    for _, f in ipairs(snap.falls) do
        local t = targetById(f.id)
        if t then lowerBurnsAt(t) end
    end
end)

AddEventHandler('onResourceStop', function(res)
    if res ~= GetCurrentResourceName() then return end
    if viewCam then EndCam(viewCam); ClearFocus() end
    if watchCam then EndCam(watchCam); ClearFocus() end
    if busyCut then RenderScriptCams(false, false, 0, true, false) end
    if hintShown or busyCut then lib.hideTextUI() end
    for _, b in pairs(Bombs) do removeVisual(b) end
    for id in pairs(Fallen) do restoreTarget(id) end
    for _, b in ipairs(Burns) do stopBurn(b) end
    SendNUIMessage({ type = 'stopAll' })
end)
