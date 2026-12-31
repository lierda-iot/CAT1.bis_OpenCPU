/**
 * @file audio_volume.c
 * @brief Implementation of the shared system user volume.
 */
#include "audio_volume.h"

#include "liot_audio2.h"
#include "liot_log.h"

static volatile int s_user_volume = APP_AUDIO_VOLUME_DEFAULT;
static volatile bool s_audio_ready = false;

int app_audio_volume_get_user(void)
{
    return s_user_volume;
}

bool app_audio_volume_is_ready(void)
{
    return s_audio_ready;
}

int app_audio_volume_apply(void)
{
    int user_volume;
    int hw_volume;
    Liot_AudErr_e sw_ret;
    Liot_AudErr_e codec_ret;

    if (!s_audio_ready) {
        return 0;
    }

    user_volume = s_user_volume;
    hw_volume = app_audio_volume_hw_from_user(user_volume);
    if (hw_volume < 0) {
        return -1;
    }

    sw_ret = Liot_AudioSetVolume(hw_volume);
    codec_ret = Liot_AudioSetCodecVolume(hw_volume);
    liot_trace("[audio_volume] user=%d hw=%d sw=%d codec=%d\n",
               user_volume, hw_volume, (int)sw_ret, (int)codec_ret);
    return (sw_ret == L_AUD_ERR_SUCCESS && codec_ret == L_AUD_ERR_SUCCESS)
               ? 0
               : -1;
}

int app_audio_volume_set_user(int user_volume)
{
    if (user_volume < 0 || user_volume > APP_AUDIO_VOLUME_MAX) {
        return -1;
    }
    s_user_volume = user_volume;
    if (!s_audio_ready) {
        return 0;
    }
    return app_audio_volume_apply();
}

int app_audio_volume_audio_ready(void)
{
    s_audio_ready = true;
    return app_audio_volume_apply();
}
