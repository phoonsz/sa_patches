// Bind rotation for the skin bones the cutscene animations get wrong (see patch_skinface.py).
// Freestanding PPC64, no TOC: no float literals (they would come from a constant pool), no calls.
typedef unsigned int u32;
#define PTR(t, a) ((t *)(unsigned long)(a))

static inline float bits(u32 v) { volatile union { u32 u; float f; } x; x.u = v; return x.f; }

// clumpData: bone count at +8, frames at +16 (24 bytes: flags, bind position, interp frame at +16, bone id at +20).
// mats: the skin's inverse bind matrices, 16 floats each (rows right, up, at, pos), same order as the frames.
__attribute__((section(".text.entry"))) void skinface(const unsigned char *clumpData, const float *mats, int bones)
{
    int count = *(const int *)(clumpData + 8);
    const unsigned char *frames = PTR(const unsigned char, *(const u32 *)(clumpData + 16));
    const float one = bits(0x3F800000u), quarter = bits(0x3E800000u), zero = one - one;
    if (count > bones) count = bones;
    for (int i = 0; i < count; ++i) {
        int id = *(const int *)(frames + 24 * i + 20);
        int parentId = (id >= 6 && id <= 8) ? 5 : (id == 301 || id == 302) ? 3 : -1;   // face under head, breasts under spine
        if (parentId < 0) continue;
        int p = -1;
        for (int j = 0; j < count; ++j)
            if (*(const int *)(frames + 24 * j + 20) == parentId) { p = j; break; }
        if (p < 0) continue;
        const float *a = mats + 16 * i, *b = mats + 16 * p;
        float m[3][3];                                    // local = transpose(bone) * parent
        for (int r = 0; r < 3; ++r)
            for (int c = 0; c < 3; ++c)
                m[r][c] = a[r] * b[c] + a[4 + r] * b[4 + c] + a[8 + r] * b[8 + c];
        // quaternion (x y z w); the usual column matrix is the transpose of the RenderWare one
        float x, y, z, w, s;
        float t = m[0][0] + m[1][1] + m[2][2];
        if (t > zero) {
            s = __builtin_sqrtf(t + one); w = s * (one / (one + one)); s = (one / (one + one)) / s;
            x = (m[1][2] - m[2][1]) * s; y = (m[2][0] - m[0][2]) * s; z = (m[0][1] - m[1][0]) * s;
        } else if (m[0][0] >= m[1][1] && m[0][0] >= m[2][2]) {
            s = __builtin_sqrtf(one + m[0][0] - m[1][1] - m[2][2]); x = s * (one / (one + one)); s = quarter / x;
            w = (m[1][2] - m[2][1]) * s; y = (m[0][1] + m[1][0]) * s; z = (m[0][2] + m[2][0]) * s;
        } else if (m[1][1] >= m[2][2]) {
            s = __builtin_sqrtf(one + m[1][1] - m[0][0] - m[2][2]); y = s * (one / (one + one)); s = quarter / y;
            w = (m[2][0] - m[0][2]) * s; x = (m[0][1] + m[1][0]) * s; z = (m[1][2] + m[2][1]) * s;
        } else {
            s = __builtin_sqrtf(one + m[2][2] - m[0][0] - m[1][1]); z = s * (one / (one + one)); s = quarter / z;
            w = (m[0][1] - m[1][0]) * s; x = (m[0][2] + m[2][0]) * s; y = (m[1][2] + m[2][1]) * s;
        }
        float *q = PTR(float, *(const u32 *)(frames + 24 * i + 16));
        q[0] = x; q[1] = y; q[2] = z; q[3] = w;
    }
}
