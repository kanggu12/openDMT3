/*
 * The post-process chain's numbers and plan, in plain C with no Windows calls, so the native tests check each one:
 * which passes a choice of upscale filter and anti-aliasing runs, and the constants each filter's shader is given
 * (AMD FSR 1's EASU and RCAS, NVIDIA NIS's scaler), worked out as their published sources work them out on the CPU.
 * post.c runs the passes on the game's Direct3D 9 device.
 */
#ifndef OPENDMT3_POSTMATH_H
#define OPENDMT3_POSTMATH_H

/* The upscale filters (OPENDMT3_UPSCALE): the game's 1280x768 picture to the window's size. */
enum {
    UPSCALE_OFF = 0,       /* nearest: each game pixel as a block, the game's own pixels */
    UPSCALE_SMOOTH = 1,    /* bilinear, as Direct3D's own stretch draws it today */
    UPSCALE_FSR1 = 2,      /* AMD FidelityFX Super Resolution 1: EASU, then RCAS sharpening */
    UPSCALE_NIS = 3,       /* NVIDIA Image Scaling: its 6-tap directional scaler with built-in sharpening */
    UPSCALE_ANIME4K = 4,   /* Anime4K's CNN x2 (S): a small convolutional network doubles the picture, bilinear after */
    UPSCALE_COUNT = 5
};

/* The anti-aliasing choices (OPENDMT3_ANTIALIASING), run on the game's picture before the upscale; the last two have the
 * game draw more pixels than the picture has, at the screen's size (render.c), and bring them down to it. */
enum {
    AA_OFF = 0,
    AA_FXAA = 1,           /* FXAA 3.11, its quality version */
    AA_SMAA_LOW = 2,       /* SMAA 1x at its four presets */
    AA_SMAA_MEDIUM = 3,
    AA_SMAA_HIGH = 4,
    AA_SMAA_ULTRA = 5,
    AA_SSAA_2X = 6,        /* supersampled: two pixels drawn for each of the picture's (1.41 times each side) */
    AA_SSAA_4X = 7,        /* four (twice each side) */
    AA_COUNT = 8
};
/* No MSAA choice: measured on the game, multisampling its drawing changes no pixel of its static pictures (the game
 * draws textured quads whose edges are see-through; its hard edges are inside its textures, where samples do not
 * reach). docs/architecture.md has the measurement. */

/* The defaults (the launcher's are the same, in values.py), chosen on the game's own frames at 3840x2160: FSR 1 is
 * sharper than bilinear with no halo past the picture's own values on chrome and lime (none over 16 levels at 50;
 * NIS rings, from 0.08 % to 2.4 % of pixels over 16 levels); RCAS at 50 adds sharpness with that still none, and above
 * 75 it starts to halo; the game's art is drawn already smooth in its textures, so anti-aliasing has little to find
 * and FXAA softens its text: off. */
#define UPSCALE_DEFAULT UPSCALE_FSR1
#define SHARPNESS_DEFAULT 50
#define AA_DEFAULT AA_OFF

/* The picture's tone (OPENDMT3_BRIGHTNESS, OPENDMT3_CONTRAST, OPENDMT3_SATURATION, OPENDMT3_GAMMA): each from -TONE_MOST
 * to TONE_MOST, 0 the game's own picture (values.py's TONE_RANGE). */
#define TONE_MOST 50
typedef struct {
    int brightness;        /* every colour's share of light: half as much at the least, half as much again at the most */
    int contrast;          /* the distance from the middle grey: the same shares of it */
    int saturation;        /* the distance from a colour's own grey: none at the least, twice at the most */
    int gamma;             /* the middle tones, black and white where they are: the exponent 2 to 1/2 */
} Tone;

/* The names the launcher writes for each choice (the same as its --set values), in the order of the enums. */
extern const char *const UPSCALE_NAMES[UPSCALE_COUNT];
extern const char *const AA_NAMES[AA_COUNT];

/* A name to its choice; -1 when it is not one. Case does not matter. */
int upscale_from_name(const char *name);
int aa_from_name(const char *name);

/* The SMAA preset a choice runs (0 low to 3 ultra), or -1 when it is not SMAA. */
int aa_smaa_preset(int aa);
/* The pixels a choice has the game draw for each of the picture's: 2 or 4 supersampled, else 1. */
int aa_pixels(int aa);
/* The size the game draws at for a picture of w x h with that many pixels for each of its: the same shape, held to the
 * device's largest texture. 0, and the picture's own size, when that leaves less than a fifth more each side (nothing to
 * bring down), or for one pixel. */
int ssaa_size(int w, int h, int pixels, int max_w, int max_h, int *out_w, int *out_h);

/* The passes the chain can run, each one draw of a full-screen triangle with one pixel shader. */
enum {
    PASS_FXAA = 0,
    PASS_SSAA,             /* the supersampled picture brought down to its size */
    PASS_SMAA_EDGES,       /* SMAA's luma edge detection */
    PASS_SMAA_WEIGHTS,     /* its blending weights, with the area and search textures */
    PASS_SMAA_BLEND,       /* its neighbourhood blending */
    PASS_NEAREST,          /* the upscale passes */
    PASS_BILINEAR,
    PASS_EASU_LEN,         /* EASU's lengths of each texel's edge, at the game's size (once, not per output pixel) */
    PASS_EASU,
    PASS_RCAS,
    PASS_NIS_EDGES,        /* NIS's edge map, at the game's size */
    PASS_NIS_ROWS,         /* NIS's scaler down each of the game's columns, at the game's width and the window's height */
    PASS_NIS_SCALE,        /* NIS's scaler across them and its directions' filters, at the window's size */
    PASS_ANIME4K,          /* Anime4K's network: four layers at the game's size, its 2x picture (anime4k_x2_s.hlsl) */
    PASS_UI_DOWN,          /* the in-game layer's glass: the game's frame averaged to a quarter of its size, */
    PASS_UI_BLUR,          /* blurred, */
    PASS_UI_GLASS,         /* and a panel laid over it, tinted (never in a choice's plan: the layer draws them) */
    PASS_UI_COMPOSE,       /* or a panel composed so into a texture of its own, drawn every frame as that texture */
    PASS_TONE,             /* the picture's tone, put on as the picture goes to the window (never in a plan either) */
    PASS_UI_DOWN_TONE,     /* PASS_UI_DOWN with it, so the glass shows the picture around it */
    PASS_BARS_STATE,       /* the bars' picture: the game's blurred, followed slowly from frame to frame, */
    PASS_BARS,             /* and the bars drawn with it, enlarged to the window's width or height and dark */
    PASS_TEXTURE_2X,       /* one of the game's own pictures twice as large, from what the network made of it, */
    PASS_TEXTURE_SAME,     /* and as it is, the larger one's second level (textures.c; never in a plan) */
    PASS_KINDS
};

/* The passes for a choice, in order, into `out` (at most 8); how many. An output smaller than the game's picture in
 * either direction gets bilinear (FSR's EASU and NIS's scaler only enlarge); Anime4K runs when the output is more than
 * 1.2 times the input both ways (its own rule), its 2x picture then brought to the output by bilinear. */
int post_plan(int upscale, int aa, int in_w, int in_h, int out_w, int out_h, int out[8]);

/* Whether any of the four moves the picture. */
int tone_set(const Tone *t);
/* The tone as the shader's one constant (c9): a colour times the first plus the second, held to 0 to 1, to the power of
 * the third, then from its own grey out by the fourth. */
void tone_constant(const Tone *t, float out[4]);
/* post.hlsl's toned(), the same sums: a colour of 0 to 1 with the constant on it. */
void toned(const float k[4], const float in[3], float out[3]);

/* The bars beside the picture (OPENDMT3_BARS): the launcher's darkest neutral (the default), or the game's own picture
 * enlarged to cover the window, blurred and dark. The names are the launcher's (values.py's BARS). */
enum { BARS_DARK = 0, BARS_BLUR = 1, BARS_COUNT = 2 };
extern const char *const BARS_NAMES[BARS_COUNT];
int bars_from_name(const char *name);
/* The bars' blurred picture: its size (one of its texels is 32 of the game's pixels each way) and how much of the light of
 * the game's own it has. */
#define BARS_W 40
#define BARS_H 24
#define BARS_LIGHT 0.3f
/* A window's pixel as a place in the game's picture enlarged to cover that window, its middle the window's, its own shape
 * kept: the place is the pixel's centre times the first two plus the last two. */
void bars_cover(int client_w, int client_h, float out[4]);
/* How far the bars' picture goes towards the game's in a frame, `seconds` after the one before: two thirds of the way in
 * BARS_SECONDS whatever the frame rate, all of it the first time (seconds below 0). What passes quickly (a flash, the line
 * that sweeps the stage every bar) hardly shows there; a change of screen does, softly. */
#define BARS_SECONDS 1.5f
float bars_follow(float seconds);

/* The cubic the supersampled picture is brought down with (its B and C). */
#define SSAA_B 0.1f
#define SSAA_C 0.4f
/* One way's reads of that bringing down, as post.hlsl's cubic_reads has them: around the middle `t` (in drawn pixels), with
 * `ratio` drawn pixels to one of the picture's and `last` of them drawn in all, four bilinear reads' places (`at`, in drawn
 * pixels) and their weights, together 1. */
void ssaa_reads(float t, float ratio, float last, float b, float c, float at[4], float weight[4]);

/* Where a vertex of Direct3D's old format `fvf` keeps its first texture coordinates (two floats), or -1 when it has none
 * of two. */
int fvf_uv_at(unsigned fvf);
/* Whether the texture coordinates at `at` in each of `n` vertices of `stride` bytes all lie inside the texture (0 to 1). */
int uv_inside(const void *vertices, int n, int stride, int at);

/* The game's pictures twice as large (textures.c, OPENDMT3_TEXTURES=2x), by the names the launcher has for the choice
 * (values.py's TEXTURES). */
enum { TEXTURES_PLAIN = 0, TEXTURES_2X = 1, TEXTURES_COUNT = 2 };
extern const char *const TEXTURES_NAMES[TEXTURES_COUNT];
int textures_from_name(const char *name);
/* The largest picture made twice as large (the network's targets have this size), whether a size is one to make (from 8
 * texels each way: a smaller one is a plain colour or a dot), and the bytes the larger one takes with its second level. */
#define TEXTURE_2X_W 1280
#define TEXTURE_2X_H 1024
int texture_2x_size(int w, int h);
long long texture_2x_bytes(int w, int h);
/* The room all of them have in the card's memory, the texels of the game's enlarged in a frame, and the frames one is not
 * drawn with before another may have its room. */
#define TEXTURE_2X_ROOM (256ll << 20)
#define TEXTURE_2X_A_FRAME 350000
#define TEXTURE_2X_IDLE 120
/* The levels' bias: the larger picture alone for a sprite drawn at its own size or larger (up to 2 texels of it a pixel),
 * the game's own from half its size down, between them in between. */
#define TEXTURE_2X_BIAS (-1.0f)

/* The safety net's next lighter choice, in place: four pixels supersampled to two, two to FXAA, SMAA (any preset) to
 * FXAA, FXAA to none, then NVIDIA NIS, AMD FSR 1 or Anime4K to bilinear. 0 when nothing lighter is left (nearest or
 * bilinear with no anti-aliasing). */
int post_lighter(int *upscale, int *aa);

/* Whether a choice needs a pass of the chain's for the picture itself: bilinear with no anti-aliasing is what
 * Direct3D's own stretch would show. (The chain runs for it all the same: the in-game layer is drawn in it.) */
int post_wanted(int upscale, int aa);

/* FSR 1's EASU constants (FsrEasuCon in ffx_fsr1.h), as four float4s: con0 the output pixel to input pixel scale and
 * offset, con1 to con3 the offsets between its taps in the input's normalised coordinates. */
void easu_constants(float in_w, float in_h, float out_w, float out_h, float con[16]);

/* RCAS's sharpness in stops (0 the most, each stop half as much), from openDMT3's 0 to 100: as FidelityFX's own
 * remapping of a 0 to 1 slider, stops = 2 - 2 * sharpness. */
float rcas_stops(int sharpness);
/* RCAS's constant (FsrRcasCon): 2 to the power of minus the stops. */
float rcas_constant(float stops);

/* NIS's scaler constants (NVScalerUpdateConfig in NIS_Config.h, its SDR branch), from a 0 to 1 sharpness. */
typedef struct {
    float scale_x, scale_y;          /* input size over output size */
    float src_norm_x, src_norm_y;    /* one over the input's size */
    float detect_ratio, detect_thres, min_contrast_ratio, ratio_norm, contrast_boost, eps;
    float sharp_start_y, sharp_scale_y, sharp_strength_min, sharp_strength_scale, sharp_limit_min, sharp_limit_scale;
} NisConfig;
void nis_config(float sharpness, int in_w, int in_h, int out_w, int out_h, NisConfig *c);

/* NIS's filter banks (coef_scale and coef_usm in NIS_Config.h): 64 phases of 6 taps each. */
#define NIS_PHASES 64
#define NIS_TAPS 6
extern const float NIS_COEF_SCALE[NIS_PHASES][NIS_TAPS];
extern const float NIS_COEF_USM[NIS_PHASES][NIS_TAPS];

/* The back buffer openDMT3 asks for when the chain runs: the window's client size, at least the monitor's (so the
 * window can grow to it with no reset), and never smaller than the game's own picture. */
void back_buffer_size(int client_w, int client_h, int monitor_w, int monitor_h, int *w, int *h);
/* The flip model's back buffer: presented whole (no source rectangle), so exactly the window's client, smaller than the
 * game's picture too (a window the chip makes on a 768-line screen); back_buffer_size's for a client of no size (a
 * window minimised, or not known). */
void flip_back_buffer_size(int client_w, int client_h, int monitor_w, int monitor_h, int *w, int *h);

/* "Off" (sharp bilinear), the shader ps_nearest's sums for one axis: where to read with a bilinear filter, in input
 * texels, for the output pixel whose centre is at `t` input texels, `scale` output pixels to an input one, so each
 * input pixel shows as a box `scale` output pixels wide and the output pixel on a box's edge mixes the two by how much
 * of it each covers (whole multiples of the size give nearest itself; under 1, plain bilinear). */
float sharp_coord(float t, float scale);

#endif
