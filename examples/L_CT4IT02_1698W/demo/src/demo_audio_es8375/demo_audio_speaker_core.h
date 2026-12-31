#ifndef DEMO_AUDIO_SPEAKER_CORE_H
#define DEMO_AUDIO_SPEAKER_CORE_H

#include <stdint.h>

/*
 * Pure contract for the 30 s speaker-performance stimulus.
 *
 * The source is the left channel of assets/21. 1KHzL-0dB-30s.wav
 * (44.1 kHz / 24-bit / stereo). The linked PCM is the board-native
 * 16 kHz / 16-bit / mono / s16le conversion; keeping the format here lets the
 * production integrity check and the host tests share one definition.
 */
#define DEMO_AUDIO_SPEAKER_SOURCE_RATE_HZ 44100u
#define DEMO_AUDIO_SPEAKER_SOURCE_BITS_PER_SAMPLE 24u
#define DEMO_AUDIO_SPEAKER_SOURCE_CHANNELS 2u
#define DEMO_AUDIO_SPEAKER_SOURCE_FRAMES 1323000u

#define DEMO_AUDIO_SPEAKER_SAMPLE_RATE_HZ 16000u
#define DEMO_AUDIO_SPEAKER_BITS_PER_SAMPLE 16u
#define DEMO_AUDIO_SPEAKER_CHANNELS 1u
#define DEMO_AUDIO_SPEAKER_BYTES_PER_SAMPLE (DEMO_AUDIO_SPEAKER_BITS_PER_SAMPLE / 8u)
#define DEMO_AUDIO_SPEAKER_DURATION_MS 30000u
#define DEMO_AUDIO_SPEAKER_FRAMES \
    (DEMO_AUDIO_SPEAKER_SAMPLE_RATE_HZ * (DEMO_AUDIO_SPEAKER_DURATION_MS / 1000u))
#define DEMO_AUDIO_SPEAKER_PCM_BYTES \
    (DEMO_AUDIO_SPEAKER_FRAMES * DEMO_AUDIO_SPEAKER_CHANNELS * \
     DEMO_AUDIO_SPEAKER_BYTES_PER_SAMPLE)

static inline int demo_audio_speaker_pcm_len_valid(int bytes)
{
    return bytes == (int)DEMO_AUDIO_SPEAKER_PCM_BYTES;
}

/* Wrap-safe elapsed time between two liot_rtos_get_system_tick() values. */
static inline uint32_t demo_audio_speaker_elapsed_ms(uint32_t start, uint32_t now)
{
    return (uint32_t)(now - start);
}

#endif /* DEMO_AUDIO_SPEAKER_CORE_H */
