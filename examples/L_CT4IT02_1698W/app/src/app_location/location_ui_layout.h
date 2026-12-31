/*
 * location_ui_layout.h - panel-space geometry for the Location page.
 *
 * These values are the contract shared by the page and its host test. Keeping
 * them free of LVGL types lets the test prove the round-screen bounds without
 * starting a display. All coordinates are for the 360x360 panel, origin at the
 * top-left corner.
 */
#ifndef LOCATION_UI_LAYOUT_H
#define LOCATION_UI_LAYOUT_H

#include "ui_tokens.h"

/* Title: fixed box so the centered text cannot drift with the word width. */
#define LOCATION_UI_TITLE_X          ((UI_SCREEN_W - LOCATION_UI_TITLE_W) / 2)
#define LOCATION_UI_TITLE_Y          UI_LAYOUT_TITLE_Y
#define LOCATION_UI_TITLE_W          80
#define LOCATION_UI_TITLE_H          18

/* Card: the single surface that groups state, place name and coordinates. */
#define LOCATION_UI_CARD_X           62
#define LOCATION_UI_CARD_Y           64
#define LOCATION_UI_CARD_W           236
#define LOCATION_UI_CARD_H           164
#define LOCATION_UI_CARD_BORDER_W    1

/* Status row. The dot is centered on the 16 px status text line. */
#define LOCATION_UI_DOT_X            78
#define LOCATION_UI_DOT_Y            82
#define LOCATION_UI_DOT_W            6
#define LOCATION_UI_DOT_H            6
#define LOCATION_UI_STATUS_X         90
#define LOCATION_UI_STATUS_Y         77
#define LOCATION_UI_STATUS_W         192
#define LOCATION_UI_STATUS_H         18

/* Hairlines that separate status, place result and coordinates. */
#define LOCATION_UI_RULE_X           78
#define LOCATION_UI_RULE_W           204
#define LOCATION_UI_RULE_TOP_Y       100
#define LOCATION_UI_RULE_BOTTOM_Y    180
#define LOCATION_UI_RULE_H           1

/* Place result: four CJK16 lines (font line_height = 17) with ellipsis. */
#define LOCATION_UI_DESC_X           78
#define LOCATION_UI_DESC_Y           107
#define LOCATION_UI_DESC_W           204
#define LOCATION_UI_DESC_H           68

/* Coordinate rows, kept in the original seven-decimal format. */
#define LOCATION_UI_LAT_X            78
#define LOCATION_UI_LAT_Y            186
#define LOCATION_UI_LON_X            78
#define LOCATION_UI_LON_Y            203
#define LOCATION_UI_COORD_W          204
#define LOCATION_UI_COORD_H          16

/* The only touch target on the page. */
#define LOCATION_UI_BUTTON_X         92
#define LOCATION_UI_BUTTON_Y         242
#define LOCATION_UI_BUTTON_W         176
#define LOCATION_UI_BUTTON_H         52
#define LOCATION_UI_BUTTON_RADIUS    (LOCATION_UI_BUTTON_H / 2)

#endif /* LOCATION_UI_LAYOUT_H */
