-- One drawn device = the body model + its separate parts (buttons, four cables, lit parts, display bars).
-- Used by the admin preview, the carried device, the placement ghost and every armed device in the world.
-- All objects are local to this client (never networked); the server only sends positions and states.

local P = ABG_PROP

SEGMENTS = {
    ['0'] = 'abcdef', ['1'] = 'bc', ['2'] = 'abged', ['3'] = 'abgcd', ['4'] = 'fgbc',
    ['5'] = 'afgcd', ['6'] = 'afgedc', ['7'] = 'abc', ['8'] = 'abcdefg', ['9'] = 'abcdfg', ['-'] = 'g', [' '] = '',
}
CABLES = { 'red', 'white', 'yellow', 'blue' }

function LoadModel(model)
    if HasModelLoaded(model) then return true end
    if not IsModelInCdimage(model) then
        print(('[abg_c4] model %s is not streamed (restart the game once after the resource was added)'):format(model))
        return false
    end
    RequestModel(model)
    local t = GetGameTimer() + 5000
    while not HasModelLoaded(model) do
        if GetGameTimer() > t then
            print(('[abg_c4] model %s did not load in 5 s'):format(model))
            return false
        end
        Wait(0)
    end
    return true
end

-- rotation (pitch, roll, yaw; rotation order 2) of an entity whose local x/y/z axes should become right/forward/up
function RotFromBasis(right, fwd, up)
    local pitch = math.deg(math.asin(math.max(-1.0, math.min(1.0, fwd.z))))
    local yaw = math.deg(math.atan(-fwd.x, fwd.y))
    local roll = math.deg(math.atan(-right.z, up.z))
    return vec3(pitch, roll, yaw)
end

-- right/forward/up of a rotation made by RotFromBasis (inverse of the formula above)
function BasisFromRot(rot)
    local a, b, c = math.rad(rot.x), math.rad(rot.y), math.rad(rot.z)
    local ca, sa, cb, sb, cc, sc = math.cos(a), math.sin(a), math.cos(b), math.sin(b), math.cos(c), math.sin(c)
    -- R = Rz(c) * Rx(a) * Ry(b)
    local right = vec3(cc * cb - sc * sa * sb, sc * cb + cc * sa * sb, -ca * sb)
    local fwd = vec3(-sc * ca, cc * ca, sa)
    local up = vec3(cc * sb + sc * sa * cb, sc * sb - cc * sa * cb, ca * cb)
    return right, fwd, up
end

-- scripted camera placed in an entity's own axes (offset and look-at point are local to the entity)
function EntityCam(entity, off, look, fov)
    local p = GetOffsetFromEntityInWorldCoords(entity, off.x, off.y, off.z)
    local t = GetOffsetFromEntityInWorldCoords(entity, look.x, look.y, look.z)
    local cam = CreateCamWithParams('DEFAULT_SCRIPTED_CAMERA', p.x, p.y, p.z, 0.0, 0.0, 0.0, fov or 40.0, false, 2)
    PointCamAtCoord(cam, t.x, t.y, t.z)
    SetCamActive(cam, true)
    RenderScriptCams(true, true, 350, true, false)
    return cam
end

function EndCam(cam, ease)
    if not cam then return end
    RenderScriptCams(false, ease == true, 350, true, false)
    DestroyCam(cam, false)
end

-- close-up views of the device used by the timer setup and the wire cutting
CLOSE_VIEWS = {
    display = { vec3(0.0, -0.20, 0.50), vec3(0.0, 0.14, 0.12), 30.0 },
    cables = { vec3(0.42, -0.05, 0.42), vec3(0.08, 0.06, 0.10), 38.0 },
    wires = { vec3(0.0, -0.34, 0.56), vec3(0.0, 0.04, 0.10), 46.0 },   -- all four cables in view (wire cutting)
}

Assembly = {}
Assembly.__index = Assembly

local function newObject(model, pos)
    if not LoadModel(model) then return nil end
    local e = CreateObjectNoOffset(model, pos.x, pos.y, pos.z, false, false, false)
    SetEntityCollision(e, false, false)
    SetModelAsNoLongerNeeded(model)
    return e
end

-- opts: alpha (number), collision (bool), cut (table colour -> bool)
function Assembly.new(pos, rot, opts)
    opts = opts or {}
    if not LoadModel(P.body) then return nil end
    local self = setmetatable({ parts = {}, lit = {}, bars = {}, cut = {}, lights = false, text = nil, alpha = opts.alpha }, Assembly)
    self.body = CreateObjectNoOffset(P.body, pos.x, pos.y, pos.z, false, false, false)
    SetModelAsNoLongerNeeded(P.body)
    SetEntityRotation(self.body, rot.x, rot.y, rot.z, 2, true)
    FreezeEntityPosition(self.body, true)
    SetEntityCollision(self.body, opts.collision == true, opts.collision == true)
    self.parts.confirm = self:attach(P.buttons.confirm.model)
    self.parts.cancel = self:attach(P.buttons.cancel.model)
    for _, c in ipairs(CABLES) do
        self.cut[c] = opts.cut and opts.cut[c] or false
        self:setCut(c, self.cut[c])
    end
    if self.alpha then self:setAlpha(self.alpha) end
    return self
end

function Assembly:exists()
    return self.body and DoesEntityExist(self.body)
end

function Assembly:attach(model, offset)
    local pos = GetEntityCoords(self.body)
    local e = newObject(model, pos)
    if not e then return nil end
    local o = offset or vec3(0, 0, 0)
    AttachEntityToEntity(e, self.body, 0, o.x, o.y, o.z, 0.0, 0.0, 0.0, false, false, false, false, 2, true)
    if self.alpha then SetEntityAlpha(e, self.alpha, false) end
    return e
end

local function remove(e)
    if e and DoesEntityExist(e) then DeleteEntity(e) end
end

function Assembly:setAlpha(a)
    self.alpha = a
    local function set(e) if e and DoesEntityExist(e) then if a then SetEntityAlpha(e, a, false) else ResetEntityAlpha(e) end end end
    set(self.body)
    for _, e in pairs(self.parts) do set(e) end
    for _, e in ipairs(self.lit) do set(e) end
    for _, e in pairs(self.bars) do set(e) end
end

function Assembly:setCut(colour, cut)
    local c = P.cables[colour]
    if not c then return end
    self.cut[colour] = cut
    remove(self.parts[colour])
    self.parts[colour] = self:attach(cut and c.split or c.intact)
end

-- lights: display backlight, five small lights, indicator (blinks via :blink)
function Assembly:setLights(on)
    if self.lights == on then return end
    self.lights = on
    for i = #self.lit, 1, -1 do remove(self.lit[i]); self.lit[i] = nil end
    remove(self.indicator)
    self.indicator = nil
    if on then
        self.lit[#self.lit + 1] = self:attach(P.screen_on)
        for _, l in ipairs(P.lamps) do self.lit[#self.lit + 1] = self:attach(l.model) end
        self.indicator = self:attach(P.indicator_on)
        self:setText(self.text or '00:00', true)
    else
        self:clearBars()
    end
end

function Assembly:blink(visible)
    if self.indicator and DoesEntityExist(self.indicator) then SetEntityVisible(self.indicator, visible, false) end
end

function Assembly:clearBars()
    for k, e in pairs(self.bars) do remove(e); self.bars[k] = nil end
    self.barsBuilt = false
end

-- all 28 bars + colon are created once, then shown/hidden: cheap to update every second
function Assembly:buildBars()
    self:clearBars()
    for i = 1, 4 do
        local d = P.digits[i]
        for key, b in pairs(P.bars) do
            local e = self:attach(b.model, vec3(d.x + b.x, d.y + b.y, d.z))
            if e then SetEntityVisible(e, false, false) end
            self.bars[i .. key] = e
        end
    end
    self.bars.colon = self:attach(P.colon.model, P.colon.pos)
    self.barsBuilt = true
end

function Assembly:setText(text, force)
    if text == self.text and not force then return end
    self.text = text
    if not self.lights then return end
    if not self.barsBuilt then self:buildBars() end
    local chars = text:gsub(':', '')
    for i = 1, 4 do
        local on = SEGMENTS[chars:sub(i, i)] or ''
        for key in pairs(P.bars) do
            local e = self.bars[i .. key]
            if e then SetEntityVisible(e, on:find(key, 1, true) ~= nil, false) end
        end
    end
end

-- press animation of a button: sink 2 mm for a moment
function Assembly:press(name)
    local e = self.parts[name]
    if not e then return end
    CreateThread(function()
        DetachEntity(e, false, false)
        AttachEntityToEntity(e, self.body, 0, 0.0, 0.0, -0.002, 0.0, 0.0, 0.0, false, false, false, false, 2, true)
        Wait(160)
        if DoesEntityExist(e) and self:exists() then
            DetachEntity(e, false, false)
            AttachEntityToEntity(e, self.body, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, false, false, false, false, 2, true)
        end
    end)
end

function Assembly:moveTo(pos, rot)
    SetEntityCoordsNoOffset(self.body, pos.x, pos.y, pos.z, false, false, false)
    SetEntityRotation(self.body, rot.x, rot.y, rot.z, 2, true)
end

function Assembly:attachToPed(ped, bone, off, rot)
    FreezeEntityPosition(self.body, false)
    AttachEntityToEntity(self.body, ped, GetPedBoneIndex(ped, bone), off.x, off.y, off.z, rot.x, rot.y, rot.z, true, true, false, true, 1, true)
end

function Assembly:detach(pos, rot)
    DetachEntity(self.body, false, false)
    FreezeEntityPosition(self.body, true)
    self:moveTo(pos, rot)
end

function Assembly:delete()
    self:clearBars()
    for i = #self.lit, 1, -1 do remove(self.lit[i]) end
    self.lit = {}
    remove(self.indicator)
    for k, e in pairs(self.parts) do remove(e); self.parts[k] = nil end
    remove(self.body)
    self.body = nil
end
