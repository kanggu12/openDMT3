/*
 * The game's frame recorded and drawn again (replay.h): the smooth line's sub-frames.
 *
 * The game draws a frame with a few hundred calls of its device, then presents it. Every entry of the device's method
 * table is turned once, each kind by what it is:
 *  - the calls a frame is drawn with (its states, textures, shaders and their constants, draws, clears and copies) go
 *    to a recorder of their own, which keeps each call the game makes between the end of one of its presents and the
 *    start of the next, with what its pointers point at, and the objects it names held for as long as it is kept;
 *  - the calls that draw nothing and change nothing a frame is drawn with (the getters, the makers of objects, the
 *    cursor's, the present and the reset, which the layer has) are left as they are;
 *  - every other method goes through a marker: when the game calls one while a frame is recorded, that frame is not
 *    drawn again (counted, and said once in the log), as nothing of what such a call does would be in the record.
 * A state block's Capture and Apply (D3DX's sprites and effects put the device's state back through them) are
 * recorded too, from the state blocks' own table. Calls returning into the layer's own code are never the game's: they
 * pass as they are, recorded or not.
 *
 * Drawn again, each recorded call goes to the method the game's went to (openDMT3's picture methods, render.c,
 * included: they are handed the game's own return address, so they judge it as the game's), in the order the game
 * made them, the judgement line's quads moved along x when asked (those drawn inside the line panel's draw with the
 * texture of its first draw: the line and its second line, never its bar counts).
 */
#include "ingame.h"
#include "methods.h"
#include "replay.h"

#include <stddef.h>
#include <string.h>

/* A method's slot in the device's table, and the method the recorder's turn found there (the game's calls go on to
 * it, and so do the frame's calls drawn again). */
#define SLOT(m) ((int)(offsetof(IDirect3DDevice9Vtbl, m) / sizeof(void *)))
#define REAL(m) ((__typeof__(((IDirect3DDevice9Vtbl *)0)->m))g_replay_real[SLOT(m)])

/* Not static: the marker's assembly names them. The methods found in the table, the layer's own code, whether a frame
 * is being recorded, and the other methods the game called in it (how many, and the last one's slot). */
void *g_replay_real[REPLAY_TABLE_9EX];
const BYTE *g_replay_self_lo, *g_replay_self_hi;
volatile LONG g_replay_recording;
volatile LONG g_replay_other;
volatile LONG g_replay_other_slot = -1;

/* The marker every other method goes through: EAX the slot (its stub sets it), the caller's return address on the
 * stack's top as the call left it. A call from outside the layer's own code while a frame is recorded is counted;
 * then on to the method that was there, the stack as the caller made it (EDX kept; EAX and the flags are the callee's
 * to change, as every method's are). */
__attribute__((naked)) void replay_marker(void)
{
    __asm__(
        "    pushl %edx\n"
        /* The caller's return address, below the EDX just kept. */
        "    movl 4(%esp), %edx\n"
        "    cmpl _g_replay_self_lo, %edx\n"
        "    jb 1f\n"
        "    cmpl _g_replay_self_hi, %edx\n"
        "    jb 2f\n"
        /* The game's call: counted only while a frame is recorded. */
        "1:  cmpl $0, _g_replay_recording\n"
        "    je 2f\n"
        "    lock incl _g_replay_other\n"
        "    movl %eax, _g_replay_other_slot\n"
        "2:  popl %edx\n"
        "    jmp *_g_replay_real(,%eax,4)\n");
}

/* The stubs that hand each other method's slot to the marker: mov eax, slot; jmp replay_marker (10 bytes each), in
 * memory of their own that may run code. */
#define STUB 10
static BYTE *g_stubs;

/* ------------------------------------------------------------------------------------------------ the record */

/* One call recorded: its slot, whether it was drawn inside the line panel's draw (2: a quad of the line itself), the
 * room it takes and the bytes of it used so far, the game's return address, its arguments as 32-bit words (a
 * pointer's data copied after them, its word then the data's place from the record's start), which words are such
 * places and which are objects held, then the data. */
typedef struct {
    uint16_t slot;
    uint16_t line;
    uint32_t room, size;
    const void *ret;
    uint32_t places, objects;
    DWORD a[8];
} Rec;

/* The room for a frame's calls (a song's frame is some 300 calls and some 30 KB of vertices). */
#define ROOM (2u << 20)
static BYTE g_room[ROOM];
static size_t g_used;
static long g_calls, g_line_draws;
static int g_full;
/* The last frame ended: recorded whole (1), and its counts. */
static int g_whole;
static ReplayCounts g_counts = {0, 0, 0, 0, -1, 0, 0};
/* Inside the line panel's draw, and the texture of its first draw there this frame (the line's own); the first
 * stage's texture as the game last set it (kept from frame to frame, as the device keeps it). */
static volatile LONG g_in_line;
static IDirect3DBaseTexture9 *g_stage0, *g_line_texture;
/* The thread the frame is recorded on (the game's, at its present): a call from any other while a frame is recorded
 * leaves that frame out, as the other methods do (the recorder's room is the game thread's alone). */
static DWORD g_thread;
/* Said once: a frame left out for another method, a frame too big. */
static int g_said_other, g_said_full;

/* A COM object's AddRef and Release, by its table (no call goes through the device's). */
static void hold(void *object)
{
    if (object)
        ((IUnknown *)object)->lpVtbl->AddRef((IUnknown *)object);
}
static void let_go(void *object)
{
    if (object)
        ((IUnknown *)object)->lpVtbl->Release((IUnknown *)object);
}

/* Whether a call returning to `ret` is the game's (not the layer's own) and a frame is being recorded. */
static int recording(const void *ret)
{
    return g_replay_recording && !((const BYTE *)ret >= g_replay_self_lo && (const BYTE *)ret < g_replay_self_hi);
}

/* A new record for a call of `slot` with `data` bytes of pointers' data to come; NULL when not recorded (not the
 * game's call, or no frame recorded) or when the room is full (the frame then left out). */
static Rec *rec_new(int slot, const void *ret, size_t data)
{
    if (!recording(ret) || g_full)
        return NULL;
    if (GetCurrentThreadId() != g_thread) {
        InterlockedIncrement(&g_replay_other);
        g_replay_other_slot = slot;
        return NULL;
    }
    size_t size = (sizeof(Rec) + data + 3) & ~(size_t)3;
    if (g_used + size > ROOM) {
        g_full = 1;
        return NULL;
    }
    Rec *r = (Rec *)(g_room + g_used);
    memset(r, 0, sizeof *r);
    r->slot = (uint16_t)slot;
    r->line = (uint16_t)(g_in_line > 0);
    r->room = (uint32_t)size;
    r->size = (uint32_t)sizeof(Rec);
    r->ret = ret;
    g_used += size;
    g_calls++;
    return r;
}

/* Argument `i`'s data: `n` bytes from `src` copied after the record's words (none for NULL). */
static void rec_data(Rec *r, int i, const void *src, size_t n)
{
    if (!src)
        return;
    memcpy((BYTE *)r + r->size, src, n);
    r->a[i] = r->size;
    r->places |= 1u << i;
    r->size += (uint32_t)((n + 3) & ~(size_t)3);
}

/* Argument `i` an object, held for as long as the record is kept. */
static void rec_object(Rec *r, int i, void *object)
{
    r->a[i] = (DWORD)(uintptr_t)object;
    if (object) {
        hold(object);
        r->objects |= 1u << i;
    }
}

/* Argument `i` as the call takes it again: its data's place, or the word itself. */
static void *arg_place(Rec *r, int i)
{
    return r->places & (1u << i) ? (void *)((BYTE *)r + r->a[i]) : (void *)(uintptr_t)r->a[i];
}

/* A float argument kept in a word, and given back. */
static DWORD from_float(float f)
{
    DWORD d;
    memcpy(&d, &f, 4);
    return d;
}
static float to_float(DWORD d)
{
    float f;
    memcpy(&f, &d, 4);
    return f;
}

/* The records' objects let go of and the room emptied. */
static void empty_room(void)
{
    for (size_t at = 0; at < g_used;) {
        Rec *r = (Rec *)(g_room + at);
        for (int i = 0; i < 8; i++)
            if (r->objects & (1u << i))
                let_go((void *)(uintptr_t)r->a[i]);
        at += r->room;
    }
    g_used = 0;
    g_calls = 0;
    g_line_draws = 0;
    g_full = 0;
    g_line_texture = NULL;
}

/* The vertices a draw of `count` primitives of type `type` takes. */
static UINT vertices_for(D3DPRIMITIVETYPE type, UINT count)
{
    switch (type) {
    case D3DPT_POINTLIST:
        return count;
    case D3DPT_LINELIST:
        return count * 2;
    case D3DPT_LINESTRIP:
        return count + 1;
    case D3DPT_TRIANGLELIST:
        return count * 3;
    case D3DPT_TRIANGLESTRIP:
    case D3DPT_TRIANGLEFAN:
        return count + 2;
    default:
        return 0;
    }
}

/* ----------------------------------------------------------------------------------------------- the recorded calls */

/* Each records its call (the game's, while a frame is recorded), then calls the method that was there. */
#define RET __builtin_return_address(0)

static HRESULT STDMETHODCALLTYPE w_begin_scene(IDirect3DDevice9 *d)
{
    rec_new(SLOT(BeginScene), RET, 0);
    return REAL(BeginScene)(d);
}

static HRESULT STDMETHODCALLTYPE w_end_scene(IDirect3DDevice9 *d)
{
    rec_new(SLOT(EndScene), RET, 0);
    return REAL(EndScene)(d);
}

static HRESULT STDMETHODCALLTYPE w_clear(IDirect3DDevice9 *d, DWORD n, const D3DRECT *rects, DWORD flags, D3DCOLOR c,
                                         float z, DWORD stencil)
{
    Rec *r = rec_new(SLOT(Clear), RET, rects ? n * sizeof *rects : 0);
    if (r) {
        r->a[0] = n;
        rec_data(r, 1, rects, n * sizeof *rects);
        r->a[2] = flags;
        r->a[3] = c;
        r->a[4] = from_float(z);
        r->a[5] = stencil;
    }
    return REAL(Clear)(d, n, rects, flags, c, z, stencil);
}

static HRESULT STDMETHODCALLTYPE w_set_transform(IDirect3DDevice9 *d, D3DTRANSFORMSTATETYPE s, const D3DMATRIX *m)
{
    Rec *r = rec_new(SLOT(SetTransform), RET, sizeof *m);
    if (r) {
        r->a[0] = s;
        rec_data(r, 1, m, sizeof *m);
    }
    return REAL(SetTransform)(d, s, m);
}

static HRESULT STDMETHODCALLTYPE w_multiply_transform(IDirect3DDevice9 *d, D3DTRANSFORMSTATETYPE s, const D3DMATRIX *m)
{
    Rec *r = rec_new(SLOT(MultiplyTransform), RET, sizeof *m);
    if (r) {
        r->a[0] = s;
        rec_data(r, 1, m, sizeof *m);
    }
    return REAL(MultiplyTransform)(d, s, m);
}

static HRESULT STDMETHODCALLTYPE w_set_viewport(IDirect3DDevice9 *d, const D3DVIEWPORT9 *v)
{
    Rec *r = rec_new(SLOT(SetViewport), RET, sizeof *v);
    if (r)
        rec_data(r, 0, v, sizeof *v);
    return REAL(SetViewport)(d, v);
}

static HRESULT STDMETHODCALLTYPE w_set_material(IDirect3DDevice9 *d, const D3DMATERIAL9 *m)
{
    Rec *r = rec_new(SLOT(SetMaterial), RET, sizeof *m);
    if (r)
        rec_data(r, 0, m, sizeof *m);
    return REAL(SetMaterial)(d, m);
}

static HRESULT STDMETHODCALLTYPE w_set_light(IDirect3DDevice9 *d, DWORD i, const D3DLIGHT9 *l)
{
    Rec *r = rec_new(SLOT(SetLight), RET, sizeof *l);
    if (r) {
        r->a[0] = i;
        rec_data(r, 1, l, sizeof *l);
    }
    return REAL(SetLight)(d, i, l);
}

static HRESULT STDMETHODCALLTYPE w_light_enable(IDirect3DDevice9 *d, DWORD i, BOOL on)
{
    Rec *r = rec_new(SLOT(LightEnable), RET, 0);
    if (r) {
        r->a[0] = i;
        r->a[1] = (DWORD)on;
    }
    return REAL(LightEnable)(d, i, on);
}

static HRESULT STDMETHODCALLTYPE w_set_clip_plane(IDirect3DDevice9 *d, DWORD i, const float *plane)
{
    Rec *r = rec_new(SLOT(SetClipPlane), RET, 4 * sizeof(float));
    if (r) {
        r->a[0] = i;
        rec_data(r, 1, plane, 4 * sizeof(float));
    }
    return REAL(SetClipPlane)(d, i, plane);
}

static HRESULT STDMETHODCALLTYPE w_set_render_state(IDirect3DDevice9 *d, D3DRENDERSTATETYPE s, DWORD v)
{
    Rec *r = rec_new(SLOT(SetRenderState), RET, 0);
    if (r) {
        r->a[0] = s;
        r->a[1] = v;
    }
    return REAL(SetRenderState)(d, s, v);
}

static HRESULT STDMETHODCALLTYPE w_set_clip_status(IDirect3DDevice9 *d, const D3DCLIPSTATUS9 *c)
{
    Rec *r = rec_new(SLOT(SetClipStatus), RET, sizeof *c);
    if (r)
        rec_data(r, 0, c, sizeof *c);
    return REAL(SetClipStatus)(d, c);
}

static HRESULT STDMETHODCALLTYPE w_set_texture(IDirect3DDevice9 *d, DWORD stage, IDirect3DBaseTexture9 *t)
{
    Rec *r = rec_new(SLOT(SetTexture), RET, 0);
    if (r) {
        r->a[0] = stage;
        rec_object(r, 1, t);
        /* The first stage's texture as the game sets it, for the line's draws. */
        if (stage == 0)
            g_stage0 = t;
    }
    return REAL(SetTexture)(d, stage, t);
}

static HRESULT STDMETHODCALLTYPE w_set_texture_stage_state(IDirect3DDevice9 *d, DWORD stage,
                                                           D3DTEXTURESTAGESTATETYPE s, DWORD v)
{
    Rec *r = rec_new(SLOT(SetTextureStageState), RET, 0);
    if (r) {
        r->a[0] = stage;
        r->a[1] = s;
        r->a[2] = v;
    }
    return REAL(SetTextureStageState)(d, stage, s, v);
}

static HRESULT STDMETHODCALLTYPE w_set_sampler_state(IDirect3DDevice9 *d, DWORD sampler, D3DSAMPLERSTATETYPE s,
                                                     DWORD v)
{
    Rec *r = rec_new(SLOT(SetSamplerState), RET, 0);
    if (r) {
        r->a[0] = sampler;
        r->a[1] = s;
        r->a[2] = v;
    }
    return REAL(SetSamplerState)(d, sampler, s, v);
}

static HRESULT STDMETHODCALLTYPE w_set_palette_entries(IDirect3DDevice9 *d, UINT palette, const PALETTEENTRY *e)
{
    Rec *r = rec_new(SLOT(SetPaletteEntries), RET, 256 * sizeof *e);
    if (r) {
        r->a[0] = palette;
        rec_data(r, 1, e, 256 * sizeof *e);
    }
    return REAL(SetPaletteEntries)(d, palette, e);
}

static HRESULT STDMETHODCALLTYPE w_set_current_texture_palette(IDirect3DDevice9 *d, UINT palette)
{
    Rec *r = rec_new(SLOT(SetCurrentTexturePalette), RET, 0);
    if (r)
        r->a[0] = palette;
    return REAL(SetCurrentTexturePalette)(d, palette);
}

static HRESULT STDMETHODCALLTYPE w_set_scissor_rect(IDirect3DDevice9 *d, const RECT *rc)
{
    Rec *r = rec_new(SLOT(SetScissorRect), RET, sizeof *rc);
    if (r)
        rec_data(r, 0, rc, sizeof *rc);
    return REAL(SetScissorRect)(d, rc);
}

static HRESULT STDMETHODCALLTYPE w_set_software_vertex_processing(IDirect3DDevice9 *d, BOOL on)
{
    Rec *r = rec_new(SLOT(SetSoftwareVertexProcessing), RET, 0);
    if (r)
        r->a[0] = (DWORD)on;
    return REAL(SetSoftwareVertexProcessing)(d, on);
}

static HRESULT STDMETHODCALLTYPE w_set_n_patch_mode(IDirect3DDevice9 *d, float segments)
{
    Rec *r = rec_new(SLOT(SetNPatchMode), RET, 0);
    if (r)
        r->a[0] = from_float(segments);
    return REAL(SetNPatchMode)(d, segments);
}

static HRESULT STDMETHODCALLTYPE w_draw_primitive(IDirect3DDevice9 *d, D3DPRIMITIVETYPE type, UINT start, UINT count)
{
    Rec *r = rec_new(SLOT(DrawPrimitive), RET, 0);
    if (r) {
        r->a[0] = type;
        r->a[1] = start;
        r->a[2] = count;
    }
    return REAL(DrawPrimitive)(d, type, start, count);
}

static HRESULT STDMETHODCALLTYPE w_draw_indexed_primitive(IDirect3DDevice9 *d, D3DPRIMITIVETYPE type, INT base,
                                                          UINT min, UINT n, UINT start, UINT count)
{
    Rec *r = rec_new(SLOT(DrawIndexedPrimitive), RET, 0);
    if (r) {
        r->a[0] = type;
        r->a[1] = (DWORD)base;
        r->a[2] = min;
        r->a[3] = n;
        r->a[4] = start;
        r->a[5] = count;
    }
    return REAL(DrawIndexedPrimitive)(d, type, base, min, n, start, count);
}

static HRESULT STDMETHODCALLTYPE w_draw_primitive_up(IDirect3DDevice9 *d, D3DPRIMITIVETYPE type, UINT count,
                                                     const void *v, UINT stride)
{
    size_t bytes = (size_t)vertices_for(type, count) * stride;
    Rec *r = rec_new(SLOT(DrawPrimitiveUP), RET, bytes);
    if (r) {
        r->a[0] = type;
        r->a[1] = count;
        rec_data(r, 2, v, bytes);
        r->a[3] = stride;
        /* Inside the line panel's draw: the line's quads are those with its first draw's texture. */
        if (r->line) {
            if (!g_line_texture)
                g_line_texture = g_stage0;
            if (g_stage0 == g_line_texture) {
                r->line = 2;
                g_line_draws++;
            }
        }
    }
    return REAL(DrawPrimitiveUP)(d, type, count, v, stride);
}

static HRESULT STDMETHODCALLTYPE w_draw_indexed_primitive_up(IDirect3DDevice9 *d, D3DPRIMITIVETYPE type, UINT min,
                                                             UINT n, UINT count, const void *idx, D3DFORMAT format,
                                                             const void *v, UINT stride)
{
    size_t index_bytes = (size_t)vertices_for(type, count) * (format == D3DFMT_INDEX32 ? 4 : 2);
    size_t vertex_bytes = (size_t)(min + n) * stride;
    Rec *r = rec_new(SLOT(DrawIndexedPrimitiveUP), RET, index_bytes + vertex_bytes + 4);
    if (r) {
        r->a[0] = type;
        r->a[1] = min;
        r->a[2] = n;
        r->a[3] = count;
        rec_data(r, 4, idx, index_bytes);
        r->a[5] = format;
        rec_data(r, 6, v, vertex_bytes);
        r->a[7] = stride;
    }
    return REAL(DrawIndexedPrimitiveUP)(d, type, min, n, count, idx, format, v, stride);
}

static HRESULT STDMETHODCALLTYPE w_set_vertex_declaration(IDirect3DDevice9 *d, IDirect3DVertexDeclaration9 *decl)
{
    Rec *r = rec_new(SLOT(SetVertexDeclaration), RET, 0);
    if (r)
        rec_object(r, 0, decl);
    return REAL(SetVertexDeclaration)(d, decl);
}

static HRESULT STDMETHODCALLTYPE w_set_fvf(IDirect3DDevice9 *d, DWORD fvf)
{
    Rec *r = rec_new(SLOT(SetFVF), RET, 0);
    if (r)
        r->a[0] = fvf;
    return REAL(SetFVF)(d, fvf);
}

static HRESULT STDMETHODCALLTYPE w_set_vertex_shader(IDirect3DDevice9 *d, IDirect3DVertexShader9 *s)
{
    Rec *r = rec_new(SLOT(SetVertexShader), RET, 0);
    if (r)
        rec_object(r, 0, s);
    return REAL(SetVertexShader)(d, s);
}

static HRESULT STDMETHODCALLTYPE w_set_pixel_shader(IDirect3DDevice9 *d, IDirect3DPixelShader9 *s)
{
    Rec *r = rec_new(SLOT(SetPixelShader), RET, 0);
    if (r)
        rec_object(r, 0, s);
    return REAL(SetPixelShader)(d, s);
}

/* A shader's constants: a start, the values, and their count (of four floats, four ints, or one BOOL each). */
#define CONSTANTS(name, slot, type, each)                                                                             \
    static HRESULT STDMETHODCALLTYPE name(IDirect3DDevice9 *d, UINT start, const type *v, UINT n)                      \
    {                                                                                                                  \
        Rec *r = rec_new(SLOT(slot), RET, (size_t)n * (each));                                                         \
        if (r) {                                                                                                       \
            r->a[0] = start;                                                                                           \
            rec_data(r, 1, v, (size_t)n * (each));                                                                     \
            r->a[2] = n;                                                                                               \
        }                                                                                                              \
        return REAL(slot)(d, start, v, n);                                                                             \
    }
CONSTANTS(w_vs_constant_f, SetVertexShaderConstantF, float, 16)
CONSTANTS(w_vs_constant_i, SetVertexShaderConstantI, int, 16)
CONSTANTS(w_vs_constant_b, SetVertexShaderConstantB, BOOL, 4)
CONSTANTS(w_ps_constant_f, SetPixelShaderConstantF, float, 16)
CONSTANTS(w_ps_constant_i, SetPixelShaderConstantI, int, 16)
CONSTANTS(w_ps_constant_b, SetPixelShaderConstantB, BOOL, 4)

static HRESULT STDMETHODCALLTYPE w_set_stream_source(IDirect3DDevice9 *d, UINT n, IDirect3DVertexBuffer9 *vb,
                                                     UINT offset, UINT stride)
{
    Rec *r = rec_new(SLOT(SetStreamSource), RET, 0);
    if (r) {
        r->a[0] = n;
        rec_object(r, 1, vb);
        r->a[2] = offset;
        r->a[3] = stride;
    }
    return REAL(SetStreamSource)(d, n, vb, offset, stride);
}

static HRESULT STDMETHODCALLTYPE w_set_stream_source_freq(IDirect3DDevice9 *d, UINT n, UINT divider)
{
    Rec *r = rec_new(SLOT(SetStreamSourceFreq), RET, 0);
    if (r) {
        r->a[0] = n;
        r->a[1] = divider;
    }
    return REAL(SetStreamSourceFreq)(d, n, divider);
}

static HRESULT STDMETHODCALLTYPE w_set_indices(IDirect3DDevice9 *d, IDirect3DIndexBuffer9 *ib)
{
    Rec *r = rec_new(SLOT(SetIndices), RET, 0);
    if (r)
        rec_object(r, 0, ib);
    return REAL(SetIndices)(d, ib);
}

static HRESULT STDMETHODCALLTYPE w_set_render_target(IDirect3DDevice9 *d, DWORD i, IDirect3DSurface9 *s)
{
    Rec *r = rec_new(SLOT(SetRenderTarget), RET, 0);
    if (r) {
        r->a[0] = i;
        rec_object(r, 1, s);
    }
    return REAL(SetRenderTarget)(d, i, s);
}

static HRESULT STDMETHODCALLTYPE w_set_depth_stencil(IDirect3DDevice9 *d, IDirect3DSurface9 *s)
{
    Rec *r = rec_new(SLOT(SetDepthStencilSurface), RET, 0);
    if (r)
        rec_object(r, 0, s);
    return REAL(SetDepthStencilSurface)(d, s);
}

static HRESULT STDMETHODCALLTYPE w_stretch_rect(IDirect3DDevice9 *d, IDirect3DSurface9 *src, const RECT *from,
                                                IDirect3DSurface9 *dst, const RECT *to, D3DTEXTUREFILTERTYPE filter)
{
    Rec *r = rec_new(SLOT(StretchRect), RET, 2 * sizeof(RECT));
    if (r) {
        rec_object(r, 0, src);
        rec_data(r, 1, from, sizeof *from);
        rec_object(r, 2, dst);
        rec_data(r, 3, to, sizeof *to);
        r->a[4] = filter;
    }
    return REAL(StretchRect)(d, src, from, dst, to, filter);
}

static HRESULT STDMETHODCALLTYPE w_color_fill(IDirect3DDevice9 *d, IDirect3DSurface9 *s, const RECT *rc, D3DCOLOR c)
{
    Rec *r = rec_new(SLOT(ColorFill), RET, sizeof(RECT));
    if (r) {
        rec_object(r, 0, s);
        rec_data(r, 1, rc, sizeof *rc);
        r->a[2] = c;
    }
    return REAL(ColorFill)(d, s, rc, c);
}

static HRESULT STDMETHODCALLTYPE w_update_surface(IDirect3DDevice9 *d, IDirect3DSurface9 *src, const RECT *from,
                                                  IDirect3DSurface9 *dst, const POINT *at)
{
    Rec *r = rec_new(SLOT(UpdateSurface), RET, sizeof(RECT) + sizeof(POINT));
    if (r) {
        rec_object(r, 0, src);
        rec_data(r, 1, from, sizeof *from);
        rec_object(r, 2, dst);
        rec_data(r, 3, at, sizeof *at);
    }
    return REAL(UpdateSurface)(d, src, from, dst, at);
}

static HRESULT STDMETHODCALLTYPE w_update_texture(IDirect3DDevice9 *d, IDirect3DBaseTexture9 *src,
                                                  IDirect3DBaseTexture9 *dst)
{
    Rec *r = rec_new(SLOT(UpdateTexture), RET, 0);
    if (r) {
        rec_object(r, 0, src);
        rec_object(r, 1, dst);
    }
    return REAL(UpdateTexture)(d, src, dst);
}

/* A state block's own two that set or keep the device's state (its table's slots 4 and 5), recorded as the device's
 * are, under slots of their own past the device's. */
#define SB_CAPTURE (REPLAY_TABLE_9EX + 0)
#define SB_APPLY (REPLAY_TABLE_9EX + 1)
typedef HRESULT(STDMETHODCALLTYPE *StateBlockFn)(IDirect3DStateBlock9 *);
static StateBlockFn g_sb_capture, g_sb_apply;

static HRESULT STDMETHODCALLTYPE w_sb_capture(IDirect3DStateBlock9 *sb)
{
    Rec *r = rec_new(SB_CAPTURE, RET, 0);
    if (r)
        rec_object(r, 0, sb);
    return g_sb_capture(sb);
}

static HRESULT STDMETHODCALLTYPE w_sb_apply(IDirect3DStateBlock9 *sb)
{
    Rec *r = rec_new(SB_APPLY, RET, 0);
    if (r)
        rec_object(r, 0, sb);
    return g_sb_apply(sb);
}

/* ------------------------------------------------------------------------------------------------ the table */

/* The recorded methods, by slot, and those left as they are (drawing nothing, changing nothing a frame is drawn
 * with); every other slot gets the marker. */
typedef struct {
    int slot;
    void *ours;
} Recorded;

static int left_alone(int slot)
{
    static const int ALONE[] = {
        SLOT(QueryInterface), SLOT(AddRef), SLOT(Release), SLOT(TestCooperativeLevel), SLOT(GetAvailableTextureMem),
        SLOT(EvictManagedResources), SLOT(GetDirect3D), SLOT(GetDeviceCaps), SLOT(GetDisplayMode),
        SLOT(GetCreationParameters), SLOT(SetCursorProperties), SLOT(SetCursorPosition), SLOT(ShowCursor),
        SLOT(CreateAdditionalSwapChain), SLOT(GetSwapChain), SLOT(GetNumberOfSwapChains), SLOT(Reset), SLOT(Present),
        SLOT(GetBackBuffer), SLOT(GetRasterStatus), SLOT(SetDialogBoxMode), SLOT(GetGammaRamp), SLOT(CreateTexture),
        SLOT(CreateVolumeTexture), SLOT(CreateCubeTexture), SLOT(CreateVertexBuffer), SLOT(CreateIndexBuffer),
        SLOT(CreateRenderTarget), SLOT(CreateDepthStencilSurface), SLOT(GetRenderTargetData), SLOT(GetFrontBufferData),
        SLOT(CreateOffscreenPlainSurface), SLOT(GetRenderTarget), SLOT(GetDepthStencilSurface), SLOT(GetTransform),
        SLOT(GetViewport), SLOT(GetMaterial), SLOT(GetLight), SLOT(GetLightEnable), SLOT(GetClipPlane),
        SLOT(GetRenderState), SLOT(CreateStateBlock), SLOT(GetClipStatus), SLOT(GetTexture),
        SLOT(GetTextureStageState), SLOT(GetSamplerState), SLOT(ValidateDevice), SLOT(GetPaletteEntries),
        SLOT(GetCurrentTexturePalette), SLOT(GetScissorRect), SLOT(GetSoftwareVertexProcessing), SLOT(GetNPatchMode),
        SLOT(CreateVertexDeclaration), SLOT(GetVertexDeclaration), SLOT(GetFVF), SLOT(CreateVertexShader),
        SLOT(GetVertexShader), SLOT(GetVertexShaderConstantF), SLOT(GetVertexShaderConstantI),
        SLOT(GetVertexShaderConstantB), SLOT(GetStreamSource), SLOT(GetStreamSourceFreq), SLOT(GetIndices),
        SLOT(CreatePixelShader), SLOT(GetPixelShader), SLOT(GetPixelShaderConstantF), SLOT(GetPixelShaderConstantI),
        SLOT(GetPixelShaderConstantB), SLOT(CreateQuery)};
    for (size_t i = 0; i < sizeof ALONE / sizeof ALONE[0]; i++)
        if (ALONE[i] == slot)
            return 1;
    return 0;
}

static const Recorded RECORDED[] = {
    {SLOT(BeginScene), (void *)w_begin_scene},
    {SLOT(EndScene), (void *)w_end_scene},
    {SLOT(Clear), (void *)w_clear},
    {SLOT(SetTransform), (void *)w_set_transform},
    {SLOT(MultiplyTransform), (void *)w_multiply_transform},
    {SLOT(SetViewport), (void *)w_set_viewport},
    {SLOT(SetMaterial), (void *)w_set_material},
    {SLOT(SetLight), (void *)w_set_light},
    {SLOT(LightEnable), (void *)w_light_enable},
    {SLOT(SetClipPlane), (void *)w_set_clip_plane},
    {SLOT(SetRenderState), (void *)w_set_render_state},
    {SLOT(SetClipStatus), (void *)w_set_clip_status},
    {SLOT(SetTexture), (void *)w_set_texture},
    {SLOT(SetTextureStageState), (void *)w_set_texture_stage_state},
    {SLOT(SetSamplerState), (void *)w_set_sampler_state},
    {SLOT(SetPaletteEntries), (void *)w_set_palette_entries},
    {SLOT(SetCurrentTexturePalette), (void *)w_set_current_texture_palette},
    {SLOT(SetScissorRect), (void *)w_set_scissor_rect},
    {SLOT(SetSoftwareVertexProcessing), (void *)w_set_software_vertex_processing},
    {SLOT(SetNPatchMode), (void *)w_set_n_patch_mode},
    {SLOT(DrawPrimitive), (void *)w_draw_primitive},
    {SLOT(DrawIndexedPrimitive), (void *)w_draw_indexed_primitive},
    {SLOT(DrawPrimitiveUP), (void *)w_draw_primitive_up},
    {SLOT(DrawIndexedPrimitiveUP), (void *)w_draw_indexed_primitive_up},
    {SLOT(SetVertexDeclaration), (void *)w_set_vertex_declaration},
    {SLOT(SetFVF), (void *)w_set_fvf},
    {SLOT(SetVertexShader), (void *)w_set_vertex_shader},
    {SLOT(SetVertexShaderConstantF), (void *)w_vs_constant_f},
    {SLOT(SetVertexShaderConstantI), (void *)w_vs_constant_i},
    {SLOT(SetVertexShaderConstantB), (void *)w_vs_constant_b},
    {SLOT(SetStreamSource), (void *)w_set_stream_source},
    {SLOT(SetStreamSourceFreq), (void *)w_set_stream_source_freq},
    {SLOT(SetIndices), (void *)w_set_indices},
    {SLOT(SetPixelShader), (void *)w_set_pixel_shader},
    {SLOT(SetPixelShaderConstantF), (void *)w_ps_constant_f},
    {SLOT(SetPixelShaderConstantI), (void *)w_ps_constant_i},
    {SLOT(SetPixelShaderConstantB), (void *)w_ps_constant_b},
    {SLOT(SetRenderTarget), (void *)w_set_render_target},
    {SLOT(SetDepthStencilSurface), (void *)w_set_depth_stencil},
    {SLOT(StretchRect), (void *)w_stretch_rect},
    {SLOT(ColorFill), (void *)w_color_fill},
    {SLOT(UpdateSurface), (void *)w_update_surface},
    {SLOT(UpdateTexture), (void *)w_update_texture},
};

/* One entry of a table to `ours`, writable for the one write, then as it was; watched from then on (methods.c). */
static int turn_entry(void **table, int slot, void *ours, const char *name)
{
    DWORD old;
    if (!VirtualProtect(&table[slot], sizeof(void *), PAGE_READWRITE, &old))
        return 0;
    table[slot] = ours;
    VirtualProtect(&table[slot], sizeof(void *), old, &old);
    methods_watch(&table[slot], ours, name, slot);
    return 1;
}

int replay_wrap(IDirect3DDevice9 *dev, int entries)
{
    /* Once a process: a second device shares the table, already turned. */
    static int done;
    if (done)
        return 1;
    if (entries != REPLAY_TABLE_9 && entries != REPLAY_TABLE_9EX)
        return 0;
    g_stubs = VirtualAlloc(NULL, (size_t)entries * STUB, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE);
    if (!g_stubs)
        return 0;
    void **table = *(void ***)dev;
    for (int slot = 0; slot < entries; slot++) {
        g_replay_real[slot] = table[slot];
        if (left_alone(slot))
            continue;
        void *ours = NULL;
        for (size_t i = 0; i < sizeof RECORDED / sizeof RECORDED[0]; i++)
            if (RECORDED[i].slot == slot)
                ours = RECORDED[i].ours;
        if (!ours) {
            /* The marker's stub: mov eax, slot; jmp replay_marker. */
            BYTE *s = g_stubs + (size_t)slot * STUB;
            LONG rel = (LONG)((BYTE *)(void *)replay_marker - (s + STUB));
            s[0] = 0xb8;
            memcpy(s + 1, &slot, 4);
            s[5] = 0xe9;
            memcpy(s + 6, &rel, 4);
            ours = s;
        }
        turn_entry(table, slot, ours, "the frame's recorder");
    }
    FlushInstructionCache(GetCurrentProcess(), g_stubs, (size_t)entries * STUB);
    /* A state block's table, from one made here and let go of at once (the game's share it). */
    IDirect3DStateBlock9 *sb = NULL;
    if (SUCCEEDED(REAL(CreateStateBlock)(dev, D3DSBT_ALL, &sb)) && sb) {
        void **sbt = *(void ***)sb;
        g_sb_capture = (StateBlockFn)sbt[4];
        g_sb_apply = (StateBlockFn)sbt[5];
        turn_entry(sbt, 4, (void *)w_sb_capture, "the frame's recorder (state block)");
        turn_entry(sbt, 5, (void *)w_sb_apply, "the frame's recorder (state block)");
        sb->lpVtbl->Release(sb);
    }
    done = 1;
    return 1;
}

void replay_self(const void *lo, const void *hi)
{
    g_replay_self_lo = lo;
    g_replay_self_hi = hi;
}

void replay_frame_start(void)
{
    /* The last frame's record let go of; this one's begins empty. */
    empty_room();
    g_replay_other = 0;
    g_in_line = 0;
    g_thread = GetCurrentThreadId();
    InterlockedExchange(&g_replay_recording, 1);
}

void replay_frame_end(void)
{
    if (!g_replay_recording)
        return;
    InterlockedExchange(&g_replay_recording, 0);
    g_counts.frames++;
    g_counts.calls = g_calls;
    g_counts.line_draws = g_line_draws;
    g_whole = 0;
    if (g_replay_other) {
        g_counts.other++;
        g_counts.other_slot = (int)g_replay_other_slot;
        if (!g_said_other) {
            g_said_other = 1;
            ingame_log("smooth line: the game called a method the frame's recorder does not know (slot %ld of its "
                       "device's table): no sub-frames for such frames (counted)", (long)g_replay_other_slot);
        }
    } else if (g_full) {
        g_counts.full++;
        if (!g_said_full) {
            g_said_full = 1;
            ingame_log("smooth line: a frame of the game's needed more than the recorder's %u KB: no sub-frames for "
                       "such frames (counted)", ROOM >> 10);
        }
    } else if (g_calls) {
        g_whole = 1;
        g_counts.whole++;
    }
}

void replay_drop(void)
{
    InterlockedExchange(&g_replay_recording, 0);
    empty_room();
    g_whole = 0;
}

void replay_line(int inside)
{
    if (inside)
        InterlockedIncrement(&g_in_line);
    else if (g_in_line > 0)
        InterlockedDecrement(&g_in_line);
}

int replay_whole(void)
{
    return g_whole;
}

ReplayCounts replay_counts(void)
{
    return g_counts;
}

/* A line quad's vertices moved along x by its row's move (the first float of each vertex is its x, whatever its
 * format), into `out`. */
static void move_line(const Rec *r, BYTE *out, const ReplayMove *m)
{
    UINT stride = r->a[3];
    UINT n = vertices_for((D3DPRIMITIVETYPE)r->a[0], r->a[1]);
    const BYTE *v = (const BYTE *)r + r->a[2];
    memcpy(out, v, (size_t)n * stride);
    /* The quad's middle against the rows' split (y is the second float). */
    float y = 0;
    for (UINT i = 0; i < n; i++) {
        float yi;
        memcpy(&yi, v + (size_t)i * stride + 4, 4);
        y += yi;
    }
    double by = n && y / (float)n < m->split_y ? m->upper : m->lower;
    for (UINT i = 0; i < n; i++) {
        float x;
        memcpy(&x, out + (size_t)i * stride, 4);
        x = (float)(x + by);
        memcpy(out + (size_t)i * stride, &x, 4);
    }
}

int replay_run(IDirect3DDevice9 *d, const ReplayMove *move)
{
    if (!g_whole)
        return 0;
    /* The moved quads' vertices (a line quad is four of them; room for any the game draws). */
    static BYTE moved[64 * 1024];
    for (size_t at = 0; at < g_used;) {
        Rec *r = (Rec *)(g_room + at);
        at += r->room;
        /* Judged as the game's call by openDMT3's picture methods it goes on to. */
        render_from(r->ret);
        DWORD *a = r->a;
        switch (r->slot) {
        case SLOT(BeginScene):
            REAL(BeginScene)(d);
            break;
        case SLOT(EndScene):
            REAL(EndScene)(d);
            break;
        case SLOT(Clear):
            REAL(Clear)(d, a[0], arg_place(r, 1), a[2], a[3], to_float(a[4]), a[5]);
            break;
        case SLOT(SetTransform):
            REAL(SetTransform)(d, (D3DTRANSFORMSTATETYPE)a[0], arg_place(r, 1));
            break;
        case SLOT(MultiplyTransform):
            REAL(MultiplyTransform)(d, (D3DTRANSFORMSTATETYPE)a[0], arg_place(r, 1));
            break;
        case SLOT(SetViewport):
            REAL(SetViewport)(d, arg_place(r, 0));
            break;
        case SLOT(SetMaterial):
            REAL(SetMaterial)(d, arg_place(r, 0));
            break;
        case SLOT(SetLight):
            REAL(SetLight)(d, a[0], arg_place(r, 1));
            break;
        case SLOT(LightEnable):
            REAL(LightEnable)(d, a[0], (BOOL)a[1]);
            break;
        case SLOT(SetClipPlane):
            REAL(SetClipPlane)(d, a[0], arg_place(r, 1));
            break;
        case SLOT(SetRenderState):
            REAL(SetRenderState)(d, (D3DRENDERSTATETYPE)a[0], a[1]);
            break;
        case SLOT(SetClipStatus):
            REAL(SetClipStatus)(d, arg_place(r, 0));
            break;
        case SLOT(SetTexture):
            REAL(SetTexture)(d, a[0], arg_place(r, 1));
            break;
        case SLOT(SetTextureStageState):
            REAL(SetTextureStageState)(d, a[0], (D3DTEXTURESTAGESTATETYPE)a[1], a[2]);
            break;
        case SLOT(SetSamplerState):
            REAL(SetSamplerState)(d, a[0], (D3DSAMPLERSTATETYPE)a[1], a[2]);
            break;
        case SLOT(SetPaletteEntries):
            REAL(SetPaletteEntries)(d, a[0], arg_place(r, 1));
            break;
        case SLOT(SetCurrentTexturePalette):
            REAL(SetCurrentTexturePalette)(d, a[0]);
            break;
        case SLOT(SetScissorRect):
            REAL(SetScissorRect)(d, arg_place(r, 0));
            break;
        case SLOT(SetSoftwareVertexProcessing):
            REAL(SetSoftwareVertexProcessing)(d, (BOOL)a[0]);
            break;
        case SLOT(SetNPatchMode):
            REAL(SetNPatchMode)(d, to_float(a[0]));
            break;
        case SLOT(DrawPrimitive):
            REAL(DrawPrimitive)(d, (D3DPRIMITIVETYPE)a[0], a[1], a[2]);
            break;
        case SLOT(DrawIndexedPrimitive):
            REAL(DrawIndexedPrimitive)(d, (D3DPRIMITIVETYPE)a[0], (INT)a[1], a[2], a[3], a[4], a[5]);
            break;
        case SLOT(DrawPrimitiveUP): {
            const void *v = arg_place(r, 2);
            /* The line's quads moved when asked (and when they fit the room kept for them). */
            if (move && r->line == 2 &&
                (size_t)vertices_for((D3DPRIMITIVETYPE)a[0], a[1]) * a[3] <= sizeof moved) {
                move_line(r, moved, move);
                v = moved;
            }
            REAL(DrawPrimitiveUP)(d, (D3DPRIMITIVETYPE)a[0], a[1], v, a[3]);
            break;
        }
        case SLOT(DrawIndexedPrimitiveUP):
            REAL(DrawIndexedPrimitiveUP)(d, (D3DPRIMITIVETYPE)a[0], a[1], a[2], a[3], arg_place(r, 4),
                                         (D3DFORMAT)a[5], arg_place(r, 6), a[7]);
            break;
        case SLOT(SetVertexDeclaration):
            REAL(SetVertexDeclaration)(d, arg_place(r, 0));
            break;
        case SLOT(SetFVF):
            REAL(SetFVF)(d, a[0]);
            break;
        case SLOT(SetVertexShader):
            REAL(SetVertexShader)(d, arg_place(r, 0));
            break;
        case SLOT(SetVertexShaderConstantF):
            REAL(SetVertexShaderConstantF)(d, a[0], arg_place(r, 1), a[2]);
            break;
        case SLOT(SetVertexShaderConstantI):
            REAL(SetVertexShaderConstantI)(d, a[0], arg_place(r, 1), a[2]);
            break;
        case SLOT(SetVertexShaderConstantB):
            REAL(SetVertexShaderConstantB)(d, a[0], arg_place(r, 1), a[2]);
            break;
        case SLOT(SetStreamSource):
            REAL(SetStreamSource)(d, a[0], arg_place(r, 1), a[2], a[3]);
            break;
        case SLOT(SetStreamSourceFreq):
            REAL(SetStreamSourceFreq)(d, a[0], a[1]);
            break;
        case SLOT(SetIndices):
            REAL(SetIndices)(d, arg_place(r, 0));
            break;
        case SLOT(SetPixelShader):
            REAL(SetPixelShader)(d, arg_place(r, 0));
            break;
        case SLOT(SetPixelShaderConstantF):
            REAL(SetPixelShaderConstantF)(d, a[0], arg_place(r, 1), a[2]);
            break;
        case SLOT(SetPixelShaderConstantI):
            REAL(SetPixelShaderConstantI)(d, a[0], arg_place(r, 1), a[2]);
            break;
        case SLOT(SetPixelShaderConstantB):
            REAL(SetPixelShaderConstantB)(d, a[0], arg_place(r, 1), a[2]);
            break;
        case SLOT(SetRenderTarget):
            REAL(SetRenderTarget)(d, a[0], arg_place(r, 1));
            break;
        case SLOT(SetDepthStencilSurface):
            REAL(SetDepthStencilSurface)(d, arg_place(r, 0));
            break;
        case SLOT(StretchRect):
            REAL(StretchRect)(d, arg_place(r, 0), arg_place(r, 1), arg_place(r, 2), arg_place(r, 3),
                              (D3DTEXTUREFILTERTYPE)a[4]);
            break;
        case SLOT(ColorFill):
            REAL(ColorFill)(d, arg_place(r, 0), arg_place(r, 1), a[2]);
            break;
        case SLOT(UpdateSurface):
            REAL(UpdateSurface)(d, arg_place(r, 0), arg_place(r, 1), arg_place(r, 2), arg_place(r, 3));
            break;
        case SLOT(UpdateTexture):
            REAL(UpdateTexture)(d, arg_place(r, 0), arg_place(r, 1));
            break;
        case SB_CAPTURE:
            g_sb_capture(arg_place(r, 0));
            break;
        case SB_APPLY:
            g_sb_apply(arg_place(r, 0));
            break;
        }
        render_from(NULL);
    }
    return 1;
}
