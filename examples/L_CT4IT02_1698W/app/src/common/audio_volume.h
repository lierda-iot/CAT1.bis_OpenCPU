/**
 * @file audio_volume.h
 * @brief Shared system user volume for MP3, Xiaozhi, Salary and Settings.
 *
 * The value is the one user-facing level (0..100). It is stored once and
 * applied to the codec/software volume only after an audio path reports that
 * its Liot_AudioInit() succeeded. Nothing here initializes the codec or takes
 * ownership of the codec; audio owners keep their existing lifecycle.
 */
#ifndef AUDIO_VOLUME_H
#define AUDIO_VOLUME_H

#include <stdbool.h>

#define APP_AUDIO_VOLUME_DEFAULT 70
#define APP_AUDIO_VOLUME_MAX 100
#define APP_AUDIO_VOLUME_HW_MAX 70

/** Map a user volume (0..100) to the safe hardware volume (0..70), -1 if invalid. */
static inline int app_audio_volume_hw_from_user(int user_volume)
{
    if (user_volume < 0 || user_volume > APP_AUDIO_VOLUME_MAX) {
        return -1;
    }
    return (user_volume * APP_AUDIO_VOLUME_HW_MAX + 50) / 100;
}

/** Current user volume, 0..100. */
int app_audio_volume_get_user(void);

/**
 * Save the user volume and, when an audio path is ready, apply it to both the
 * software and codec volume. Returns 0 on success, -1 on invalid input or a
 * hardware write failure.
 */
int app_audio_volume_set_user(int user_volume);

/**
 * Report that an audio owner's Liot_AudioInit() succeeded. Marks the hardware
 * as ready and applies the stored user volume. Idempotent.
 */
int app_audio_volume_audio_ready(void);

/** Apply the stored volume if the hardware is ready; stores only otherwise. */
int app_audio_volume_apply(void);

/** True after the first successful audio_ready() call. */
bool app_audio_volume_is_ready(void);

#endif /* AUDIO_VOLUME_H */
