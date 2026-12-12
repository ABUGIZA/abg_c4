-- Run with stock Lua 5.4 from the resource root. These stubs only exercise
-- client scene state and the baked data, not GTA streaming or collision.
local function read(file)
    local f = assert(io.open(file,'rb'))
    local data = f:read('a')
    f:close()
    return data
end
local function source(file)
    return (read(file):gsub('`([%w_]+)`',"'%1'"))
end
local function noop() end
local mt = {
    __add=function(a,b) return vec3(a.x+b.x,a.y+b.y,a.z+b.z) end,
    __sub=function(a,b) return vec3(a.x-b.x,a.y-b.y,a.z-b.z) end,
    __mul=function(a,b) return vec3(a.x*b,a.y*b,a.z*b) end,
    __len=function(a) return math.sqrt(a.x*a.x+a.y*a.y+a.z*a.z) end,
}
function vec3(x,y,z) return setmetatable({x=x,y=y,z=z},mt) end
function LoadResourceFile(_,path) return read(path) end
GetCurrentResourceName,CreateThread,AddEventHandler=noop,noop,noop
for _,file in ipairs({'structures','slods','joint_slods','rail','config','effects'}) do
    assert(load(source('shared/'..file..'.lua')))()
end
for id in pairs(ABG_STRUCTURES) do
    for _,suffix in ipairs({'','_bake'}) do
        assert(load(source('shared/frac/'..id..suffix..'.lua')))()
    end
end
assert(load(source('shared/targets.lua')))()
local n,tracks,keys,sites=0,0,0,0
local api=assert(load(source('client/structures.lua')..[[
return {props=proxySites,read=readMotion, pose=trackPose, update=updateBlocks, active=active, sessions=Frac, refresh=reconcile}
]]))()
local contacts,zones=0,0
function GetEntityCoords() return vec3(2,3,4) end
function GetEntityQuaternion() return 0,0,0,1 end
for _,t in ipairs(Config.Targets) do
    if t.proxy then
        contacts=contacts+1
        assert(api.props[t.id].origin==t.coords)
        SetPropContact(t,'moving')
        assert(not api.props[t.id])
        SetPropContact(t,'landed',1)
        assert(api.props[t.id].origin.z==4)
        SetPropContact(t,'standing')
        assert(api.props[t.id].origin==t.coords)
    end
    local id=t.structure
    if id then
        sites=sites+1
        dofile('client/frac/'..id..'.lua')
        local fr=ABG_FRAC[id]
        for index,sc in ipairs(ABG_FRAC_BAKE[id].scenarios) do
            if ABG_FRAC_BAKE[id].kind=='zones' then
                zones=zones+1
                assert(fr.zones.list[index][1]==sc.s0 and fr.zones.list[index][2]==sc.s1)
                for _,ci in ipairs(sc.chunks) do assert(fr.chunks[ci][6]==index) end
            end
            n=n+1
            local packed=api.read(id,sc.name)
            local original=ABG_FRAC_TRACKS[id][sc.name]
            assert(math.abs(packed.dur-original.dur)<.001 and #packed.impacts==#original.impacts)
            local count=0
            for i,tr in pairs(packed) do
                if type(i)=='number' then
                    count=count+1
                    tracks=tracks+1
                    assert(#tr==#original[i]*4)
                    for j=1,#tr,4 do
                        assert(math.abs(string.unpack('<f',tr,j)-original[i][(j+3)//4])<.0001)
                    end
                    keys=keys+#tr//32
                    local p=api.pose(tr,0,1)
                    assert(#(p-fr.chunks[i][2])<.002)
                    local pos,q=api.pose(tr,packed.dur/2,1)
                    assert(pos.x==pos.x and math.abs(q[1]^2+q[2]^2+q[3]^2+q[4]^2-1)<.002)
                    local _,_,last=api.pose(tr,1e9,1)
                    assert(last*32==#tr)
                end
            end
            assert(count==#sc.chunks)
            for _,i in ipairs(sc.chunks) do assert(packed[i]) end
        end
        ABG_FRAC_TRACKS[id]=nil
    end
end
assert(contacts==5 and zones==21)
local queue={}
function CreateThread(fn) queue[#queue+1]=coroutine.create(fn) end
function Wait() coroutine.yield() end
function drain()
    while #queue>0 do
        local co=table.remove(queue,1)
        assert(coroutine.resume(co))
        if coroutine.status(co)~='dead' then queue[#queue+1]=co end
    end
end
RequestModel,SetModelAsNoLongerNeeded,RemoveModelSwap=noop,noop,noop
local applied=0
function CreateModelSwap() applied=applied+1 end
function LoadModel() Wait() return true end
api.update('ls_bridge_steel',1)
assert(coroutine.resume(queue[1]))
api.update('ls_bridge_steel',nil)
drain()
assert(applied==0 and not next(api.active),'stale model published after restore')
api.update('ls_bridge_steel',2)
api.update('ls_bridge_sanandreas',1)
drain()
local function shared()
    for _,l in pairs(api.active) do if l.model=='hei_id2_lod_slod4' then return l.swap end end
end
assert(shared():find('abg_joint_'))
api.update('ls_bridge_sanandreas',nil)
drain()
assert(shared():find('steel'))
api.update('ls_bridge_steel',nil)
drain()
assert(not next(api.active))
print(('PASS %d targets, %d structures, %d scenarios, %d tracks, %d keys, stale and joint swaps'):format(#Config.Targets,sites,n,tracks,keys))
