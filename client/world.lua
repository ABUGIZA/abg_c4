-- Armed devices, explosions, smoke and falling targets as this client sees them.
-- The server sends positions, remaining times and results; everything here is drawn locally.

local Bombs = {}          -- id -> { data, endsAt (local ms), dev, zone, nextBeep }
local Fallen = {}         -- target id -> { obj, rubble = {} }
local Burns = {}          -- burning spots: { id, coords, size, startAt, fireLen, fireEnd, smokeEnd (local ms), smokeFx, fireFx, heat }
-- target id -> { from, to }: a tipping prop that met the map before lying down. The server puts its landing fire
-- where the top of a full fall would be (from); the top is at `to` instead, or nowhere on the ground (to = nil: it
-- leans on what it met; seen 13 Dec: the port tank leant on the shed roof and the fire burnt on that roof 7 m away)
local TipEnds = {}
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

-- a dry surface flat enough to burn on, straight down from (x, y, top); nil if none
local function burnFloor(x, y, top)
    local ray = StartExpensiveSynchronousShapeTestLosProbe(x,y,top,x,y,top-300.0,17,0,7)
    local status,hit,at,normal = GetShapeTestResult(ray)
    if status ~= 2 or not (hit == 1 or hit == true) or normal.z < 0.35 then return nil end
    local wet,level = GetWaterHeightNoWaves(at.x,at.y,at.z+8.0)
    if wet and level >= at.z-0.05 then return nil end
    return at
end

-- Resolve against the live scene, never cached ground height. A former
-- deck can still report a hit while its collision is streaming out.
-- Where a structure fell, the flames go on the highest surface of the rubble near the spot: the single ray
-- slipped between the fallen beams to the floor under the pile, which hid the flames and left only the smoke
-- (seen 13 Dec on the rail bridge: burning at z 10.9 under the rubble, no flame visible from any side).
local function dropBurn(b)
    if b.noSmoke and not b.tipChecked then
        for _, e in pairs(TipEnds) do
            if #(vec2(b.raw.x, b.raw.y) - vec2(e.from.x, e.from.y)) < 1.0 then
                b.tipChecked = true
                if not e.to then                      -- nothing came down there: no landing fire
                    b.fireEnd, b.smokeEnd = GetGameTimer(), GetGameTimer()
                    return
                end
                b.raw = e.to
                break
            end
        end
    end
    local c = b.raw
    local top = CollapseSurfaceCeiling(c) or (c.z + 1.0)
    local at = burnFloor(c.x, c.y, top)
    if b.big then
        for ring = 1, 2 do
            local r = ring * 1.2 * b.size
            for i = 0, 7 do
                local a = i * math.pi / 4 + ring * math.pi / 8
                local p = burnFloor(c.x + math.cos(a) * r, c.y + math.sin(a) * r, top)
                if p and (not at or p.z > at.z + 0.3) then at = p end
            end
        end
    end
    b.supported = at ~= nil
    if not at then return end
    if #(at-b.coords) > 0.12 then
        stopLayers(b.smokeFx)
        stopLayers(b.fireFx)
        b.coords = at
    end
end

-- b: { coords, big, delay, fire, smoke } with times in ms from now (sent by the server)
local function addBurn(b)
    burnSeq = burnSeq + 1
    local now = GetGameTimer()
    local cfg = b.big and Config.Burn.target or Config.Burn.plain
    local burn = {
        id = 'burn' .. burnSeq, raw = b.coords, coords = b.coords, supported = false, big = b.big,
        size = cfg.size * (b.landing and 0.75 or 1.0), noSmoke = b.landing,
        startAt = now + (b.delay or 0), fireLen = cfg.fire * 1000, fireEnd = now + b.fire, smokeEnd = now + b.smoke,
        smokeFx = {}, fireFx = {}, heat = 0.0, dist = 1e9,
    }
    Burns[#Burns + 1] = burn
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
        local now, pc, cam = GetGameTimer(), pedCoords(), GetFinalRenderedCamCoord()
        local active = {}
        for i = #Burns, 1, -1 do
            local b = Burns[i]
            if now >= b.smokeEnd then
                stopBurn(b)
                table.remove(Burns, i)
            elseif now >= b.startAt then
                -- near = the player or the camera close by: a camera far from the player (a spectator or a
                -- scripted camera) saw only the smoke - no flames, no floor search (seen 13 Dec: 0 flames from 25 m)
                b.viewDist = #(cam - b.coords)
                b.dist = math.min(#(pc - b.coords), b.viewDist)
                active[#active + 1] = b
            end
        end
        table.sort(active, function(x, y) return x.dist < y.dist end)
        for rank, b in ipairs(active) do
            -- while what fell is still coming down, look for the floor again every second, later every 5 s
            if rank <= C.maxDrawn and b.dist <= C.fireDistance and now >= (b.nextDrop or 0) then
                b.nextDrop = now + ((now - b.startAt < 25000) and 250 or 2500)
                dropBurn(b)
            end
            local near = rank <= C.maxDrawn
            local drawSmoke = near and (b.supported or b.dist > C.fireDistance) and not b.noSmoke and b.viewDist <= C.smokeDistance
            local drawFire = near and b.supported and b.dist <= C.fireDistance
            for i, l in ipairs(C.smoke) do
                local visible = drawSmoke and (not l.nearOnly or b.viewDist <= l.nearOnly)
                    and (not l.farOnly or b.viewDist >= l.farOnly)
                if b.smokeFx[i] and not DoesParticleFxLoopedExist(b.smokeFx[i]) then b.smokeFx[i] = nil end
                if visible and not b.smokeFx[i] then
                    local base = b.coords
                    b.smokeFx[i] = startLayer(l, base, b.size, C.smokeDistance)
                elseif not visible and b.smokeFx[i] then
                    StopParticleFxLooped(b.smokeFx[i], false)
                    b.smokeFx[i] = nil
                end
            end
            local burning = 0
            for i, l in ipairs(C.fire) do
                local alive = now < b.fireEnd - b.fireLen * (1.0 - (l.life or 1.0))
                if alive then burning = burning + 1 end
                if drawFire and alive and not b.fireFx[i] then
                    b.fireFx[i] = startLayer(l, b.coords - l.offset * b.size, b.size, C.fireDistance)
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

-- Keep the light on nearby rubble stable. The particle itself supplies
-- the flame animation. Smooth changes of intensity as layers expire.
CreateThread(function()
    local g = Config.Burn.glow
    while true do
        local any = false
        local blend = 1.0 - math.exp(-GetFrameTime() * 6.0)
        for _, b in ipairs(Burns) do
            local target = b.heat > 0 and (0.35 + 0.65*b.heat) or 0.0
            b.glow = b.glow or 0.0
            b.glow = b.supported and (b.glow + (target-b.glow)*blend) or 0.0
            if target > 0 or b.glow > 0.005 then
                any = true
                local c = b.coords
                DrawLightWithRange(c.x,c.y,c.z+1.4*b.size,255,143,38,g.range*b.size,g.intensity*b.glow)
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
        -- Cosmetic debris is local to each client, never a player obstacle.
        local untilTime = GetGameTimer()+cfg.life*1000
        repeat
            local ped = PlayerPedId()
            local vehicle = GetVehiclePedIsIn(ped,false)
            for _,o in ipairs(list) do
                if DoesEntityExist(o) then
                    SetEntityNoCollisionEntity(o,ped,true)
                    if vehicle ~= 0 then SetEntityNoCollisionEntity(o,vehicle,true) end
                end
            end
            Wait(0)
        until GetGameTimer() >= untilTime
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
    CreateModelHideExcludingScriptObjects(t.coords.x, t.coords.y, t.coords.z, 4.0, t.model, true)
    for _, m in ipairs(t.lods or {}) do CreateModelHide(t.coords.x, t.coords.y, t.coords.z, 6.0, m, true) end
    for _, h in ipairs(t.hideModels or {}) do CreateModelHide(h.at.x, h.at.y, h.at.z, h.r, h.model, true) end
end

local function showMap(t)
    RemoveModelHide(t.coords.x, t.coords.y, t.coords.z, 4.0, t.model, false)
    for _, m in ipairs(t.lods or {}) do RemoveModelHide(t.coords.x, t.coords.y, t.coords.z, 6.0, m, false) end
    for _, h in ipairs(t.hideModels or {}) do RemoveModelHide(h.at.x, h.at.y, h.at.z, h.r, h.model, false) end
end

local generation = {}
local function restoreTarget(id)
    generation[id] = (generation[id] or 0) + 1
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
    TipEnds[id] = nil
    local t = targetById(id)
    if t then showMap(t) SetPropContact(t,"standing") end
end

-- How far a tipping prop turns before it meets the map: rays along the paths of points of its body (the axis from
-- under half its height up to its top, and its front and sides), in steps of 2 degrees; the first hit ends the turn
-- there and it leans on what it met. (Seen 13 Dec 2026: the Sandy Shores water tower fell through the shed beside it.)
-- Map collision only (buildings, walls, the ground): fences and other props give way to it.
-- Points every 5 % of its height from 30 % up, and at every step the lines of its body in the new pose too: with
-- points 9 m apart the Cypress pylon swung through the side of the rail bridge's truss between them (13 Dec 2026).
local function tipLimit(t, f, obj, pos0, axis)
    local mn, mx = GetModelDimensions(t.model)
    local r = math.min(3.0, math.max(-mn.x, -mn.y, mx.x, mx.y) * 0.8)
    local H = t.height or 10.0
    local side = vec3(axis.x, axis.y, 0.0)
    -- its body: as wide as its feet (from the centre of mass to the farthest support) up to bodyTop of its height,
    -- the wide top (a tank, the windmill's wheel) above (the Grapeseed windmill's slim tower stands 1.5 m from the
    -- barn's eaves: a body as wide as its wheel all the way down met them before it moved, 13 Dec 2026)
    local h = math.rad(t.heading or 0.0)
    local com = t.com or vec3(0.0, 0.0, 0.0)
    local c0 = pos0 + vec3(math.cos(h), math.sin(h), 0.0) * com.x + vec3(-math.sin(h), math.cos(h), 0.0) * com.y
    local spread = 0.0
    for _, s in ipairs(t.supports or {}) do spread = math.max(spread, #(vec2(s.x, s.y) - vec2(com.x, com.y))) end
    local foot, kTop = math.min(r, spread > 0.0 and spread or r), t.bodyTop or 0.6
    -- t.topSize: the top's own half-width along its x and y, where it is wider one way than r (the Cypress pylon's
    -- cross-arms reach 7.9 m each side: taken 3 m wide, they swung through the rail bridge's truss, 14 Dec 2026)
    local right, fwd = vec3(math.cos(h), math.sin(h), 0.0), vec3(-math.sin(h), math.cos(h), 0.0)
    local function offsets(k)
        if k >= kTop and t.topSize then
            local x, y = right * t.topSize.x, fwd * t.topSize.y
            return { x, -x, y, -y }
        end
        local w = k < kTop and foot or r
        return { f.dir * w, side * w, -side * w }
    end
    local function at(k) return c0 + vec3(0.0, 0.0, H * k) - f.pivot end
    local pts, lines = {}, {}
    for _, seg in ipairs({ { 0.3, kTop }, { kTop, 1.0 } }) do
        local a, b = at(seg[1]), at(seg[2])
        lines[#lines + 1] = { a, b }
        for _, d in ipairs(offsets(seg[1])) do lines[#lines + 1] = { a + d, b + d } end
    end
    for n = 0, 14 do
        local k = 0.3 + n * 0.05
        local o = at(k)
        pts[#pts + 1] = o
        for _, d in ipairs(offsets(k)) do pts[#pts + 1] = o + d end
    end
    local function probe(p0, p1)
        local ray = StartExpensiveSynchronousShapeTestLosProbe(p0.x, p0.y, p0.z, p1.x, p1.y, p1.z, 1, obj, 7)
        local _, hit, at, _, ent = GetShapeTestResult(ray)
        if hit == 1 or hit == true then return at, ent end
    end
    -- turning from a0 to a1 (radians): what it meets on the way
    local function meets(a0, a1)
        for _, o in ipairs(pts) do
            local at, ent = probe(f.pivot + rotate(o, axis, a0), f.pivot + rotate(o, axis, a1))
            if at then return at, ent end
        end
        for _, l in ipairs(lines) do
            local at, ent = probe(f.pivot + rotate(l[1], axis, a1), f.pivot + rotate(l[2], axis, a1))
            if at then return at, ent end
        end
    end
    local steps = math.max(1, math.ceil(f.angle / 2.0))
    for i = 1, steps do
        local a0, a1 = math.rad(f.angle) * (i - 1) / steps, math.rad(f.angle) * i / steps
        local at, ent = meets(a0, a1)
        if at then
            -- the last 2 degrees in halves down to 1/16 degree, then 0.2 m back from it (its parts are thicker than
            -- the rays): it stopped up to 2 degrees early, the Cypress pylon 1.4 m short of the truss it leans on,
            -- held up by nothing (14 Dec 2026)
            for _ = 1, 5 do
                local mid = (a0 + a1) / 2
                local at2, ent2 = meets(a0, mid)
                if at2 then a1, at, ent = mid, at2, ent2 else a0 = mid end
            end
            local reach = math.max(1.0, #(at - f.pivot))
            return math.max(0.0, math.deg(a0 - 0.2 / reach)), at, ent
        end
    end
    return f.angle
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
    if not LoadModel(t.model) then
        if Fallen[f.id] == rec then Fallen[f.id] = nil end
        return
    end
    if Fallen[f.id] ~= rec then SetModelAsNoLongerNeeded(t.model) return end
    hideMap(t)
    local h = math.rad(t.heading or 0.0)
    local right0 = vec3(math.cos(h), math.sin(h), 0.0)
    local fwd0 = vec3(-math.sin(h), math.cos(h), 0.0)
    local up0 = vec3(0.0, 0.0, 1.0)
    local pos0 = t.coords
    rec.obj = CreateObjectNoOffset(t.model, pos0.x, pos0.y, pos0.z, false, false, false)
    if rec.obj == 0 then
        SetModelAsNoLongerNeeded(t.model)
        Fallen[f.id] = nil
        showMap(t)
        return
    end
    SetPropContact(t,"moving")
    SetEntityCollision(rec.obj,false,false)
    SetEntityRotation(rec.obj, 0.0, 0.0, t.heading or 0.0, 2, true)
    FreezeEntityPosition(rec.obj, true)
    SetEntityLodDist(rec.obj, 1000)
    SetModelAsNoLongerNeeded(t.model)

    -- the map's collision around it first: a player far away has none loaded there, and the ground under the edge
    -- and what it meets below were missing - it tipped through the buildings beside it for him
    local untilT = GetGameTimer() + 3000
    repeat
        RequestCollisionAtCoord(pos0.x, pos0.y, pos0.z)
        if HasCollisionLoadedAroundEntity(rec.obj) then break end
        Wait(0)
    until GetGameTimer() > untilT
    if Fallen[f.id] ~= rec or not DoesEntityExist(rec.obj) then return end

    -- tip over the real ground under the edge (some props have their origin above the ground, e.g. pylons on slopes)
    local okG, gz = GetGroundZFor_3dCoord(f.pivot.x, f.pivot.y, f.pivot.z + 2.0, false)
    if okG and math.abs(gz - f.pivot.z) < 15.0 then f.pivot = vec3(f.pivot.x, f.pivot.y, gz) end
    local axis = vec3(-f.dir.y, f.dir.x, 0.0)
    local H = t.height or 10.0
    local landing0 = f.pivot + f.dir * (H * 0.85)            -- where the server burns its top (a full fall)
    local full = f.angle
    local at, ent
    f.angle, at, ent = tipLimit(t, f, rec.obj, pos0, axis)
    -- held up before it moved (the Grapeseed windmill's broken leg faces the barn's eaves 1 m away, 13 Dec 2026):
    -- it falls the nearest way that is free instead, around its foot on that side
    local turned = false
    if f.angle < 6.0 and full > 6.0 then
        local h = math.rad(t.heading or 0.0)
        local com = t.com or vec3(0.0, 0.0, 0.0)
        local c0 = pos0 + vec3(math.cos(h), math.sin(h), 0.0) * com.x + vec3(-math.sin(h), math.cos(h), 0.0) * com.y
        local reach = #(vec2(f.pivot.x, f.pivot.y) - vec2(c0.x, c0.y))
        local best
        for _, deg in ipairs({ 30, -30, 60, -60, 90, -90, 135, -135, 180 }) do
            local a = math.rad(deg)
            local d = vec3(f.dir.x * math.cos(a) - f.dir.y * math.sin(a), f.dir.x * math.sin(a) + f.dir.y * math.cos(a), 0.0)
            local g = { pivot = vec3(c0.x + d.x * reach, c0.y + d.y * reach, f.pivot.z), dir = d, angle = full }
            local ax = vec3(-d.y, d.x, 0.0)
            local ang, at2, ent2 = tipLimit(t, g, rec.obj, pos0, ax)
            if not best or ang > best.angle then best = { g = g, ax = ax, angle = ang, at = at2, ent = ent2 } end
            if ang >= 30.0 then break end
        end
        if best and best.angle > f.angle then
            f.pivot, f.dir, axis, f.angle, at, ent = best.g.pivot, best.g.dir, best.ax, best.angle, best.at, best.ent
            turned = true
        end
    end
    local offset0 = pos0 - f.pivot
    if f.angle < full or turned then
        local kind = (ent and ent ~= 0 and DoesEntityExist(ent)) and GetEntityType(ent) or 0
        print(('[abg_c4] %s tips %.1f of %.0f degrees%s: it meets the map there (%.1f %.1f %.1f, entity type %d)'):format(
            t.id, f.angle, full, turned and ' (the way it leant was blocked: turned)' or '',
            at and at.x or 0, at and at.y or 0, at and at.z or 0, kind))
        local top = f.pivot + rotate(pos0 + vec3(0.0, 0.0, H * 0.85) - f.pivot, axis, math.rad(f.angle))
        -- under half way down it only leans: its top is up on what it met. Its top burns only where it lies on the
        -- map (within 3 m above it), never on the prop up in the air
        local ray = StartExpensiveSynchronousShapeTestLosProbe(top.x, top.y, top.z + 0.5, top.x, top.y, top.z - 3.0, 1, rec.obj, 7)
        local _, down = GetShapeTestResult(ray)
        TipEnds[t.id] = {
            from = landing0,
            to = (f.angle >= 45.0 and (down == 1 or down == true)) and top or nil,
        }
    end
    local function pose(p)
        local a = math.rad(f.angle) * p
        local o = rotate(offset0, axis, a)
        local r, fw, u = rotate(right0, axis, a), rotate(fwd0, axis, a), rotate(up0, axis, a)
        local pos = f.pivot + o
        SetEntityCoordsNoOffset(rec.obj, pos.x, pos.y, pos.z, false, false, false)
        local rot = RotFromBasis(r, fw, u)
        SetEntityRotation(rec.obj, rot.x, rot.y, rot.z, 2, true)
        if p >= 1.0 then
            if t.proxy then SetPropContact(t,'landed',rec.obj)
            else SetEntityCollision(rec.obj,true,true) end
        end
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
                local top = f.pivot + rotate(pos0 + vec3(0.0, 0.0, (t.height or 10.0) * 0.85) - f.pivot, axis, math.rad(f.angle))
                impact(t, top, isHost)
            end
        end)
    end
    -- a couple of rubble piles where it stood
    for i, m in ipairs(Config.Explosion.rubble or {}) do
        if IsModelInCdimage(m) and LoadModel(m) then
            if Fallen[f.id] ~= rec then SetModelAsNoLongerNeeded(m) return end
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
        local token = generation[f.id]
        CreateThread(function()
            Wait(450)
            if generation[f.id] == token then fallTarget(f, d.host == myServerId) end
        end)
    end
    for _, b in ipairs(d.burns or {}) do addBurn(b) end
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

-- admin test camera: look at a target from `dist` metres, `ang` degrees around it (0 = back to normal).
-- along/side/lift (optional, metres): move the looked-at point from the target's centre along its heading, to its
-- right and up, to inspect one part of the rubble up close.
local watchCam
RegisterNetEvent('abg_c4:watchTarget', function(id, dist, ang, up, along, side, lift)
    if watchCam then
        EndCam(watchCam)
        ClearFocus()
        watchCam = nil
    end
    local t = targetById(id)
    if not t or not dist or dist <= 0 then return end
    local a = math.rad((t.heading or 0.0) + (ang or 200.0))
    local h = math.rad(t.heading or 0.0)
    local c = t.coords + vec3(0.0, 0.0, (t.height or 10.0) * 0.25)
        + vec3(-math.sin(h), math.cos(h), 0.0) * (along or 0.0)
        + vec3(math.cos(h), math.sin(h), 0.0) * (side or 0.0)
        + vec3(0.0, 0.0, lift or 0.0)
    local p = c + vec3(math.cos(a) * dist, math.sin(a) * dist, dist * (up or 0.3))
    watchCam = CreateCamWithParams('DEFAULT_SCRIPTED_CAMERA', p.x, p.y, p.z, 0.0, 0.0, 0.0, 50.0, false, 2)
    PointCamAtCoord(watchCam, c.x, c.y, c.z)
    SetCamActive(watchCam, true)
    RenderScriptCams(true, false, 0, true, false)
    SetFocusPosAndVel(c.x, c.y, c.z, 0.0, 0.0, 0.0)
end)

-- admin test: list every visible object within `radius` m of a target that has nothing under it (a gap of more than
-- 0.5 m between its lowest point and what the game's collision finds below). Printed to the F8 console / client log.
-- With `all`, every visible object on screen is listed with where it is on the screen (x, y from 0 to 1).
RegisterNetEvent('abg_c4:floatCheck', function(id, radius, all)
    local t = targetById(id)
    if not t then return end
    local r, checked, found = radius or 90.0, 0, 0
    for _, e in ipairs(GetGamePool('CObject')) do
        local p = GetEntityCoords(e)
        if #(p - t.coords) < r and IsEntityVisible(e) then
            checked = checked + 1
            local gap, size = ABG_AirGap(e)
            local on, sx, sy = GetScreenCoordFromWorldCoord(p.x, p.y, p.z)
            if all and on then
                print(('[abg_c4] seen %s model=%d at %.2f %.2f %.2f screen %.3f %.3f gap=%s size=%.1f collision=%s'):format(id,
                    GetEntityModel(e), p.x, p.y, p.z, sx, sy, gap == math.huge and 'none' or ('%.2f'):format(gap), size,
                    tostring(not GetEntityCollisionDisabled(e))))
            elseif not all and gap > 0.5 then
                found = found + 1
                -- one long ray from above the middle too: what is under it at all (map = 0, object = 3)
                local h = StartExpensiveSynchronousShapeTestLosProbe(p.x, p.y, p.z + 30.0, p.x, p.y, p.z - 100.0, 1 | 16, e, 7)
                local _, hit, at, _, he = GetShapeTestResult(h)
                local below = (hit == 1 or hit == true) and ('%.2f/%d'):format(at.z, he ~= 0 and DoesEntityExist(he) and GetEntityType(he) or 0) or 'none'
                print(('[abg_c4] float %s model=%d at %.2f %.2f %.2f gap=%s size=%.1f below=%s'):format(id, GetEntityModel(e),
                    p.x, p.y, p.z, gap == math.huge and 'none' or ('%.2f'):format(gap), size, below))
            end
        end
    end
    print(('[abg_c4] float %s: %d objects checked, %d with a gap under them'):format(id, checked, found))
end)

-- admin test: where under a structure the map itself has no collision (only the standing structure's own collision
-- object covers it, so it opens when the structure falls). Vertical rays over its footprint that hit only the map.
-- With `all`, objects count too: what is left is where nothing at all would hold a player (after a collapse).
RegisterNetEvent('abg_c4:holes', function(id, step, all, dump)
    local t = targetById(id)
    local s = t and t.structure and ABG_STRUCTURES and ABG_STRUCTURES[t.structure]
    if not s then return print(('[abg_c4] holes %s: no structure'):format(tostring(id))) end
    step = step or 2.0
    local lo, hi = s.box[1], s.box[2]
    -- the standing collision object can reach past the box (a bridge's approaches): over both
    if s.proxy and LoadModel(s.proxy) then
        local mn, mx = GetModelDimensions(s.proxy)
        lo = vec3(math.min(lo.x, mn.x), math.min(lo.y, mn.y), math.min(lo.z, mn.z))
        hi = vec3(math.max(hi.x, mx.x), math.max(hi.y, mx.y), math.max(hi.z, mx.z))
    end
    local h = math.rad(s.heading or 0.0)
    local c, sn = math.cos(h), math.sin(h)
    local top, bottom = s.origin.z + hi.z + 20.0, s.base - 30.0
    local n, miss = 0, 0
    -- with objects: where the ground a fallen structure leaves (rest_ground.py, floor_patch.py) is hit first, marked
    -- with a green dot for a minute, to compare with what is drawn there
    local mine = { [GetHashKey(('abg_st_%s_rest'):format(t.structure))] = true, [GetHashKey(('abg_st_%s_floor'):format(t.structure))] = true }
    local dots = {}
    for x = lo.x, hi.x, step do
        for y = lo.y, hi.y, step do
            local wx, wy = s.origin.x + x * c - y * sn, s.origin.y + x * sn + y * c
            local ray = StartExpensiveSynchronousShapeTestLosProbe(wx, wy, top, wx, wy, bottom, all and (1 | 16) or 1, 0, 7)
            local _, hit, at, _, e = GetShapeTestResult(ray)
            n = n + 1
            if hit ~= 1 and hit ~= true then
                miss = miss + 1
                print(('[abg_c4] hole %s %.1f %.1f world %.2f %.2f'):format(id, x, y, wx, wy))
            elseif all and e and e ~= 0 and DoesEntityExist(e) and GetEntityType(e) ~= 0 and mine[GetEntityModel(e)] then
                dots[#dots + 1] = at
            elseif dump then
                -- the height of what is hit (floor_patch.py lays the floor of a fallen building at it)
                print(('[abg_c4] ground %s %.2f %.2f z %.2f'):format(id, x, y, at.z))
            end
        end
        Wait(0)
    end
    print(('[abg_c4] holes %s: %d of %d points have no %s under them'):format(id, miss, n, all and 'collision at all' or 'map collision'))
    if all then
        print(('[abg_c4] holes %s: %d points land first on the ground it leaves'):format(id, #dots))
        local untilT = GetGameTimer() + 60000
        CreateThread(function()
            while GetGameTimer() < untilT do
                for _, p in ipairs(dots) do
                    DrawMarker(28, p.x, p.y, p.z + 0.15, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.25, 0.25, 0.25, 40, 255, 80, 220,
                        false, false, 2, false, nil, nil, false)
                end
                Wait(0)
            end
        end)
    end
end)

-- admin test: what is at a point of the screen (x, y from 0 to 1)? Casts a ray from the camera through that point and
-- prints what it hits: where, the entity type and model (0 = map collision, which has no entity), and the gap under it.
-- Something seen there but not hit has no collision.
RegisterNetEvent('abg_c4:probe', function(sx, sy)
    local cam, rot = GetFinalRenderedCamCoord(), GetFinalRenderedCamRot(2)
    local p, h = math.rad(rot.x), math.rad(rot.z)
    local fwd = vec3(-math.sin(h) * math.cos(p), math.cos(h) * math.cos(p), math.sin(p))
    local right = vec3(math.cos(h), math.sin(h), 0.0)
    local up = vec3(right.y * fwd.z - right.z * fwd.y, right.z * fwd.x - right.x * fwd.z, right.x * fwd.y - right.y * fwd.x)
    local t = math.tan(math.rad(GetFinalRenderedCamFov()) / 2)
    local d = fwd + right * ((2 * sx - 1) * t * GetAspectRatio(false)) + up * ((1 - 2 * sy) * t)
    d = d / #d
    local ray = StartExpensiveSynchronousShapeTestLosProbe(cam.x, cam.y, cam.z, cam.x + d.x * 300, cam.y + d.y * 300,
        cam.z + d.z * 300, 1 | 2 | 16, PlayerPedId(), 7)
    local _, hit, at, _, e = GetShapeTestResult(ray)
    if hit ~= 1 and hit ~= true then
        return print(('[abg_c4] probe %.3f %.3f: nothing (camera %.1f %.1f %.1f, looking %.2f %.2f %.2f, hit=%s)'):format(sx, sy,
            cam.x, cam.y, cam.z, d.x, d.y, d.z, tostring(hit)))
    end
    local kind, model, gap = 0, 0, ''
    -- a map building hit comes back as a handle too, but reading its model fails: type 0 = the map
    if e and e ~= 0 and DoesEntityExist(e) and GetEntityType(e) ~= 0 then
        kind, model = GetEntityType(e), GetEntityModel(e)
        local g = ABG_AirGap(e)
        gap = (' gap=%s mission=%s'):format(g == math.huge and 'none' or ('%.2f'):format(g), tostring(IsEntityAMissionEntity(e)))
        -- and straight under that point, past this object: what holds it up
        local down = StartExpensiveSynchronousShapeTestLosProbe(at.x, at.y, at.z, at.x, at.y, at.z - 60.0, 1 | 16, e, 7)
        local _, dh, dat, _, de = GetShapeTestResult(down)
        if dh == 1 or dh == true then
            local dk = (de ~= 0 and DoesEntityExist(de)) and GetEntityType(de) or 0
            gap = gap .. (' under=%.2f type=%d model=%d visible=%s'):format(dat.z, dk, dk ~= 0 and GetEntityModel(de) or 0,
                dk ~= 0 and tostring(IsEntityVisible(de)) or 'map')
        else
            gap = gap .. ' under=none'
        end
    end
    print(('[abg_c4] probe %.3f %.3f: hit %.2f %.2f %.2f type=%d model=%d%s'):format(sx, sy, at.x, at.y, at.z,
        kind, model, gap))
end)

-- admin test: the collision layers at a spot (c4col). Map collision (flag 1: buildings, the ground, and the collision
-- objects this resource places) over a square of half-size r around x y, every 0.25 m: each surface going down from
-- z + 12 to z - 1 (t3 = an object), printed for points whose top surface is more than 0.3 m above z. Used to find
-- collision a fallen prop leaves standing (13 Dec 2026: the port tank's whole collision stood where it had been).
RegisterNetEvent('abg_c4:collisionScan', function(x, y, z, r)
    for dx = -r, r, 0.25 do
        for dy = -r, r, 0.25 do
            local top, hits, first = z + 12.0, {}, nil
            for _ = 1, 6 do
                local ray = StartExpensiveSynchronousShapeTestLosProbe(x + dx, y + dy, top, x + dx, y + dy, z - 1.0, 1, 0, 7)
                local _, hit, at, _, e = GetShapeTestResult(ray)
                if not (hit == 1 or hit == true) then break end
                local kind = (e and e ~= 0 and DoesEntityExist(e)) and GetEntityType(e) or 0
                hits[#hits + 1] = ('%.2f%s'):format(at.z - z, kind ~= 0 and ('(t%d)'):format(kind) or '')
                first = first or (at.z - z)
                top = at.z - 0.05
            end
            if first and first > 0.3 then
                print(('[abg_c4] col %.2f %.2f: %s'):format(dx, dy, table.concat(hits, ' ')))
            end
        end
        Wait(0)
    end
    print(('[abg_c4] col done at %.1f %.1f %.1f r=%.1f'):format(x, y, z, r))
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
    local n, f = 0, 0
    for _ in pairs(s.smokeFx) do n = n + 1 end
    for _ in pairs(s.fireFx) do f = f + 1 end
    print(('[abg_c4] fire/smoke view from %.0f m (%d smoke columns, %d flames drawn, heat %.2f, on the floor: %s, at %.1f %.1f %.1f)'):format(
        dist, n, f, s.heat, tostring(s.supported), s.coords.x, s.coords.y, s.coords.z))
end)

-- ---------------------------------------------------------------- start-up: draw the current world (late joiners too)

CreateThread(function()
    while not NetworkIsPlayerActive(PlayerId()) do Wait(500) end
    myServerId = GetPlayerServerId(PlayerId())
    local before = {}
    for id,revision in pairs(generation) do before[id] = revision end
    local snap = lib.callback.await('abg_c4:snapshot', false)
    if not snap then return end
    for _, b in ipairs(snap.bombs) do upsert(b) end
    for _, f in ipairs(snap.falls) do
        if before[f.id] == generation[f.id] then
            f.elapsed = math.max(0,(f.elapsed or 0)-450)
            fallTarget(f, false)
        end
    end
    for _, b in ipairs(snap.burns or {}) do addBurn(b) end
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
