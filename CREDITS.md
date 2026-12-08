# abg_c4 — credits and licences

## Sounds (html/sounds)

| File | Source | Author | Licence |
|---|---|---|---|
| `beep.ogg` | "Digital watch, beep #1", BigSoundBank sound no. 2254 — https://bigsoundbank.com/digital-watch-beep-1-s2254.html (file: https://bigsoundbank.com/UPLOAD/ogg/2254.ogg) | Joseph SARDIN | CC0 (public domain) |
| `arm.ogg` | "Digital watch, beep #2", BigSoundBank sound no. 2255 — https://bigsoundbank.com/digital-watch-beep-2-s2255.html (file: https://bigsoundbank.com/UPLOAD/ogg/2255.ogg) | Joseph SARDIN | CC0 (public domain) |

| `fire.ogg` | "Big Branching Fire #1", BigSoundBank sound no. 987 — https://bigsoundbank.com/big-branching-fire-1-s0987.html (file: https://bigsoundbank.com/UPLOAD/ogg/0987.ogg) | Joseph SARDIN | CC0 (public domain) |
| `snip.ogg` | "Scissors", BigSoundBank sound no. 8 — https://bigsoundbank.com/scissors-s0008.html (file: https://bigsoundbank.com/UPLOAD/ogg/0008.ogg) | Joseph SARDIN | CC0 (public domain) |

The beeps are real studio recordings of a digital watch (SoundDevices MixPre-3 + Neumann KM184, per the sound pages), not synthesized;
used unchanged. The fire is a real outdoor recording of a burning branch fire (Tascam DR-40 + Sennheiser ME66, per its page);
edited only to loop without a seam: the first 2 seconds are crossfaded into the end, loudness evened out (ffmpeg, 36.4 s, mono).
Downloaded 6 December 2026. Attribution is not required by CC0; it is given here anyway.

Explosion sounds are GTA V's own explosion sounds (the script creates GTA explosions with `AddExplosion`); no explosion audio files are shipped.

## Fire and smoke

GTA V's own particle effects (`des_shipwreck/ent_ray_shipwreck_smoke_plume`, `scr_agencyheistb/scr_agency3b_blding_smoke`,
`core/ent_ray_ch2_farm_fire_u_l`, `core/fire_wrecked_plane_cockpit`, `des_trailerpark/ent_ray_trailerpark_fires`).
Effect names were found in the public GTA V data dump by DurtyFree (github.com/DurtyFree/gta-v-data-dumps, particleEffectsCompact.json)
and chosen by comparing them side by side in game. No game files are shipped.

## Device model and textures (stream)

Built from scratch for this resource by `source/prop_build.py` (Blender 5.2 + Sollumz). The ArtStation piece
"Inert C4 (Explosive)" by Daniil Gibbs was used only as a shape and proportion reference; none of its files or textures were used.

## Targets

The falling structures are GTA V's own map props (`prop_watertower04`, `prop_watertower02`, `prop_rural_windmill`, `prop_pylon_04`);
the resource hides the map copy and moves a copy of the same model. No game files are shipped.

## Buildings and bridges (stream/struct, stream/frac, stream/slod)

The collapsing buildings and bridges are GTA V's own map models (Sandy Shores, Alamo Sea, Harmony and Los Santos areas).
The files in these folders are derived from the game's own map data by the tools in `source/tools`:
- `stream/struct`: the structure's collision polygons are cut out of the area's static collision files (`.ybn`) and kept
  in a separate collision object;
- `stream/frac`: pre-broken chunks of the structures' own models;
- `stream/slod`: far block models with the structure removed.

They contain game data that belongs to Rockstar Games / Take-Two, work only with a legitimate copy of GTA V on FiveM,
and are not covered by this resource's licence.
