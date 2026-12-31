/*
 * demo_audio_meter_core.c - see demo_audio_meter_core.h for why this exists.
 *
 * Everything here is integer arithmetic on purpose: the module builds for the
 * host with -Werror and for the target with no libm in the link, so a float
 * would either pull in a maths library or silently differ between the two.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 1.0
 */

#include "demo_audio_meter_core.h"

#include <stdio.h>

#define DEMO_AUDIO_METER_Q8_ONE         (256)

static int32_t demo_audio_meter_clamp(int32_t dd)
{
    if (dd < DEMO_AUDIO_METER_MIN_DD) {
        return DEMO_AUDIO_METER_MIN_DD;
    }
    if (dd > DEMO_AUDIO_METER_MAX_DD) {
        return DEMO_AUDIO_METER_MAX_DD;
    }
    return dd;
}

int32_t demo_audio_meter_alpha_q8(uint32_t dt_ms, uint32_t tau_ms)
{
    uint32_t den;

    if (dt_ms == 0u) {
        return 0;
    }
    den = dt_ms + tau_ms;
    if (den == 0u) {
        /* A zero time constant means "no filtering": jump to the target. */
        return DEMO_AUDIO_METER_Q8_ONE;
    }
    return (int32_t)(((uint32_t)DEMO_AUDIO_METER_Q8_ONE * dt_ms + den / 2u) /
                     den);
}

void demo_audio_meter_init(demo_audio_meter_model_t *model,
                           const demo_audio_meter_cfg_t *cfg)
{
    if (model == NULL) {
        return;
    }
    model->cfg.attack_ms = (cfg == NULL) ? DEMO_AUDIO_METER_ATTACK_MS
                                         : cfg->attack_ms;
    model->cfg.release_ms = (cfg == NULL) ? DEMO_AUDIO_METER_RELEASE_MS
                                          : cfg->release_ms;
    model->attack_q8 = demo_audio_meter_alpha_q8(DEMO_AUDIO_METER_SAMPLE_MS,
                                                 model->cfg.attack_ms);
    model->release_q8 = demo_audio_meter_alpha_q8(DEMO_AUDIO_METER_SAMPLE_MS,
                                                  model->cfg.release_ms);
    demo_audio_meter_reset_stats(model);
    model->smooth_dd = 0;
    model->raw_dd = 0;
    model->primed = false;
}

void demo_audio_meter_reset_stats(demo_audio_meter_model_t *model)
{
    if (model == NULL) {
        return;
    }
    model->peak_dd = DEMO_AUDIO_METER_MIN_DD;
    model->sum_dd = 0;
    model->count = 0u;
}

int32_t demo_audio_meter_feed(demo_audio_meter_model_t *model, int32_t raw_dd)
{
    int32_t delta;
    int32_t alpha;
    int32_t step;

    if (model == NULL) {
        return 0;
    }

    raw_dd = demo_audio_meter_clamp(raw_dd);
    model->raw_dd = raw_dd;
    if (raw_dd > model->peak_dd) {
        model->peak_dd = raw_dd;
    }
    model->sum_dd += raw_dd;
    model->count++;

    if (!model->primed) {
        /* First frame straight through: the page is not blank while the filter
         * warms up, and the very first sample is already a real measurement. */
        model->smooth_dd = raw_dd;
        model->primed = true;
        return model->smooth_dd;
    }

    delta = raw_dd - model->smooth_dd;
    if (delta == 0) {
        return model->smooth_dd;
    }
    alpha = (delta > 0) ? model->attack_q8 : model->release_q8;

    /* Rounded Q8 step, and never zero when the gap is not zero: plain integer
     * truncation makes a small gap stall the needle a whole decibel short of
     * the reading, which looks like a dead sensor rather than a filter. */
    step = (delta * alpha + ((delta > 0) ? 128 : -128)) / DEMO_AUDIO_METER_Q8_ONE;
    if (step == 0) {
        step = (delta > 0) ? 1 : -1;
    }
    model->smooth_dd += step;
    return model->smooth_dd;
}

int32_t demo_audio_meter_average_dd(const demo_audio_meter_model_t *model)
{
    if ((model == NULL) || (model->count == 0u)) {
        return 0;
    }
    return (int32_t)(model->sum_dd / (int64_t)model->count);
}

uint32_t demo_audio_meter_rms(const int16_t *pcm, size_t samples)
{
    int64_t sum = 0;
    size_t i;

    if ((pcm == NULL) || (samples == 0u)) {
        return 0u;
    }
    for (i = 0u; i < samples; i++) {
        int32_t sample = (int32_t)pcm[i];
        sum += (int64_t)sample * (int64_t)sample;
    }
    /* Integer square root by Newton's method: no libm, and exact for the
     * range a 16-bit block can reach. */
    {
        uint64_t value = (uint64_t)(sum / (int64_t)samples);
        uint64_t root = value;

        if (root == 0u) {
            return 0u;
        }
        for (i = 0u; i < 24u; i++) {
            uint64_t next = (root + (value / root)) / 2u;
            if (next >= root) {
                break;
            }
            root = next;
        }
        while ((root * root) > value) {
            root--;
        }
        return (uint32_t)root;
    }
}

int32_t demo_audio_meter_dbfs_q8(uint32_t rms)
{
    uint32_t value;
    uint32_t exponent = 0u;
    int32_t fraction_q8;
    int32_t log2_q8;
    int32_t dbfs_q8;

    if (rms == 0u) {
        /* Silence: the quiet end of the scale, not the loud one. */
        return DEMO_AUDIO_METER_DBFS_FLOOR_Q8;
    }
    if (rms > (uint32_t)DEMO_AUDIO_METER_PCM_FULL_SCALE) {
        rms = (uint32_t)DEMO_AUDIO_METER_PCM_FULL_SCALE;
    }

    /* log2(rms) = exponent + log2(mantissa), mantissa in [1, 2). */
    value = rms;
    while (value > 1u) {
        value >>= 1;
        exponent++;
    }
    /* Linear interpolation of the mantissa: (rms / 2^exponent) - 1, in Q8. */
    fraction_q8 = (int32_t)(((rms << 8) >> exponent)) - 256;
    log2_q8 = ((int32_t)exponent << 8) + fraction_q8;

    /* 20*log10(v/32767) = 6.0206 * log2(v) - 90.3, in Q8. 6.0206*256 = 1541,
     * 90.31*256 = 23119. */
    dbfs_q8 = ((log2_q8 * 1541) / 256) - 23119;
    if (dbfs_q8 > 0) {
        dbfs_q8 = 0;
    }
    if (dbfs_q8 < DEMO_AUDIO_METER_DBFS_FLOOR_Q8) {
        dbfs_q8 = DEMO_AUDIO_METER_DBFS_FLOOR_Q8;
    }
    return dbfs_q8;
}

int32_t demo_audio_meter_db_from_pcm(const int16_t *pcm, size_t samples)
{
    int32_t dbfs_q8 = demo_audio_meter_dbfs_q8(demo_audio_meter_rms(pcm,
                                                                   samples));

    /* dBFS is <= 0; subtract it from the offset so "louder" is "bigger". */
    return demo_audio_meter_clamp(DEMO_AUDIO_METER_DB_OFFSET_DD -
                                  ((-dbfs_q8 * 10) / 256));
}

demo_audio_meter_zone_t demo_audio_meter_zone(int32_t dd)
{
    if (dd < DEMO_AUDIO_METER_ZONE_QUIET_DD) {
        return DEMO_AUDIO_METER_ZONE_QUIET;
    }
    if (dd >= DEMO_AUDIO_METER_ZONE_LOUD_DD) {
        return DEMO_AUDIO_METER_ZONE_LOUD;
    }
    return DEMO_AUDIO_METER_ZONE_NORMAL;
}

size_t demo_audio_meter_format(int32_t dd, char *buf, size_t cap)
{
    int32_t whole;
    int32_t tenth;

    if (buf == NULL) {
        return 0u;
    }
    if (cap < DEMO_AUDIO_METER_TEXT_W + 1u) {
        /* Refused, and the caller is told by an empty string rather than by a
         * truncated number that would look like a reading. */
        buf[0] = '\0';
        return 0u;
    }
    dd = demo_audio_meter_clamp(dd);
    whole = dd / 10;
    tenth = dd % 10;

    /* "%4d.%d" is exactly DEMO_AUDIO_METER_TEXT_W characters wide for every
     * value in range, which is the whole point: the unit and the badge next to
     * it never move when the reading crosses 100.0. */
    (void)snprintf(buf, cap, "%4d.%d", (int)whole, (int)tenth);
    return (size_t)DEMO_AUDIO_METER_TEXT_W;
}

int32_t demo_audio_meter_bob_offset(uint32_t elapsed_ms, int32_t amplitude_px,
                                    uint32_t period_ms)
{
    uint32_t period = (period_ms == 0u) ? 1u : period_ms;
    uint32_t half = period / 2u;
    uint32_t phase;
    int32_t span;

    if (amplitude_px < 0) {
        amplitude_px = -amplitude_px;
    }
    if ((amplitude_px == 0) || (half == 0u)) {
        return 0;
    }

    phase = elapsed_ms % period;
    span = 2 * amplitude_px;
    if (phase < half) {
        /* Down to up over the first half: -amp .. +amp. */
        return (int32_t)(((int64_t)span * (int64_t)phase) / (int64_t)half) -
               amplitude_px;
    }
    /* And back down over the second half. */
    return amplitude_px -
           (int32_t)(((int64_t)span * (int64_t)(phase - half)) / (int64_t)half);
}

int32_t demo_audio_meter_bob_y(uint32_t elapsed_ms, int32_t base_y,
                               int32_t amplitude_px, uint32_t period_ms)
{
    return base_y + demo_audio_meter_bob_offset(elapsed_ms, amplitude_px,
                                                period_ms);
}

uint32_t demo_audio_meter_popup_layers(bool visible)
{
    return visible ? DEMO_AUDIO_METER_LAYER_POPUP : 0u;
}

bool demo_audio_meter_popup_consistent(uint32_t layers)
{
    uint32_t popup = layers & DEMO_AUDIO_METER_LAYER_POPUP;

    return (popup == 0u) || (popup == DEMO_AUDIO_METER_LAYER_POPUP);
}
