/*
 * Audio shims.
 *
 * The salary page plays a coin sound when the value changes.  There is no codec
 * and no audio path on the host, so every entry point reports "not supported"
 * and returns immediately: the page then takes its silent branch and the frames
 * stay deterministic.  Faking success would make the page wait on a play that
 * never finishes.
 */
#include <stdint.h>

#include "liot_audio2.h"

Liot_AudErr_e Liot_AudioInit(Liot_AudHwConfig_t *config)
{
    (void)config;
    return L_AUD_ERR_NO_SUPPORT;
}

Liot_AudErr_e Liot_AudioSetCodecVolume(int Volume)
{
    (void)Volume;
    return L_AUD_ERR_NO_SUPPORT;
}

Liot_AudErr_e Liot_AudioSetVolume(int Volume)
{
    (void)Volume;
    return L_AUD_ERR_NO_SUPPORT;
}

Liot_AudErr_e Liot_AudioSetMicVolume(uint8_t micGain, int micVolume)
{
    (void)micGain;
    (void)micVolume;
    return L_AUD_ERR_NO_SUPPORT;
}

/* The sound meter samples the microphone in a loop. There is no microphone on the
 * host, so the call fails the way an absent codec would: the page still builds and
 * paints (the meter reads zero), which is what the simulator is for. */
Liot_AudErr_e Liot_AudioRecord(uint8_t *data, int datalen)
{
    (void)data;
    (void)datalen;
    return L_AUD_ERR_NO_SUPPORT;
}

/* Raw PCM: same convention as the rest of this file - no codec on the host, so report
 * not-supported and let the page take its silent branch. Returning success here would make
 * a page wait for a playback that never finishes, and the frames would stop being
 * deterministic - which is the opposite of what a baseline needs. */
Liot_AudErr_e Liot_AudioPlay(uint8_t *data, int datalen)
{
    (void)data;
    (void)datalen;
    return L_AUD_ERR_NO_SUPPORT;
}

Liot_AudErr_e Liot_AudioPlayPause(void)
{
    return L_AUD_ERR_NO_SUPPORT;
}

Liot_AudErr_e Liot_AudioPlayResume(void)
{
    return L_AUD_ERR_NO_SUPPORT;
}

Liot_AudErr_e Liot_AudioWaitPlayFinish(int timeout)
{
    (void)timeout;
    return L_AUD_ERR_NO_SUPPORT;
}

Liot_AudErr_e Liot_AudioStop(void)
{
    return L_AUD_ERR_NO_SUPPORT;
}

Liot_AudErr_e Liot_AudioPlayMp3File(char *fileName)
{
    (void)fileName;
    return L_AUD_ERR_NO_SUPPORT;
}

Liot_AudErr_e Liot_AudioPlayMp3(uint8_t *data, int datalen)
{
    (void)data;
    (void)datalen;
    return L_AUD_ERR_NO_SUPPORT;
}

Liot_AudErr_e Liot_AudioMp3StreamStart(void)
{
    return L_AUD_ERR_NO_SUPPORT;
}

Liot_AudErr_e Liot_AudioMp3StreamPlay(uint8_t *data, int datalen)
{
    (void)data;
    (void)datalen;
    return L_AUD_ERR_NO_SUPPORT;
}

Liot_AudErr_e Liot_AudioMp3StreamStop(void)
{
    return L_AUD_ERR_NO_SUPPORT;
}

/*
 * demo_mp3_resources.c embeds the coin sample and the player's own track and
 * cover with .incbin, exporting four labels; the pages derive lengths from the
 * differences.  The host has no audio path, so the payloads are empty: same
 * symbols, zero bytes, and playback stops at the NO_SUPPORT answers above.
 */
const uint8_t g_salary_coin_mp3_start[] = {0};
const uint8_t g_salary_coin_mp3_end[] = {0};
const uint8_t g_demo_mp3_because_mp3_start[] = {0};
const uint8_t g_demo_mp3_because_mp3_end[] = {0};
const uint8_t g_demo_mp3_because_cover_start[] = {0};
const uint8_t g_demo_mp3_because_cover_end[] = {0};
