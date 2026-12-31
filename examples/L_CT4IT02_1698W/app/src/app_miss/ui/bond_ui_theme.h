#pragma once

/* Midnight Bloom design tokens for the Miss page (EC718, 360x360 RGB565).
 *
 * Single source of truth for colors / fonts / spacing / motion. The page must
 * never call lv_color_hex() directly; use BOND_COLOR_* only.
 */

#include "liot_sms_mqtt_bond_ui_port.h"

/* Optional photo background. Off by default: the bitmap costs 253 KiB of
 * .rodata and flips the whole palette from "Midnight Bloom" to a light
 * pink-cream set, because cream-on-pastel drops to ~1.1:1 contrast.
 *
 * The asset is generated, not hand-written:
 *   python3 app/test/bond/gen_bond_background.py --source <photo.jpg>
 * The importer normalises the photo into a luminance band (mean ~0.74, p99
 * ~0.90) so every light-mode token keeps its contrast budget regardless of the
 * source picture. Verify the image licence before enabling this in a release.
 */
#ifndef LIOT_BOND_BG_PHOTO
#define LIOT_BOND_BG_PHOTO 0
#endif

/* Keep the dark palette over a dark photo instead of flipping to the light one.
 * The photo is then drawn at LV_OPA_70 over BG_BASE as a scrim, so a dark
 * red/bokeh picture keeps its mood while cream text still clears 4.5:1. */
#ifndef LIOT_BOND_BG_PHOTO_DARK
#define LIOT_BOND_BG_PHOTO_DARK 0
#endif

#if LIOT_BOND_BG_PHOTO && !LIOT_BOND_BG_PHOTO_DARK
/* Light "pink cream" palette. Foregrounds are deep plum/rose so they stay
 * readable over a pastel photo; halo tones are pre-blended over the light
 * background instead of over BG_DEEP. */
#define BOND_COLOR_BG_BASE   (lv_color_hex(0xF7E9EC))
#define BOND_COLOR_BG_DEEP   (lv_color_hex(0xF2DCE3))
#define BOND_COLOR_SURFACE   (lv_color_hex(0xFFFFFF))
#define BOND_COLOR_ROSE      (lv_color_hex(0xB21454))
#define BOND_COLOR_ROSE_SOFT (lv_color_hex(0xAE225A))
#define BOND_COLOR_LILAC     (lv_color_hex(0x5B3FBF))
#define BOND_COLOR_CREAM     (lv_color_hex(0x2A1020))
#define BOND_COLOR_MUTED     (lv_color_hex(0x6B4A5C))
#define BOND_COLOR_ONLINE    (lv_color_hex(0x0B6A4A))

#define BOND_COLOR_GLOW_OUTER (lv_color_hex(0xFBE3EC))
#define BOND_COLOR_GLOW_INNER (lv_color_hex(0xF7CFE0))
#define BOND_COLOR_ROSE_DIM   (lv_color_hex(0xE3A8C0))

#define BOND_COLOR_RECV_TINT  (lv_color_hex(0xF6D9E4))
#else
/* Palette (design truth in the visual-system doc). */
#define BOND_COLOR_BG_BASE   (lv_color_hex(0x0B0714))
#define BOND_COLOR_BG_DEEP   (lv_color_hex(0x1A1030))
#define BOND_COLOR_SURFACE   (lv_color_hex(0x241640))
#define BOND_COLOR_ROSE      (lv_color_hex(0xFF4D9D))
#define BOND_COLOR_ROSE_SOFT (lv_color_hex(0xFF8CC4))
#define BOND_COLOR_LILAC     (lv_color_hex(0xB497FF))
#define BOND_COLOR_CREAM     (lv_color_hex(0xFFF4F8))
#define BOND_COLOR_MUTED     (lv_color_hex(0xB9AECB))
#define BOND_COLOR_ONLINE    (lv_color_hex(0x36D6A3))

/* Opaque halo tones, pre-blended from ROSE_SOFT over BG_DEEP. This EC718 build
 * has LV_COLOR_SCREEN_TRANSP=0, so LVGL refuses to create alpha layers for
 * translucent objects. Concentric opaque silhouettes give a soft bloom without
 * double-blended seams and without any layer allocation. */
#define BOND_COLOR_GLOW_OUTER (lv_color_hex(0x311C3F))
#define BOND_COLOR_GLOW_INNER (lv_color_hex(0x46284C))
#define BOND_COLOR_ROSE_DIM   (lv_color_hex(0x76426B))

/* Restrained rose tint for the receive-view gradient end. A full-strength ROSE
 * would wash out the CREAM caption on the lower half of the round screen. */
#define BOND_COLOR_RECV_TINT  (lv_color_hex(0x5A1E52))
#endif /* LIOT_BOND_BG_PHOTO */

/* Gen Z Refresh color additions (2026-12-12): cyberpunk accents, holographic
 * tones, and aurora highlights. Enabled by LIOT_BOND_VISUAL_GENZ=1 (default).
 * When disabled, these macros alias back to the Midnight Bloom base palette. */
#ifndef LIOT_BOND_VISUAL_GENZ
#define LIOT_BOND_VISUAL_GENZ 1
#endif

#if LIOT_BOND_VISUAL_GENZ
#if LIOT_BOND_BG_PHOTO && !LIOT_BOND_BG_PHOTO_DARK
/* Neon accents re-toned for a light background: the dark-mode values are
 * near-white and would disappear over the photo. */
#define BOND_COLOR_CYBER_PINK    (lv_color_hex(0xD6006B))  /* Neon highlights / particles */
#define BOND_COLOR_HOLO_START    (lv_color_hex(0xE7C9D8))  /* Glassmorphic edge gradient start */
#define BOND_COLOR_HOLO_END      (lv_color_hex(0xF6DCE8))  /* Glassmorphic edge gradient end */
#define BOND_COLOR_HOLO_MID      (lv_color_hex(0xEFD3E1))  /* Glassmorphic border (single color fallback) */
#define BOND_COLOR_NEON_CYAN     (lv_color_hex(0x0B6E7A))  /* Online pulse / special signals */
#define BOND_COLOR_AURORA_GREEN  (lv_color_hex(0x0B7D5A))  /* Delivery confirmation / holiday */
#define BOND_COLOR_SUNSET_ORANGE (lv_color_hex(0xB04A12))  /* Morning/night signals */
#define BOND_COLOR_BG_DEEP_STAR  (lv_color_hex(0xEFD2DC))  /* BG_DEEP + 20% LILAC for deep-space gradient */
#else
#define BOND_COLOR_CYBER_PINK    (lv_color_hex(0xFF007F))  /* Neon highlights / particles */
#define BOND_COLOR_HOLO_START    (lv_color_hex(0xC4B5FD))  /* Glassmorphic edge gradient start */
#define BOND_COLOR_HOLO_END      (lv_color_hex(0xFBCAF9))  /* Glassmorphic edge gradient end */
#define BOND_COLOR_HOLO_MID      (lv_color_hex(0xD9CAF9))  /* Glassmorphic border (single color fallback) */
#define BOND_COLOR_NEON_CYAN     (lv_color_hex(0x00FFFF))  /* Online pulse / special signals */
#define BOND_COLOR_AURORA_GREEN  (lv_color_hex(0x6EE7B7))  /* Delivery confirmation / holiday */
#define BOND_COLOR_SUNSET_ORANGE (lv_color_hex(0xFB923C))  /* Morning/night signals */
#define BOND_COLOR_BG_DEEP_STAR  (lv_color_hex(0x1E1540))  /* BG_DEEP + 20% LILAC for deep-space gradient */
#endif /* LIOT_BOND_BG_PHOTO */
#else
/* Fallback to Midnight Bloom base when Gen Z mode is disabled */
#define BOND_COLOR_CYBER_PINK    BOND_COLOR_ROSE
#define BOND_COLOR_HOLO_START    BOND_COLOR_SURFACE
#define BOND_COLOR_HOLO_END      BOND_COLOR_SURFACE
#define BOND_COLOR_HOLO_MID      BOND_COLOR_SURFACE
#define BOND_COLOR_NEON_CYAN     BOND_COLOR_ONLINE
#define BOND_COLOR_AURORA_GREEN  BOND_COLOR_ONLINE
#define BOND_COLOR_SUNSET_ORANGE BOND_COLOR_ROSE
#define BOND_COLOR_BG_DEEP_STAR  BOND_COLOR_BG_DEEP
#endif

/* Type scale — only fonts actually enabled in this EC718 build. */
#define BOND_FONT_TIME  (LIOT_SMS_MQTT_BOND_UI_FONT_DIGITS_48)
#define BOND_FONT_TITLE (LIOT_SMS_MQTT_BOND_UI_FONT_16)
#define BOND_FONT_HEAD  (LIOT_SMS_MQTT_BOND_UI_FONT_16)
#define BOND_FONT_BODY  (LIOT_SMS_MQTT_BOND_UI_FONT_14)
#define BOND_FONT_CAP   (LIOT_SMS_MQTT_BOND_UI_FONT_12)

/* Round-screen geometry: keep critical content inside the 268 px band.
 * bond_center()/bond_bloom() take a CENTER-relative offset, so an absolute
 * centre Y maps to (Y - BOND_SCREEN_CENTER). bond_top() and
 * lv_obj_set_pos() use absolute top-left coordinates — never mix the two. */
#define BOND_SCREEN_SIZE      360
#define BOND_SCREEN_CENTER    180
#define BOND_SAFE_BAND        268
#define BOND_TITLE_Y          24
#define BOND_BOTTOM_HINT_Y    (-46)
#define BOND_FACE_HEART_CY    140
#define BOND_FACE_MINI_CY     236
#define BOND_PILL_W           232
#define BOND_PILL_H           72

#define BOND_SEND_ACTION_W    160
#define BOND_SEND_ACTION_H    112
#define BOND_SEND_ACTION_CY   24
#define BOND_SEND_ACTION_LABEL_CY 62
#define BOND_SEND_ARROW_CY    24
#define BOND_SEND_CHOICE_VISUAL_W 120
#define BOND_SEND_CHOICE_VISUAL_H 120
#define BOND_SEND_ICON_ZOOM   256
#define BOND_SEND_RING_OPA    LV_OPA_10
#define BOND_RECEIVE_ICON_ZOOM 256
/* Relative to screen center (180): icon+title+meta form one optically
 * centered group; Tap to Close is a bottom footer. */
#define BOND_RECEIVE_ICON_CY   (-26)
#define BOND_RECEIVE_TITLE_CY  50
#define BOND_RECEIVE_META_CY   76
#define BOND_RECEIVE_HINT_CY   130
#define BOND_RECEIVE_BACK_CY   (-142)
/* One fixed single-line text box width for title, meta and footer so a long
 * summary or fresh count can never wrap into the next row. */
#define BOND_RECEIVE_TEXT_W    280
/* Send page: 56 px avatar, one peer-name line, one peer-state line; lower
 * pagination dots are separate from the fixed 48 px result row. */
#define BOND_SEND_PEER_AVATAR_CY (-110)
#define BOND_SEND_PEER_DOT_DX  28
#define BOND_SEND_PEER_DOT_CY  (-90)
#define BOND_SEND_PEER_NAME_W 208
#define BOND_SEND_PEER_NAME_CY (-66)
#define BOND_SEND_PEER_STATE_W 220
#define BOND_SEND_PEER_STATE_CY (-44)
#define BOND_SEND_INDICATOR_CY 84
#define BOND_SEND_STATUS_ROW_W 220
#if defined(LIOT_BOND_VOICE_ENABLE) && LIOT_BOND_VOICE_ENABLE
#define BOND_SEND_STATUS_ROW_H 28
#define BOND_SEND_STATUS_ROW_CY 101
#else
#define BOND_SEND_STATUS_ROW_H 48
#define BOND_SEND_STATUS_ROW_CY 118
#endif
#define BOND_SEND_STATUS_ICON_DX 97
#define BOND_PEER_AVATAR_SIZE  56
#define BOND_PROFILE_AVATAR_SIZE 64
#define BOND_SEND_MODE_BUTTON_W 76
#define BOND_SEND_MODE_BUTTON_H 40
#define BOND_SEND_MODE_BUTTON_OVERHANG 8
#define BOND_SEND_MODE_BUTTON_CY 76
#define BOND_SEND_MODE_BUTTON_DX 150
#define BOND_SEND_MODE_ICON_INSET 8
#define BOND_SEND_MODE_CLEARANCE_PX 4
#define BOND_VOICE_TOUCH_SIZE 96
#define BOND_VOICE_VISUAL_SIZE 60
#define BOND_VOICE_MIC_SIZE 64

/* Heart silhouette, in 1/1000 units of the object box. Geometric basis:
 * assets/icons/heart-phosphor-straight-fill.svg. Two overlapping lobes, one
 * straight-sided body triangle and a rounded tip; all primitives are convex
 * and painted opaque, so overlaps are seamless. */
#define BOND_HEART_GEOM_SCALE      1000
#define BOND_HEART_GEOM_MID         500
#define BOND_HEART_LOBES_CX_L      300
#define BOND_HEART_LOBES_CX_R      700
#define BOND_HEART_LOBES_CY        300
#define BOND_HEART_LOBES_R         240
#define BOND_HEART_BODY_TOP_Y      340
#define BOND_HEART_BODY_LEFT_X      60
#define BOND_HEART_BODY_RIGHT_X    940
#define BOND_HEART_TIP_Y           940
#define BOND_HEART_TIP_R            35

/* Two concentric opaque halos behind the main heart (percent of heart size). */
#define BOND_BLOOM_LAYERS        2
#define BOND_BLOOM_GROW_OUTER   142
#define BOND_BLOOM_GROW_INNER   120

/* Pointer cancellation. */
#define BOND_SIGNAL_MOVE_LIMIT_PX  16

/* Settings drawer and DND duration picker share one centered 252 px card
 * inside the 360 px round screen. Three 48 px action rows are grouped by
 * thin dividers; an optional 28 px status inset sits in the reserved bottom
 * margin without moving the rows. */
#define BOND_MORE_CARD_W          252
#define BOND_MORE_CARD_H          252
#define BOND_MORE_ROW_W           220
#define BOND_MORE_ROW_H           48
#define BOND_MORE_ROW1_CY         (-62)
#define BOND_MORE_ROW2_CY         0
#define BOND_MORE_ROW3_CY         62
#define BOND_MORE_DIVIDER_W       188
#define BOND_MORE_DIVIDER1_CY     (-31)
#define BOND_MORE_DIVIDER2_CY     31
#define BOND_MORE_STATUS_W        220
#define BOND_MORE_STATUS_H        28
#define BOND_MORE_STATUS_CY       106

/* Glassmorphism constants (Gen Z Refresh): translucent surfaces with edge
 * highlights, no real blur (LV_COLOR_SCREEN_TRANSP=0 constraint). */
#if LIOT_BOND_BG_PHOTO && !LIOT_BOND_BG_PHOTO_DARK
/* Over a pastel photo a 60% white glass barely separates from the backdrop, so
 * the floating controls go slightly denser. */
#define BOND_GLASS_OPA            LV_OPA_70       /* 70% opacity for glass surfaces */
#else
#define BOND_GLASS_OPA            LV_OPA_60       /* 60% opacity for glass surfaces */
#endif
#define BOND_GLASS_BORDER_WIDTH   1               /* 1 px holographic edge */
#define BOND_GLASS_RADIUS         24              /* Round corners for pills/cards */

/* Particle system: burst on send success, sparkle on receive */
#define BOND_PARTICLE_COUNT_MIN   5
#define BOND_PARTICLE_COUNT_MAX   8
#define BOND_PARTICLE_SIZE_PX     4
#define BOND_PARTICLE_SPREAD_PX   80
#define BOND_PARTICLE_BURST_MS    800
#define BOND_SPARKLE_SIZE_PX      4
#define BOND_SPARKLE_BLINK_MS     500
#define BOND_SPARKLE_PHASE_MS     100

/* Button press feedback (micro-interactions) */
#define BOND_BTN_PRESS_SCALE      950   /* 95% when pressed */
#define BOND_BTN_PRESS_MS         20    /* Fast press */
#define BOND_BTN_RELEASE_MS       150   /* Ease-out bounce back */

/* Unified page skeleton: status pill always at top-right, hint at bottom.
 * Competitive optimization: Bond Touch / Apple Watch unified skeleton. */
#define BOND_STATUS_PILL_X        260   /* Right side, 100 px from edge */
#define BOND_STATUS_PILL_Y        24    /* Top, aligned with title */
#define BOND_STATUS_PILL_W        80    /* Min width for "DND · 2H" */
#define BOND_STATUS_PILL_H        32    /* Compact height */

/* Interaction: send cancel window (miss-touch protection).
 * Competitive optimization: Apple Walkie-Talkie long-press confirmation. */
#define BOND_CANCEL_WINDOW_MS     300   /* 300 ms to swipe-cancel after tap */
#define BOND_CANCEL_SWIPE_MIN_PX  30    /* Min right-swipe distance to cancel */

/* Error & warning colors (competitive: Locket RETRY, Apple HIG). */
#if LIOT_BOND_BG_PHOTO && !LIOT_BOND_BG_PHOTO_DARK
/* Darkened so the confirm/expired text keeps 4.5:1 over the light photo. */
#define BOND_COLOR_DANGER         (lv_color_hex(0xB3261E))  /* Unpair confirm */
#define BOND_COLOR_WARNING        (lv_color_hex(0x7A4F00))  /* Code expired */
#else
#define BOND_COLOR_DANGER         (lv_color_hex(0xEF4444))  /* Unpair confirm */
#define BOND_COLOR_WARNING        (lv_color_hex(0xFBBF24))  /* Code expired */
#endif
