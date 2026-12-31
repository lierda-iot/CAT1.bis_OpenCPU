#include <stddef.h>

#include "board_map_core.h"

/* Every coordinate below is 360x360 screen space. The original table came from
   docs/board-map-menu-plan-2026-12-11.md (section 4); lcd/gnss/ant were then
   re-measured against assets/board_map_360.rgb565 and re-cut per
   docs/board-map-hotspot-optimization-plan-2026-12-18.md (lcd bottom aligns to
   the orange block, gnss covers the whole green CC1161W block, the two ANT
   members sit on the real antenna glyphs). The hit boxes are deliberately
   more forgiving than the outlines: the outline is what the eye checks, the box
   is what the finger has to hit. */

#if defined(APP_BAJI_EN) && APP_BAJI_EN
#define BM_LCD_ID "baji"
#define BM_LCD_SUB "Tap to open Photos"
#else
#define BM_LCD_ID NULL
#define BM_LCD_SUB "Not in this build"
#endif

#if defined(APP_LOCATION_EN) && APP_LOCATION_EN
#define BM_GNSS_ID "location"
#define BM_GNSS_SUB "Tap to open Location"
#else
#define BM_GNSS_ID NULL
#define BM_GNSS_SUB "Not in this build"
#endif

#if defined(APP_ATTITUDE_EN) && APP_ATTITUDE_EN
#define BM_GSENSOR_ID "attitude"
#define BM_GSENSOR_SUB "Tap to open Attitude"
#else
#define BM_GSENSOR_ID NULL
#define BM_GSENSOR_SUB "Not in this build"
#endif

#if defined(APP_XIAOZHI_EN) && APP_XIAOZHI_EN
#define BM_SIM_ID "xiaozhi"
#define BM_SIM_SUB "Tap to open Xiaozhi"
#else
#define BM_SIM_ID NULL
#define BM_SIM_SUB "Not in this build"
#endif

#if defined(APP_RECORD_CARD_EN) && APP_RECORD_CARD_EN
#define BM_RECORD_ID "record_card"
#define BM_RECORD_SUB "Tap to open Recorder"
#else
#define BM_RECORD_ID NULL
#define BM_RECORD_SUB "Not in this build"
#endif

#if defined(APP_SETTINGS_EN) && APP_SETTINGS_EN
#define BM_SETTINGS_ID "settings"
#define BM_SETTINGS_SUB "Tap to open Settings"
#else
#define BM_SETTINGS_ID NULL
#define BM_SETTINGS_SUB "Not in this build"
#endif

const board_map_hotspot_t g_board_map_hotspots[] = {
    {
        .id = "lcd",
        .title = "2.1 Inch LCD with TP",
        .subtitle = BM_LCD_SUB,
        .launch_id = BM_LCD_ID,
        .member_count = 1u,
        .hit = {{131, 10, 229, 71}},
        .poly = {{
            8u,
            {{131, 18}, {150, 13}, {171, 10}, {188, 10}, {210, 13},
             {228, 18}, {228, 70}, {131, 70}},
        }},
    },
    {
        .id = "pwrkey",
        .title = "PWR KEY",
        .subtitle = BM_SETTINGS_SUB,
        .launch_id = BM_SETTINGS_ID,
        .member_count = 1u,
        .hit = {{232, 26, 320, 76}},
        .poly = {{
            10u,
            {{242, 26}, {261, 26}, {267, 29}, {282, 39}, {296, 51},
             {315, 71}, {310, 76}, {242, 76}, {232, 66}, {232, 36}},
        }},
    },
    {
        .id = "es8375",
        .title = "ES8375+Speaker",
        .subtitle = BM_RECORD_SUB,
        .launch_id = BM_RECORD_ID,
        .member_count = 3u,
        .hit = {{42, 28, 128, 72}, {50, 73, 118, 120}, {280, 298, 305, 319}},
        .poly = {
            {
                9u,
                {{95, 28}, {116, 28}, {128, 40}, {128, 68}, {116, 80},
                 {54, 80}, {45, 71}, {57, 57}, {71, 45}},
            },
            {
                8u,
                {{56, 73}, {112, 73}, {118, 79}, {118, 114}, {112, 120},
                 {56, 120}, {50, 114}, {50, 79}},
            },
            {
                8u,
                {{283, 298}, {302, 298}, {305, 301}, {290, 315}, {285, 319},
                 {283, 319}, {280, 316}, {280, 301}},
            },
        },
    },
    {
        .id = "flash",
        .title = "Flash",
        .subtitle = "P25Q64SH 8 MiB",
        .launch_id = NULL,
        .member_count = 1u,
        .hit = {{22, 157, 90, 182}},
        .poly = {{
            8u,
            {{27, 157}, {85, 157}, {90, 162}, {90, 177}, {85, 182},
             {27, 182}, {22, 177}, {22, 162}},
        }},
    },
    {
        .id = "modem",
        .title = "NT26F+NANO SIM",
        .subtitle = BM_SIM_SUB,
        .launch_id = BM_SIM_ID,
        .member_count = 2u,
        .hit = {{126, 120, 234, 225}, {282, 80, 338, 114}},
        .poly = {
            {
                8u,
                {{132, 120}, {228, 120}, {234, 126}, {234, 219}, {228, 225},
                 {132, 225}, {126, 219}, {126, 126}},
            },
            {
                9u,
                {{286, 80}, {322, 80}, {335, 101}, {338, 107}, {338, 110},
                 {334, 114}, {286, 114}, {282, 110}, {282, 84}},
            },
        },
    },
    {
        .id = "gnss",
        .title = "GNSS",
        .subtitle = BM_GNSS_SUB,
        .launch_id = BM_GNSS_ID,
        .member_count = 1u,
        .hit = {{266, 121, 327, 163}},
        .poly = {{
            7u,
            {{266, 121}, {342, 121}, {345, 131}, {348, 142}, {350, 153},
             {351, 163}, {266, 163}},
        }},
    },
    {
        .id = "gsensor",
        .title = "3-Axis Gsensor",
        .subtitle = BM_GSENSOR_SUB,
        .launch_id = BM_GSENSOR_ID,
        .member_count = 1u,
        .hit = {{263, 186, 350, 216}},
        .poly = {{
            8u,
            {{268, 186}, {345, 186}, {350, 191}, {350, 211}, {345, 216},
             {268, 216}, {263, 211}, {263, 191}},
        }},
    },
    {
        .id = "power",
        .title = "Power",
        .subtitle = "PPM / charger / Type-C",
        .launch_id = NULL,
        .member_count = 6u,
        .hit = {
            {57, 190, 95, 207}, {40, 239, 108, 268}, {131, 256, 178, 273},
            {131, 280, 178, 297}, {131, 302, 179, 320}, {193, 297, 270, 331},
        },
        .poly = {
            {
                8u,
                {{60, 190}, {92, 190}, {95, 193}, {95, 204}, {92, 207},
                 {60, 207}, {57, 204}, {57, 193}},
            },
            {
                8u,
                {{46, 239}, {102, 239}, {108, 245}, {108, 262}, {102, 268},
                 {46, 268}, {40, 262}, {40, 245}},
            },
            {
                8u,
                {{134, 256}, {175, 256}, {178, 259}, {178, 270}, {175, 273},
                 {134, 273}, {131, 270}, {131, 259}},
            },
            {
                8u,
                {{134, 280}, {175, 280}, {178, 283}, {178, 294}, {175, 297},
                 {134, 297}, {131, 294}, {131, 283}},
            },
            {
                8u,
                {{134, 302}, {176, 302}, {179, 305}, {179, 317}, {176, 320},
                 {134, 320}, {131, 317}, {131, 305}},
            },
            {
                8u,
                {{199, 297}, {264, 297}, {270, 303}, {270, 325}, {264, 331},
                 {199, 331}, {193, 325}, {193, 303}},
            },
        },
    },
    {
        .id = "ant",
        .title = "Antenna",
        .subtitle = "Cellular + GNSS",
        .launch_id = NULL,
        .member_count = 2u,
        .hit = {{17, 72, 50, 119}, {327, 121, 351, 163}},
        .poly = {
            {4u, {{19, 118}, {45, 72}, {48, 76}, {48, 118}}},
            {8u,
             {{330, 125}, {339, 125}, {342, 128}, {342, 146}, {339, 149},
              {330, 149}, {327, 146}, {327, 128}}},
        },
    },
};

const uint8_t g_board_map_hotspot_count =
    (uint8_t)(sizeof(g_board_map_hotspots) / sizeof(g_board_map_hotspots[0]));
