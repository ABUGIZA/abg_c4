-- Using the item: carry the device with both hands, aim a transparent preview at a floor or wall,
-- place it with an animation, set the timer on the device's own display, confirm. The server checks and arms it.

local CARRY = {
    dict = 'anim@heists@box_carry@', clip = 'idle',
    bone = 60309, off = vec3(0.10, 0.04, 0.24), rot = vec3(-150.0, 290.0, 0.0),
}
local PLANT_FLOOR = { dict = 'amb@medic@standing@kneel@base', clip = 'base', time = 2200, flag = 1 }
local PLANT_WALL = { dict = 'anim@heists@ornate_bank@thermal_charge', clip = 'thermal_charge', time = 2600, flag = 0 }

-- aiming: a ray from the camera through the screen centre. Thin things (tower legs, poles, pipes) are easy to hit:
-- when the centre ray misses or lands too far away, a ring of parallel rays around it is tried as well.
local AIM = {
    length = 14.0, flags = 1 | 2 | 16,    -- map + vehicles (rejected, they move) + objects/props
    ring = 0.09, ringCount = 8,            -- metres around the centre ray
    smooth = 20.0,                         -- how fast the preview glides to the aimed spot (higher = snappier)
    snap = 1.2,                            -- jumps further than this (or onto another face) are not glided
}
local REACH = { up = 1.15, down = 1.35 } -- height range around the player's hips that hands can reach

local busy = false        -- carrying, placing or setting the timer
local dev, ghost
local spin, spinShown = 0.0, 0.0          -- rotation chosen with the mouse wheel (target, shown)
local shown                               -- the preview's current (smoothed) pose: { pos, fwd, up }
local shownHelp           -- text currently shown by lib.showTextUI
local prevView            -- camera view mode before carrying (a closer camera is used while aiming)

local function notify(key, kind)
    lib.notify({ description = Config.Text[key] or key, type = kind or 'inform' })
end

function PlayLocalSound(file, volume)
    SendNUIMessage({ type = 'play', file = file, volume = volume })
end

local function loadDict(dict)
    RequestAnimDict(dict)
    local t = GetGameTimer() + 3000
    while not HasAnimDictLoaded(dict) and GetGameTimer() < t do Wait(0) end
    return HasAnimDictLoaded(dict)
end

local function norm(v)
    local l = #v
    return l > 1e-6 and v / l or v
end

local function cross(a, b)
    return vec3(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x)
end

local function dot(a, b) return a.x * b.x + a.y * b.y + a.z * b.z end

local function camBasis()
    local cr = GetGameplayCamRot(2)
    local rx, rz = math.rad(cr.x), math.rad(cr.z)
    local dir = vec3(-math.sin(rz) * math.abs(math.cos(rx)), math.cos(rz) * math.abs(math.cos(rx)), math.sin(rx))
    local right = norm(cross(dir, vec3(0.0, 0.0, 1.0)))
    return GetGameplayCamCoord(), dir, right, cross(right, dir)
end

local function probe(from, to)
    local h = StartExpensiveSynchronousShapeTestLosProbe(from.x, from.y, from.z, to.x, to.y, to.z, AIM.flags, PlayerPedId(), 7)
    local _, hit, pos, normal, ent = GetShapeTestResult(h)
    if hit ~= 1 then return nil end
    return { pos = pos, normal = norm(normal), ent = ent, dist = #(pos - from) }
end

-- can the player's hands reach this point (after a step or two towards it)?
local function reachable(pos)
    local pc = GetEntityCoords(PlayerPedId())
    local side = #(vec2(pos.x, pos.y) - vec2(pc.x, pc.y))
    local dz = pos.z - pc.z
    return side <= Config.PlaceDistance and dz <= REACH.up and dz >= -REACH.down
end

local function usable(h)
    if not h or h.normal.z < -0.25 then return false end                  -- no ceilings
    if h.ent ~= 0 and GetEntityType(h.ent) == 2 then return false end      -- not on vehicles (they drive away)
    return true
end

-- the aimed surface point: { pos, normal, ok } (ok = in reach), or nil when nothing usable is aimed at
local function aimedSurface()
    local cc, dir, right, up = camBasis()
    local main = probe(cc, cc + dir * AIM.length)
    if usable(main) and reachable(main.pos) then return { pos = main.pos, normal = main.normal, ok = true } end
    local best
    for i = 0, AIM.ringCount - 1 do
        local a = i / AIM.ringCount * math.pi * 2.0
        local o = (right * math.cos(a) + up * math.sin(a)) * AIM.ring
        local h = probe(cc + o, cc + o + dir * AIM.length)
        if usable(h) and reachable(h.pos) and (not best or h.dist < best.dist) then best = h end
    end
    if best then return { pos = best.pos, normal = best.normal, ok = true } end
    if usable(main) then return { pos = main.pos, normal = main.normal, ok = false } end
    return nil
end

-- device axes on a surface: back face on the surface; on floors the display end points away from the camera,
-- on walls and poles it points up. spinDeg turns it around the surface normal.
local function surfaceBasis(normal, spinDeg)
    local up = normal
    local floor = up.z > 0.75
    local fwd
    if floor then
        local h = math.rad(GetGameplayCamRot(2).z)
        fwd = vec3(-math.sin(h), math.cos(h), 0.0)
    else
        fwd = vec3(0.0, 0.0, 1.0)
    end
    fwd = norm(fwd - up * dot(fwd, up))
    local s = math.rad(spinDeg)
    fwd = norm(fwd * math.cos(s) + cross(up, fwd) * math.sin(s))
    return fwd, up, floor
end

local function poseRot(fwd, up)
    return RotFromBasis(cross(fwd, up), fwd, up)
end

-- the spot that would be used if the player pressed E now (exact, not smoothed)
local function findSpot()
    local s = aimedSurface()
    if not s then return nil end
    local fwd, up, floor = surfaceBasis(s.normal, spin)
    return { coords = s.pos + up * 0.003, rot = poseRot(fwd, up), fwd = fwd, up = up, normal = s.normal, floor = floor, ok = s.ok }
end

-- glide the preview towards the spot (no jitter, no popping); jumps and face changes snap
local function smoothPose(spot, dt)
    local k = 1.0 - math.exp(-dt * AIM.smooth)
    local d = ((spin - spinShown + 540.0) % 360.0) - 180.0
    spinShown = (spinShown + d * k) % 360.0
    local fwd, up = surfaceBasis(spot.normal, spinShown)
    local pos = spot.coords
    if shown and #(shown.pos - pos) < AIM.snap and dot(shown.up, up) > 0.7 then
        pos = shown.pos + (pos - shown.pos) * k
        up = norm(shown.up + (up - shown.up) * k)
        fwd = shown.fwd + (fwd - shown.fwd) * k
        fwd = norm(fwd - up * dot(fwd, up))
    end
    shown = { pos = pos, fwd = fwd, up = up }
    return pos, poseRot(fwd, up)
end

-- small dot in the screen centre: where the ray goes. white = can place, red = too far, grey = nothing to place on
local function drawReticle(state)
    local r, g, b = 160, 160, 160
    if state == 'ok' then r, g, b = 255, 255, 255 elseif state == 'far' then r, g, b = 235, 60, 50 end
    local ar = GetAspectRatio(false)
    DrawRect(0.5, 0.5, 0.0060 / ar, 0.0060, 0, 0, 0, 150)
    DrawRect(0.5, 0.5, 0.0036 / ar, 0.0036, r, g, b, 235)
end

local function startCarryAnim()
    local ped = PlayerPedId()
    if loadDict(CARRY.dict) then
        TaskPlayAnim(ped, CARRY.dict, CARRY.clip, 4.0, -4.0, -1, 49, 0.0, false, false, false)
    end
end

local function holdDevice()
    local ped = PlayerPedId()
    dev:setLights(false)
    dev:attachToPed(ped, CARRY.bone, CARRY.off, CARRY.rot)
    startCarryAnim()
end

local function setAimCamera(on)
    if not Config.CloseCameraWhileCarrying then return end
    if on then
        prevView = GetFollowPedCamViewMode()
        if prevView ~= 4 then SetFollowPedCamViewMode(0) end   -- closer third-person camera (first person stays)
    elseif prevView then
        SetFollowPedCamViewMode(prevView)
        prevView = nil
    end
end

local function stopAll()
    local ped = PlayerPedId()
    if ghost then ghost:delete() end
    if dev then dev:delete() end
    ghost, dev, shown = nil, nil, nil
    StopAnimTask(ped, CARRY.dict, CARRY.clip, 2.0)
    lib.hideTextUI()
    shownHelp = nil
    setAimCamera(false)
    busy = false
end

local function fmt(s) return ('%02d:%02d'):format(math.min(99, s // 60), s % 60) end

-- timer setup on the device itself. returns seconds, or nil when cancelled
local function setupTimer()
    local secs = Config.Timer.default
    dev:setLights(true)
    dev:setText(fmt(secs), true)
    local cam = EntityCam(dev.body, CLOSE_VIEWS.display[1], CLOSE_VIEWS.display[2], CLOSE_VIEWS.display[3])
    lib.showTextUI(Config.Text.timerHelp, { position = 'right-center' })
    local result
    local blinkAt, visible = 0, true
    while result == nil do
        DisableAllControlActions(0)
        SetEntityLocallyInvisible(PlayerPedId())         -- the close-up camera sits where the player's arms are
        local d = 0
        if IsDisabledControlJustPressed(0, 172) then d = Config.Timer.step end          -- arrow up
        if IsDisabledControlJustPressed(0, 173) then d = -Config.Timer.step end         -- arrow down
        if IsDisabledControlJustPressed(0, 175) then d = Config.Timer.bigStep end       -- arrow right
        if IsDisabledControlJustPressed(0, 174) then d = -Config.Timer.bigStep end      -- arrow left
        if d ~= 0 then
            secs = math.max(Config.Timer.min, math.min(Config.Timer.max, secs + d))
            dev:setText(fmt(secs))
            PlayLocalSound(Config.Beep.file, 0.25)
        end
        if IsDisabledControlJustPressed(0, 191) or IsDisabledControlJustPressed(0, 201) then       -- enter
            dev:press('confirm')
            result = secs
        elseif IsDisabledControlJustPressed(0, 194) or IsDisabledControlJustPressed(0, 202) then   -- backspace / esc
            dev:press('cancel')
            result = false
        end
        if GetGameTimer() > blinkAt then
            visible = not visible
            dev:blink(visible)
            blinkAt = GetGameTimer() + 500
        end
        if IsEntityDead(PlayerPedId()) then result = false end
        -- moved away from the device meanwhile (knocked over by a car, teleported): the setup is dropped
        if #(GetEntityCoords(PlayerPedId()) - GetEntityCoords(dev.body)) > 5.0 then result = false end
        Wait(0)
    end
    Wait(200)
    lib.hideTextUI()
    EndCam(cam, true)
    return result or nil
end

-- step up to the spot: in front of a wall/pole along its surface normal, or just short of a floor spot
local function walkTo(spot)
    local ped = PlayerPedId()
    local pc = GetEntityCoords(ped)
    local away
    if spot.floor then
        away = vec2(pc.x - spot.coords.x, pc.y - spot.coords.y)
    else
        away = vec2(spot.normal.x, spot.normal.y)
    end
    away = (#away > 0.01) and (away / #away) or vec2(0.0, -1.0)
    local gap = spot.floor and 0.75 or 0.62
    local stand = vec3(spot.coords.x + away.x * gap, spot.coords.y + away.y * gap, pc.z)
    local heading = GetHeadingFromVector_2d(spot.coords.x - stand.x, spot.coords.y - stand.y)
    if #(vec2(pc.x, pc.y) - vec2(stand.x, stand.y)) > 0.3 then
        TaskGoStraightToCoord(ped, stand.x, stand.y, stand.z, 1.0, 3000, heading, 0.15)
        local t = GetGameTimer() + 3000
        while GetGameTimer() < t do
            local p = GetEntityCoords(ped)
            if #(vec2(p.x, p.y) - vec2(stand.x, stand.y)) < 0.25 then break end
            DisableControlAction(0, 30, true)
            DisableControlAction(0, 31, true)
            Wait(0)
        end
    end
    TaskTurnPedToFaceCoord(ped, spot.coords.x, spot.coords.y, spot.coords.z, 600)
    Wait(600)
end

local function plant(spot)
    local ped = PlayerPedId()
    lib.hideTextUI()
    shownHelp = nil
    if ghost then ghost:delete(); ghost = nil end
    shown = nil
    walkTo(spot)
    StopAnimTask(ped, CARRY.dict, CARRY.clip, 2.0)
    -- kneel for floors and for low spots on walls/legs; reach forward for everything at chest height
    local low = spot.coords.z < GetEntityCoords(ped).z - 0.5
    local a = (spot.floor or low) and PLANT_FLOOR or PLANT_WALL
    if loadDict(a.dict) then
        TaskPlayAnim(ped, a.dict, a.clip, 4.0, -4.0, a.time, a.flag, 0.0, false, false, false)
    end
    Wait(math.floor(a.time * 0.55))
    dev:detach(spot.coords, spot.rot)
    Wait(math.floor(a.time * 0.45))
    ClearPedTasks(ped)

    local secs = setupTimer()
    if not secs then
        holdDevice()
        return false
    end
    local ok, why = lib.callback.await('abg_c4:plant', false, { coords = spot.coords, rot = spot.rot, seconds = secs })
    if not ok then
        notify(why or 'failed', 'error')
        holdDevice()
        return false
    end
    PlayLocalSound(Config.ArmSound.file, Config.ArmSound.volume)
    notify('planted', 'success')
    return true
end

local function carryLoop()
    while busy and dev do
        local ped = PlayerPedId()
        if IsEntityDead(ped) or IsPedInAnyVehicle(ped, false) then break end
        for _, c in ipairs({ 21, 22, 23, 24, 25, 37, 44, 45, 140, 141, 142, 14, 15, 16, 17, 99, 100, 115, 116 }) do
            DisableControlAction(0, c, true)
        end
        if not IsEntityPlayingAnim(ped, CARRY.dict, CARRY.clip, 3) then startCarryAnim() end
        local step = IsDisabledControlPressed(0, 21) and 5.0 or 15.0         -- hold Shift for fine turning
        if IsDisabledControlJustPressed(0, 241) then spin = (spin + step) % 360.0 end
        if IsDisabledControlJustPressed(0, 242) then spin = (spin - step) % 360.0 end

        local spot = findSpot()
        local help, state
        if spot then
            local pos, rot = smoothPose(spot, GetFrameTime())
            if not ghost then ghost = Assembly.new(pos, rot, { alpha = 160 }) end
            if ghost then
                ghost:moveTo(pos, rot)
                local a = spot.ok and 160 or 60
                if ghost.alpha ~= a then ghost:setAlpha(a) end
            end
            state = spot.ok and 'ok' or 'far'
            help = spot.ok and Config.Text.carryHelp or Config.Text.tooFar
        else
            if ghost then ghost:delete(); ghost = nil end
            shown = nil
            state = 'none'
            help = Config.Text.noSurface
        end
        drawReticle(state)
        if help ~= shownHelp then
            lib.showTextUI(help, { position = 'right-center' })
            shownHelp = help
        end

        if IsControlJustPressed(0, 47) then break end                       -- G: put it away
        if spot and spot.ok and (IsControlJustPressed(0, 38) or IsDisabledControlJustPressed(0, 24)) then   -- E or left click: place
            if plant(spot) then
                dev:delete()
                dev = nil
                break
            end
        end
        Wait(0)
    end
    stopAll()
end

local function startCarry()
    if busy then return end
    local ped = PlayerPedId()
    if IsPedInAnyVehicle(ped, false) or IsEntityDead(ped) then return end
    busy = true
    spin, spinShown, shown = 0.0, 0.0, nil
    dev = Assembly.new(GetEntityCoords(ped), vec3(0, 0, 0))
    if not dev then
        busy = false
        return
    end
    holdDevice()
    setAimCamera(true)
    CreateThread(carryLoop)
end

-- other client scripts ask this before using E near a device
function C4CarryBusy() return busy end

-- ox_inventory: client = { export = 'abg_c4.useItem' }
exports('useItem', function()
    startCarry()
end)

AddEventHandler('onResourceStop', function(res)
    if res == GetCurrentResourceName() and busy then stopAll() end
end)
