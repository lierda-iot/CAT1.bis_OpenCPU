/*
 * SDL2 window backend.
 *
 * Scope for P1: window, RGB565 texture, dirty-rect upload, present, and the
 * event pump (quit, ESC, expose).  Mouse-to-touch synthesis comes with the
 * input step; mouse handling is deliberately absent here rather than
 * half-done, because the plan's touch semantics are decided in one place
 * (sim_input.c, plan 3.5).
 *
 * Without SDL (-DSIM_HAVE_SDL unset) the same symbols compile to no-ops so
 * that one build script covers both a machine with the SDK and one without.
 */
#include <math.h>
#include <stdio.h>
#include <time.h>

#include "sim_tft_port.h"

/* Defined once, after the backend blocks: the queue is not SDL-specific. */
static void port_push_mouse(int x, int y, int event);

#ifdef SIM_HAVE_SDL

#define SDL_MAIN_HANDLED   /* we provide main() ourselves */
#include <SDL.h>

static struct {
    SDL_Window *window;
    SDL_Renderer *renderer;
    SDL_Texture *texture;
    int width;
    int height;
    int mouse_x;     /* last pointer position, panel coordinates */
    int mouse_y;
    int mouse_down;
    int redraw;      /* window was exposed: repaint even without a dirty rect */
    int quit;
    int key;         /* pending arrow key, consumed by sim_port_take_key() */
    int round;       /* draw the circular glass instead of the full square */
} g_port;

/* Segments of the circle.  Sixty is smooth at 360 px and cheap enough to build
 * per present: the fan is 61 vertices and 180 indices. */
#define PORT_CIRCLE_SEGMENTS 60

int sim_port_open(const char *title, int width, int height, int scale, int round)
{
    Uint32 renderer_flags;
    int window_w;
    int window_h;
    char window_title[128];

    if (scale < 1) {
        scale = 1;
    }
    if (SDL_Init(SDL_INIT_VIDEO) != 0) {
        fprintf(stderr, "SDL_Init failed: %s\n", SDL_GetError());
        return -1;
    }

    window_w = width * scale;
    window_h = height * scale;
    /* The title says what is on screen: several windows at 2x and 1x are
     * otherwise indistinguishable in the task bar. */
    snprintf(window_title, sizeof(window_title), "%s %dx%d%s x%d", title, width, height,
             round ? " round" : "", scale);
    g_port.window = SDL_CreateWindow(window_title, SDL_WINDOWPOS_CENTERED,
                                     SDL_WINDOWPOS_CENTERED, window_w, window_h,
                                     SDL_WINDOW_SHOWN);
    if (g_port.window == NULL) {
        fprintf(stderr, "SDL_CreateWindow failed: %s\n", SDL_GetError());
        SDL_Quit();
        return -1;
    }

    renderer_flags = SDL_RENDERER_ACCELERATED | SDL_RENDERER_PRESENTVSYNC;
    g_port.renderer = SDL_CreateRenderer(g_port.window, -1, renderer_flags);
    if (g_port.renderer == NULL) {
        /* Software fallback keeps the simulator usable on machines without a
         * usable GPU driver, including remote sessions. */
        g_port.renderer = SDL_CreateRenderer(g_port.window, -1, SDL_RENDERER_SOFTWARE);
    }
    if (g_port.renderer == NULL) {
        fprintf(stderr, "SDL_CreateRenderer failed: %s\n", SDL_GetError());
        SDL_DestroyWindow(g_port.window);
        g_port.window = NULL;
        SDL_Quit();
        return -1;
    }

    /* Logical size = panel size: the window may be 2x or 3x larger, the
     * pixels stay 360x360 and the snapshot stays byte-identical. */
    SDL_RenderSetLogicalSize(g_port.renderer, width, height);

    g_port.texture = SDL_CreateTexture(g_port.renderer, SDL_PIXELFORMAT_RGB565,
                                       SDL_TEXTUREACCESS_STREAMING, width, height);
    if (g_port.texture == NULL) {
        fprintf(stderr, "SDL_CreateTexture failed: %s\n", SDL_GetError());
        sim_port_close();
        return -1;
    }

    g_port.width = width;
    g_port.height = height;
    g_port.redraw = 1;
    g_port.quit = 0;
    g_port.round = round;
    {
        SDL_RendererInfo info;
        const char *renderer_name = "unknown";

        if (SDL_GetRendererInfo(g_port.renderer, &info) == 0 && info.name != NULL) {
            renderer_name = info.name;
        }
        printf("window=%dx%d scale=%d renderer=%s\n", window_w, window_h, scale,
               renderer_name);
    }
    return 0;
}

void sim_port_close(void)
{
    if (g_port.texture != NULL) {
        SDL_DestroyTexture(g_port.texture);
        g_port.texture = NULL;
    }
    if (g_port.renderer != NULL) {
        SDL_DestroyRenderer(g_port.renderer);
        g_port.renderer = NULL;
    }
    if (g_port.window != NULL) {
        SDL_DestroyWindow(g_port.window);
        g_port.window = NULL;
    }
    SDL_Quit();
}

/* Draw the texture through a circular fan instead of a full quad: this is the
 * panel's round glass, approximated with PORT_CIRCLE_SEGMENTS triangles whose
 * texture coordinates sit on the inscribed circle.  The renderer's filtering
 * smooths the edge, so the result reads as a watch face rather than a stair
 * case.  Falls back to the plain quad when the backend cannot do geometry. */
static int port_present_round(void)
{
    SDL_Vertex vertices[PORT_CIRCLE_SEGMENTS + 2];
    int indices[PORT_CIRCLE_SEGMENTS * 3];
    const float cx = (float)g_port.width / 2.0f;
    const float cy = (float)g_port.height / 2.0f;
    const float radius = (g_port.width < g_port.height ? (float)g_port.width
                                                     : (float)g_port.height) / 2.0f;
    const float inv_w = 1.0f / (float)g_port.width;
    const float inv_h = 1.0f / (float)g_port.height;
    SDL_Color white = { 255, 255, 255, 255 };
    int segment;
    int count = 0;

    vertices[0].position.x = cx;
    vertices[0].position.y = cy;
    vertices[0].color = white;
    vertices[0].tex_coord.x = cx * inv_w;
    vertices[0].tex_coord.y = cy * inv_h;

    for (segment = 0; segment < PORT_CIRCLE_SEGMENTS; ++segment) {
        const float angle = 6.28318530718f * (float)segment / (float)PORT_CIRCLE_SEGMENTS;
        const float x = cx + radius * cosf(angle);
        const float y = cy + radius * sinf(angle);

        vertices[segment + 1].position.x = x;
        vertices[segment + 1].position.y = y;
        vertices[segment + 1].color = white;
        vertices[segment + 1].tex_coord.x = x * inv_w;
        vertices[segment + 1].tex_coord.y = y * inv_h;
    }
    vertices[PORT_CIRCLE_SEGMENTS + 1] = vertices[1];   /* close the fan */

    for (segment = 0; segment < PORT_CIRCLE_SEGMENTS; ++segment) {
        indices[count++] = 0;
        indices[count++] = segment + 1;
        indices[count++] = segment + 2;
    }

    return SDL_RenderGeometry(g_port.renderer, g_port.texture, vertices,
                              PORT_CIRCLE_SEGMENTS + 2, indices, count);
}

void sim_port_present(sim_fb_t *fb)
{
    SDL_Rect area;

    if (fb == NULL || g_port.texture == NULL) {
        return;
    }
    if (fb->dirty) {
        area.x = fb->dirty_x1;
        area.y = fb->dirty_y1;
        area.w = fb->dirty_x2 - fb->dirty_x1 + 1;
        area.h = fb->dirty_y2 - fb->dirty_y1 + 1;
        if (SDL_UpdateTexture(g_port.texture, &area,
                              fb->pixels + (size_t)area.y * (size_t)fb->width + (size_t)area.x,
                              fb->width * (int)sizeof(uint16_t)) != 0) {
            fprintf(stderr, "SDL_UpdateTexture failed: %s\n", SDL_GetError());
        }
        sim_fb_clear_dirty(fb);
        g_port.redraw = 1;
    }
    if (!g_port.redraw) {
        return;
    }
    SDL_RenderClear(g_port.renderer);
    if (g_port.round) {
        if (port_present_round() != 0) {
            /* Geometry is a presentation detail: a backend without it still has
             * to show the page, just square.  Say so, so a square window is never
             * blamed on the page, then clear the error so the next call does not
             * inherit it. */
            fprintf(stderr, "[sim] round glass unsupported by this renderer (%s); "
                            "drawing the square frame\n", SDL_GetError());
            SDL_ClearError();
            SDL_RenderCopy(g_port.renderer, g_port.texture, NULL, NULL);
        }
    } else {
        SDL_RenderCopy(g_port.renderer, g_port.texture, NULL, NULL);
    }
    SDL_RenderPresent(g_port.renderer);
    g_port.redraw = 0;
}

/* Window pixels -> panel pixels.  The window is the logical size multiplied by
 * --scale, so the divisions stay exact; clamping keeps a drag that leaves the
 * window from producing coordinates outside the panel. */
static void port_track_mouse(int window_x, int window_y)
{
    float logical_x;
    float logical_y;

    if (g_port.renderer == NULL) {
        return;
    }
    SDL_RenderWindowToLogical(g_port.renderer, window_x, window_y, &logical_x, &logical_y);
    if (logical_x < 0.0f) {
        logical_x = 0.0f;
    }
    if (logical_y < 0.0f) {
        logical_y = 0.0f;
    }
    if (logical_x > (float)(g_port.width - 1)) {
        logical_x = (float)(g_port.width - 1);
    }
    if (logical_y > (float)(g_port.height - 1)) {
        logical_y = (float)(g_port.height - 1);
    }
    g_port.mouse_x = (int)logical_x;
    g_port.mouse_y = (int)logical_y;
}

int sim_port_pump(void)
{
    SDL_Event event;

    while (SDL_PollEvent(&event)) {
        switch (event.type) {
        case SDL_QUIT:
            g_port.quit = 1;
            break;
        case SDL_KEYDOWN:
            if (event.key.keysym.sym == SDLK_ESCAPE || event.key.keysym.sym == SDLK_q) {
                g_port.quit = 1;
            } else if (event.key.keysym.sym == SDLK_LEFT) {
                g_port.key = SIM_KEY_PREV;
            } else if (event.key.keysym.sym == SDLK_RIGHT) {
                g_port.key = SIM_KEY_NEXT;
            }
            break;
        case SDL_MOUSEMOTION:
            port_track_mouse(event.motion.x, event.motion.y);
            g_port.mouse_down = (event.motion.state & SDL_BUTTON_LMASK) ? 1 : 0;
            if (g_port.mouse_down) {
                port_push_mouse(g_port.mouse_x, g_port.mouse_y, 2);
            }
            break;
        case SDL_MOUSEBUTTONDOWN:
        case SDL_MOUSEBUTTONUP:
            if (event.button.button == SDL_BUTTON_LEFT) {
                int pressed = (event.type == SDL_MOUSEBUTTONDOWN) ? 1 : 0;

                port_track_mouse(event.button.x, event.button.y);
                g_port.mouse_down = pressed;
                port_push_mouse(g_port.mouse_x, g_port.mouse_y, pressed ? 0 : 1);
            }
            break;
        case SDL_WINDOWEVENT:
            if (event.window.event == SDL_WINDOWEVENT_EXPOSED ||
                event.window.event == SDL_WINDOWEVENT_SIZE_CHANGED ||
                event.window.event == SDL_WINDOWEVENT_RESTORED) {
                g_port.redraw = 1;
            }
            break;
        default:
            break;
        }
    }
    return g_port.quit;
}

int sim_port_mouse(int *x, int *y, int *down)
{
    if (g_port.window == NULL) {
        return 0;
    }
    if (x != NULL) {
        *x = g_port.mouse_x;
    }
    if (y != NULL) {
        *y = g_port.mouse_y;
    }
    if (down != NULL) {
        *down = g_port.mouse_down;
    }
    return 1;
}

int sim_port_take_key(void)
{
    int key = g_port.key;

    g_port.key = SIM_KEY_NONE;
    return key;
}

void sim_port_delay(int ms)
{
    if (ms > 0) {
        SDL_Delay((Uint32)ms);
    }
}

unsigned long long sim_port_ticks_us(void)
{
    unsigned long long frequency = (unsigned long long)SDL_GetPerformanceFrequency();

    if (frequency == 0ull) {
        return 0ull;
    }
    return (unsigned long long)SDL_GetPerformanceCounter() * 1000000ull / frequency;
}

const char *sim_port_backend(void)
{
    return "sdl";
}

#else  /* !SIM_HAVE_SDL */

int sim_port_open(const char *title, int width, int height, int scale, int round)
{
    (void)title;
    (void)width;
    (void)height;
    (void)scale;
    (void)round;
    return -1;
}

void sim_port_close(void)
{
}

void sim_port_present(sim_fb_t *fb)
{
    (void)fb;
}

int sim_port_pump(void)
{
    return 0;
}

void sim_port_delay(int ms)
{
    (void)ms;
}

unsigned long long sim_port_ticks_us(void)
{
    return (unsigned long long)clock() * 1000000ull / (unsigned long long)CLOCKS_PER_SEC;
}

const char *sim_port_backend(void)
{
    return "none";
}

int sim_port_mouse(int *x, int *y, int *down)
{
    (void)x;
    (void)y;
    (void)down;
    return 0;
}

int sim_port_take_key(void)
{
    return SIM_KEY_NONE;
}

#endif /* SIM_HAVE_SDL */

/* ------------------------------------------------------------- pointer queue */

/* Depth 64 is the same order as the touch shim's input ring: a frame of motion at
 * 60 Hz is a handful of events, and the queue exists so that a press and a release
 * cannot cancel each other out inside one frame's state snapshot. */
#define PORT_MOUSE_EVENTS 64

static struct {
    int x;
    int y;
    int event;
} g_mouse_events[PORT_MOUSE_EVENTS];
static int g_mouse_head;
static int g_mouse_tail;

/* A drag is mostly motion: keep the newest position of a run instead of filling
 * the queue with samples the product would coalesce anyway. */
static void port_push_mouse(int x, int y, int event)
{
    int next = (g_mouse_tail + 1) % PORT_MOUSE_EVENTS;

    if ((event == 2) && (g_mouse_tail != g_mouse_head)) {
        int last = (g_mouse_tail + PORT_MOUSE_EVENTS - 1) % PORT_MOUSE_EVENTS;

        if (g_mouse_events[last].event == 2) {
            g_mouse_events[last].x = x;
            g_mouse_events[last].y = y;
            return;
        }
    }
    if (next == g_mouse_head) {
        return;   /* full: drop the newest, the next frame catches up */
    }
    g_mouse_events[g_mouse_tail].x = x;
    g_mouse_events[g_mouse_tail].y = y;
    g_mouse_events[g_mouse_tail].event = event;
    g_mouse_tail = next;
}

int sim_port_mouse_event(int *x, int *y, int *event)
{
    if (g_mouse_head == g_mouse_tail) {
        return 0;
    }
    if (x != NULL) {
        *x = g_mouse_events[g_mouse_head].x;
    }
    if (y != NULL) {
        *y = g_mouse_events[g_mouse_head].y;
    }
    if (event != NULL) {
        *event = g_mouse_events[g_mouse_head].event;
    }
    g_mouse_head = (g_mouse_head + 1) % PORT_MOUSE_EVENTS;
    return 1;
}

void sim_port_mouse_inject(int x, int y, int event)
{
    port_push_mouse(x, y, event);
}

/* The three properties the frame loop relies on: edges in order, one MOVE per run,
 * and a drained queue that keeps saying "empty" rather than wrapping into junk. */
int sim_port_mouse_selftest(void)
{
    int failures = 0;
    int x = 0;
    int y = 0;
    int event = -1;

    /* Drain whatever a previous case left behind. */
    while (sim_port_mouse_event(NULL, NULL, NULL)) {
    }

    port_push_mouse(10, 20, 0);    /* press */
    port_push_mouse(30, 40, 2);    /* move */
    port_push_mouse(50, 60, 2);    /* move: coalesces with the one above */
    port_push_mouse(50, 60, 1);    /* release */

    if (!sim_port_mouse_event(&x, &y, &event) || (x != 10) || (y != 20) || (event != 0)) {
        fprintf(stderr, "[mouse] first event was (%d,%d,%d), expected (10,20,0)\n",
                x, y, event);
        failures++;
    }
    if (!sim_port_mouse_event(&x, &y, &event) || (x != 50) || (y != 60) || (event != 2)) {
        fprintf(stderr, "[mouse] second event was (%d,%d,%d), expected (50,60,2)\n",
                x, y, event);
        failures++;
    }
    if (!sim_port_mouse_event(&x, &y, &event) || (event != 1)) {
        fprintf(stderr, "[mouse] third event was (%d,%d,%d), expected a release\n",
                x, y, event);
        failures++;
    }
    if (sim_port_mouse_event(&x, &y, &event)) {
        fprintf(stderr, "[mouse] queue was not empty after three events\n");
        failures++;
    }
    return (failures == 0) ? 0 : 1;
}
