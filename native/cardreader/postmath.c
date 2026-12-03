/*
 * The post-process chain's numbers and plan (postmath.h): no Windows calls here, so the native tests check each one.
 *
 * easu_constants and rcas_constant follow FsrEasuCon and FsrRcasCon in AMD's ffx_fsr1.h; nis_config follows
 * NVScalerUpdateConfig in NVIDIA's NIS_Config.h, and the filter banks below are its coef_scale and coef_usm (the six
 * taps the shader reads of each phase; the two after them are zero padding). Both sources are MIT licensed; their
 * licence texts are beside this file in third_party/.
 */
#include "logic.h"
#include "postmath.h"

#include <ctype.h>
#include <math.h>
#include <string.h>

const char *const UPSCALE_NAMES[UPSCALE_COUNT] = {"off", "smooth", "fsr1", "nis", "anime4k"};
const char *const AA_NAMES[AA_COUNT] = {"off", "fxaa", "smaa-low", "smaa-medium", "smaa-high", "smaa-ultra",
                                         "ssaa-2x", "ssaa-4x"};

/* Text equal to `word`, whatever its case (the launcher writes lower case; a hand-set variable may not). */
static int same(const char *a, const char *word)
{
    for (; *a && *word; a++, word++)
        if (tolower((unsigned char)*a) != tolower((unsigned char)*word))
            return 0;
    return *a == *word;
}

/* The index of `name` in a list of names, or -1. */
static int find(const char *name, const char *const *names, int count)
{
    if (!name)
        return -1;
    for (int i = 0; i < count; i++)
        if (same(name, names[i]))
            return i;
    return -1;
}

int upscale_from_name(const char *name)
{
    return find(name, UPSCALE_NAMES, UPSCALE_COUNT);
}

int aa_from_name(const char *name)
{
    return find(name, AA_NAMES, AA_COUNT);
}

int aa_smaa_preset(int aa)
{
    /* The four SMAA choices sit in a row in the enum, low first. */
    return aa >= AA_SMAA_LOW && aa <= AA_SMAA_ULTRA ? aa - AA_SMAA_LOW : -1;
}

int aa_pixels(int aa)
{
    return aa == AA_SSAA_4X ? 4 : aa == AA_SSAA_2X ? 2 : 1;
}

int ssaa_size(int w, int h, int pixels, int max_w, int max_h, int *out_w, int *out_h)
{
    *out_w = w;
    *out_h = h;
    if (pixels < 2 || w <= 0 || h <= 0)
        return 0;
    /* The pixels a side: their number's square root, less where the device's largest texture is smaller than that. */
    double k = sqrt((double)pixels);
    if (max_w > 0 && k * w > max_w)
        k = (double)max_w / w;
    if (max_h > 0 && k * h > max_h)
        k = (double)max_h / h;
    if (k < 1.2)
        return 0;
    /* Rounded to whole pixels, twice a side to exactly two each. */
    *out_w = (int)(k * w + 0.5);
    *out_h = (int)(k * h + 0.5);
    return 1;
}

/* The cubic's weight at `d` of the picture's pixels: one polynomial within one, another to two, nothing from there. */
static float cubic(float d, float b, float c)
{
    float x = fabsf(d);
    if (x < 1)
        return ((12 - 9 * b - 6 * c) * x + (12 * b + 6 * c - 18)) * x * x + (6 - 2 * b);
    if (x < 2)
        return (((-b - 6 * c) * x + (6 * b + 30 * c)) * x + (-12 * b - 48 * c)) * x + (8 * b + 24 * c);
    return 0;
}

void ssaa_reads(float t, float ratio, float last, float b, float c, float at[4], float weight[4])
{
    /* Eight drawn pixels from three before the one just under the middle, two to a read. */
    float first = floorf(t - 0.5f) - 3, sum = 0;
    for (int i = 0; i < 4; i++) {
        float p = first + 0.5f + 2 * i;
        float wa = cubic((p - t) / ratio, b, c), wb = cubic((p + 1 - t) / ratio, b, c), w = wa + wb;
        float between = fabsf(w) < 1e-5f ? wb : wb / w;
        p += between < 0 ? 0 : between > 1 ? 1 : between;
        at[i] = p < 0.5f ? 0.5f : p > last - 0.5f ? last - 0.5f : p;
        weight[i] = w;
        sum += w;
    }
    for (int i = 0; i < 4; i++)
        weight[i] /= sum;
}

const char *const BARS_NAMES[BARS_COUNT] = {"dark", "blur"};

int bars_from_name(const char *name)
{
    return find(name, BARS_NAMES, BARS_COUNT);
}

void bars_cover(int client_w, int client_h, float out[4])
{
    float w = (float)client_w, h = (float)client_h, shape = (float)GAME_W / (float)GAME_H;
    /* As wide as the window, or as high where that is the larger picture. */
    float cover_w = w > h * shape ? w : h * shape, cover_h = cover_w / shape;
    out[0] = 1 / cover_w;
    out[1] = 1 / cover_h;
    out[2] = 0.5f - 0.5f * w / cover_w;
    out[3] = 0.5f - 0.5f * h / cover_h;
}

float bars_follow(float seconds)
{
    return seconds < 0 ? 1 : 1 - expf(-seconds / BARS_SECONDS);
}

int tone_set(const Tone *t)
{
    return t->brightness || t->contrast || t->saturation || t->gamma;
}

void tone_constant(const Tone *t, float out[4])
{
    /* The brightness then the contrast about the middle grey, as one product and one sum: a light colour past white on the
     * way comes back under it where the contrast is turned down. */
    float b = 1 + (float)t->brightness / 100, c = 1 + (float)t->contrast / 100;
    out[0] = b * c;
    out[1] = 0.5f * (1 - c);
    out[2] = powf(2, -(float)t->gamma / TONE_MOST);
    out[3] = 1 + (float)t->saturation / TONE_MOST;
}

void toned(const float k[4], const float in[3], float out[3])
{
    float c[3], grey = 0;
    static const float LUMA[3] = {0.2126f, 0.7152f, 0.0722f};
    for (int i = 0; i < 3; i++) {
        c[i] = in[i] * k[0] + k[1];
        c[i] = c[i] < 0 ? 0 : c[i] > 1 ? 1 : c[i];
        c[i] = powf(c[i] > 1e-6f ? c[i] : 1e-6f, k[2]);
        grey += c[i] * LUMA[i];
    }
    for (int i = 0; i < 3; i++) {
        out[i] = grey + (c[i] - grey) * k[3];
        out[i] = out[i] < 0 ? 0 : out[i] > 1 ? 1 : out[i];
    }
}

int fvf_uv_at(unsigned fvf)
{
    /* The fields in the format's own order: a position (three floats, or four when it is in screen pixels), a normal, a
     * point size, two colours. Blend weights (the position's other kinds) are not used by anything drawn here. */
    unsigned position = fvf & 0x400e;
    int at = position == 0x002 ? 12 : position == 0x004 ? 16 : -1;
    if (at < 0 || !(fvf & 0xf00))
        return -1;
    at += (fvf & 0x010 ? 12 : 0) + (fvf & 0x020 ? 4 : 0) + (fvf & 0x040 ? 4 : 0) + (fvf & 0x080 ? 4 : 0);
    /* The first set's own two bits: 0 is two floats. */
    return (fvf >> 16) & 3 ? -1 : at;
}

int uv_inside(const void *vertices, int n, int stride, int at)
{
    /* A hair outside is a rounding of 0 or 1. */
    const float low = -1.0f / 4096, high = 1.0f + 1.0f / 4096;
    for (int i = 0; i < n; i++) {
        float uv[2];
        memcpy(uv, (const char *)vertices + (size_t)i * (size_t)stride + at, sizeof uv);
        /* Written so that what is no number is outside. */
        if (!(uv[0] >= low && uv[0] <= high && uv[1] >= low && uv[1] <= high))
            return 0;
    }
    return n > 0;
}

int post_wanted(int upscale, int aa)
{
    /* Bilinear and no anti-aliasing is what Direct3D's own stretch already shows: no pass of ours is needed. */
    return !(upscale == UPSCALE_SMOOTH && aa == AA_OFF);
}

int post_plan(int upscale, int aa, int in_w, int in_h, int out_w, int out_h, int out[8])
{
    int n = 0;
    /* Anti-aliasing first, on the game's own pixels: it finds the game's edges where they are one pixel wide. */
    if (aa_pixels(aa) > 1) {
        /* Supersampled: the larger picture brought down to this one's size. */
        out[n++] = PASS_SSAA;
    } else if (aa == AA_FXAA) {
        out[n++] = PASS_FXAA;
    } else if (aa_smaa_preset(aa) >= 0) {
        /* SMAA 1x is three passes: the edges, their blending weights, the blend. */
        out[n++] = PASS_SMAA_EDGES;
        out[n++] = PASS_SMAA_WEIGHTS;
        out[n++] = PASS_SMAA_BLEND;
    }
    /* EASU and NIS only enlarge: a window smaller than the game's picture in either direction gets bilinear. */
    int shrinks = out_w < in_w || out_h < in_h;
    if (upscale == UPSCALE_FSR1 && !shrinks) {
        /* EASU's lengths of each texel at the game's size, EASU at the window's with them, then RCAS sharpening it in
         * place on the way to the back buffer. */
        out[n++] = PASS_EASU_LEN;
        out[n++] = PASS_EASU;
        out[n++] = PASS_RCAS;
    } else if (upscale == UPSCALE_ANIME4K && (long long)out_w * 5 > (long long)in_w * 6 &&
               (long long)out_h * 5 > (long long)in_h * 6) {
        /* Anime4K's layers and its 2x picture, then that picture to the window (down at 1080 lines, up past 1536). */
        out[n++] = PASS_ANIME4K;
        out[n++] = PASS_BILINEAR;
    } else if (upscale == UPSCALE_NIS && !shrinks) {
        /* NIS's edge map at the game's size, its scaler down the game's columns for each of the window's rows, then
         * across them at the window's size with its directions' filters. */
        out[n++] = PASS_NIS_EDGES;
        out[n++] = PASS_NIS_ROWS;
        out[n++] = PASS_NIS_SCALE;
    } else if (upscale == UPSCALE_OFF) {
        out[n++] = PASS_NEAREST;
    } else {
        out[n++] = PASS_BILINEAR;
    }
    return n;
}

void easu_constants(float in_w, float in_h, float out_w, float out_h, float con[16])
{
    /* con0: an output pixel's integer position times the scale, plus half the scale less a half, is the input
     * position of its centre (FsrEasuCon's con0). */
    con[0] = in_w / out_w;
    con[1] = in_h / out_h;
    con[2] = 0.5f * in_w / out_w - 0.5f;
    con[3] = 0.5f * in_h / out_h - 0.5f;
    /* con1: one input pixel in normalised coordinates, and the offset from the 'F' tap's corner to the first gather's
     * centre (1, -1) pixels away. */
    con[4] = 1.0f / in_w;
    con[5] = 1.0f / in_h;
    con[6] = 1.0f / in_w;
    con[7] = -1.0f / in_h;
    /* con2 and con3: the other three gathers' centres from the first, (-1, 2), (1, 2) and (0, 4) pixels away. */
    con[8] = -1.0f / in_w;
    con[9] = 2.0f / in_h;
    con[10] = 1.0f / in_w;
    con[11] = 2.0f / in_h;
    con[12] = 0.0f;
    con[13] = 4.0f / in_h;
    con[14] = 0.0f;
    con[15] = 0.0f;
}

float rcas_stops(int sharpness)
{
    /* Out of range values are held to the ends of the slider. */
    if (sharpness < 0)
        sharpness = 0;
    if (sharpness > 100)
        sharpness = 100;
    /* FidelityFX maps a 0 to 1 sharpness slider to RCAS's stops as 2 - 2 * sharpness: 100 is RCAS's most, 0 its
     * least (two stops, a quarter). */
    return 2.0f - 2.0f * (float)sharpness / 100.0f;
}

float rcas_constant(float stops)
{
    /* FsrRcasCon: stops to a linear amount, each stop halving it. */
    return exp2f(-stops);
}

void nis_config(float sharpness, int in_w, int in_h, int out_w, int out_h, NisConfig *c)
{
    memset(c, 0, sizeof *c);
    /* NVScalerUpdateConfig, line by line, for SDR input (the game's picture is display-referred 8-bit colour). */
    sharpness = sharpness < 0.0f ? 0.0f : sharpness > 1.0f ? 1.0f : sharpness;
    /* The slider's 0 to 1 is -0.5 to +0.5 around its middle. */
    float slider = sharpness - 0.5f;
    /* Different scales below and above the middle: 0 % means no sharpening, 100 % not too much. */
    float max_scale = slider >= 0.0f ? 1.25f : 1.75f;
    float min_scale = slider >= 0.0f ? 1.25f : 1.0f;
    float limit_scale = slider >= 0.0f ? 1.25f : 1.0f;
    float detect_ratio = 2 * 1127.f / 1024.f;
    float detect_thres = 64.0f / 1024.0f;
    float min_contrast = 2.0f, max_contrast = 10.0f;
    float start_y = 0.45f, end_y = 0.9f;
    float strength_min = 0.4f + slider * min_scale * 1.2f;
    float strength_max = 1.6f + slider * max_scale * 1.8f;
    float limit_min = 0.14f + slider * limit_scale * 0.32f;
    float limit_max = 0.5f + slider * limit_scale * 0.6f;
    /* std::max of NIS_Config.h: the strength never below 0, the limit never below 0.1. */
    if (strength_min < 0.0f)
        strength_min = 0.0f;
    if (limit_min < 0.1f)
        limit_min = 0.1f;
    c->scale_x = (float)in_w / (float)out_w;
    c->scale_y = (float)in_h / (float)out_h;
    c->src_norm_x = 1.0f / (float)in_w;
    c->src_norm_y = 1.0f / (float)in_h;
    c->detect_ratio = detect_ratio;
    c->detect_thres = detect_thres;
    c->min_contrast_ratio = min_contrast;
    c->ratio_norm = 1.0f / (max_contrast - min_contrast);
    c->contrast_boost = 1.0f;
    c->eps = 1.0f / 255.0f;
    c->sharp_start_y = start_y;
    c->sharp_scale_y = 1.0f / (end_y - start_y);
    c->sharp_strength_min = strength_min;
    c->sharp_strength_scale = strength_max - strength_min;
    c->sharp_limit_min = limit_min;
    c->sharp_limit_scale = limit_max - limit_min;
}

void flip_back_buffer_size(int client_w, int client_h, int monitor_w, int monitor_h, int *w, int *h)
{
    /* The client as it is: the whole back buffer is what Windows shows in it, one to one. */
    if (client_w > 0 && client_h > 0) {
        *w = client_w;
        *h = client_h;
        return;
    }
    /* No client to fit: the copy model's size, which a window grows into later. */
    back_buffer_size(client_w, client_h, monitor_w, monitor_h, w, h);
}

void back_buffer_size(int client_w, int client_h, int monitor_w, int monitor_h, int *w, int *h)
{
    /* The larger of the window and its monitor: the window may grow to the monitor without a device reset. */
    *w = client_w > monitor_w ? client_w : monitor_w;
    *h = client_h > monitor_h ? client_h : monitor_h;
    /* Never under the game's picture: its depth surface and its copies are that size. */
    if (*w < 1280)
        *w = 1280;
    if (*h < 768)
        *h = 768;
}

/* NIS_Config.h's coef_scale and coef_usm, the six taps of each of 64 phases. */
const float NIS_COEF_SCALE[NIS_PHASES][NIS_TAPS] = {
    {0.0f, 0.0f, 1.0000f, 0.0f, 0.0f, 0.0f},
    {0.0029f, -0.0127f, 1.0000f, 0.0132f, -0.0034f, 0.0f},
    {0.0063f, -0.0249f, 0.9985f, 0.0269f, -0.0068f, 0.0f},
    {0.0088f, -0.0361f, 0.9956f, 0.0415f, -0.0103f, 0.0005f},
    {0.0117f, -0.0474f, 0.9932f, 0.0562f, -0.0142f, 0.0005f},
    {0.0142f, -0.0576f, 0.9897f, 0.0713f, -0.0181f, 0.0005f},
    {0.0166f, -0.0674f, 0.9844f, 0.0874f, -0.0220f, 0.0010f},
    {0.0186f, -0.0762f, 0.9785f, 0.1040f, -0.0264f, 0.0015f},
    {0.0205f, -0.0850f, 0.9727f, 0.1206f, -0.0308f, 0.0020f},
    {0.0225f, -0.0928f, 0.9648f, 0.1382f, -0.0352f, 0.0024f},
    {0.0239f, -0.1006f, 0.9575f, 0.1558f, -0.0396f, 0.0029f},
    {0.0254f, -0.1074f, 0.9487f, 0.1738f, -0.0439f, 0.0034f},
    {0.0264f, -0.1138f, 0.9390f, 0.1929f, -0.0488f, 0.0044f},
    {0.0278f, -0.1191f, 0.9282f, 0.2119f, -0.0537f, 0.0049f},
    {0.0288f, -0.1245f, 0.9170f, 0.2310f, -0.0581f, 0.0059f},
    {0.0293f, -0.1294f, 0.9058f, 0.2510f, -0.0630f, 0.0063f},
    {0.0303f, -0.1333f, 0.8926f, 0.2710f, -0.0679f, 0.0073f},
    {0.0308f, -0.1367f, 0.8789f, 0.2915f, -0.0728f, 0.0083f},
    {0.0308f, -0.1401f, 0.8657f, 0.3120f, -0.0776f, 0.0093f},
    {0.0313f, -0.1426f, 0.8506f, 0.3330f, -0.0825f, 0.0103f},
    {0.0313f, -0.1445f, 0.8354f, 0.3540f, -0.0874f, 0.0112f},
    {0.0313f, -0.1460f, 0.8193f, 0.3755f, -0.0923f, 0.0122f},
    {0.0313f, -0.1470f, 0.8022f, 0.3965f, -0.0967f, 0.0137f},
    {0.0308f, -0.1479f, 0.7856f, 0.4185f, -0.1016f, 0.0146f},
    {0.0303f, -0.1479f, 0.7681f, 0.4399f, -0.1060f, 0.0156f},
    {0.0298f, -0.1479f, 0.7505f, 0.4614f, -0.1104f, 0.0166f},
    {0.0293f, -0.1470f, 0.7314f, 0.4829f, -0.1147f, 0.0181f},
    {0.0288f, -0.1460f, 0.7119f, 0.5049f, -0.1187f, 0.0190f},
    {0.0278f, -0.1445f, 0.6929f, 0.5264f, -0.1226f, 0.0200f},
    {0.0273f, -0.1431f, 0.6724f, 0.5479f, -0.1260f, 0.0215f},
    {0.0264f, -0.1411f, 0.6528f, 0.5693f, -0.1299f, 0.0225f},
    {0.0254f, -0.1387f, 0.6323f, 0.5903f, -0.1328f, 0.0234f},
    {0.0244f, -0.1357f, 0.6113f, 0.6113f, -0.1357f, 0.0244f},
    {0.0234f, -0.1328f, 0.5903f, 0.6323f, -0.1387f, 0.0254f},
    {0.0225f, -0.1299f, 0.5693f, 0.6528f, -0.1411f, 0.0264f},
    {0.0215f, -0.1260f, 0.5479f, 0.6724f, -0.1431f, 0.0273f},
    {0.0200f, -0.1226f, 0.5264f, 0.6929f, -0.1445f, 0.0278f},
    {0.0190f, -0.1187f, 0.5049f, 0.7119f, -0.1460f, 0.0288f},
    {0.0181f, -0.1147f, 0.4829f, 0.7314f, -0.1470f, 0.0293f},
    {0.0166f, -0.1104f, 0.4614f, 0.7505f, -0.1479f, 0.0298f},
    {0.0156f, -0.1060f, 0.4399f, 0.7681f, -0.1479f, 0.0303f},
    {0.0146f, -0.1016f, 0.4185f, 0.7856f, -0.1479f, 0.0308f},
    {0.0137f, -0.0967f, 0.3965f, 0.8022f, -0.1470f, 0.0313f},
    {0.0122f, -0.0923f, 0.3755f, 0.8193f, -0.1460f, 0.0313f},
    {0.0112f, -0.0874f, 0.3540f, 0.8354f, -0.1445f, 0.0313f},
    {0.0103f, -0.0825f, 0.3330f, 0.8506f, -0.1426f, 0.0313f},
    {0.0093f, -0.0776f, 0.3120f, 0.8657f, -0.1401f, 0.0308f},
    {0.0083f, -0.0728f, 0.2915f, 0.8789f, -0.1367f, 0.0308f},
    {0.0073f, -0.0679f, 0.2710f, 0.8926f, -0.1333f, 0.0303f},
    {0.0063f, -0.0630f, 0.2510f, 0.9058f, -0.1294f, 0.0293f},
    {0.0059f, -0.0581f, 0.2310f, 0.9170f, -0.1245f, 0.0288f},
    {0.0049f, -0.0537f, 0.2119f, 0.9282f, -0.1191f, 0.0278f},
    {0.0044f, -0.0488f, 0.1929f, 0.9390f, -0.1138f, 0.0264f},
    {0.0034f, -0.0439f, 0.1738f, 0.9487f, -0.1074f, 0.0254f},
    {0.0029f, -0.0396f, 0.1558f, 0.9575f, -0.1006f, 0.0239f},
    {0.0024f, -0.0352f, 0.1382f, 0.9648f, -0.0928f, 0.0225f},
    {0.0020f, -0.0308f, 0.1206f, 0.9727f, -0.0850f, 0.0205f},
    {0.0015f, -0.0264f, 0.1040f, 0.9785f, -0.0762f, 0.0186f},
    {0.0010f, -0.0220f, 0.0874f, 0.9844f, -0.0674f, 0.0166f},
    {0.0005f, -0.0181f, 0.0713f, 0.9897f, -0.0576f, 0.0142f},
    {0.0005f, -0.0142f, 0.0562f, 0.9932f, -0.0474f, 0.0117f},
    {0.0005f, -0.0103f, 0.0415f, 0.9956f, -0.0361f, 0.0088f},
    {0.0f, -0.0068f, 0.0269f, 0.9985f, -0.0249f, 0.0063f},
    {0.0f, -0.0034f, 0.0132f, 1.0000f, -0.0127f, 0.0029f},
};
const float NIS_COEF_USM[NIS_PHASES][NIS_TAPS] = {
    {0.0f, -0.6001f, 1.2002f, -0.6001f, 0.0f, 0.0f},
    {0.0029f, -0.6084f, 1.1987f, -0.5903f, -0.0029f, 0.0f},
    {0.0049f, -0.6147f, 1.1958f, -0.5791f, -0.0068f, 0.0005f},
    {0.0073f, -0.6196f, 1.1890f, -0.5659f, -0.0103f, 0.0f},
    {0.0093f, -0.6235f, 1.1802f, -0.5513f, -0.0151f, 0.0f},
    {0.0112f, -0.6265f, 1.1699f, -0.5352f, -0.0195f, 0.0005f},
    {0.0122f, -0.6270f, 1.1582f, -0.5181f, -0.0259f, 0.0005f},
    {0.0142f, -0.6284f, 1.1455f, -0.5005f, -0.0317f, 0.0005f},
    {0.0156f, -0.6265f, 1.1274f, -0.4790f, -0.0386f, 0.0005f},
    {0.0166f, -0.6235f, 1.1089f, -0.4570f, -0.0454f, 0.0010f},
    {0.0176f, -0.6187f, 1.0879f, -0.4346f, -0.0532f, 0.0010f},
    {0.0181f, -0.6138f, 1.0659f, -0.4102f, -0.0615f, 0.0015f},
    {0.0190f, -0.6069f, 1.0405f, -0.3843f, -0.0698f, 0.0015f},
    {0.0195f, -0.6006f, 1.0161f, -0.3574f, -0.0796f, 0.0020f},
    {0.0200f, -0.5928f, 0.9893f, -0.3286f, -0.0898f, 0.0024f},
    {0.0200f, -0.5820f, 0.9580f, -0.2988f, -0.1001f, 0.0029f},
    {0.0200f, -0.5728f, 0.9292f, -0.2690f, -0.1104f, 0.0034f},
    {0.0200f, -0.5620f, 0.8975f, -0.2368f, -0.1226f, 0.0039f},
    {0.0205f, -0.5498f, 0.8643f, -0.2046f, -0.1343f, 0.0044f},
    {0.0200f, -0.5371f, 0.8301f, -0.1709f, -0.1465f, 0.0049f},
    {0.0195f, -0.5239f, 0.7944f, -0.1367f, -0.1587f, 0.0054f},
    {0.0195f, -0.5107f, 0.7598f, -0.1021f, -0.1724f, 0.0059f},
    {0.0190f, -0.4966f, 0.7231f, -0.0649f, -0.1865f, 0.0063f},
    {0.0186f, -0.4819f, 0.6846f, -0.0288f, -0.1997f, 0.0068f},
    {0.0186f, -0.4668f, 0.6460f, 0.0093f, -0.2144f, 0.0073f},
    {0.0176f, -0.4507f, 0.6055f, 0.0479f, -0.2290f, 0.0083f},
    {0.0171f, -0.4370f, 0.5693f, 0.0859f, -0.2446f, 0.0088f},
    {0.0161f, -0.4199f, 0.5283f, 0.1255f, -0.2598f, 0.0098f},
    {0.0161f, -0.4048f, 0.4883f, 0.1655f, -0.2754f, 0.0103f},
    {0.0151f, -0.3887f, 0.4497f, 0.2041f, -0.2910f, 0.0107f},
    {0.0142f, -0.3711f, 0.4072f, 0.2446f, -0.3066f, 0.0117f},
    {0.0137f, -0.3555f, 0.3672f, 0.2852f, -0.3228f, 0.0122f},
    {0.0132f, -0.3394f, 0.3262f, 0.3262f, -0.3394f, 0.0132f},
    {0.0122f, -0.3228f, 0.2852f, 0.3672f, -0.3555f, 0.0137f},
    {0.0117f, -0.3066f, 0.2446f, 0.4072f, -0.3711f, 0.0142f},
    {0.0107f, -0.2910f, 0.2041f, 0.4497f, -0.3887f, 0.0151f},
    {0.0103f, -0.2754f, 0.1655f, 0.4883f, -0.4048f, 0.0161f},
    {0.0098f, -0.2598f, 0.1255f, 0.5283f, -0.4199f, 0.0161f},
    {0.0088f, -0.2446f, 0.0859f, 0.5693f, -0.4370f, 0.0171f},
    {0.0083f, -0.2290f, 0.0479f, 0.6055f, -0.4507f, 0.0176f},
    {0.0073f, -0.2144f, 0.0093f, 0.6460f, -0.4668f, 0.0186f},
    {0.0068f, -0.1997f, -0.0288f, 0.6846f, -0.4819f, 0.0186f},
    {0.0063f, -0.1865f, -0.0649f, 0.7231f, -0.4966f, 0.0190f},
    {0.0059f, -0.1724f, -0.1021f, 0.7598f, -0.5107f, 0.0195f},
    {0.0054f, -0.1587f, -0.1367f, 0.7944f, -0.5239f, 0.0195f},
    {0.0049f, -0.1465f, -0.1709f, 0.8301f, -0.5371f, 0.0200f},
    {0.0044f, -0.1343f, -0.2046f, 0.8643f, -0.5498f, 0.0205f},
    {0.0039f, -0.1226f, -0.2368f, 0.8975f, -0.5620f, 0.0200f},
    {0.0034f, -0.1104f, -0.2690f, 0.9292f, -0.5728f, 0.0200f},
    {0.0029f, -0.1001f, -0.2988f, 0.9580f, -0.5820f, 0.0200f},
    {0.0024f, -0.0898f, -0.3286f, 0.9893f, -0.5928f, 0.0200f},
    {0.0020f, -0.0796f, -0.3574f, 1.0161f, -0.6006f, 0.0195f},
    {0.0015f, -0.0698f, -0.3843f, 1.0405f, -0.6069f, 0.0190f},
    {0.0015f, -0.0615f, -0.4102f, 1.0659f, -0.6138f, 0.0181f},
    {0.0010f, -0.0532f, -0.4346f, 1.0879f, -0.6187f, 0.0176f},
    {0.0010f, -0.0454f, -0.4570f, 1.1089f, -0.6235f, 0.0166f},
    {0.0005f, -0.0386f, -0.4790f, 1.1274f, -0.6265f, 0.0156f},
    {0.0005f, -0.0317f, -0.5005f, 1.1455f, -0.6284f, 0.0142f},
    {0.0005f, -0.0259f, -0.5181f, 1.1582f, -0.6270f, 0.0122f},
    {0.0005f, -0.0195f, -0.5352f, 1.1699f, -0.6265f, 0.0112f},
    {0.0f, -0.0151f, -0.5513f, 1.1802f, -0.6235f, 0.0093f},
    {0.0f, -0.0103f, -0.5659f, 1.1890f, -0.6196f, 0.0073f},
    {0.0005f, -0.0068f, -0.5791f, 1.1958f, -0.6147f, 0.0049f},
    {0.0f, -0.0029f, -0.5903f, 1.1987f, -0.6084f, 0.0029f},
};

const char *const TEXTURES_NAMES[TEXTURES_COUNT] = {"original", "2x"};

int textures_from_name(const char *name)
{
    return find(name, TEXTURES_NAMES, TEXTURES_COUNT);
}

int texture_2x_size(int w, int h)
{
    return w >= 8 && h >= 8 && w <= TEXTURE_2X_W && h <= TEXTURE_2X_H;
}

long long texture_2x_bytes(int w, int h)
{
    /* Four bytes a texel: the larger one's four for each of the game's, and the game's own below it. */
    return (long long)w * h * 5 * 4;
}

int post_lighter(int *upscale, int *aa)
{
    /* Anti-aliasing first: the picture keeps its sharpness and size, only its edges change. */
    if (*aa == AA_SSAA_4X) {
        *aa = AA_SSAA_2X;
        return 1;
    }
    if (aa_smaa_preset(*aa) >= 0 || *aa == AA_SSAA_2X) {
        *aa = AA_FXAA;
        return 1;
    }
    if (*aa == AA_FXAA) {
        *aa = AA_OFF;
        return 1;
    }
    /* Then the heavier filters to bilinear, the picture as Direct3D's own stretch draws it. */
    if (*upscale == UPSCALE_FSR1 || *upscale == UPSCALE_NIS || *upscale == UPSCALE_ANIME4K) {
        *upscale = UPSCALE_SMOOTH;
        return 1;
    }
    /* Nearest and bilinear cost one texture read a pixel: nothing lighter. */
    return 0;
}

float sharp_coord(float t, float scale)
{
    /* The texel the centre lies in, and how far from that texel's own centre. */
    float base = floorf(t), centre = t - base - 0.5f;
    /* Within this much of the texel's centre the output pixel lies wholly in it: read at its centre (none when the
     * picture shrinks: every pixel spans more than one texel). */
    float range = 0.5f - 0.5f / scale;
    if (range < 0.0f)
        range = 0.0f;
    float inside = centre < -range ? -range : centre > range ? range : centre;
    /* Past it, towards the next texel by the share of the output pixel that lies over the edge. */
    return base + (centre - inside) * scale + 0.5f;
}

