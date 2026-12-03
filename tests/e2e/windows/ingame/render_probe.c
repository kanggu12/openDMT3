/*
 * The game drawn at the screen's size (native/cardreader/render.c), tried without the game
 * (tests/e2e/windows/render.sh): this program imports Direct3DCreate9 by name as the game does, loads openDMT3's
 * CRT_R1.dll (whose DllMain turns that import to its own), makes a device for a 1280x768 back buffer in a window of
 * the screen's size, as the game does with OPENDMT3_RENDER=display, and asks what the game asks:
 *   - its back buffer's size, a 1280x768 render-target texture's size (its level and its surface), the viewport;
 *   - a viewport in its own pixels set and read back;
 *   - a screenshot of its own: the back buffer read into a 1280x768 surface in memory.
 * Then it draws in its own 1280x768 coordinates as the game draws: red over the top-left quarter and green over the
 * bottom-right one through an orthographic projection, the frame copied whole into its texture and that drawn back over
 * the left half, and a yellow square of screen-space vertices (XYZRHW, as the game's videos are drawn) in the top-right
 * corner, 128 of its pixels wide. The chain's measuring dump (dump.now, frame 20) writes the frame as the game drew it
 * (probe-src.bmp, at the larger size): render_probe.py checks where each colour landed. A texture white down its first
 * column and purple elsewhere is drawn once whole and once repeated, with the addressing the game leaves (a wrap): the
 * whole one's last column stays purple to its edge, the repeated one shows its white column in the middle. Then a device
 * reset, as the game makes one when its window turns between full screen and a window, and all of it again
 * (after-src.bmp). Supersampled (OPENDMT3_ANTIALIASING=ssaa-2x or ssaa-4x), then each lighter choice the safety net steps
 * to, with no target made again: half-src.bmp, one-src.bmp. With PROBE_TONE set, instead: the picture with a ramp of
 * colours in it through every upscale filter, each as it is (NAME-plain-out.bmp) and with that tone (NAME-toned-out.bmp),
 * which tone_probe.py holds to each other; then the bars beside it dark (bars-dark-out.bmp) and twice with the picture
 * blurred in them (bars-one-out.bmp, bars-two-out.bmp), which bars_probe.py looks at. With PROBE_TEXTURES set (and
 * OPENDMT3_TEXTURES=2x), instead: a picture of 48 x 48 in the default pool, filled from the memory as the game's D3DX fills
 * its own, drawn so that a texel of its larger one is a pixel, its colours and then its alpha, and once at half its size;
 * with the larger one and with its own (picture-2x-src.bmp, picture-own-src.bmp), filled again with another picture
 * (again-2x-src.bmp) and after a reset (after-2x-src.bmp); and a page of letters, 512 x 512 of alpha, drawn while it is
 * empty and again when a letter was written into it (again-2x-src.bmp); textures_probe.py works the larger picture out and
 * compares. Then one thread loads pictures, fills them again and lets go of them for 8 s while the other draws with them:
 * neither may hold the other up.
 *
 *   wine render_probe.exe       (OPENDMT3_RENDER, OPENDMT3_INGAME_LOG and OPENDMT3_POSTFX_DUMP in the environment)
 * Prints one line a finding; exits 0 when the game is answered its own sizes everywhere, 1 when it is not.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d9.h>
#include <stdio.h>

/* The window carries the pictures only. */
static LRESULT CALLBACK proc(HWND w, UINT m, WPARAM wp, LPARAM lp)
{
    return DefWindowProcA(w, m, wp, lp);
}

/* A vertex in the game's own pixels (its projection turns it), with a colour and a texture coordinate. */
typedef struct {
    float x, y, z;
    DWORD c;
    float u, v;
} V;
#define FVF (D3DFVF_XYZ | D3DFVF_DIFFUSE | D3DFVF_TEX1)
/* A vertex already in the target's pixels (screen space), with a colour. */
typedef struct {
    float x, y, z, rhw;
    DWORD c;
} S;
#define FVF_SCREEN (D3DFVF_XYZRHW | D3DFVF_DIFFUSE)

/* A quad of colour c from (x0, y0) to (x1, y1) of the game's pixels, as two triangles. */
static void quad(IDirect3DDevice9 *d, float x0, float y0, float x1, float y1, DWORD c)
{
    V v[4] = {{x0, y0, 0, c, 0, 0}, {x1, y0, 0, c, 1, 0}, {x0, y1, 0, c, 0, 1}, {x1, y1, 0, c, 1, 1}};
    IDirect3DDevice9_DrawPrimitiveUP(d, D3DPT_TRIANGLESTRIP, 2, v, sizeof v[0]);
}

/* A finding: its line, and whether it held (counted against the exit code). */
static int g_bad;
static void say(int ok, const char *what, unsigned a, unsigned b, unsigned c, unsigned e)
{
    printf("%s %s %u %u %u %u\n", ok ? "ok  " : "FAIL", what, a, b, c, e);
    g_bad += !ok;
}

/* The game's projection: 0..1280 and 0..768 to clip space, y down (its trace's 2/1280 and -2/768). */
static const D3DMATRIX PROJ = {{{2.0f / 1280, 0, 0, 0, 0, -2.0f / 768, 0, 0, 0, 0, 1, 0, -1, 1, 0, 1}}};
static const D3DMATRIX IDENTITY = {{{1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1}}};

/* What the game reads of its targets' sizes: its back buffer's, a 1280x768 render-target texture's (its level and its
 * surface), the viewport, a viewport of its own set and read back. `when` names the moment in each line. */
static void sizes(IDirect3DDevice9 *d, IDirect3DSurface9 *bb, IDirect3DTexture9 *t, IDirect3DSurface9 *ts,
                  const char *when)
{
    char what[160];
    D3DSURFACE_DESC desc;
    IDirect3DSurface9_GetDesc(bb, &desc);
    snprintf(what, sizeof what, "the back buffer's size as the game reads it%s", when);
    say(desc.Width == 1280 && desc.Height == 768, what, desc.Width, desc.Height, 0, 0);
    IDirect3DTexture9_GetLevelDesc(t, 0, &desc);
    snprintf(what, sizeof what, "its 1280x768 render-target texture's level%s", when);
    say(desc.Width == 1280 && desc.Height == 768, what, desc.Width, desc.Height, 0, 0);
    IDirect3DSurface9_GetDesc(ts, &desc);
    snprintf(what, sizeof what, "that texture's surface%s", when);
    say(desc.Width == 1280 && desc.Height == 768, what, desc.Width, desc.Height, 0, 0);
    D3DVIEWPORT9 vp;
    IDirect3DDevice9_SetRenderTarget(d, 0, bb);
    IDirect3DDevice9_GetViewport(d, &vp);
    snprintf(what, sizeof what, "the viewport on its back buffer%s", when);
    say(!vp.X && !vp.Y && vp.Width == 1280 && vp.Height == 768, what, vp.X, vp.Y, vp.Width, vp.Height);
    D3DVIEWPORT9 part = {320, 192, 640, 384, 0, 1};
    IDirect3DDevice9_SetViewport(d, &part);
    IDirect3DDevice9_GetViewport(d, &vp);
    snprintf(what, sizeof what, "a viewport of its own set and read back%s", when);
    say(vp.X == 320 && vp.Y == 192 && vp.Width == 640 && vp.Height == 384, what, vp.X, vp.Y, vp.Width, vp.Height);
}

/* The texture drawn whole and repeated: 16 x 16, its first column white, the rest purple. */
static IDirect3DTexture9 *g_striped;
static void make_striped(IDirect3DDevice9 *d)
{
    D3DLOCKED_RECT lr;
    if (FAILED(IDirect3DDevice9_CreateTexture(d, 16, 16, 1, 0, D3DFMT_X8R8G8B8, D3DPOOL_MANAGED, &g_striped, NULL)) ||
        FAILED(IDirect3DTexture9_LockRect(g_striped, 0, &lr, NULL, 0)))
        return;
    for (int y = 0; y < 16; y++)
        for (int x = 0; x < 16; x++)
            ((DWORD *)((BYTE *)lr.pBits + y * lr.Pitch))[x] = x ? D3DCOLOR_XRGB(128, 0, 128) : D3DCOLOR_XRGB(255, 255, 255);
    IDirect3DTexture9_UnlockRect(g_striped, 0);
}

/* It drawn from (x0, y0), 128 of the game's pixels each way, `times` over, read between its texels. */
static void striped(IDirect3DDevice9 *d, float x0, float y0, float times)
{
    V v[4] = {{x0, y0, 0, 0, 0, 0}, {x0 + 128, y0, 0, 0, times, 0}, {x0, y0 + 128, 0, 0, 0, times},
              {x0 + 128, y0 + 128, 0, 0, times, times}};
    IDirect3DDevice9_SetTexture(d, 0, (IDirect3DBaseTexture9 *)g_striped);
    IDirect3DDevice9_SetSamplerState(d, 0, D3DSAMP_MINFILTER, D3DTEXF_LINEAR);
    IDirect3DDevice9_SetSamplerState(d, 0, D3DSAMP_MAGFILTER, D3DTEXF_LINEAR);
    IDirect3DDevice9_SetSamplerState(d, 0, D3DSAMP_ADDRESSU, D3DTADDRESS_WRAP);
    IDirect3DDevice9_SetSamplerState(d, 0, D3DSAMP_ADDRESSV, D3DTADDRESS_WRAP);
    IDirect3DDevice9_DrawPrimitiveUP(d, D3DPT_TRIANGLESTRIP, 2, v, sizeof v[0]);
    /* The addressing the game set is the one it reads back after its draw. */
    DWORD u = 0, w = 0;
    IDirect3DDevice9_GetSamplerState(d, 0, D3DSAMP_ADDRESSU, &u);
    IDirect3DDevice9_GetSamplerState(d, 0, D3DSAMP_ADDRESSV, &w);
    static int said;
    if (u != D3DTADDRESS_WRAP || w != D3DTADDRESS_WRAP || !said++)
        say(u == D3DTADDRESS_WRAP && w == D3DTADDRESS_WRAP, "its own addressing kept after a draw", u, w, 0, 0);
}

/* The pictures' alpha, a disc: twice the distance from the middle, squared. */
#define PICTURE 48
static int from_middle(int x, int y)
{
    int dx = 2 * x - (PICTURE - 1), dy = 2 * y - (PICTURE - 1);
    return dx * dx + dy * dy;
}

static BYTE disc(int r)
{
    return r < 1600 ? 255 : r < 1800 ? 128 : 0;
}

/* The game's way with its letters: a page of alpha in the managed pool, locked a part at a time to write one into it. Made
 * empty, then one letter (the disc) written into its corner. */
#define PAGE 512
static IDirect3DTexture9 *g_letters;
static void letters(IDirect3DDevice9 *d, int write)
{
    D3DLOCKED_RECT lr;
    RECT one = {0, 0, PICTURE, PICTURE};
    if (!g_letters)
        IDirect3DDevice9_CreateTexture(d, PAGE, PAGE, 1, 0, D3DFMT_A8, D3DPOOL_MANAGED, &g_letters, NULL);
    if (!g_letters || FAILED(IDirect3DTexture9_LockRect(g_letters, 0, &lr, write ? &one : NULL, 0))) {
        say(0, "a page of letters made", 0, 0, 0, 0);
        return;
    }
    for (int y = 0; y < (write ? PICTURE : PAGE); y++)
        for (int x = 0; x < (write ? PICTURE : PAGE); x++)
            ((BYTE *)lr.pBits)[y * lr.Pitch + x] = write ? disc(from_middle(x, y)) : 0;
    IDirect3DTexture9_UnlockRect(g_letters, 0);
}

/* The game's way with a picture of its own: in the default pool, with no usage and one level, filled from a twin in the
 * memory. `which` is the picture: a disc with a slanted line through it on nothing (as a note is), or its colours turned.
 * textures_probe.py makes the same from the same sums. */
static IDirect3DTexture9 *g_picture;
static void fill(IDirect3DDevice9 *d, IDirect3DTexture9 **picture, int which)
{
    IDirect3DTexture9 *twin = NULL;
    D3DLOCKED_RECT lr;
    if (!*picture)
        IDirect3DDevice9_CreateTexture(d, PICTURE, PICTURE, 1, 0, D3DFMT_A8R8G8B8, D3DPOOL_DEFAULT, picture, NULL);
    IDirect3DDevice9_CreateTexture(d, PICTURE, PICTURE, 1, 0, D3DFMT_A8R8G8B8, D3DPOOL_SYSTEMMEM, &twin, NULL);
    if (!*picture || !twin || FAILED(IDirect3DTexture9_LockRect(twin, 0, &lr, NULL, 0))) {
        say(0, "a picture of its own made", 0, 0, 0, 0);
        return;
    }
    for (int y = 0; y < PICTURE; y++)
        for (int x = 0; x < PICTURE; x++) {
            /* The line where x and y are near each other. */
            int r = from_middle(x, y), line = 3 * x - 2 * y;
            BYTE a = disc(r);
            BYTE red = line > 8 && line < 20 ? 250 : 40, green = r < 700 ? 200 : 90, blue = (BYTE)(x * 5);
            ((DWORD *)((BYTE *)lr.pBits + y * lr.Pitch))[x] =
                which ? D3DCOLOR_ARGB(a, blue, red, green) : D3DCOLOR_ARGB(a, red, green, blue);
        }
    IDirect3DTexture9_UnlockRect(twin, 0);
    IDirect3DDevice9_UpdateTexture(d, (IDirect3DBaseTexture9 *)twin, (IDirect3DBaseTexture9 *)*picture);
    IDirect3DTexture9_Release(twin);
}

static void fill_picture(IDirect3DDevice9 *d, int which)
{
    fill(d, &g_picture, which);
}

/* `part` of the texture's side (from its corner) drawn `across` of the screen's pixels each way from the pixel (px, py) of
 * the 1800 x 1080 picture. */
static void picture_at(IDirect3DDevice9 *d, int px, int py, int across, float part)
{
    const float s = 1280.0f / 1800.0f, x0 = (px - 0.5f) * s, y0 = (py - 0.5f) * s, w = across * s;
    V v[4] = {{x0, y0, 0, 0xffffffff, 0, 0}, {x0 + w, y0, 0, 0xffffffff, part, 0}, {x0, y0 + w, 0, 0xffffffff, 0, part},
              {x0 + w, y0 + w, 0, 0xffffffff, part, part}};
    IDirect3DDevice9_DrawPrimitiveUP(d, D3DPT_TRIANGLESTRIP, 2, v, sizeof v[0]);
}

/* The picture's colours at twice its size, its alpha beside them, and its colours at half its size. */
static void picture(IDirect3DDevice9 *d)
{
    IDirect3DDevice9_SetTexture(d, 0, (IDirect3DBaseTexture9 *)g_picture);
    IDirect3DDevice9_SetTextureStageState(d, 0, D3DTSS_COLORARG1, D3DTA_TEXTURE);
    IDirect3DDevice9_SetSamplerState(d, 0, D3DSAMP_MINFILTER, D3DTEXF_LINEAR);
    IDirect3DDevice9_SetSamplerState(d, 0, D3DSAMP_MAGFILTER, D3DTEXF_LINEAR);
    picture_at(d, 1000, 100, 2 * PICTURE, 1);
    IDirect3DDevice9_SetTextureStageState(d, 0, D3DTSS_COLORARG1, D3DTA_TEXTURE | D3DTA_ALPHAREPLICATE);
    picture_at(d, 1120, 100, 2 * PICTURE, 1);
    /* The letters' corner, its alpha below the picture's. */
    IDirect3DDevice9_SetTexture(d, 0, (IDirect3DBaseTexture9 *)g_letters);
    picture_at(d, 1120, 220, 2 * PICTURE, (float)PICTURE / PAGE);
    IDirect3DDevice9_SetTexture(d, 0, (IDirect3DBaseTexture9 *)g_picture);
    IDirect3DDevice9_SetTextureStageState(d, 0, D3DTSS_COLORARG1, D3DTA_TEXTURE);
    picture_at(d, 1240, 100, PICTURE / 2, 1);
    /* What the game reads back after its draws is what it set. */
    IDirect3DBaseTexture9 *set = NULL;
    DWORD mip = 9, bias = 9;
    IDirect3DDevice9_GetTexture(d, 0, &set);
    IDirect3DDevice9_GetSamplerState(d, 0, D3DSAMP_MIPFILTER, &mip);
    IDirect3DDevice9_GetSamplerState(d, 0, D3DSAMP_MIPMAPLODBIAS, &bias);
    int ok = set == (IDirect3DBaseTexture9 *)g_picture && mip == D3DTEXF_NONE && bias == 0;
    static int said;
    if (!ok || !said++)
        say(ok, "its own texture and filter kept after a draw", set == (IDirect3DBaseTexture9 *)g_picture, mip, bias, 0);
    if (set)
        IDirect3DBaseTexture9_Release(set);
}

/* A file of the chain's measuring folder written with `words` (dump.now, choice.now). */
static void tell(const char *name, const char *words)
{
    char dir[MAX_PATH], path[MAX_PATH + 16];
    DWORD got = GetEnvironmentVariableA("OPENDMT3_POSTFX_DUMP", dir, sizeof dir);
    snprintf(path, sizeof path, "%s\\%s", got && got < sizeof dir ? dir : ".", name);
    FILE *f = fopen(path, "w");
    if (f) {
        fprintf(f, "%s\n", words);
        fclose(f);
    }
}

/* The tone to try (PROBE_TONE's four numbers), and the ramp drawn with it: every grey across, red to its complement down,
 * so that each of the tone's sums is met all along its range. */
static char g_tone[32];
static void ramp(IDirect3DDevice9 *d)
{
    V v[4] = {{660, 20, 0, D3DCOLOR_XRGB(0, 0, 0), 0, 0}, {1140, 20, 0, D3DCOLOR_XRGB(255, 255, 255), 0, 0},
              {660, 360, 0, D3DCOLOR_XRGB(200, 40, 0), 0, 0}, {1140, 360, 0, D3DCOLOR_XRGB(0, 160, 230), 0, 0}};
    IDirect3DDevice9_DrawPrimitiveUP(d, D3DPT_TRIANGLESTRIP, 2, v, sizeof v[0]);
}

/* `count` frames drawn in the game's own 1280x768 coordinates as the game draws (see the top), the chain's dump of the
 * frame `dump_at` frames in asked for under `label` (it looks every tenth frame). */
static void frames(IDirect3DDevice9 *d, IDirect3DSurface9 *bb, IDirect3DTexture9 *t, IDirect3DSurface9 *ts, int count,
                   int dump_at, const char *label)
{
    for (int frame = 0; frame < count; frame++) {
        if (frame == dump_at) {
            char words[32];
            snprintf(words, sizeof words, "%s one", label);
            tell("dump.now", words);
        }
        IDirect3DDevice9_SetRenderTarget(d, 0, bb);
        IDirect3DDevice9_BeginScene(d);
        IDirect3DDevice9_Clear(d, 0, NULL, D3DCLEAR_TARGET | D3DCLEAR_ZBUFFER, D3DCOLOR_XRGB(0, 0, 255), 1.0f, 0);
        IDirect3DDevice9_SetRenderState(d, D3DRS_LIGHTING, FALSE);
        IDirect3DDevice9_SetRenderState(d, D3DRS_ZENABLE, FALSE);
        IDirect3DDevice9_SetRenderState(d, D3DRS_CULLMODE, D3DCULL_NONE);
        IDirect3DDevice9_SetTransform(d, D3DTS_PROJECTION, &PROJ);
        IDirect3DDevice9_SetTransform(d, D3DTS_VIEW, &IDENTITY);
        IDirect3DDevice9_SetTransform(d, D3DTS_WORLD, &IDENTITY);
        IDirect3DDevice9_SetFVF(d, FVF);
        IDirect3DDevice9_SetTexture(d, 0, NULL);
        IDirect3DDevice9_SetTextureStageState(d, 0, D3DTSS_COLOROP, D3DTOP_SELECTARG1);
        IDirect3DDevice9_SetTextureStageState(d, 0, D3DTSS_COLORARG1, D3DTA_DIFFUSE);
        quad(d, 0, 0, 640, 384, D3DCOLOR_XRGB(255, 0, 0));
        quad(d, 640, 384, 1280, 768, D3DCOLOR_XRGB(0, 255, 0));
        if (g_tone[0])
            ramp(d);
        /* The glow's way: the frame copied whole into the texture, the texture's left half drawn back over the left
         * half (clamped, point-sampled), so a texture holding the frame anywhere but whole shows here as another
         * picture. */
        IDirect3DDevice9_StretchRect(d, bb, NULL, ts, NULL, D3DTEXF_NONE);
        IDirect3DDevice9_SetTexture(d, 0, (IDirect3DBaseTexture9 *)t);
        IDirect3DDevice9_SetTextureStageState(d, 0, D3DTSS_COLORARG1, D3DTA_TEXTURE);
        IDirect3DDevice9_SetSamplerState(d, 0, D3DSAMP_MINFILTER, D3DTEXF_POINT);
        IDirect3DDevice9_SetSamplerState(d, 0, D3DSAMP_MAGFILTER, D3DTEXF_POINT);
        IDirect3DDevice9_SetSamplerState(d, 0, D3DSAMP_ADDRESSU, D3DTADDRESS_CLAMP);
        IDirect3DDevice9_SetSamplerState(d, 0, D3DSAMP_ADDRESSV, D3DTADDRESS_CLAMP);
        V v[4] = {{0, 0, 0, 0, 0, 0}, {640, 0, 0, 0, 0.5f, 0}, {0, 768, 0, 0, 0, 1}, {640, 768, 0, 0, 0.5f, 1}};
        IDirect3DDevice9_DrawPrimitiveUP(d, D3DPT_TRIANGLESTRIP, 2, v, sizeof v[0]);
        /* The striped texture whole, then twice each way. */
        striped(d, 200, 500, 1);
        striped(d, 400, 500, 2);
        if (g_picture)
            picture(d);
        IDirect3DDevice9_SetTexture(d, 0, NULL);
        /* A square of screen-space vertices in the top-right corner, as the game's videos are drawn: its own pixels,
         * which no projection turns. */
        IDirect3DDevice9_SetTextureStageState(d, 0, D3DTSS_COLORARG1, D3DTA_DIFFUSE);
        IDirect3DDevice9_SetFVF(d, FVF_SCREEN);
        DWORD yellow = D3DCOLOR_XRGB(255, 255, 0);
        S s[4] = {{1152, 0, 0, 1, yellow}, {1280, 0, 0, 1, yellow}, {1152, 128, 0, 1, yellow},
                  {1280, 128, 0, 1, yellow}};
        IDirect3DDevice9_DrawPrimitiveUP(d, D3DPT_TRIANGLESTRIP, 2, s, sizeof s[0]);
        IDirect3DDevice9_EndScene(d);
        IDirect3DDevice9_Present(d, NULL, NULL, NULL, NULL);
        Sleep(16);
    }
}

/* Pictures loaded and let go of by one thread while another draws with them, as a game may (its device is made for more
 * than one thread). Each place holds one, taken whole by whoever uses it. */
#define PLACES 16
static IDirect3DTexture9 *volatile g_places[PLACES];
static volatile LONG g_loading, g_loaded, g_shown;
static IDirect3DTexture9 *swap_place(int i, IDirect3DTexture9 *t)
{
    return (IDirect3DTexture9 *)InterlockedExchangePointer((void *volatile *)&g_places[i], t);
}

static DWORD WINAPI loads(void *d)
{
    for (LONG n = 0; g_loading; n++) {
        IDirect3DTexture9 *t = swap_place((int)(n % PLACES), NULL);
        /* Two of three filled again (a larger one that is no longer right), the third let go of and another made. */
        if (t && n % 3 == 0) {
            IDirect3DTexture9_Release(t);
            t = NULL;
        }
        fill((IDirect3DDevice9 *)d, &t, (int)(n & 1));
        t = swap_place((int)(n % PLACES), t);
        if (t)
            IDirect3DTexture9_Release(t);
        InterlockedIncrement(&g_loaded);
    }
    return 0;
}

/* The two held up by each other never come back: said, and the program ended, when neither has moved for 10 s. */
static DWORD WINAPI watches(void *unused)
{
    (void)unused;
    for (LONG was = -1, still = 0; g_loading; Sleep(100)) {
        LONG now = g_loaded + g_shown;
        still = now == was ? still + 1 : 0;
        was = now;
        if (still >= 100) {
            say(0, "pictures loaded by one thread while another draws (pictures, frames)", (unsigned)g_loaded,
                (unsigned)g_shown, 0, 0);
            fflush(stdout);
            TerminateProcess(GetCurrentProcess(), 1);
        }
    }
    return 0;
}

static void two_threads(IDirect3DDevice9 *d, IDirect3DSurface9 *bb)
{
    g_loading = 1;
    HANDLE both[2] = {CreateThread(NULL, 0, loads, d, 0, NULL), CreateThread(NULL, 0, watches, NULL, 0, NULL)};
    /* 8 s, and as long as it takes a busy machine to load and draw enough of them, a minute at most. */
    for (DWORD start = GetTickCount(), gone = 0; gone < 8000 || ((g_loaded <= 100 || g_shown <= 30) && gone < 60000);
         InterlockedIncrement(&g_shown), gone = GetTickCount() - start) {
        IDirect3DDevice9_SetRenderTarget(d, 0, bb);
        IDirect3DDevice9_BeginScene(d);
        IDirect3DDevice9_SetTransform(d, D3DTS_PROJECTION, &PROJ);
        IDirect3DDevice9_SetFVF(d, FVF);
        for (int i = 0; i < PLACES; i++) {
            IDirect3DTexture9 *t = swap_place(i, NULL);
            if (!t)
                continue;
            IDirect3DDevice9_SetTexture(d, 0, (IDirect3DBaseTexture9 *)t);
            picture_at(d, 100 * i, 100, 2 * PICTURE, 1);
            IDirect3DDevice9_SetTexture(d, 0, NULL);
            t = swap_place(i, t);
            if (t)
                IDirect3DTexture9_Release(t);
        }
        IDirect3DDevice9_EndScene(d);
        IDirect3DDevice9_Present(d, NULL, NULL, NULL, NULL);
    }
    g_loading = 0;
    WaitForMultipleObjects(2, both, TRUE, 10000);
    for (int i = 0; i < PLACES; i++) {
        IDirect3DTexture9 *t = swap_place(i, NULL);
        if (t)
            IDirect3DTexture9_Release(t);
    }
    say(g_loaded > 100 && g_shown > 30, "pictures loaded by one thread while another draws (pictures, frames)",
        (unsigned)g_loaded, (unsigned)g_shown, 0, 0);
}

/* A screenshot of its own: the back buffer read into a 1280x768 surface in memory (red at 100,100, green at
 * 1200,700). */
static void screenshot(IDirect3DDevice9 *d, IDirect3DSurface9 *bb, const char *when)
{
    char what[160];
    IDirect3DSurface9 *sys = NULL;
    IDirect3DDevice9_CreateOffscreenPlainSurface(d, 1280, 768, D3DFMT_X8R8G8B8, D3DPOOL_SYSTEMMEM, &sys, NULL);
    HRESULT hr = sys ? IDirect3DDevice9_GetRenderTargetData(d, bb, sys) : E_FAIL;
    D3DLOCKED_RECT lr;
    DWORD tl = 0, br = 0;
    if (SUCCEEDED(hr) && SUCCEEDED(IDirect3DSurface9_LockRect(sys, &lr, NULL, D3DLOCK_READONLY))) {
        tl = ((DWORD *)((BYTE *)lr.pBits + 100 * lr.Pitch))[100] & 0xffffff;
        br = ((DWORD *)((BYTE *)lr.pBits + 700 * lr.Pitch))[1200] & 0xffffff;
        IDirect3DSurface9_UnlockRect(sys);
    }
    if (sys)
        IDirect3DSurface9_Release(sys);
    snprintf(what, sizeof what, "its own 1280x768 screenshot (colours at 100,100 and 1200,700)%s", when);
    say(SUCCEEDED(hr) && tl == 0xff0000 && br == 0x00ff00, what, (unsigned)SUCCEEDED(hr), (unsigned)tl,
        (unsigned)br, 0);
}

int main(void)
{
    int sw = GetSystemMetrics(SM_CXSCREEN), sh = GetSystemMetrics(SM_CYSCREEN);
    WNDCLASSA wc = {0};
    wc.lpfnWndProc = proc;
    wc.hInstance = GetModuleHandleA(NULL);
    wc.lpszClassName = "render_probe";
    RegisterClassA(&wc);
    /* A borderless window over the whole screen, as the display fix sizes the game's. */
    HWND win = CreateWindowExA(0, "render_probe", "render_probe", WS_POPUP | WS_VISIBLE, 0, 0, sw, sh, NULL, NULL,
                               wc.hInstance, NULL);
    /* The library loaded as the game loads it, before its own code: its DllMain turns this program's imports. */
    if (!LoadLibraryA("CRT_R1.dll")) {
        printf("FAIL no CRT_R1.dll\n");
        return 1;
    }
    IDirect3D9 *d3d = Direct3DCreate9(D3D_SDK_VERSION);
    D3DPRESENT_PARAMETERS pp = {0};
    pp.BackBufferWidth = 1280;
    pp.BackBufferHeight = 768;
    pp.BackBufferFormat = D3DFMT_X8R8G8B8;
    pp.BackBufferCount = 1;
    pp.SwapEffect = D3DSWAPEFFECT_DISCARD;
    pp.hDeviceWindow = win;
    pp.Windowed = TRUE;
    pp.EnableAutoDepthStencil = TRUE;
    pp.AutoDepthStencilFormat = D3DFMT_D24S8;
    pp.PresentationInterval = D3DPRESENT_INTERVAL_IMMEDIATE;
    IDirect3DDevice9 *d = NULL;
    /* For more than one thread, as the game makes it. */
    if (!d3d || FAILED(IDirect3D9_CreateDevice(d3d, 0, D3DDEVTYPE_HAL, win, D3DCREATE_HARDWARE_VERTEXPROCESSING |
                                               D3DCREATE_MULTITHREADED, &pp, &d))) {
        printf("FAIL no device\n");
        return 1;
    }
    /* Its back buffer and its glow's render-target texture, as the game makes them. */
    IDirect3DSurface9 *bb = NULL, *ts = NULL;
    IDirect3DTexture9 *t = NULL;
    IDirect3DDevice9_GetBackBuffer(d, 0, 0, D3DBACKBUFFER_TYPE_MONO, &bb);
    IDirect3DDevice9_CreateTexture(d, 1280, 768, 1, D3DUSAGE_RENDERTARGET, D3DFMT_X8R8G8B8, D3DPOOL_DEFAULT, &t, NULL);
    IDirect3DTexture9_GetSurfaceLevel(t, 0, &ts);
    make_striped(d);
    if (GetEnvironmentVariableA("PROBE_TONE", g_tone, sizeof g_tone)) {
        static const char *const FILTERS[5] = {"off", "smooth", "fsr1", "nis", "anime4k"};
        for (int i = 0; i < 5; i++) {
            char words[48], label[32];
            snprintf(words, sizeof words, "%s 50 off keep", FILTERS[i]);
            /* The filter with no tone, then with it: each a while before its dump (the chain looks every tenth frame). */
            tell("choice.now", words);
            tell("tone.now", "0 0 0 0");
            snprintf(label, sizeof label, "%s-plain", FILTERS[i]);
            frames(d, bb, t, ts, 40, 20, label);
            tell("tone.now", g_tone);
            snprintf(label, sizeof label, "%s-toned", FILTERS[i]);
            frames(d, bb, t, ts, 40, 20, label);
        }
        tell("tone.now", "0 0 0 0");
        tell("choice.now", "smooth 50 off keep");
        frames(d, bb, t, ts, 40, 20, "bars-dark");
        tell("choice.now", "smooth 50 off blur");
        frames(d, bb, t, ts, 40, 20, "bars-one");
        frames(d, bb, t, ts, 40, 20, "bars-two");
        return g_bad ? 1 : 0;
    }
    /* A picture of its own, twice as large: the larger one's, its own, filled again, and after a reset. */
    int pictures = GetEnvironmentVariableA("PROBE_TEXTURES", NULL, 0) > 0;
    if (pictures) {
        fill_picture(d, 0);
        letters(d, 0);
        frames(d, bb, t, ts, 40, 20, "picture-2x");
        tell("textures.now", "original");
        frames(d, bb, t, ts, 40, 20, "picture-own");
        tell("textures.now", "2x");
        fill_picture(d, 1);
        letters(d, 1);
        frames(d, bb, t, ts, 40, 20, "again-2x");
        /* Gone, and another made where it was: nothing of the first is left to it. */
        IDirect3DTexture9_Release(g_picture);
        g_picture = NULL;
        frames(d, bb, t, ts, 5, -1, "");
        fill_picture(d, 0);
        frames(d, bb, t, ts, 40, 20, "new-2x");
        IDirect3DTexture9_Release(g_picture);
        g_picture = NULL;
        two_threads(d, bb);
    }
    sizes(d, bb, t, ts, "");
    frames(d, bb, t, ts, 40, 20, "probe");
    screenshot(d, bb, "");
    /* A device reset, as the game makes one when its window turns between full screen and a window: its default-pool
     * objects let go first, the device reset with the same parameters, the objects made again, all of it again. One of its
     * pictures goes last, with no frame after it: its larger one is not in the reset's way. */
    if (pictures) {
        fill_picture(d, 0);
        frames(d, bb, t, ts, 20, -1, "");
        IDirect3DDevice9_SetTexture(d, 0, NULL);
        IDirect3DTexture9_Release(g_picture);
        g_picture = NULL;
    }
    IDirect3DSurface9_Release(ts);
    IDirect3DTexture9_Release(t);
    IDirect3DSurface9_Release(bb);
    ts = bb = NULL;
    t = NULL;
    HRESULT reset = IDirect3DDevice9_Reset(d, &pp);
    say(SUCCEEDED(reset), "the device reset", (unsigned)reset, 0, 0, 0);
    if (FAILED(reset))
        return 1;
    IDirect3DDevice9_GetBackBuffer(d, 0, 0, D3DBACKBUFFER_TYPE_MONO, &bb);
    IDirect3DDevice9_CreateTexture(d, 1280, 768, 1, D3DUSAGE_RENDERTARGET, D3DFMT_X8R8G8B8, D3DPOOL_DEFAULT, &t, NULL);
    IDirect3DTexture9_GetSurfaceLevel(t, 0, &ts);
    if (pictures) {
        fill_picture(d, 1);
        frames(d, bb, t, ts, 40, 20, "after-2x");
    }
    sizes(d, bb, t, ts, " after a reset");
    frames(d, bb, t, ts, 40, 20, "after");
    screenshot(d, bb, " after a reset");
    /* Supersampled: the lighter choices in the same targets, as the safety net steps to them while the game plays. */
    char aa[16] = "";
    GetEnvironmentVariableA("OPENDMT3_ANTIALIASING", aa, sizeof aa);
    if (!strncmp(aa, "ssaa", 4)) {
        static const char *const LIGHTER[2][3] = {{"ssaa-2x", "half", " with two pixels for each"},
                                                  {"off", "one", " with one pixel for each"}};
        for (int i = 0; i < 2; i++) {
            char words[48];
            snprintf(words, sizeof words, "smooth 50 %s keep", LIGHTER[i][0]);
            tell("choice.now", words);
            frames(d, bb, t, ts, 60, 40, LIGHTER[i][1]);
            sizes(d, bb, t, ts, LIGHTER[i][2]);
            frames(d, bb, t, ts, 2, -1, "");
            screenshot(d, bb, LIGHTER[i][2]);
        }
    }
    /* Its exit code is the run's verdict (render.sh writes it after these lines). */
    return g_bad ? 1 : 0;
}
