/*
 * demo_mp3.c - MP3 player (streaming engine + demo thread).
 *
 * Plan stage S4 step 1 moved the LVGL page to app/src/pages/mp3; what is
 * left here is the streaming decoder, the track table, the audio power-up,
 * the AT+MP3VOL handler and liot_mp3_demo_thread(). The two halves call each
 * other, so mp3_internal.h declares both directions.
 */

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>

#include "lierda_app_main.h"
#include "liot_audio2.h"
#include "liot_gpio2.h"
#include "liot_log.h"
#include "liot_os.h"
#if defined(DEMO_ATCMD_MP3_EN)
#include "liot_at_cmd.h"
#endif
#include "lvgl.h"
#include "gui_guider.h"

#include "mp3_service.h"
#include "mp3_core.h"
#include "mp3_internal.h"
#include "audio_volume.h"

extern const uint8_t g_demo_mp3_because_mp3_start[];
extern const uint8_t g_demo_mp3_because_mp3_end[];
extern const uint8_t g_demo_mp3_because_cover_start[];
extern const uint8_t g_demo_mp3_because_cover_end[];
extern void lvgl_init(void);

static const mp3_track_t g_mp3_tracks[] = {
    {
        "Because Of You",
        g_demo_mp3_because_mp3_start,
        g_demo_mp3_because_mp3_end,
        g_demo_mp3_because_cover_start,
        g_demo_mp3_because_cover_end,
    },
};

#define MP3_TRACK_COUNT             (sizeof(g_mp3_tracks) / sizeof(g_mp3_tracks[0]))

/* AT+MP3VOL may arrive before the audio hardware is ready; keep 100 (= HW 70)
 * as the boot default so the UI sounds exactly as before. */
demo_mp3_ctx_t g_mp3 = {0};

#include "mp3_service.h"
#include "mp3_core.h"

#define MP3_LOG_PREFIX              "[demo_mp3]"
#define MP3_BOOT_DELAY_MS           (8000U)
#define MP3_AUDIO_READY_DELAY_MS    (2000U)

#define MP3_COVER_W                 (360U)
#define MP3_COVER_H                 (360U)
#define MP3_UI_UPDATE_MS            (250U)

/* Streaming feed parameters. */
#define MP3_STREAM_CHUNK_SIZE       (4096U)
#define MP3_WAIT_FINISH_TIMEOUT_S   (120)

/* Autokick for the ES8375 cold-start first-play silence workaround. */
#define MP3_AUTOKICK_DELAY_MS       (500U)
#define MP3_AUTOKICK_PAUSE_MS       (80U)

/* Page exit / long-press gesture. */
#define MP3_EXIT_HOLD_MS            (1200U)
#define MP3_EXIT_MOVE_LIMIT         (12)
#define MP3_RESTART_DELAY_MS        (100U)
#define MP3_ERROR_RETRY_MS          (1000U)
#define MP3_REENTER_BLOCK_MS        (2000U)
#define MP3_EXIT_DELAY_MS           (300U)
#define MP3_TOGGLE_MIN_INTERVAL_MS  (100U)

void mp3_at_log(const char *fmt, ...)
{
    char buf[256];
    va_list ap;
    int len;

    va_start(ap, fmt);
    len = vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    if (len > 0) {
        liot_trace("%s\n", buf);
    }
}

#define MP3_LOG(fmt, ...) mp3_at_log(fmt, ##__VA_ARGS__)

const mp3_track_t *mp3_current_track(void)
{
    if (g_mp3.current_track >= MP3_TRACK_COUNT) {
        g_mp3.current_track = 0;
    }
    return &g_mp3_tracks[g_mp3.current_track];
}

bool mp3_set_embedded_cover_desc(void)
{
    const mp3_track_t *track = mp3_current_track();
    uint32_t cover_size = mp3_seed_size(track->cover_start, track->cover_end);

    if ((track->cover_start == NULL) ||
        (cover_size != (MP3_COVER_W * MP3_COVER_H * 2U))) {
        return false;
    }

    memset(&g_mp3.cover_dsc, 0, sizeof(g_mp3.cover_dsc));
    g_mp3.cover_dsc.header.always_zero = 0;
    g_mp3.cover_dsc.header.w = MP3_COVER_W;
    g_mp3.cover_dsc.header.h = MP3_COVER_H;
    g_mp3.cover_dsc.header.cf = LV_IMG_CF_TRUE_COLOR;
    g_mp3.cover_dsc.data_size = cover_size;
    g_mp3.cover_dsc.data = track->cover_start;
    return true;
}

uint32_t mp3_now_ms(void)
{
    return liot_rtos_get_system_tick();
}

uint32_t mp3_elapsed_ms(uint32_t start)
{
    return (uint32_t)(mp3_now_ms() - start);
}

static void mp3_audio_callback(Liot_AudEvent_e event, void *context)
{
    (void)context;

    switch (event) {
    case L_AUD_EVT_START:
        mp3_at_log("%s EVT_START state=%s", MP3_LOG_PREFIX, mp3_state_name(g_mp3.state));
        break;
    case L_AUD_EVT_FINISH:
        mp3_at_log("%s EVT_FINISH state=%s", MP3_LOG_PREFIX, mp3_state_name(g_mp3.state));
        /*
         * Deferred-finish semantics: do not require state==PLAYING. If we are
         * paused while the FIFO drains, remember the finish and let the resume
         * path observe it. Otherwise this is a natural completion.
         */
        if (!g_mp3.page_exiting) {
            g_mp3.play_finished = true;
        }
        break;
    case L_AUD_EVT_ERROR:
        mp3_at_log("%s EVT_ERROR state=%s", MP3_LOG_PREFIX, mp3_state_name(g_mp3.state));
        if (!g_mp3.page_exiting) {
            mp3_set_state(MP3_STATE_ERROR);
            g_mp3.play_finished = true;
        }
        break;
    case L_AUD_EVT_CLOSE:
        mp3_at_log("%s EVT_CLOSE state=%s", MP3_LOG_PREFIX, mp3_state_name(g_mp3.state));
        if (!g_mp3.page_exiting) {
            g_mp3.play_finished = true;
        }
        break;
    default:
        break;
    }
}

static int mp3_set_user_volume(int volume)
{
    /* MP3 no longer owns a second user-volume state; AT+MP3VOL, Settings and
       the player all use the shared system volume. */
    return app_audio_volume_set_user(volume);
}

static void mp3_audio_init_once(void)
{
    Liot_AudHwConfig_t cfg;
    Liot_AudErr_e ret;

    if (g_mp3.audio_ready) return;

    liot_rtos_task_sleep_ms(MP3_AUDIO_READY_DELAY_MS);
    Liot_AonPowerCtl(TRUE);
    Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);
    Liot_GpioInit(L_GPIO_25, L_IO_OUTPUT, L_IO_HIGH, NULL);
    Liot_GpioInit(L_GPIO_27, L_IO_OUTPUT, L_IO_HIGH, NULL);

    memset(&cfg, 0, sizeof(cfg));
    cfg.i2cNum = 0;
    cfg.i2sNum = 0;
    cfg.paGpioNum = -1;
    cfg.codecType = L_AUD_ES8375;
    cfg.channel = L_AUD_MONO_RIGHT;
    cfg.role = L_AUD_ROLE_SLAVE;
    cfg.mode = L_AUD_MODE_I2S;
    cfg.frameSize = L_AUD_FRAMESIZE_16_16;
    cfg.samples = L_AUD_44K_SAMPLES;
    cfg.callback = mp3_audio_callback;

    ret = Liot_AudioInit(&cfg);
    liot_trace("%s AudioInit ret=%d\n", MP3_LOG_PREFIX, (int)ret);
    if (ret == L_AUD_ERR_SUCCESS) {
        Liot_AudioSetMicVolume(8, 200);
        g_mp3.audio_ready = true;
        (void)app_audio_volume_audio_ready();
    }
}

void mp3_service_audio_preinit(void)
{
    mp3_audio_init_once();
}

bool mp3_service_audio_is_ready(void)
{
    return g_mp3.audio_ready;
}

#if defined(DEMO_ATCMD_MP3_EN)
/*
 * AT+MP3VOL handler. The table entry and the single liot_atcmd_register() live
 * in demo_atcmd.c; this function only owns the volume state.
 */
liot_at_result_enum_type mp3_service_volume_atcmd(
    const liot_atCommand_Input *input)
{
    char response[40];

    if (input == NULL) return LIOT_AT_ERROR;
    switch (input->op) {
    case LIOT_AT_CMD_SET: {
        char *end = NULL;
        long volume;

        if (input->args_count != 1 || input->arg[0] == '\0')
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        volume = strtol(input->arg, &end, 10);
        if (end == input->arg || *end != '\0' ||
            volume < 0 || volume > MP3_USER_VOLUME_MAX ||
            mp3_set_user_volume((int)volume) != 0)
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
        snprintf(response, sizeof(response), "+MP3VOL: %d", app_audio_volume_get_user());
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    }
    case LIOT_AT_CMD_READ:
        snprintf(response, sizeof(response), "+MP3VOL: %d", app_audio_volume_get_user());
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);
    case LIOT_AT_CMD_TEST:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK,
                                "+MP3VOL: (0-100)");
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}
#endif /* DEMO_ATCMD_MP3_EN */

void mp3_set_state_from(mp3_state_t state, const char *reason)
{
    mp3_at_log("%s STATE %s -> %s (%s)", MP3_LOG_PREFIX,
               mp3_state_name(g_mp3.state), mp3_state_name(state), reason);
    g_mp3.state = state;
}

/*
 * Read one chunk from the embedded MP3 resource. The seed already points at a
 * frame-aligned offset (the -12dB source has no ID3 in front; the decoder's
 * input callback tolerates a short scan window anyway).
 */
static uint32_t mp3_read_chunk(const mp3_track_t *track, uint32_t base,
                               uint32_t offset,
                               uint8_t *buf, uint32_t buf_size)
{
    uint32_t total = mp3_seed_size(track->mp3_start, track->mp3_end) - base;
    uint32_t n;

    if (offset >= total) {
        return 0;
    }
    n = total - offset;
    if (n > buf_size) {
        n = buf_size;
    }
    memcpy(buf, track->mp3_start + base + offset, n);
    return n;
}

/*
 * Streaming playback task.
 *
 *   Mp3StreamStart()  once -> persistent decoder
 *   loop: Mp3StreamPlay(chunk) -> mad_decoder_run -> Liot_AudioPlay(pcm)
 *   pause: stop feeding + Liot_AudioPlayPause()
 *   resume: Liot_AudioPlayResume() + continue feeding from fed_bytes
 *   end: feed all bytes, then Liot_AudioWaitPlayFinish(timeout)
 *   stop: Mp3StreamStop() clean release
 */
static void mp3_playback_task(void *argv)
{
    const mp3_track_t *track;
    uint8_t *chunk = NULL;
    uint32_t total;
    uint32_t base;
    uint32_t fed;
    uint32_t chunk_size = MP3_STREAM_CHUNK_SIZE;
    Liot_AudErr_e ret;
    bool restart_req;
    bool resume_failed = false;
    uint32_t watchdog_budget;

    (void)argv;
    g_mp3.stop_req = false;
    g_mp3.restart_req = false;
    g_mp3.resume_req = false;
    g_mp3.play_finished = false;
    g_mp3.stream_started = false;
    g_mp3.paused_total_ms = 0;
    g_mp3.pause_started_ms = 0;

    mp3_audio_init_once();
    if (!g_mp3.audio_ready) {
        mp3_set_state(MP3_STATE_ERROR);
        goto done;
    }

    track = mp3_current_track();
    total = mp3_seed_size(track->mp3_start, track->mp3_end);
    if ((track->mp3_start == NULL) || (total == 0U)) {
        mp3_set_state(MP3_STATE_ERROR);
        goto done;
    }
    base = mp3_frame_offset(track);
    total -= base;
    if (total == 0U) {
        mp3_set_state(MP3_STATE_ERROR);
        goto done;
    }

    chunk = (uint8_t *)malloc(chunk_size);
    if (chunk == NULL) {
        mp3_at_log("%s malloc chunk failed size=%lu", MP3_LOG_PREFIX, (unsigned long)chunk_size);
        mp3_set_state(MP3_STATE_ERROR);
        goto done;
    }

    ret = Liot_AudioMp3StreamStart();
    mp3_at_log("%s StreamStart ret=%d", MP3_LOG_PREFIX, (int)ret);
    if (ret != L_AUD_ERR_SUCCESS) {
        mp3_set_state(MP3_STATE_ERROR);
        goto done;
    }
    g_mp3.stream_started = true;

    g_mp3.total_bytes = total;
    g_mp3.fed_bytes = 0;
    g_mp3.duration_ms = mp3_estimate_duration_ms(track, base);
    if (g_mp3.duration_ms == 0U) {
        mp3_at_log("%s duration estimate failed, fallback to measured",
                   MP3_LOG_PREFIX);
    }
    g_mp3.started_tick = mp3_now_ms();
    mp3_set_state(MP3_STATE_PLAYING);
    watchdog_budget = (uint32_t)MP3_WAIT_FINISH_TIMEOUT_S * 1000U;

    fed = 0;
    while (fed < total && !g_mp3.stop_req) {
        uint32_t n;

        if (g_mp3.state == MP3_STATE_PAUSED) {
            if (g_mp3.resume_req) {
                ret = Liot_AudioPlayResume();
                mp3_at_log("%s Resume ret=%d", MP3_LOG_PREFIX, (int)ret);
                g_mp3.resume_req = false;
                if (ret == L_AUD_ERR_SUCCESS) {
                    mp3_set_state(MP3_STATE_PLAYING);
                    g_mp3.pause_started_ms = 0;
                } else {
                    /* Resume failed: fall back to a clean restart of the track. */
                    resume_failed = true;
                    break;
                }
            }
            liot_rtos_task_sleep_ms(20);
            continue;
        }

        n = mp3_read_chunk(track, base, fed, chunk, chunk_size);
        if (n == 0U) {
            mp3_at_log("%s read_chunk empty offset=%lu", MP3_LOG_PREFIX, (unsigned long)fed);
            mp3_set_state(MP3_STATE_ERROR);
            break;
        }

        ret = Liot_AudioMp3StreamPlay(chunk, (int)n);
        if (ret != L_AUD_ERR_SUCCESS) {
            mp3_at_log("%s StreamPlay failed ret=%d fed=%lu", MP3_LOG_PREFIX, (int)ret, (unsigned long)fed);
            mp3_set_state(MP3_STATE_ERROR);
            break;
        }
        fed += n;
        g_mp3.fed_bytes = fed;

        /*
         * ES8375 cold-start silence workaround: kick pause/resume once right
         * after the first chunk has primed the FIFO (not after the whole file).
         */
        if (!g_mp3.loop || !g_mp3.autokicked) {
            if (g_mp3.loop) {
                g_mp3.autokicked = true;
            }
            liot_rtos_task_sleep_ms(MP3_AUTOKICK_DELAY_MS);
            if (!g_mp3.stop_req) {
                (void)Liot_AudioPlayPause();
                liot_rtos_task_sleep_ms(MP3_AUTOKICK_PAUSE_MS);
                (void)Liot_AudioPlayResume();
            }
        }
    }

    if (resume_failed) {
        /* Resume failed under rapid toggling: request a clean restart. */
        mp3_at_log("%s resume failed, restart track", MP3_LOG_PREFIX);
        mp3_set_state(MP3_STATE_LOADING);
        g_mp3.restart_req = true;
    } else if (!g_mp3.stop_req && g_mp3.state != MP3_STATE_ERROR &&
               fed >= total) {
        /*
         * Only treat as natural completion once every byte has been fed AND
         * the FIFO has actually drained. EVT_FINISH may fire early during the
         * feed loop because decoding is far faster than real-time playback, so
         * gate completion on fed >= total and then wait for a real drain.
         */
        uint32_t waited_ms = 0U;
        bool drained = false;

        /* Drop any premature EVT_FINISH accumulated while feeding. */
        g_mp3.play_finished = false;

        while (!g_mp3.stop_req && g_mp3.state != MP3_STATE_ERROR) {
            if (g_mp3.state == MP3_STATE_PAUSED) {
                liot_rtos_task_sleep_ms(20);
                continue; /* pause: do not advance the watchdog */
            }
            ret = Liot_AudioWaitPlayFinish(1); /* one second slice */
            if (ret == L_AUD_ERR_SUCCESS) {
                drained = true;
                break;
            }
            waited_ms += 1000U;
            if (waited_ms >= watchdog_budget) {
                mp3_at_log("%s drain watchdog timeout waited=%lu",
                           MP3_LOG_PREFIX, (unsigned long)waited_ms);
                mp3_set_state(MP3_STATE_ERROR);
                break;
            }
        }

        if (drained && !g_mp3.stop_req && g_mp3.state != MP3_STATE_ERROR) {
            uint32_t elapsed = mp3_elapsed_ms(g_mp3.started_tick);

            if (elapsed > g_mp3.paused_total_ms) {
                elapsed -= g_mp3.paused_total_ms;
            } else {
                elapsed = 0U;
            }
            if (g_mp3.duration_ms == 0U && elapsed > 0U) {
                g_mp3.duration_ms = elapsed;
            }
            g_mp3.play_finished = true;
            mp3_set_state(MP3_STATE_STOPPED);
        }
    }

    if (g_mp3.stop_req) {
        (void)Liot_AudioStop();
    }

done:
    if (g_mp3.stream_started) {
        (void)Liot_AudioMp3StreamStop();
        g_mp3.stream_started = false;
    }
    if (chunk != NULL) {
        free(chunk);
        chunk = NULL;
    }

    restart_req = g_mp3.restart_req;
    g_mp3.restart_req = false;
    g_mp3.play_task = NULL;

    if (restart_req && g_mp3.page_active && !g_mp3.page_exiting) {
        mp3_set_state(MP3_STATE_STOPPED);
        liot_rtos_task_sleep_ms(MP3_RESTART_DELAY_MS);
        mp3_start_play();
    } else if (g_mp3.loop && !g_mp3.stop_req) {
        /* Headless: natural end restarts quickly; an error (including a failed
         * audio init) retries at the legacy 1 s cadence. */
        if (g_mp3.state == MP3_STATE_STOPPED) {
            liot_rtos_task_sleep_ms(MP3_RESTART_DELAY_MS);
            mp3_start_play();
        } else if (g_mp3.state == MP3_STATE_ERROR) {
            liot_rtos_task_sleep_ms(MP3_ERROR_RETRY_MS);
            mp3_start_play();
        }
    }
    liot_rtos_task_delete(NULL);
}

void mp3_start_play(void)
{
#if defined(APP_GNSS_RAW_FWD_EN) && APP_GNSS_RAW_FWD_EN
    /* Temporary coexistence bench: keep playing so GNSS runs against a
     * continuous audio workload instead of one track. */
    g_mp3.loop = true;
#endif
    if (g_mp3.page_exiting) return;

    if (g_mp3.state == MP3_STATE_PAUSED) {
        g_mp3.paused_total_ms += mp3_elapsed_ms(g_mp3.paused_tick);
        g_mp3.resume_req = true;
        return;
    }

    if ((g_mp3.state == MP3_STATE_PLAYING) || (g_mp3.state == MP3_STATE_LOADING)) return;
    if (g_mp3.play_task != NULL) {
        g_mp3.restart_req = true;
        return;
    }

    g_mp3.stop_req = false;
    liot_rtos_task_create(&g_mp3.play_task, 10 * 1024, LIOT_APP_TASK_PRIORITY,
                          "mp3_playback", mp3_playback_task, NULL);
}

void mp3_pause_play(void)
{
    Liot_AudErr_e ret;

    if (g_mp3.state != MP3_STATE_PLAYING) return;
    g_mp3.pause_started_ms = mp3_core_current_ms(g_mp3.state, g_mp3.play_finished,
                                                 g_mp3.duration_ms, g_mp3.pause_started_ms,
                                                 g_mp3.started_tick, g_mp3.paused_total_ms,
                                                 mp3_now_ms());
    g_mp3.paused_tick = mp3_now_ms();
    ret = Liot_AudioPlayPause();
    mp3_at_log("%s Pause ret=%d", MP3_LOG_PREFIX, (int)ret);
    if (ret == L_AUD_ERR_SUCCESS) {
        mp3_set_state(MP3_STATE_PAUSED);
    }
    /* On failure keep PLAYING: app state stays consistent with hardware. */
}

void mp3_request_restart_play(void)
{
    if (g_mp3.play_task != NULL) {
        g_mp3.stop_req = true;
        g_mp3.restart_req = true;
        mp3_set_state(MP3_STATE_LOADING);
        return;
    }

    mp3_start_play();
}

void mp3_switch_track(int delta)
{
    uint32_t next_track;

    if (delta < 0) {
        next_track = (g_mp3.current_track + MP3_TRACK_COUNT - 1U) % MP3_TRACK_COUNT;
    } else {
        next_track = (g_mp3.current_track + 1U) % MP3_TRACK_COUNT;
    }
    g_mp3.current_track = next_track;
    mp3_refresh_track_ui();
    mp3_request_restart_play();
}

void mp3_service_handle_load_done(void)
{
    bool ok = g_mp3.load_ok;

    g_mp3.load_done = false;
    if (!g_mp3.page_active || g_mp3.page_exiting) {
        mp3_at_log("%s load done ignored active=%d exiting=%d",
                   MP3_LOG_PREFIX, g_mp3.page_active ? 1 : 0, g_mp3.page_exiting ? 1 : 0);
        return;
    }

    mp3_at_log("%s load done ok=%d", MP3_LOG_PREFIX, ok ? 1 : 0);
    if (ok) {
        mp3_set_state(MP3_STATE_STOPPED);
        mp3_update_ui();
        /* The player page is the demo's main entry: start the first track
         * automatically once the codec is ready (the play button still toggles
         * pause/resume afterwards). */
        mp3_start_play();
    } else {
        mp3_set_state(MP3_STATE_ERROR);
        mp3_update_ui();
    }
}

static void mp3_load_task(void *argv)
{
    bool ok = false;

    (void)argv;
    mp3_at_log("%s load task begin", MP3_LOG_PREFIX);
    mp3_audio_init_once();
    ok = g_mp3.audio_ready;
    mp3_at_log("%s load step audio ok=%d", MP3_LOG_PREFIX, ok ? 1 : 0);

    g_mp3.load_ok = ok;
    g_mp3.load_done = true;
    g_mp3.load_task = NULL;
    liot_rtos_task_delete(NULL);
}

void mp3_start_load_task(void)
{
    LiotOSStatus_t ret;

    if (g_mp3.load_task != NULL) {
        mp3_at_log("%s load task already running", MP3_LOG_PREFIX);
        return;
    }

    ret = liot_rtos_task_create(&g_mp3.load_task, 16 * 1024, LIOT_APP_TASK_PRIORITY,
                                "mp3_load", mp3_load_task, NULL);
    mp3_at_log("%s create load task ret=%d handle=%p", MP3_LOG_PREFIX, (int)ret, g_mp3.load_task);
    if (ret != LIOT_OSI_SUCCESS) {
        g_mp3.load_task = NULL;
        mp3_set_state(MP3_STATE_ERROR);
        mp3_update_ui();
    }
}
