/*
 * fake_widgets.c - recording implementations of the shared widget layer.
 *
 * Small on purpose: an arena of objects plus the last few value pushes. If a
 * test needs more than this to say something about a page, the page is probably
 * doing work that belongs in a core seam.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */

#include "ui_widgets.h"

#include <string.h>

#define FAKE_CAP 64

struct fake_obj {
    fake_kind_t kind;
    const char *text;
    int32_t max_value;
    int32_t value;
    int32_t thickness;
    int32_t percent;
    ui_box_t box;
    bool complete;
    bool selected;
    bool alive;
};

static struct fake_obj s_objs[FAKE_CAP];
static int s_count = 0;
static uint8_t s_backlight = 0u;
static int s_reset_count = 0;
static struct fake_obj s_screen;

static struct fake_obj *fake_new(fake_kind_t kind)
{
    struct fake_obj *obj;

    if (s_count >= FAKE_CAP)
    {
        return NULL;
    }
    obj = &s_objs[s_count++];
    memset(obj, 0, sizeof(*obj));
    obj->kind = kind;
    obj->alive = true;
    return obj;
}

void fake_reset(void)
{
    memset(s_objs, 0, sizeof(s_objs));
    s_count = 0;
    s_backlight = 0u;
    s_reset_count = 0;
    memset(&s_screen, 0, sizeof(s_screen));
    s_screen.kind = FAKE_SCREEN;
    s_screen.alive = true;
}

int fake_live_count(void)
{
    int live = 0;
    int i;

    for (i = 0; i < s_count; ++i)
    {
        if (s_objs[i].alive && (s_objs[i].kind != FAKE_SCREEN))
        {
            ++live;
        }
    }
    return live;
}

const fake_obj *fake_find(fake_kind_t kind)
{
    const struct fake_obj *found = NULL;
    int i;

    for (i = 0; i < s_count; ++i)
    {
        if (s_objs[i].alive && (s_objs[i].kind == kind))
        {
            found = &s_objs[i];
        }
    }
    return found;
}

ui_box_t fake_box(const fake_obj *obj)
{
    const ui_box_t empty = {0, 0, 0, 0};

    return (obj == NULL) ? empty : obj->box;
}

int32_t fake_ring_thickness(const fake_obj *obj)
{
    return (obj == NULL) ? -1 : obj->thickness;
}

int32_t fake_ring_percent(const fake_obj *obj)
{
    return (obj == NULL) ? -1 : obj->percent;
}

const char *fake_text(const fake_obj *obj)
{
    return (obj == NULL) ? NULL : obj->text;
}

int32_t fake_bar_max(const fake_obj *bar)
{
    return (bar == NULL) ? -1 : bar->max_value;
}

int32_t fake_bar_value(const fake_obj *bar)
{
    return (bar == NULL) ? -1 : bar->value;
}

bool fake_bar_complete(const fake_obj *bar)
{
    return (bar != NULL) && bar->complete;
}

uint8_t fake_backlight(void)
{
    return s_backlight;
}

int fake_reset_count(void)
{
    return s_reset_count;
}

/* --- the API a page sees -------------------------------------------------- */

int ui_panel_begin(const char *log_prefix)
{
    (void)log_prefix;
    return 0;
}

bool ui_scrshot_capture(void)
{
    return false;
}

lv_obj_t *ui_screen_begin(void)
{
    s_screen.alive = true;
    return (lv_obj_t *)&s_screen;
}

int ui_screen_reset(void)
{
    int i;

    for (i = 0; i < s_count; ++i)
    {
        s_objs[i].alive = false;
    }
    ++s_reset_count;
    return 0;
}

void ui_backlight_set(uint8_t percent)
{
    s_backlight = percent;
}

lv_obj_t *ui_title(lv_obj_t *parent, const char *text)
{
    struct fake_obj *obj = fake_new(FAKE_TITLE);

    (void)parent;
    if (obj != NULL)
    {
        obj->text = text;
    }
    return (lv_obj_t *)obj;
}

lv_obj_t *ui_metric(lv_obj_t *parent, const char *text)
{
    struct fake_obj *obj = fake_new(FAKE_METRIC);

    (void)parent;
    if (obj != NULL)
    {
        obj->text = text;
    }
    return (lv_obj_t *)obj;
}

lv_obj_t *ui_hint(lv_obj_t *parent, const char *text)
{
    struct fake_obj *obj = fake_new(FAKE_HINT);

    (void)parent;
    if (obj != NULL)
    {
        obj->text = text;
    }
    return (lv_obj_t *)obj;
}

lv_obj_t *ui_page_index(lv_obj_t *parent, const char *text)
{
    struct fake_obj *obj = fake_new(FAKE_INDEX);

    (void)parent;
    if (obj != NULL)
    {
        obj->text = text;
    }
    return (lv_obj_t *)obj;
}

lv_obj_t *ui_bar(lv_obj_t *parent, int32_t max_value)
{
    struct fake_obj *obj = fake_new(FAKE_BAR);

    (void)parent;
    if (obj != NULL)
    {
        obj->max_value = max_value;
    }
    return (lv_obj_t *)obj;
}

void ui_bar_set(lv_obj_t *bar, int32_t value, bool accent_alt)
{
    struct fake_obj *obj = (struct fake_obj *)bar;

    if (obj == NULL)
    {
        return;
    }
    obj->value = value;
    obj->complete = accent_alt;
}

lv_obj_t *ui_card(lv_obj_t *parent, ui_box_t box)
{
    struct fake_obj *obj = fake_new(FAKE_CARD);

    (void)parent;
    if (obj != NULL)
    {
        obj->box = box;
    }
    return (lv_obj_t *)obj;
}

lv_obj_t *ui_pill(lv_obj_t *parent, ui_box_t box)
{
    struct fake_obj *obj = fake_new(FAKE_PILL);

    (void)parent;
    if (obj != NULL)
    {
        obj->box = box;
    }
    return (lv_obj_t *)obj;
}

lv_obj_t *ui_ring(lv_obj_t *parent, ui_box_t box, int32_t thickness)
{
    struct fake_obj *obj = fake_new(FAKE_RING);

    (void)parent;
    if (obj != NULL)
    {
        obj->box = box;
        obj->thickness = thickness;
    }
    return (lv_obj_t *)obj;
}

void ui_ring_set(lv_obj_t *ring, int32_t percent)
{
    struct fake_obj *obj = (struct fake_obj *)ring;

    if (obj != NULL)
    {
        obj->percent = percent;
    }
}

lv_obj_t *ui_badge(lv_obj_t *parent, ui_box_t box, const char *text)
{
    struct fake_obj *obj = fake_new(FAKE_BADGE);

    (void)parent;
    if (obj != NULL)
    {
        obj->box = box;
        obj->text = text;
    }
    return (lv_obj_t *)obj;
}

lv_obj_t *ui_list_row(lv_obj_t *parent, const char *text, bool selected)
{
    struct fake_obj *obj = fake_new(FAKE_ROW);

    (void)parent;
    if (obj != NULL)
    {
        obj->text = text;
        obj->selected = selected;
    }
    return (lv_obj_t *)obj;
}
