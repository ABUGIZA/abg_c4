"""Pack each baked scenario separately so a client never parses unrelated tracks."""
import math
import re
import struct
from pathlib import Path


def pack(path):
    out = path.parent.parent / 'motion'
    out.mkdir(exist_ok=True)
    cases = re.split(r"^    \['([-+a-z0-9]+)'\] = ", path.read_text(), flags=re.M)
    assert len(cases) >= 3
    for name, body in zip(cases[1::2], cases[2::2]):
        duration = float(re.search(r'dur = ([\d.]+)', body)[1])
        impacts = re.findall(r'\{ ([-0-9., ]+) \}', re.search('impacts = (.*)', body)[1])
        tracks = re.findall(r'^        \[(\d+)\] = \{ (.*?) \}', body, re.M)
        assert tracks
        key = name.replace('+','pos').replace('-','neg')
        with (out / f'{path.stem}_{key}.bin').open('wb') as f:
            f.write(struct.pack('<4sfHH', b'ABG2', duration, len(impacts), len(tracks)))
            for impact in impacts:
                f.write(struct.pack('<4f', *map(float,impact.split(','))))
            for index, values in tracks:
                frames = list(map(float, values.split(',')))
                assert len(frames) % 8 == 0 and all(map(math.isfinite, frames))
                assert all(t < u for t,u in zip(frames[::8],frames[8::8]))
                f.write(struct.pack('<HH', int(index), len(frames)//8))
                f.write(struct.pack(f'<{len(frames)}f', *frames))


if __name__ == '__main__':
    for source in (Path(__file__).resolve().parents[2]/'client/frac').glob('*.lua'):
        pack(source)
