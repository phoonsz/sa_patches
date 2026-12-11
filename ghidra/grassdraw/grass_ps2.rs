//! Grass as on the PS2: draws the grass triangles the surviving PS3 code keeps, in place of the empty CPlantMgr::Render.
//! Built by ../scripts/patch_grassdraw_ps2.py. No writable statics: the code lives in the executable segment.
//! From grass.rs (the PC look), plus: wind bending (plants.dat WBendScl/WBendVar and the wind the game still computes)
//! and day/night light mixed by the game clock. Surface colour, intensity and opacity are applied here; the models have
//! white vertex colours.
//! Read from the PS2 executable (SLUS_209.46): colour = surface rgb * light >> 8, THEN + ambient, clamped (0x489dd4);
//! fade set to 5 m .. 78 m (0x89cdf0), linear in the squared distance (0x48c064).
//! Read from its VU1 program (0x5d2600), per plant: colour = lit * min(1, (I + VarI * rand) / 256), drawn 1x (not
//! doubled); alpha = plants.dat A * fade, in the GS scale where 128 is opaque; the lean is added to the vertex before
//! the scale, so it is scaled by SclXY too.
#![no_std]

// Filled by the patch script: per surface in plants.dat.
include!(concat!(env!("GRASS_GEN"), "/table.rs"));

const GAME_TOC: u64 = 0x7855e8;
const SET_RENDER_STATE: u64 = 0x73d2c;
const MODEL_INFOS: u32 = 0xa2a344;
const REQUEST_MODEL: u64 = 0x198b10;
const USED_LISTS: u32 = 0x78f8e8;
const SCAN_CODE: u32 = 0x810f20;
/// Owner's choice, not a PS2 value: with the PS2's own opacity the grass is much fainter on the PS3.
/// 2026-12-10e: back to 1.0 = the PS2's opacity. PS2 grass = translucent cards (plants.dat A 16..70 of 128, so each card
/// covers at most 12..55%) blended over each other; at 1.5 the cards were nearly opaque and every overlap showed.
const SOLIDITY: f32 = 1.0;
/// The PS2's GS multiplies the texture by colour/128, the PS3 by colour/255 (PS2 frame dump; owner compared).
/// 2026-12-10b: split between texture and vertex colour per texture (tools/grasstex_gain.py): each model's `gain` is
/// (255/128) / the texture's brightening, so texture * vertex = the PS2's texture * colour / 128 without clamping the 2x.
const GS_TO_PS3: f32 = 1.0;
/// The PS3 draws the world around the grass brighter than the PS2 (same spot, weather and time: ground 1.59, 1.59, 3.04
/// times the PS2's). The grass gets the same gain so that it stands out from the ground as much as on the PS2.
const WORLD_GAIN: [f32; 3] = [1.0, 1.0, 1.0];
const TIME_MS: u32 = 0xa77df0; // game time in milliseconds
const WINDINESS: u32 = 0xc09768; // the weather's wind
const MAX_SORTED: usize = 1024;
const PER_FRAME: u32 = 4000; // safety limit only
/// m^2 of grass cards per frame, nearest first (tri_cost); farther triangles are left out
const BUDGET: f32 = 1500.0;
const FADE_NEAR2: f32 = 5.0 * 5.0;
const FADE_FAR2: f32 = 78.0 * 78.0;
const AMBIENT: u32 = 0xa7756c; // time cycle ambient colour, three floats (getters 0x37ecf4..)
const AMBIENT_SCALE: u32 = 0x7bc7a8;
const CLOCK_HOURS: u32 = 0xa5fc9a; // CClock::Update 0x32b4a0: hours, minutes (bytes), seconds (u16)
const CLOCK_MINUTES: u32 = 0xa5fc9b;
const CLOCK_SECONDS: u32 = 0xa5fc9c;
const RW_GLOBALS: u32 = 0x786fb0; // pointer to the RenderWare globals; their first word is the current camera
const CAMERA: u32 = 0x80b7e8; // where the update keeps the camera position (0x12cd1c)
/// Squared distances; nearer rings are drawn first, so the limit cuts the farthest grass.

#[inline(always)]
unsafe fn rd<T: Copy>(a: u32) -> T {
    core::ptr::read_volatile(a as usize as *const T)
}

#[inline(always)]
unsafe fn wr(a: u32, v: f32) {
    core::ptr::write_volatile(a as usize as *mut f32, v)
}

/// Calls code at `code` with `toc` in r2, through a descriptor of the kind this compiler expects.
#[inline(always)]
unsafe fn call2(code: u64, toc: u64, a: u64, b: u64) {
    let descriptor: [u64; 3] = [code, toc, 0];
    let f: extern "C" fn(u64, u64) = core::mem::transmute(core::hint::black_box(&descriptor).as_ptr());
    f(a, b)
}

/// For comparing the picture's colours with the PS2: the time cycle's current colour set (floats; same order as on the
/// PS2, where it starts at 0x707340; filter colour 1 at index 30, filter colour 2 at 34), the menu brightness and the
/// screen filter actually applied (multiply R, G, B, 1 then add R, G, B, 0), as set by 0x35c00 last frame.
const COLOUR_SET: u32 = 0xa7756c;
const BRIGHTNESS: u32 = 0x7e55d0;
const SCREEN_FILTER: u32 = 0x7d68e8;

/// Writes "TAG xxxxxxxx xxxxxxxx ... newline". Floats are passed as their bits.
#[inline(always)]
unsafe fn emit<const N: usize>(print: u64, tag: u32, values: [u32; N]) {
    let mut line = core::mem::MaybeUninit::<[u8; 96]>::uninit();
    let text = line.as_mut_ptr() as *mut u8;
    let mut at = 0usize;
    for i in 0..4 {
        core::ptr::write_volatile(text.add(at), (tag >> (24 - 8 * i)) as u8);
        at += 1;
    }
    for n in 0..N {
        let v = core::ptr::read_volatile(values.as_ptr().add(n));
        core::ptr::write_volatile(text.add(at), b' ');
        at += 1;
        for k in 0..8 {
            let digit = ((v >> (28 - 4 * k)) & 15) as u8;
            core::ptr::write_volatile(text.add(at), if digit < 10 { b'0' + digit } else { b'A' + digit - 10 });
            at += 1;
        }
    }
    core::ptr::write_volatile(text.add(at), b'\n');
    call2(print, GAME_TOC, text as u64, at as u64 + 1);
}

struct Random(u32);

impl Random {
    /// 0 .. 1
    #[inline(always)]
    fn next(&mut self) -> f32 {
        self.0 = self.0.wrapping_mul(1664525).wrapping_add(1013904223);
        (self.0 >> 16) as i32 as f32 * (1.0 / 65536.0)
    }
}

#[inline(always)]
unsafe fn entry(surface: u8) -> Option<&'static Surface> {
    SURFACES.iter().find(|s| s.id == surface)
}

#[inline(always)]
unsafe fn squared_distance(tri: u32) -> f32 {
    let mut far = 0.0f32;
    for axis in 0..3 {
        let d = rd::<f32>(tri + 0x24 + 4 * axis) - rd::<f32>(CAMERA + 4 * axis);
        far += d * d;
    }
    far
}

/// False when the triangle's sphere is behind the camera or far to the side of it.
#[inline(always)]
unsafe fn in_view(tri: u32) -> bool {
    let globals: u32 = rd(RW_GLOBALS);
    let camera: u32 = if globals == 0 { 0 } else { rd(globals) };
    let frame: u32 = if camera == 0 { 0 } else { rd(camera + 4) };
    if frame == 0 {
        return true;
    }
    let (mut along, mut far) = (0.0f32, 0.0f32);
    for axis in 0..3 {
        let d = rd::<f32>(tri + 0x24 + 4 * axis) - rd::<f32>(frame + 0x80 + 4 * axis);
        along += d * rd::<f32>(frame + 0x70 + 4 * axis);
        far += d * d;
    }
    let reach = along + rd::<f32>(tri + 0x30);
    reach > 0.0 && reach * reach > 0.16 * far
}

/// in_view for one plant: its root `at` and a radius
#[inline(always)]
unsafe fn plant_in_view(at: &[f32; 3], radius: f32) -> bool {
    let globals: u32 = rd(RW_GLOBALS);
    let camera: u32 = if globals == 0 { 0 } else { rd(globals) };
    let frame: u32 = if camera == 0 { 0 } else { rd(camera + 4) };
    if frame == 0 {
        return true;
    }
    let (mut along, mut far) = (0.0f32, 0.0f32);
    for axis in 0..3 {
        let d = *at.get_unchecked(axis) - rd::<f32>(frame + 0x80 + 4 * axis as u32);
        along += d * rd::<f32>(frame + 0x70 + 4 * axis as u32);
        far += d * d;
    }
    let reach = along + radius;
    reach > 0.0 && reach * reach > 0.16 * far
}

/// 0 by day, 1 by night, an hour of dusk and dawn between (CCustomBuildingRenderer::UpdateDayNightBalanceParam).
#[inline(always)]
unsafe fn night_balance() -> f32 {
    let minutes = (rd::<u8>(CLOCK_HOURS) as i32 * 60 + rd::<u8>(CLOCK_MINUTES) as i32) as f32
        + rd::<u16>(CLOCK_SECONDS) as i32 as f32 / 60.0;
    if minutes < 360.0 {
        1.0
    } else if minutes < 420.0 {
        (420.0 - minutes) / 60.0
    } else if minutes < 1200.0 {
        0.0
    } else if minutes < 1260.0 {
        1.0 - (1260.0 - minutes) / 60.0
    } else {
        1.0
    }
}

#[inline(always)]
unsafe fn ambient(channel: u32) -> u32 {
    let v = rd::<f32>(AMBIENT + 4 * channel) * rd::<f32>(AMBIENT_SCALE) * 255.0;
    if v <= 0.0 {
        0
    } else if v >= 255.0 {
        255
    } else {
        v as i32 as u32
    }
}

/// The PS2 sways its grass with one wave of 4096 ms whatever the weather (0x4897e0, called from its update at 0x4895d4):
/// sin(2 pi t) * (0.005 + 0.01 * windiness). The PS3's own value changes to random gusts above a windiness of 0.5.
#[inline(always)]
unsafe fn ps2_wind() -> f32 {
    let t = (rd::<u32>(TIME_MS) & 4095) as i32 as f32 * (1.0 / 4096.0);
    let (half, sign) = if t < 0.5 { (2.0 * t, 1.0) } else { (2.0 * t - 1.0, -1.0) };
    let q = half * (1.0 - half);
    // sine of half a turn, within 0.2 %, without a library call
    sign * (16.0 * q / (5.0 - 4.0 * q)) * (0.005 + 0.01 * rd::<f32>(WINDINESS))
}

/// surface colour * ground light + ambient, at most 255. The intensity is applied per plant.
#[inline(always)]
unsafe fn shade(base: u8, add: u32, light: u32) -> f32 {
    let lit = (base as u32 * light >> 8) + add;
    (if lit > 255 { 255 } else { lit }) as i32 as f32
}

/// RwIm3D (as the game's shadows and clouds use it): Transform(vertices, count, matrix, flags), RenderIndexedPrimitive
/// (type, indices, count), End. The shared buffers: TempBufferVertices (36-byte RwIm3DVertex: position, normal, RGBA bytes
/// at 0x18, u 0x1c, v 0x20) and TempBufferIndices (u16).
const IM3D_TRANSFORM: u64 = 0x69514;
const IM3D_INDEXED: u64 = 0x69684;
const IM3D_END: u64 = 0x69620;
const VB: u32 = 0xbe6868; // 0x20000 bytes
/// 2026-12-10c: one texture for all grass, the PS2's own layout: txgrass0_0 now holds the atlas (128x256: column = slot,
/// row = band, as the PS2's txgrassbig0/1), so every plant goes into one stream strictly far to near, flushed only when
/// the vertex buffer is full. The indices of a full buffer are a constant table (INDICES, table.rs).
const PLANTS_PER_FLUSH: u32 = 113; // 113 * 32 vertices * 36 bytes fits the 0x20000-byte buffer
const IM3D_FLAGS: u64 = 0x19; // rwIM3D_VERTEXUV | VERTEXXYZ | VERTEXRGBA
const TRILIST: u64 = 3;
/// Sorted triangles are drawn in groups this big: inside a group the plants are drawn texture by texture (one Im3D call
/// each), the groups themselves far to near.

#[inline(always)]
unsafe fn call4(code: u64, toc: u64, a: u64, b: u64, c: u64, d: u64) -> u64 {
    let descriptor: [u64; 3] = [code, toc, 0];
    let f: extern "C" fn(u64, u64, u64, u64) -> u64 = core::mem::transmute(core::hint::black_box(&descriptor).as_ptr());
    f(a, b, c, d)
}

struct Batch {
    raster: u32,
    verts: u32,
}

#[inline(always)]
unsafe fn flush(batch: &mut Batch) {
    if batch.verts > 0 && batch.raster != 0 {
        call2(SET_RENDER_STATE, GAME_TOC, 1, batch.raster as u64);
        if !NO_SUBMIT && call4(IM3D_TRANSFORM, GAME_TOC, VB as u64, batch.verts as u64, 0, IM3D_FLAGS) as u32 != 0 {
            call4(IM3D_INDEXED, GAME_TOC, TRILIST, INDICES.as_ptr() as u64, (batch.verts / 32 * 48) as u64, 0);
            call4(IM3D_END, GAME_TOC, 0, 0, 0, 0);
        }
    }
    batch.verts = 0;
}

#[inline(always)]
unsafe fn model(id: u16) -> Option<&'static Model> {
    MODELS.iter().find(|m| m.id == id)
}

/// The texture raster of a plant model (material 0), or 0 while it is not loaded (then the streaming is asked for it).
#[inline(always)]
unsafe fn raster_of(id: u16) -> u32 {
    let info: u32 = rd(MODEL_INFOS + 4 * id as u32);
    if info == 0 {
        return 0;
    }
    let atomic: u32 = rd(info + 0x34);
    if atomic == 0 {
        call2(REQUEST_MODEL, GAME_TOC, id as u64, 0x1a);
        return 0;
    }
    let geometry: u32 = rd(atomic + 0x18);
    if geometry == 0 {
        return 0;
    }
    let (list, count): (u32, u32) = (rd(geometry + 0x20), rd(geometry + 0x24));
    if list == 0 || count == 0 {
        return 0;
    }
    let material: u32 = rd(list);
    let texture: u32 = if material == 0 { 0 } else { rd(material) };
    if texture == 0 { 0 } else { rd(texture) }
}

#[inline(always)]
unsafe fn atlas_raster() -> u32 {
    raster_of(ATLAS_MODEL)
}

/// The plants of one kind on one collision triangle, into the batch (same positions, sizes, wind and colours as the
/// PS2: the random numbers are drawn in the same order as before).
#[inline(always)]
unsafe fn emit_kind(tri: u32, kind: u32, batch: &mut Batch, drawn: &mut u32) {
    let Some(surface) = entry(rd::<u8>(tri + 0x46)) else { return };
    let plant = surface.plants.get_unchecked(kind as usize);
    if plant.model == 0 {
        return;
    }
    let Some(shape) = model(plant.model) else { return };
    // collision face light: low nibble by day, high nibble by night, at most 127 (PS2 0x489dd4: nibble * 0.5 / 15 * 255)
    let face = rd::<u8>(tri + 0x47);
    let night = night_balance();
    let light = (((face >> 4) as i32 as f32 * night + (face & 15) as i32 as f32 * (1.0 - night)) * 8.5) as i32 as u32;
    let add = [ambient(0), ambient(1), ambient(2)];
    let wind = ps2_wind();
    // as on the PC: rounded up to the next multiple of 8
    let count = (rd::<u16>(tri + 0x40 + 2 * kind) as u32 + 8) & !7;
    let mut random = Random(rd::<u32>(tri + 0x34 + 4 * kind) ^ tri);
    let r = shade(plant.rgb[0], add[0], light);
    let g = shade(plant.rgb[1], add[1], light);
    let blue = shade(plant.rgb[2], add[2], light);
    // plants.dat opacity, from the GS scale (128 opaque) to the 255 of the material, then more solid by eye
    let opacity = plant.alpha as i32 as f32 * (255.0 / 128.0) * SOLIDITY;
    for _ in 0..count {
        if *drawn >= 2 * PER_FRAME {
            return;
        }
        let (mut a, mut b) = (random.next(), random.next());
        if a + b > 1.0 {
            a = 1.0 - a;
            b = 1.0 - b;
        }
        let c = 1.0 - a - b;
        let mut at = [0.0f32; 3];
        let mut near = 0.0f32;
        for axis in 0..3u32 {
            let p = a * rd::<f32>(tri + 4 * axis) + b * rd::<f32>(tri + 0xc + 4 * axis) + c * rd::<f32>(tri + 0x18 + 4 * axis);
            *at.get_unchecked_mut(axis as usize) = p;
            let d = p - rd::<f32>(CAMERA + 4 * axis);
            near += d * d;
        }
        let xy = plant.scale_xy + plant.var_xy * random.next();
        let z = plant.scale_z + plant.var_z * random.next();
        // final_bend = [1 + var * rand(-1, 1)] * [global wind * scale] (plants.dat header)
        let bend = (1.0 + plant.bend_var * (2.0 * random.next() - 1.0)) * wind * plant.bend;
        let k = (plant.intensity as i32 as f32 + plant.intensity_var as i32 as f32 * random.next()) * (1.0 / 256.0);
        let k = if k > 1.0 { 1.0 } else { k };
        if near < 1.0 || near >= FADE_FAR2 {
            continue; // the PC leaves out plants within a metre of the camera
        }
        let fade = if near <= FADE_NEAR2 { 1.0 } else { (FADE_FAR2 - near) / (FADE_FAR2 - FADE_NEAR2) };
        let alpha = opacity * fade;
        let alpha = if alpha >= 255.0 { 255 } else { alpha as i32 as u32 };
        if alpha == 0 {
            continue;
        }
        let bright = |v: f32, gain: f32| {
            let v = v * k * GS_TO_PS3 * shape.gain * gain;
            if v >= 255.0 { 255 } else { v as i32 as u32 }
        };
        let colour = bright(r, WORLD_GAIN[0]) << 24 | bright(g, WORLD_GAIN[1]) << 16 | bright(blue, WORLD_GAIN[2]) << 8 | alpha;
        // plant outside the camera's view cone (the triangle test, per plant; radius = its size)
        if !plant_in_view(&at, xy + z) {
            continue;
        }
        if batch.verts + 32 > PLANTS_PER_FLUSH * 32 {
            flush(batch);
        }
        // the model's matrix as before: right (xy, 0, 0), up (0, xy, 0), at (bend xy, bend xy, z), position
        // DEGENERATE (diagnostic): every vertex at the plant's root -> same CPU and submit work, no pixels drawn
        let (xy, z) = if DEGENERATE { (0.0, 0.0) } else { (xy, z) };
        let lean = bend * xy;
        let first = batch.verts;
        for v in 0..32usize {
            let p = shape.verts.get_unchecked(v);
            let out = VB + 36 * (first + v as u32);
            let (px, py, pz) = (*p.get_unchecked(0), *p.get_unchecked(1), *p.get_unchecked(2));
            wr(out, *at.get_unchecked(0) + px * xy + pz * lean);
            wr(out + 4, *at.get_unchecked(1) + py * xy + pz * lean);
            wr(out + 8, *at.get_unchecked(2) + pz * z);
            wr(out + 12, 0.0);
            wr(out + 16, 0.0);
            wr(out + 20, 1.0);
            core::ptr::write_volatile((out + 0x18) as usize as *mut u32, colour);
            wr(out + 0x1c, (shape.slot + *p.get_unchecked(3)) * 0.5);
            wr(out + 0x20, (shape.band + *p.get_unchecked(4)) * 0.25);
        }
        batch.verts += 32;
        *drawn += 1;
    }
}

/// What a triangle's plants cost: count * (mean width * mean height) of the cards, in m^2 of cards.
#[inline(always)]
unsafe fn tri_cost(tri: u32) -> f32 {
    let Some(surface) = entry(rd::<u8>(tri + 0x46)) else { return 0.0 };
    let mut cost = 0.0f32;
    for kind in 0..3u32 {
        let plant = surface.plants.get_unchecked(kind as usize);
        if plant.model != 0 {
            let count = ((rd::<u16>(tri + 0x40 + 2 * kind) as u32 + 8) & !7) as i32 as f32;
            cost += count * (plant.scale_xy + 0.5 * plant.var_xy) * (plant.scale_z + 0.5 * plant.var_z);
        }
    }
    cost
}

/// One collision triangle: its three plant kinds, in order.
#[inline(always)]
unsafe fn draw_tri(tri: u32, batch: &mut Batch, drawn: &mut u32) {
    for kind in 0..3u32 {
        emit_kind(tri, kind, batch, drawn);
    }
}

/// `print`: address of a routine (text, length) that writes to the console.
#[no_mangle]
pub unsafe extern "C" fn grass_render(print: u64) {
    let mut drawn = 0u32;
    let mut batch = Batch { raster: atlas_raster(), verts: 0 };
    // the PC's states: no depth write, depth test, alpha blending, fog, every alpha passes; and no culling
    // (the PS3 ignores 29/30: its alpha test is always GREATER with its own ref; grass gets no test, see --mode3-single)
    for (state, value) in [(8, 0), (6, 1), (12, 1), (10, 5), (11, 6), (14, 1), (29, 8), (30, 0), (20, 1)] {
        call2(SET_RENDER_STATE, GAME_TOC, state, value);
    }
    let limit = 9604.01f32; // 98 m: fade end (78 m) plus a triangle radius
    let mut keys: core::mem::MaybeUninit<[u64; MAX_SORTED]> = core::mem::MaybeUninit::uninit();
    let keys = keys.as_mut_ptr() as *mut u64;
    let mut n = 0usize;
    for slot in 0..4u32 {
        let mut tri: u32 = rd(USED_LISTS + 4 * slot);
        let mut left = 256;
        while tri != 0 && left > 0 {
            let far = squared_distance(tri);
            if far < limit && in_view(tri) {
                if n < MAX_SORTED {
                    *keys.add(n) = (far.to_bits() as u64) << 32 | tri as u64;
                    n += 1;
                } else {
                    draw_tri(tri, &mut batch, &mut drawn); // more than fits: drawn first, unsorted
                }
            }
            tri = rd(tri + 0x4c);
            left -= 1;
        }
    }
    // shell sort, farthest first
    let mut gap = n / 2;
    while gap > 0 {
        let mut i = gap;
        while i < n {
            let v = *keys.add(i);
            let mut j = i;
            while j >= gap && *keys.add(j - gap) < v {
                *keys.add(j) = *keys.add(j - gap);
                j -= gap;
            }
            *keys.add(j) = v;
            i += 1;
        }
        gap /= 2;
    }
    // budget (2026-12-10f): the PS2 drops the farthest grass when there is too much (owner). Keep the nearest triangles
    // while their plants, weighted by card size, fit BUDGET; the rest (the farthest) are not drawn at all.
    let mut first = n;
    let mut spent = 0.0f32;
    while first > 0 {
        let cost = tri_cost(*keys.add(first - 1) as u32);
        if spent + cost > BUDGET && first < n {
            break;
        }
        spent += cost;
        first -= 1;
    }
    for i in first..n {
        draw_tri(*keys.add(i) as u32, &mut batch, &mut drawn);
    }
    flush(&mut batch);
    call2(SET_RENDER_STATE, GAME_TOC, 1, 0);
    for (state, value) in [(8, 1), (29, 7), (30, 0), (20, 2)] {
        call2(SET_RENDER_STATE, GAME_TOC, state, value);
    }
    if rd::<u16>(SCAN_CODE) & 0x7f == 0 {
        emit(print, u32::from_be_bytes(*b"GFRM"), [
            (rd::<u8>(CLOCK_HOURS) as u32) << 8 | rd::<u8>(CLOCK_MINUTES) as u32,
            rd(CAMERA),
            rd(CAMERA + 4),
            rd(CAMERA + 8),
            drawn,
        ]);
        for line in 0..7u32 {
            let mut values = [0u32; 9];
            values[0] = 8 * line;
            for i in 0..8u32 {
                *values.get_unchecked_mut(1 + i as usize) = rd(COLOUR_SET + 4 * (8 * line + i));
            }
            emit(print, u32::from_be_bytes(*b"GCOL"), values);
        }
        let mut values = [0u32; 9];
        values[0] = rd(BRIGHTNESS);
        for i in 0..8u32 {
            *values.get_unchecked_mut(1 + i as usize) = rd(SCREEN_FILTER + 4 * i);
        }
        emit(print, u32::from_be_bytes(*b"GFIN"), values);
    }
}

#[panic_handler]
#[inline(always)]
fn panic(_: &core::panic::PanicInfo) -> ! {
    loop {}
}
