/*
 * The game's own videos decoded ahead (native/cardreader/video.c) against the same videos decoded as the client does, each
 * with the game's own Bink: every plane of every picture compared byte for byte (videos.sh). Arguments: video files.
 */
#include "ingame.h"
#include "video.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* What video.c has of the layer's. */
void ingame_log(const char *format, ...)
{
    va_list v;
    va_start(v, format);
    vprintf(format, v);
    va_end(v);
    printf("\n");
}

int ingame_patch_imports(HMODULE module, void *real, void *ours)
{
    (void)module, (void)real, (void)ours;
    return 0;
}

typedef void *(WINAPI *OpenFn)(const char *, uint32_t);
typedef void(WINAPI *InfoFn)(void *, VideoBuffers *);

/* A plane's size: the brightness and the transparency whole, the two colours half. */
static void size_of(const VideoBuffers *b, int plane, uint32_t *w, uint32_t *h)
{
    int colour = plane == 1 || plane == 2;
    *w = colour ? b->c_width : b->y_width;
    *h = colour ? b->c_height : b->y_height;
}

/* Memory for the pictures, as the client gives its textures' (rows of a pitch longer than they are wide). */
static void give_memory(VideoBuffers *b)
{
    for (int f = 0; f < b->total && f < 2; f++)
        for (int p = 0; p < VIDEO_PLANES; p++)
            if (b->frames[f][p].allocate) {
                uint32_t w, h;
                size_of(b, p, &w, &h);
                b->frames[f][p].pitch = (w + 255) & ~255u;
                b->frames[f][p].buffer = calloc(b->frames[f][p].pitch, h + 16);
            }
}

static void free_memory(VideoBuffers *b)
{
    for (int f = 0; f < 2; f++)
        for (int p = 0; p < VIDEO_PLANES; p++)
            free(b->frames[f][p].buffer);
}

int main(int argc, char **argv)
{
    HMODULE bink = LoadLibraryA("binkw32.dll");
    if (!bink) {
        printf("the game's Bink did not load (%lu)\n", GetLastError());
        return 2;
    }
#define CALL(name) (void *)GetProcAddress(bink, name)
    VideoCalls real = {CALL("_BinkDoFrame@4"), CALL("_BinkNextFrame@4"), CALL("_BinkGoto@12"), CALL("_BinkClose@4"),
                       CALL("_BinkRegisterFrameBuffers@8"), CALL("_BinkStartAsyncThread@8"), CALL("_BinkDoFrameAsync@12"),
                       CALL("_BinkDoFrameAsyncWait@8")};
    OpenFn open = (OpenFn)CALL("_BinkOpen@8");
    InfoFn info = (InfoFn)CALL("_BinkGetFrameBuffersInfo@8");
    if (!open || !info || !real.do_frame || !real.start_frame) {
        printf("the game's Bink has no such calls\n");
        return 2;
    }
    int bad = 0;
    long pictures = 0;
    video_use(&real, 1);
    for (int a = 1; a < argc; a++) {
        /* Twice the same video, its pictures in memory of the caller's (BINKNOFRAMEBUFFERS), as the client opens it. */
        uint32_t *theirs = open(argv[a], 0x400), *ours = open(argv[a], 0x400);
        if (!theirs || !ours) {
            printf("%s: did not open\n", argv[a]);
            bad++;
            continue;
        }
        VideoBuffers b, c;
        memset(&b, 0, sizeof b);
        memset(&c, 0, sizeof c);
        info(theirs, &b);
        info(ours, &c);
        give_memory(&b);
        give_memory(&c);
        long differ = 0;
        uint32_t frames = theirs[2];
        video_counts();
        /* Its end too, where it starts again. */
        for (uint32_t i = 0; i < frames + 5; i++) {
            real.use_buffers(theirs, &b);
            real.do_frame(theirs);
            video_use_buffers(ours, &c);
            video_do_frame(ours);
            int d = b.current != c.current || theirs[VIDEO_WORD_LAST] != ours[VIDEO_WORD_LAST] ||
                    theirs[VIDEO_WORD_PLAYED] != ours[VIDEO_WORD_PLAYED];
            for (int p = 0; p < VIDEO_PLANES; p++) {
                const VideoPlane *x = &b.frames[b.current][p], *y = &c.frames[c.current][p];
                uint32_t w, h;
                size_of(&b, p, &w, &h);
                for (uint32_t row = 0; x->allocate && row < h; row++)
                    d |= !!memcmp(x->buffer + row * x->pitch, y->buffer + row * y->pitch, w);
            }
            differ += d;
            pictures++;
            real.next_frame(theirs);
            video_next_frame(ours);
            video_between();
        }
        VideoCounts n = video_counts();
        printf("%s: %ux%u, %u pictures, %ld made ahead, %ld differ\n", argv[a], theirs[0], theirs[1], frames, n.ahead, differ);
        fflush(stdout);
        /* All but the first two (the first is the client's own, the second is under way only after it). */
        bad += differ || n.ahead < (long)frames;
        real.close(theirs);
        video_close(ours);
        free_memory(&b);
        free_memory(&c);
    }
    printf("%d videos, %ld pictures, %d videos not as the client decodes them\n", argc - 1, pictures, bad);
    return bad ? 1 : 0;
}
