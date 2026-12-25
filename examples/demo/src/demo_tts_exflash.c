/**
 * @file demo_tts_exflash.c
 * @brief TTS external flash resource verification demo
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @version 1.0
 * @date 2026-12-15
 *
 * @description
 * Standalone TTS demo using the TTS resource stored in external SPI flash
 * (SPI1, first 1MB at XIP address 0x80000000) instead of internal flash.
 */

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "lierda_app_main.h"
#include "liot_audio2.h"
#include "liot_external_flash.h"
#include "liot_gpio2.h"
#include "liot_os.h"
#include "liot_tts.h"

#ifndef CONFIG_TTS_ENABLE
#error "please set BUILD_COMP_TTS_EN = y in rules/Makefile.defs"
#endif

#if !defined(CONFIG_TTS_EXFLASH_LNA) || !defined(CONFIG_TTS_EXFLASH_SIZE)
#error "please build with EXDEMO_TTS_EXFLASH_EN = y"
#endif

/* external flash configuration (SPI1, 4MB flash) */
#define DEMO_TTS_EXFLASH_SPI_PORT       (1U)
#define DEMO_TTS_EXFLASH_TOTAL_SIZE     (0x400000U)
#define DEMO_TTS_EXFLASH_XIP_BASE       (0x80000000U)
#define DEMO_TTS_EXFLASH_LNA            ((uint32_t)(CONFIG_TTS_EXFLASH_LNA))
#define DEMO_TTS_EXFLASH_PART_SIZE      ((uint32_t)(CONFIG_TTS_EXFLASH_SIZE))

#define DEMO_TTS_SPI_MOSI_PAD           (63)
#define DEMO_TTS_SPI_MISO_PAD           (62)
#define DEMO_TTS_SPI_SCLK_PAD           (49)
#define DEMO_TTS_SPI_SSN0_PAD           (64)
#define DEMO_TTS_SPI_SSN0_GPIO          (L_GPIO_12)
#define DEMO_TTS_SPI_FUNC               (1U)
#define DEMO_TTS_FLASH_PWR_PAD          (16)
#define DEMO_TTS_FLASH_PWR_GPIO         (L_GPIO_25)
#define DEMO_TTS_FLASH_POWER_SETTLE_MS  (500U)

/* audio hardware configuration (ES8311 on I2C0/I2S0) */
#define DEMO_TTS_AUDIO_I2C_NUM          (0)
#define DEMO_TTS_AUDIO_I2S_NUM          (0)
#define DEMO_TTS_AUDIO_PA_GPIO          (11)
#define DEMO_TTS_AUDIO_VOLUME           (50)
#define DEMO_TTS_AUDIO_CODEC_VOLUME     (60)
#define DEMO_TTS_SAMPLE_RATE_HZ         (8000U)
#define DEMO_TTS_PCM_BYTES_PER_SAMPLE   (2U)
#define DEMO_TTS_PREROLL_MS             (800U)
#define DEMO_TTS_PREROLL_CHUNK_BYTES    (512U)
#define DEMO_TTS_PLAY_TIMEOUT_S         (120)

#define DEMO_TTS_START_DELAY_MS         (2000U)
#define DEMO_TTS_RETRY_DELAY_MS         (5000U)

static const char s_tts_text[] = "利尔达公司欢迎您";
static uint8_t s_tts_preroll_zero[DEMO_TTS_PREROLL_CHUNK_BYTES];
static uint32_t s_tts_callback_chunks;
static uint32_t s_tts_callback_bytes;
static uint32_t s_tts_callback_errors;
static uint32_t s_tts_resource_reads;

/**
 * @brief Initialize external flash power and SPI1 pins
 * @return 0 on success, -1 on failure
 */
static int demo_tts_exflash_init(void)
{
    liot_ext_flash_cfg_t flash_cfg;
    int32_t ret;

    (void)Liot_AonPowerCtl(true);
    (void)Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);

    (void)Liot_SetPinFunc(DEMO_TTS_FLASH_PWR_PAD, L_PIN_FUNC_0);
    (void)Liot_GpioInit(DEMO_TTS_FLASH_PWR_GPIO,
                        L_IO_OUTPUT,
                        L_IO_HIGH,
                        NULL);
    liot_rtos_task_sleep_ms(DEMO_TTS_FLASH_POWER_SETTLE_MS);

    (void)Liot_SetPinFunc(DEMO_TTS_SPI_MOSI_PAD, DEMO_TTS_SPI_FUNC);
    (void)Liot_SetPinFunc(DEMO_TTS_SPI_MISO_PAD, DEMO_TTS_SPI_FUNC);
    (void)Liot_SetPinFunc(DEMO_TTS_SPI_SCLK_PAD, DEMO_TTS_SPI_FUNC);
    (void)Liot_SetPinFunc(DEMO_TTS_SPI_SSN0_PAD, L_PIN_FUNC_0);
    (void)Liot_GpioInit(DEMO_TTS_SPI_SSN0_GPIO,
                        L_IO_OUTPUT,
                        L_IO_HIGH,
                        NULL);

    memset(&flash_cfg, 0, sizeof(flash_cfg));
    flash_cfg.spi_port = DEMO_TTS_EXFLASH_SPI_PORT;
    flash_cfg.base_addr = 0U;
    flash_cfg.total_size = DEMO_TTS_EXFLASH_TOTAL_SIZE;
    ret = liot_flash_init_ext(&flash_cfg);
    if (ret != 0) {
        liot_trace("tts exflash init failed: ret=%d", (int)ret);
        return -1;
    }
    liot_trace("tts exflash init ok: port=%u size=0x%x",
               (unsigned int)DEMO_TTS_EXFLASH_SPI_PORT,
               (unsigned int)DEMO_TTS_EXFLASH_TOTAL_SIZE);
    return 0;
}

/**
 * @brief Initialize audio codec/PA for TTS playback
 * @return L_AUD_ERR_SUCCESS on success, otherwise error code
 */
static Liot_AudErr_e demo_tts_audio_init(void)
{
    Liot_AudHwConfig_t cfg;
    Liot_AudErr_e ret;

    memset(&cfg, 0, sizeof(cfg));
    cfg.i2cNum = DEMO_TTS_AUDIO_I2C_NUM;
    cfg.i2sNum = DEMO_TTS_AUDIO_I2S_NUM;
    cfg.paGpioNum = DEMO_TTS_AUDIO_PA_GPIO;
    cfg.codecType = L_AUD_ES8311;
    cfg.channel = L_AUD_MONO_RIGHT;
    cfg.role = L_AUD_ROLE_SLAVE;
    cfg.mode = L_AUD_MODE_I2S;
    cfg.frameSize = L_AUD_FRAMESIZE_16_16;
    cfg.samples = L_AUD_08K_SAMPLES;

    (void)Liot_AonPowerCtl(true);
    (void)Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);
    liot_trace("tts audio init");
    ret = Liot_AudioInit(&cfg);
    if (ret != L_AUD_ERR_SUCCESS) {
        liot_trace("tts audio init failed: ret=%d", (int)ret);
        return ret;
    }
    (void)Liot_AudioSetVolume(DEMO_TTS_AUDIO_VOLUME);
    (void)Liot_AudioSetCodecVolume(DEMO_TTS_AUDIO_CODEC_VOLUME);
    liot_trace("tts audio init ok");
    return L_AUD_ERR_SUCCESS;
}

/**
 * @brief Log the first bytes of the TTS resource in external flash
 */
static void demo_tts_log_resource_head(void)
{
    uint8_t head[8] = {0};
    uint32_t offset = DEMO_TTS_EXFLASH_LNA - DEMO_TTS_EXFLASH_XIP_BASE;
    uint32_t ret;

    ret = liot_flash_read_ext(head, offset, sizeof(head));
    if (ret != 0U) {
        liot_trace("tts exflash head read failed: ret=%u",
                   (unsigned int)ret);
        return;
    }
    liot_trace("tts exflash head: %02x %02x %02x %02x %02x %02x %02x %02x",
               (unsigned int)head[0],
               (unsigned int)head[1],
               (unsigned int)head[2],
               (unsigned int)head[3],
               (unsigned int)head[4],
               (unsigned int)head[5],
               (unsigned int)head[6],
               (unsigned int)head[7]);
    if (head[0] != 0x49U || head[1] != 0x73U) {
        liot_trace("tts exflash resource invalid: check external flash burn");
    }
}

/**
 * @brief TTS resource read callback from external flash
 *
 * @param[in]  pParameter Resource base XIP address (0x80000000)
 * @param[out] pBuffer    Destination buffer
 * @param[in]  iPos       Read offset from resource start
 * @param[in]  nSize      Read length in bytes
 * @return true on success, false on failure
 */
static bool demo_tts_read_resource(void *pParameter,
                                   void *pBuffer,
                                   uint32_t iPos,
                                   uint32_t nSize)
{
    uint32_t base;
    uint32_t offset;
    uint32_t ret;

    if (pParameter == NULL || pBuffer == NULL || nSize == 0U) {
        return false;
    }
    base = (uint32_t)(uintptr_t)pParameter;
    if (base < DEMO_TTS_EXFLASH_XIP_BASE) {
        return false;
    }
    offset = (base - DEMO_TTS_EXFLASH_XIP_BASE) + iPos;
    if (offset > DEMO_TTS_EXFLASH_PART_SIZE ||
        nSize > (DEMO_TTS_EXFLASH_PART_SIZE - offset)) {
        liot_trace("tts exflash read out of range: off=0x%x size=%u",
                   (unsigned int)offset,
                   (unsigned int)nSize);
        return false;
    }
    ret = liot_flash_read_ext((uint8_t *)pBuffer, offset, nSize);
    if (ret != 0U) {
        liot_trace("tts exflash read failed: off=0x%x size=%u ret=%u",
                   (unsigned int)offset,
                   (unsigned int)nSize,
                   (unsigned int)ret);
        return false;
    }
    s_tts_resource_reads++;
    return true;
}

/**
 * @brief TTS audio output callback
 * @return 0 on success, -1 on playback failure
 */
static int demo_tts_output_cb(void *context,
                              int msg,
                              int ds,
                              int param2,
                              int dSize,
                              const void *dBuffer)
{
    Liot_AudErr_e ret;

    (void)context;
    (void)msg;
    (void)ds;
    (void)param2;
    if (dBuffer == NULL || dSize <= 0) {
        return 0;
    }
    s_tts_callback_chunks++;
    s_tts_callback_bytes += (uint32_t)dSize;
    ret = Liot_AudioPlay((uint8_t *)dBuffer, dSize);
    if (ret != L_AUD_ERR_SUCCESS) {
        s_tts_callback_errors++;
        liot_trace("tts audio play failed: ret=%d size=%d",
                   (int)ret,
                   dSize);
        return -1;
    }
    return 0;
}

/**
 * @brief Play silence before TTS to reduce PA pop noise
 * @return 0 on success, -1 on failure
 */
static int demo_tts_preroll(void)
{
    uint32_t total_bytes;
    uint32_t bytes_left;
    Liot_AudErr_e ret;

    total_bytes = (DEMO_TTS_SAMPLE_RATE_HZ *
                   DEMO_TTS_PCM_BYTES_PER_SAMPLE *
                   DEMO_TTS_PREROLL_MS) / 1000U;
    bytes_left = total_bytes;
    while (bytes_left > 0U) {
        uint32_t chunk = (bytes_left > DEMO_TTS_PREROLL_CHUNK_BYTES) ?
                         DEMO_TTS_PREROLL_CHUNK_BYTES : bytes_left;

        ret = Liot_AudioPlay(s_tts_preroll_zero, (int)chunk);
        if (ret != L_AUD_ERR_SUCCESS) {
            liot_trace("tts preroll failed: ret=%d", (int)ret);
            return -1;
        }
        bytes_left -= chunk;
    }
    liot_trace("tts preroll ok: ms=%u bytes=%u",
               (unsigned int)DEMO_TTS_PREROLL_MS,
               (unsigned int)total_bytes);
    return 0;
}

/**
 * @brief TTS external flash demo thread entry
 * @param[in] argv Thread argument (not used)
 */
void liot_tts_exflash_demo_thread(void *argv)
{
    liot_tts_errcode_e tts_ret;
    Liot_AudErr_e audio_ret;
    uint32_t text_len;

    (void)argv;
    liot_rtos_task_sleep_ms(DEMO_TTS_START_DELAY_MS);

    if (demo_tts_exflash_init() != 0) {
        liot_rtos_task_delete(NULL);
        return;
    }

    audio_ret = demo_tts_audio_init();
    if (audio_ret != L_AUD_ERR_SUCCESS) {
        liot_flash_deinit_ext();
        liot_rtos_task_delete(NULL);
        return;
    }

    liot_trace("tts exflash resource: lna=0x%08x part_size=0x%x",
               (unsigned int)DEMO_TTS_EXFLASH_LNA,
               (unsigned int)DEMO_TTS_EXFLASH_PART_SIZE);
    demo_tts_log_resource_head();

    liot_tts_set_resource((void *)(uintptr_t)DEMO_TTS_EXFLASH_LNA,
                          demo_tts_read_resource);
    tts_ret = liot_tts_engine_init(demo_tts_output_cb);
    if (tts_ret != LIOT_TTS_SUCCESS) {
        liot_trace("tts engine init failed: ret=%d", (int)tts_ret);
        (void)Liot_AudioDeInit();
        liot_flash_deinit_ext();
        liot_rtos_task_delete(NULL);
        return;
    }

    (void)liot_tts_set_config_param(LIOT_TTS_CONFIG_SPEED, 0);
    (void)liot_tts_set_config_param(LIOT_TTS_CONFIG_VOLUME, 50);
    (void)liot_tts_set_config_param(LIOT_TTS_CONFIG_ENCODING, LIOT_TTS_UTF8);

    if (demo_tts_preroll() != 0) {
        (void)liot_tts_end();
        (void)liot_tts_exit();
        (void)Liot_AudioDeInit();
        liot_flash_deinit_ext();
        liot_rtos_task_delete(NULL);
        return;
    }

    text_len = (uint32_t)strlen(s_tts_text);
    while (1) {
        s_tts_callback_chunks = 0U;
        s_tts_callback_bytes = 0U;
        s_tts_callback_errors = 0U;
        s_tts_resource_reads = 0U;

        liot_trace("tts exflash start: %s", s_tts_text);
        tts_ret = liot_tts_start(s_tts_text, (unsigned int)text_len);
        if (tts_ret == LIOT_TTS_SUCCESS) {
            audio_ret = Liot_AudioWaitPlayFinish(DEMO_TTS_PLAY_TIMEOUT_S);
            liot_trace("tts exflash done: wait=%d chunks=%u bytes=%u errors=%u reads=%u",
                       (int)audio_ret,
                       (unsigned int)s_tts_callback_chunks,
                       (unsigned int)s_tts_callback_bytes,
                       (unsigned int)s_tts_callback_errors,
                       (unsigned int)s_tts_resource_reads);
        } else {
            liot_trace("tts exflash start failed: ret=%d", (int)tts_ret);
        }
        liot_rtos_task_sleep_ms(DEMO_TTS_RETRY_DELAY_MS);
    }
}
