/*
 * quiz_core.c - the question bank and the state machine behind the page.
 *
 * See quiz_core.h for the product decisions. This file is deliberately
 * free of SDK calls so the host test can walk every branch in milliseconds.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.0
 */
#include "quiz_core.h"

#include <stdio.h>
#include <string.h>

#define QUIZ_SERIAL_MAGIC0     (0x51u)   /* 'Q' */
#define QUIZ_SERIAL_MAGIC1     (0x5Au)   /* 'Z' */
#define QUIZ_SERIAL_VERSION    (1u)
#define QUIZ_CRC_BYTES         (2u)
#define QUIZ_BODY_BYTES        (QUIZ_SERIAL_BYTES - QUIZ_CRC_BYTES)

/* The bank. All strings are UTF-8 and live in flash. Punctuation is ASCII on
 * purpose: the page font's source covers U+3000-303F and U+4E00-9FFF, so a
 * full-width comma would be a blank box (see docs/product/capabilities/
 * chinese-font.md, "pitfalls"). Digits and Latin fall back to Montserrat. */
static const quiz_card_t g_quiz_cards[QUIZ_COUNT] = {
    {
        "天空为什么是蓝色的?",
        { "空气散射阳光", "海水映上了天", "云朵本来蓝色" },
        0u,
        "蓝光波长短 更容易被空气散射"
    },
    {
        "鲸鱼是鱼吗?",
        { "是鱼", "不是鱼", "看品种" },
        1u,
        "鲸鱼用肺呼吸 是哺乳动物"
    },
    {
        "彩虹通常有几种颜色?",
        { "三种", "五种", "七种" },
        2u,
        "红橙黄绿蓝靛紫 一共七种"
    },
    {
        "企鹅会飞吗?",
        { "会飞", "不会飞", "夜里会飞" },
        1u,
        "企鹅的翅膀适合游泳 不适合飞行"
    },
    {
        "月亮自己会发光吗?",
        { "会", "不会", "满月才会" },
        1u,
        "月光其实是太阳光的反射"
    },
    {
        "蜜蜂采蜜时还顺便做什么?",
        { "传播花粉", "给花浇水", "松土" },
        0u,
        "授粉之后植物才能结果"
    },
    {
        "树在冬天落叶主要是为了?",
        { "怕冷", "减少水分流失", "换新叶子" },
        1u,
        "落叶能帮树熬过干燥寒冷的冬天"
    },
    {
        "人为什么会打哈欠?",
        { "身体缺氧", "给大脑降温", "只是困了" },
        1u,
        "打哈欠可能帮助大脑散热"
    },
    {
        "海水为什么是咸的?",
        { "鱼流的眼泪", "岩石带来的盐", "雨水本来咸" },
        1u,
        "河流把岩石里的盐带进了大海"
    },
    {
        "闪电和雷声哪个先到?",
        { "闪电", "雷声", "同时到" },
        0u,
        "光的速度比声音快得多"
    },
};

static uint16_t quiz_crc16(const uint8_t *data, unsigned len)
{
    uint16_t crc = 0xFFFFu;
    unsigned i;
    unsigned bit;

    if (data == NULL) {
        return 0u;
    }

    for (i = 0u; i < len; ++i) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (bit = 0u; bit < 8u; ++bit) {
            if ((crc & 0x8000u) != 0u) {
                crc = (uint16_t)((uint16_t)(crc << 1) ^ 0x1021u);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

static void quiz_put_u16(uint8_t *buf, unsigned at, uint16_t value)
{
    buf[at] = (uint8_t)(value & 0xFFu);
    buf[at + 1u] = (uint8_t)((value >> 8) & 0xFFu);
}

static void quiz_put_u32(uint8_t *buf, unsigned at, uint32_t value)
{
    buf[at] = (uint8_t)(value & 0xFFu);
    buf[at + 1u] = (uint8_t)((value >> 8) & 0xFFu);
    buf[at + 2u] = (uint8_t)((value >> 16) & 0xFFu);
    buf[at + 3u] = (uint8_t)((value >> 24) & 0xFFu);
}

static uint16_t quiz_get_u16(const uint8_t *buf, unsigned at)
{
    return (uint16_t)((uint16_t)buf[at] | ((uint16_t)buf[at + 1u] << 8));
}

static uint32_t quiz_get_u32(const uint8_t *buf, unsigned at)
{
    return (uint32_t)buf[at] | ((uint32_t)buf[at + 1u] << 8)
           | ((uint32_t)buf[at + 2u] << 16) | ((uint32_t)buf[at + 3u] << 24);
}

void quiz_init(quiz_state_t *state)
{
    if (state == NULL) {
        return;
    }
    memset(state, 0, sizeof(*state));
    state->index = 0u;
    state->selected = 0u;
    state->revealed = 0u;
    state->last_ok = 0u;
    state->streak = 0u;
    state->best = 0u;
    state->answered = 0u;
    state->correct = 0u;
}

const quiz_card_t *quiz_card(const quiz_state_t *state)
{
    if (state == NULL) {
        return &g_quiz_cards[0];
    }
    return &g_quiz_cards[state->index % QUIZ_COUNT];
}

bool quiz_select_next(quiz_state_t *state)
{
    if ((state == NULL) || (state->revealed != 0u)) {
        return false;
    }
    state->selected = (uint8_t)((state->selected + 1u) % QUIZ_OPTIONS);
    return true;
}

bool quiz_select(quiz_state_t *state, unsigned option)
{
    if ((state == NULL) || (state->revealed != 0u)
        || (option >= QUIZ_OPTIONS)) {
        return false;
    }
    if (state->selected == (uint8_t)option) {
        return false;
    }
    state->selected = (uint8_t)option;
    return true;
}

bool quiz_confirm(quiz_state_t *state)
{
    const quiz_card_t *card;
    bool ok;

    if ((state == NULL) || (state->revealed != 0u)) {
        return false;
    }

    card = quiz_card(state);
    ok = (state->selected == card->answer);
    state->last_ok = ok ? 1u : 0u;
    state->revealed = 1u;

    if (state->answered != 0xFFFFFFFFu) {
        state->answered++;
    }
    if (ok) {
        if (state->correct != 0xFFFFFFFFu) {
            state->correct++;
        }
        if (state->streak != 0xFFFFu) {
            state->streak++;
        }
        if (state->streak > state->best) {
            state->best = state->streak;
        }
    } else {
        state->streak = 0u;
    }
    return true;
}

bool quiz_next(quiz_state_t *state)
{
    if ((state == NULL) || (state->revealed == 0u)) {
        return false;
    }
    state->index = (uint16_t)((state->index + 1u) % QUIZ_COUNT);
    state->selected = 0u;
    state->revealed = 0u;
    state->last_ok = 0u;
    return true;
}

unsigned quiz_accuracy_permille(const quiz_state_t *state)
{
    if ((state == NULL) || (state->answered == 0u)) {
        return 0u;
    }
    if (state->correct >= state->answered) {
        return 1000u;
    }
    return (unsigned)(((uint64_t)state->correct * 1000u) / state->answered);
}

unsigned quiz_progress_text(char *buf, unsigned size,
                                 const quiz_state_t *state)
{
    int wrote;

    if ((buf == NULL) || (size == 0u) || (state == NULL)) {
        return 0u;
    }
    wrote = snprintf(buf, size, "%u/%u", (unsigned)(state->index + 1u),
                     (unsigned)QUIZ_COUNT);
    if ((wrote <= 0) || ((unsigned)wrote >= size)) {
        buf[0] = '\0';
        return 0u;
    }
    return (unsigned)wrote;
}

unsigned quiz_serialize(const quiz_state_t *state, uint8_t *buf,
                             unsigned cap)
{
    uint16_t crc;

    if ((state == NULL) || (buf == NULL) || (cap < QUIZ_SERIAL_BYTES)) {
        return 0u;
    }

    buf[0] = QUIZ_SERIAL_MAGIC0;
    buf[1] = QUIZ_SERIAL_MAGIC1;
    buf[2] = QUIZ_SERIAL_VERSION;
    quiz_put_u16(buf, 3u, state->index);
    buf[5] = state->selected;
    buf[6] = state->revealed;
    buf[7] = state->last_ok;
    quiz_put_u16(buf, 8u, state->streak);
    quiz_put_u16(buf, 10u, state->best);
    quiz_put_u32(buf, 12u, state->answered);
    quiz_put_u32(buf, 16u, state->correct);

    crc = quiz_crc16(buf, QUIZ_BODY_BYTES);
    quiz_put_u16(buf, QUIZ_BODY_BYTES, crc);
    return QUIZ_SERIAL_BYTES;
}

bool quiz_deserialize(quiz_state_t *state, const uint8_t *buf,
                           unsigned len)
{
    quiz_state_t parsed;
    uint16_t crc;
    uint16_t stored;

    if ((state == NULL) || (buf == NULL) || (len != QUIZ_SERIAL_BYTES)) {
        return false;
    }
    if ((buf[0] != QUIZ_SERIAL_MAGIC0)
        || (buf[1] != QUIZ_SERIAL_MAGIC1)
        || (buf[2] != QUIZ_SERIAL_VERSION)) {
        return false;
    }

    stored = quiz_get_u16(buf, QUIZ_BODY_BYTES);
    crc = quiz_crc16(buf, QUIZ_BODY_BYTES);
    if (stored != crc) {
        return false;
    }

    memset(&parsed, 0, sizeof(parsed));
    parsed.index = quiz_get_u16(buf, 3u);
    parsed.selected = buf[5];
    parsed.revealed = buf[6];
    parsed.last_ok = buf[7];
    parsed.streak = quiz_get_u16(buf, 8u);
    parsed.best = quiz_get_u16(buf, 10u);
    parsed.answered = quiz_get_u32(buf, 12u);
    parsed.correct = quiz_get_u32(buf, 16u);

    /* Every field is checked, not just the CRC: a record can be intact and
     * still describe an impossible run (a negative would wrap here, so the
     * unsigned ranges are the whole test). */
    if ((parsed.index >= QUIZ_COUNT)
        || (parsed.selected >= QUIZ_OPTIONS)
        || (parsed.revealed > 1u)
        || (parsed.last_ok > 1u)
        || (parsed.correct > parsed.answered)
        || (parsed.streak > parsed.answered)
        || (parsed.best < parsed.streak)
        || (parsed.best > parsed.answered)) {
        return false;
    }

    *state = parsed;
    return true;
}
