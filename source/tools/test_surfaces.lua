local function read(path)
    local f = assert(io.open(path))
    local src = f:read('a')
    f:close()
    return (src:gsub('`([%w_]+)`',"'%1'"))
end
local v = {}
v.__sub = function(a,b) return vec3(a.x-b.x,a.y-b.y,a.z-b.z) end
v.__len = function(a) return math.sqrt(a.x*a.x+a.y*a.y+a.z*a.z) end
function vec3(x,y,z) return setmetatable({x=x,y=y,z=z},v) end
for _,name in ipairs({'slods','joint_slods','rail'}) do
    assert(load(read('shared/'..name..'.lua')))()
end
local function model(id,name,mask)
    for _,l in ipairs(ABG_SLODS[id]) do
        if l.model==name and l.zones==mask then return l.swap end
    end
end
local seen={}
for a=0,7 do for b=0,7 do
    for _,name in ipairs({'cs3_railway_track01','cs4_railway_trk01','cs3_railway_track01_lod','cs4_railway_trk01_lod'}) do
        local x,y=model('bridge_approach',name,a),model('bridge_river',name,b)
        local value=x or y
        if x and y then
            value=assert(ABG_SHARED_BLOCKS[name].variants[a..'_'..b])
        end
        if value and value~='abg_empty' then
            assert(io.open('stream/track/'..value..'.ydr','rb')):close()
            seen[value]=true
        end
    end
end end
local n=0
for _ in pairs(seen) do n=n+1 end
assert(n==122,n)
local world=read('client/world.lua')
assert(load(world))
local src=world:match('(local function stopLayers.-)%-%- b: { coords')
local drop=assert(load(src..' return dropBurn'))()
local result,wet,normal,top,level
function CollapseSurfaceCeiling() return 45.9 end
function StartExpensiveSynchronousShapeTestLosProbe(x,y,z) top=z return 1 end
function GetShapeTestResult() return 2,result,vec3(0,0,22),vec3(0,0,normal) end
function GetWaterHeightNoWaves() return wet,level end
function StopParticleFxLooped() end
local b={raw=vec3(0,0,48),coords=vec3(0,0,48),smokeFx={1},fireFx={1}}
result,wet,normal=false,false,1
drop(b)
assert(top==45.9 and not b.supported)
result,wet,level=true,true,26
drop(b)
assert(not b.supported)
wet,normal=false,0
drop(b)
assert(not b.supported)
normal=1
drop(b)
assert(b.supported and b.coords.z==22 and not next(b.fireFx) and not next(b.smokeFx))
result=false
drop(b)
assert(not b.supported)
print('PASS 64 joint states, '..n..' rail variants, ground, missing support, wall and water')
