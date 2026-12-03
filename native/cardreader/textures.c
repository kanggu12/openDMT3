/*
 * The game's own pictures twice as large (OPENDMT3_TEXTURES=2x; ingame.h textures_*), while the game is drawn at the
 * picture's size (render.c).
 *
 * The game's art is made for 1280x768, one texel a pixel. Drawn at a larger size each sprite is enlarged by the card's
 * bilinear filter: its words and edges are soft, while the shapes they are drawn with are sharp. Here each picture the
 * game draws with is made once more at twice its size by Anime4K's network, on the card (post.c runs the passes), and the
 * game's draws read that one. Nothing is written to the disk and the game's own texture stays as it is.
 *
 * How the game has its pictures, measured: D3DX makes each one in the default pool with one level, no usage, A8R8G8B8
 * or X8R8G8B8, and fills it once from a copy in the memory (UpdateTexture); the game never locks one, never asks its
 * size and draws with coordinates from 0 to 1. So a picture is known here by the UpdateTexture that fills it. The words it
 * writes letter by letter (song titles, players' names) come from pages of letters, 512x512 of alpha alone, which it locks
 * to add letters as a screen opens: a page is known from its making, and filled again when it is unlocked. Nothing the
 * game sees changes when a draw reads another texture of the same proportions:
 *  - a draw of the game's from its own memory (render.c) asks textures_bind: the larger picture is set for that one draw,
 *    the game's texture put back after it, so whatever the game or D3DX reads back is the game's;
 *  - a picture drawn with that has no larger one yet is noted, and made at the frame's end, a few a frame;
 *  - a picture filled again loses its larger one until the next frame's end;
 *  - a picture the game lets go of takes its larger one with it: an object of ours is kept with the texture as its
 *    private data, and Direct3D lets go of that when the texture goes;
 *  - the larger ones have a room in the card's memory, the ones longest not drawn with going first, and all of them go
 *    before a device's reset and are made again as the game draws.
 *
 * The larger picture has the game's own as its second level, and the draw a bias between the two, so a sprite the game
 * draws small (a jacket in a list, a word shrinking away) is read from the picture it was read from before.
 */
#include "ingame.h"
#include "postmath.h"

#include <d3d9.h>
#include <stdlib.h>

/* The private data's name on a game's texture. */
static const GUID OURS = {0x6b1f52b0, 0x3c0d, 0x4f6a, {0x9a, 0x51, 0x0d, 0x3d, 0x54, 0x33, 0x74, 0x78}};

/* One of the game's pictures. The object Direct3D holds with the texture comes first, so its pointer is the picture's. */
typedef struct Picture {
    IUnknown held;                    /* its table (TABLE below) and the count of who holds it */
    LONG refs;
    IDirect3DTexture9 *of;            /* the game's texture (not held: the texture holds this) */
    int w, h, colour, alpha;          /* its size, whether it has colours and whether it has an alpha of its own */
    IDirect3DTexture9 *big;           /* the larger one; NULL until it is made */
    IDirect3DTexture9 *wanted;        /* the game's texture held from a draw until the frame's end, to make it from */
    int stale;                        /* filled again since `big` was made */
    int no;                           /* not made, and not tried again */
    LONG drawn;                       /* the frame it was last drawn in */
    struct Picture *next;             /* in its slot of the table below, or in the list of those gone */
} Picture;

/* The pictures by their texture's address; the game has a few hundred at a time. */
#define SLOTS 1024
static Picture *g_slots[SLOTS];
/* Those whose texture went: freed at a frame's end or before a reset, by the thread that draws. */
static Picture *g_gone;
/* The textures' thread and the drawing one's may be two. Nothing of Direct3D's is let go of under this lock: a texture
 * the game lets go of on its own thread comes here from inside Direct3D's lock, and the two would wait for each other. */
static CRITICAL_SECTION g_lock;

/* The choice (0: nothing here is used), and the measuring switch that has the game's own drawn all the same. */
static int g_on, g_plain;
/* Frames ended, pictures waiting to be made, the bytes the larger ones take and how many there are. */
static LONG g_frame, g_waiting;
static LONGLONG g_bytes;
static LONG g_made, g_known;
/* No room for another until this frame (the card's memory refused one, or all of the room is in use). */
static LONG g_full_until;
/* Since the log's last line: the game's draws, those that read a larger picture, pictures made and let go of. */
static LONG g_draws, g_bound, g_new, g_dropped;

static unsigned slot_of(const void *t)
{
    /* Textures are objects of some hundred bytes: the low bits say nothing. */
    return ((unsigned)(ULONG_PTR)t >> 5) * 2654435761u >> 22;
}

/* The picture of a game's texture, or NULL (under the lock). */
static Picture *find(const void *t)
{
    Picture *p = g_slots[slot_of(t)];
    while (p && (const void *)p->of != t)
        p = p->next;
    return p;
}

/* A picture's larger one taken from it, for the caller to let go of outside the lock; NULL when it has none. Only the
 * thread that draws does this, so a larger one in use by a draw is never taken. */
static IDirect3DTexture9 *take(Picture *p)
{
    IDirect3DTexture9 *big = p->big;
    if (!big)
        return NULL;
    p->big = NULL;
    g_bytes -= texture_2x_bytes(p->w, p->h);
    g_made--;
    g_dropped++;
    return big;
}

/* ------------------------------------------------------------------------- the object a game's texture holds */

static HRESULT STDMETHODCALLTYPE held_query(IUnknown *u, REFIID iid, void **out)
{
    if (!out)
        return E_POINTER;
    if (!IsEqualGUID(iid, &IID_IUnknown)) {
        *out = NULL;
        return E_NOINTERFACE;
    }
    InterlockedIncrement(&((Picture *)u)->refs);
    *out = u;
    return S_OK;
}

static ULONG STDMETHODCALLTYPE held_add(IUnknown *u)
{
    return (ULONG)InterlockedIncrement(&((Picture *)u)->refs);
}

static ULONG STDMETHODCALLTYPE held_release(IUnknown *u)
{
    Picture *p = (Picture *)u;
    LONG left = InterlockedDecrement(&p->refs);
    if (left > 0)
        return (ULONG)left;
    /* The texture is going: out of the table at once (another may get its address), the rest at the frame's end, as this
     * runs inside Direct3D's own letting go. */
    EnterCriticalSection(&g_lock);
    for (Picture **at = &g_slots[slot_of(p->of)]; *at; at = &(*at)->next)
        if (*at == p) {
            *at = p->next;
            g_known--;
            break;
        }
    p->next = g_gone;
    g_gone = p;
    LeaveCriticalSection(&g_lock);
    return 0;
}

static IUnknownVtbl TABLE = {held_query, held_add, held_release};

/* ---------------------------------------------------------------------------------------- the game's calls */

void textures_choose(int on)
{
    static int ready;
    if (on && !ready) {
        InitializeCriticalSection(&g_lock);
        ready = 1;
    }
    g_on = on;
}

int textures_on(void)
{
    return g_on;
}

void textures_plain(int plain)
{
    g_plain = plain;
}

/* Whether a texture is one of the pictures known; then what is larger is of what it was, until it is made again. */
static int again(const void *t)
{
    EnterCriticalSection(&g_lock);
    Picture *p = find(t);
    if (p)
        p->stale = 1;
    LeaveCriticalSection(&g_lock);
    return p != NULL;
}

/* One of the game's textures known from now on. */
static void know(IDirect3DTexture9 *tex, int w, int h, int colour, int alpha)
{
    Picture *p = calloc(1, sizeof *p);
    if (!p)
        return;
    p->held.lpVtbl = &TABLE;
    p->refs = 1;
    p->of = tex;
    p->w = w;
    p->h = h;
    p->colour = colour;
    p->alpha = alpha;
    p->drawn = -1;
    EnterCriticalSection(&g_lock);
    Picture **slot = &g_slots[slot_of(tex)];
    p->next = *slot;
    *slot = p;
    g_known++;
    LeaveCriticalSection(&g_lock);
    /* Held by the texture from now on; our own hold goes, and with it the picture when the texture did not take it. */
    IDirect3DTexture9_SetPrivateData(tex, &OURS, &p->held, sizeof(IUnknown *), D3DSPD_IUNKNOWN);
    held_release(&p->held);
}

void textures_filled(IDirect3DBaseTexture9 *t)
{
    D3DSURFACE_DESC d;
    if (!g_on || !t || IDirect3DBaseTexture9_GetType(t) != D3DRTYPE_TEXTURE || again(t))
        return;
    /* A picture of the game's: one level of plain colour in the default pool, of a size worth it. */
    IDirect3DTexture9 *tex = (IDirect3DTexture9 *)t;
    if (IDirect3DTexture9_GetLevelCount(tex) == 1 && SUCCEEDED(IDirect3DTexture9_GetLevelDesc(tex, 0, &d)) &&
        (d.Format == D3DFMT_A8R8G8B8 || d.Format == D3DFMT_X8R8G8B8) && d.Pool == D3DPOOL_DEFAULT && !d.Usage &&
        texture_2x_size((int)d.Width, (int)d.Height))
        know(tex, (int)d.Width, (int)d.Height, 1, d.Format == D3DFMT_A8R8G8B8);
}

void textures_letters(IDirect3DTexture9 *t, int size)
{
    if (g_on && t)
        know(t, size, size, 0, 1);
}

void textures_written(IDirect3DTexture9 *t)
{
    if (g_on)
        again(t);
}

void textures_part_written(IDirect3DSurface9 *s)
{
    if (!g_on || !s)
        return;
    /* A part of a texture written by its surface. */
    IDirect3DTexture9 *t = NULL;
    if (SUCCEEDED(IDirect3DSurface9_GetContainer(s, &IID_IDirect3DTexture9, (void **)&t)) && t) {
        again(t);
        IDirect3DTexture9_Release(t);
    }
}

int textures_bind(IDirect3DDevice9 *dev, TextureDraw *was)
{
    IDirect3DBaseTexture9 *t = NULL;
    if (!g_on || FAILED(IDirect3DDevice9_GetTexture(dev, 0, &t)) || !t)
        return 0;
    g_draws++;
    EnterCriticalSection(&g_lock);
    Picture *p = find(t);
    IDirect3DTexture9 *big = NULL;
    int noted = 0;
    if (p) {
        p->drawn = g_frame;
        if (p->big && !p->stale) {
            big = p->big;
        } else if (!p->no && !p->wanted) {
            /* Noted for the frame's end, held until then by the hold GetTexture gave. */
            p->wanted = p->of;
            g_waiting++;
            noted = 1;
        }
    }
    LeaveCriticalSection(&g_lock);
    if (!big || g_plain) {
        if (!noted)
            IDirect3DBaseTexture9_Release(t);
        return 0;
    }
    g_bound++;
    /* The larger one for this draw; between its two levels as far as the draw shrinks it (the bias: postmath.h). */
    union {
        float f;
        DWORD d;
    } bias = {TEXTURE_2X_BIAS};
    was->texture = t;
    IDirect3DDevice9_GetSamplerState(dev, 0, D3DSAMP_MIPFILTER, &was->mip);
    IDirect3DDevice9_GetSamplerState(dev, 0, D3DSAMP_MIPMAPLODBIAS, &was->bias);
    IDirect3DDevice9_SetTexture(dev, 0, (IDirect3DBaseTexture9 *)big);
    IDirect3DDevice9_SetSamplerState(dev, 0, D3DSAMP_MIPFILTER, D3DTEXF_LINEAR);
    IDirect3DDevice9_SetSamplerState(dev, 0, D3DSAMP_MIPMAPLODBIAS, bias.d);
    return 1;
}

void textures_unbind(IDirect3DDevice9 *dev, TextureDraw *was)
{
    IDirect3DDevice9_SetTexture(dev, 0, was->texture);
    IDirect3DDevice9_SetSamplerState(dev, 0, D3DSAMP_MIPFILTER, was->mip);
    IDirect3DDevice9_SetSamplerState(dev, 0, D3DSAMP_MIPMAPLODBIAS, was->bias);
    IDirect3DBaseTexture9_Release(was->texture);
}

/* ----------------------------------------------------------------------------------------- the frame's end */

/* The larger picture longest not drawn with, taken to make room (under the lock); NULL when all are still drawn with: the
 * next picture then waits, instead of two taking turns. */
static IDirect3DTexture9 *take_oldest(void)
{
    Picture *oldest = NULL;
    for (int i = 0; i < SLOTS; i++)
        for (Picture *p = g_slots[i]; p; p = p->next)
            if (p->big && (!oldest || p->drawn - oldest->drawn < 0))
                oldest = p;
    return oldest && g_frame - oldest->drawn >= TEXTURE_2X_IDLE ? take(oldest) : NULL;
}

/* Those whose texture went, freed with their larger ones, on the thread that draws. */
static void free_gone(void)
{
    EnterCriticalSection(&g_lock);
    Picture *gone = g_gone;
    g_gone = NULL;
    LeaveCriticalSection(&g_lock);
    while (gone) {
        Picture *next = gone->next;
        IDirect3DTexture9 *big = take(gone);
        if (big)
            IDirect3DTexture9_Release(big);
        free(gone);
        gone = next;
    }
}

int textures_next(TextureJob *job)
{
    /* The frame's first question. */
    if (!job->pixels)
        free_gone();
    /* A few a frame: enough pixels for a screen's pictures in a fraction of a second, and no frame that waits for them. */
    if (!g_waiting || job->pixels >= TEXTURE_2X_A_FRAME || g_full_until - g_frame > 0)
        return 0;
    Picture *pick;
    IDirect3DTexture9 *off;
    /* The next one waiting, once what stands in its way is let go of, one a turn and outside the lock. */
    do {
        off = NULL;
        pick = NULL;
        EnterCriticalSection(&g_lock);
        for (int i = 0; i < SLOTS && !pick; i++)
            for (Picture *p = g_slots[i]; p && !pick; p = p->next)
                if (p->wanted && (!job->pixels || job->pixels + p->w * p->h <= TEXTURE_2X_A_FRAME))
                    pick = p;
        if (pick && pick->big) {
            /* What it had is of the picture it was. */
            off = take(pick);
        } else if (pick && g_bytes + texture_2x_bytes(pick->w, pick->h) > TEXTURE_2X_ROOM) {
            off = take_oldest();
            if (!off) {
                g_full_until = g_frame + TEXTURE_2X_IDLE;
                pick = NULL;
            }
        } else if (pick) {
            job->of = pick->wanted;
            job->w = pick->w;
            job->h = pick->h;
            job->colour = pick->colour;
            job->alpha = pick->alpha;
            job->pixels += pick->w * pick->h;
            pick->stale = 0;
        }
        LeaveCriticalSection(&g_lock);
        if (off)
            IDirect3DTexture9_Release(off);
    } while (off);
    return pick != NULL;
}

void textures_made(TextureJob *job, IDirect3DTexture9 *big)
{
    EnterCriticalSection(&g_lock);
    Picture *p = find(job->of);
    if (p) {
        p->big = big;
        p->no = !big;
        if (big) {
            g_bytes += texture_2x_bytes(p->w, p->h);
            g_made++;
            g_new++;
        }
        p->wanted = NULL;
        g_waiting--;
    }
    LeaveCriticalSection(&g_lock);
    /* The hold from the draw: the last one when the game let go of it since. */
    IDirect3DTexture9_Release(job->of);
    job->of = NULL;
}

void textures_frame_done(void)
{
    g_frame++;
}

void textures_drop(void)
{
    if (!g_on)
        return;
    /* Every hold and every larger picture; the game's own pictures stay known, and are made again as they are drawn. */
    for (int i = 0; i < SLOTS; i++)
        for (;;) {
            IDirect3DTexture9 *off = NULL;
            EnterCriticalSection(&g_lock);
            for (Picture *p = g_slots[i]; p && !off; p = p->next) {
                p->no = 0;
                off = take(p);
                if (!off && p->wanted) {
                    off = p->wanted;
                    p->wanted = NULL;
                    g_waiting--;
                }
            }
            LeaveCriticalSection(&g_lock);
            /* Outside the lock, and the slot from its start again: a last hold takes its picture out of it. */
            if (!off)
                break;
            IDirect3DTexture9_Release(off);
        }
    /* And of those whose texture went since the last frame, or a moment ago with its last hold: a larger one alive, and the
     * device is not reset. */
    free_gone();
    g_full_until = g_frame;
}

void textures_summary(void)
{
    if (!g_on || (!g_new && !g_dropped && !g_bound))
        return;
    ingame_log("textures: %ld of the game's pictures known, %ld of them twice as large (%.0f MB), %ld made and %ld let go of "
               "since the last line, %ld waiting; %ld of %ld draws read a larger one", g_known, g_made,
               (double)g_bytes / 1048576.0, g_new, g_dropped, g_waiting, g_bound, g_draws);
    g_new = g_dropped = g_bound = g_draws = 0;
}
