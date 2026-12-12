"""Trim the FIB tower's static visibility blockers, preserving the other
buildings, terrain and plaza in each map. Run in Blender with -- <map cache>.
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from slodcut import RES, TARGET, read_structures, save_asset, try_load_asset


def main(root):
    st = read_structures()['ls_fib_tower']
    out = RES/'stream/visibility'
    out.mkdir(exist_ok=True)
    for f in root.glob('*/*dt1_occl_*.ymap'):
        obj = try_load_asset(str(f))
        count = 0
        for m in obj.model_occluders or []:
            points = m.vertices[m.indices].mean(axis=1) - st['origin']
            remove = np.all(np.abs(points[:, :2]) < [37.7,32.7],axis=1) & (points[:,2]+st['origin'][2] > 46)
            if remove.any():
                count += int(remove.sum())
                used,inv = np.unique(m.indices[~remove].ravel(), return_inverse=True)
                m.vertices = m.vertices[used].copy()
                m.indices = inv.reshape(-1,3).astype(m.indices.dtype)
        if count:
            obj.model_occluders = [m for m in obj.model_occluders if len(m.indices)]
            save_asset(obj, TARGET, out, f.stem)
            check = try_load_asset(str(out/f.name))
            assert len(check.model_occluders) == len(obj.model_occluders)
            print(f.name, count, 'tower triangles removed')


if __name__ == '__main__':
    main(Path(sys.argv[-1]))
