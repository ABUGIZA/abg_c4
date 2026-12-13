"""Append a gravity tail to measured clearances. Always read the original
bake from the unmodified source directory passed as the first argument.
Run python apply_settle.py ORIGINAL_RESOURCE DROP_JSON OUTPUT_RESOURCE.
"""
import json
import math
import re
import sys
from pathlib import Path
from pack_motion import pack


def extend(body, offsets):
    end = float(re.search(r'dur = ([\d.]+)',body)[1])
    used = set()

    def append(match):
        nonlocal end
        key,frames = match.groups()
        if key not in offsets:
            return match[0]
        used.add(key)
        distance = float(offsets[key])
        assert 0 < distance < 300
        row = list(map(float,frames.split(',')[-8:]))
        duration = math.sqrt(2*distance/9.81)
        steps = max(2,math.ceil(duration*30))
        extra = []
        for i in range(1,steps+1):
            u = i/steps
            extra += [row[0]+u*duration,row[1],row[2],row[3]-distance*u*u,*row[4:]]
        end = max(end,extra[-8])
        return match[0][:-2]+', '+', '.join(f'{n:.5f}' for n in extra)+' }'

    body = re.sub(r'^        \[(\d+)\] = \{ (.*?) \}',append,body,flags=re.M)
    assert used==offsets.keys()
    duration = f'{math.ceil(end*100-1e-6)/100:.2f}'
    return re.sub(r'dur = [\d.]+','dur = '+duration,body,count=1),duration


def apply(src, drops, target):
    assert src.resolve()!=target.resolve()
    for folder in ('client/frac','shared/frac'):
        (target/folder).mkdir(exist_ok=True,parents=True)
    todo = json.loads(drops.read_text())
    for path in sorted((src/'client/frac').glob('*.lua')):
        meta = Path('shared/frac',path.stem+'_bake.lua')
        header = (src/meta).read_text()
        raw = re.split(r"(^    \['[-+a-z0-9]+'\] = )",path.read_text(),flags=re.M)
        changed = False
        for index in range(1,len(raw),2):
            name = raw[index].split("'")[1]
            key = path.stem+'_'+name.replace('+','pos').replace('-','neg')
            offsets = todo.pop(key)
            if not offsets: continue
            changed = True
            raw[index+1],duration = extend(raw[index+1],offsets)
            header,n = re.subn("(name = '"+re.escape(name)+"', dur = )[0-9.]+",lambda m:m[1]+duration,header)
            assert n==1
        if changed:
            file = target/'client/frac'/path.name
            file.write_text(''.join(raw))
            (target/meta).write_text(header)
            pack(file)
    assert not todo


if __name__=='__main__':
    apply(*map(Path,sys.argv[1:]))
