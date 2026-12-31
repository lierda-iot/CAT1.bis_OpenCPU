/**
 * @file demo_audio_es8375.h
 * @brief Volume API of the ES8375 sound demo.
 *
 * The task entry is created by 0demo_main.c; AT+TONEVOL reaches these two
 * functions through demo_atcmd.c, the one AT table of the firmware.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

#ifndef DEMO_AUDIO_ES8375_H
#define DEMO_AUDIO_ES8375_H

/** Set the playback volume (0..100). Returns 0 on success, -1 when rejected. */
int demo_audio_tone_set_volume(int volume);

/** Return the current playback volume (0..100). */
int demo_audio_tone_get_volume(void);

#endif /* DEMO_AUDIO_ES8375_H */
