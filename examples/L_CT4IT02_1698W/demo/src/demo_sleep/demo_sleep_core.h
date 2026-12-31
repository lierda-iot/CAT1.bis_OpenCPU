/**
 * @file demo_sleep_core.h
 * @brief Pure-logic seam for the sleep / low-power demo (host-testable).
 *
 * @details
 * Only decisions that can run off-target live here: mode validation, wake-timer
 * second validation, sleep-state bookkeeping, boot wake-up planning and status
 * string formatting. This file includes **no liot_* header at all**, so it can be
 * compiled and unit-tested on the host (see test/, Unity based, sub-second).
 * The firmware side (demo_sleep.c) is a thin shim: read SDK state, call
 * Liot_SleepSetMode, print a log line.
 *
 * Why the logic is split out:
 *   - Misjudging "which source woke us up, should we sleep again right away"
 *     shows up as a module that either never sleeps or never comes back from
 *     deep sleep. Debugging that on hardware is expensive, so the decision is
 *     pinned down by host tests instead;
 *   - The mode numbering (0/1/2) exists twice - in the SDK header and in this
 *     demo. demo_sleep.c carries a compile-time assertion that both agree; the
 *     core only ever uses its own enum.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-04
 * @version 1.0
 */

#ifndef DEMO_SLEEP_CORE_H
#define DEMO_SLEEP_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* =========================================================================
 * Sleep depth
 *
 * The numbering must match the SDK's liot_sleep_mode_type_e
 * (NORMAL / LOW / DEEP_LOW = 0 / 1 / 2). That agreement is not a convention:
 * demo_sleep.c asserts it at compile time, because handing LOW down as DEEP_LOW
 * means RAM loses power and the program restarts.
 * ========================================================================= */

typedef enum {
    DEMO_SLEEP_MODE_NORMAL = 0,   /**< Awake: full power, peripherals, AT and network up */
    DEMO_SLEEP_MODE_LOW = 1,      /**< Light sleep: peripherals off, AON output kept, RAM retained */
    DEMO_SLEEP_MODE_DEEP_LOW = 2, /**< Deep sleep: RAM loses power, wake-up behaves like a reboot */
    DEMO_SLEEP_MODE_MAX           /**< Number of modes (invalid-value sentinel) */
} demo_sleep_mode_t;

/** Generic result code: 0 = changed / positive = nothing to do / negative = error */
typedef enum {
    DEMO_SLEEP_OK = 0,          /**< State really changed */
    DEMO_SLEEP_NOOP = 1,        /**< Legal but unchanged (same value set twice) */
    DEMO_SLEEP_ERR_PARAM = -1,  /**< Invalid parameter (NULL / out of range / undefined enum) */
    DEMO_SLEEP_ERR_BUFFER = -2  /**< Output buffer too small */
} demo_sleep_rc_t;

/* =========================================================================
 * Wake-up source
 *
 * Order follows the SDK's liot_wakeup_src_e. UNKNOWN is this demo's own
 * fallback and is treated as "not a cold boot": an extra wake-up log line is
 * cheap, silently going back to sleep is not.
 * ========================================================================= */

typedef enum {
    DEMO_SLEEP_WAKE_POR = 0,    /**< Power-on / cold boot */
    DEMO_SLEEP_WAKE_RTC = 1,    /**< RTC timer wake-up (this demo's wake timer lands here) */
    DEMO_SLEEP_WAKE_PAD = 2,    /**< Wake-up pad / GPIO wake-up */
    DEMO_SLEEP_WAKE_LPUART = 3, /**< Low-power UART wake-up (data on the serial port) */
    DEMO_SLEEP_WAKE_LPUSB = 4,  /**< Low-power USB wake-up */
    DEMO_SLEEP_WAKE_PWRKEY = 5, /**< Power-key wake-up */
    DEMO_SLEEP_WAKE_CHARG = 6,  /**< Charger-insert wake-up */
    DEMO_SLEEP_WAKE_T3412 = 7,  /**< PSM T3412 timer wake-up */
    DEMO_SLEEP_WAKE_UNKNOWN = 8,
    DEMO_SLEEP_WAKE_MAX
} demo_sleep_wake_src_t;

/* =========================================================================
 * Wake timer
 *
 * 0 seconds means "timer not used"; anything else must sit inside [MIN, MAX].
 * The 3600 s ceiling is deliberately conservative: the real AON timer range
 * (and whether flash takes part) needs measurement, and a range that cannot
 * lock the tester out of the board is the right default.
 * ========================================================================= */

#define DEMO_SLEEP_TIMER_SEC_MIN 1u
#define DEMO_SLEEP_TIMER_SEC_MAX 3600u

/** Sentinel for "no timer id available" (SDK timer ids start at 0, so -1 is never valid) */
#define DEMO_SLEEP_TIMER_ID_NONE (-1)

/* =========================================================================
 * Runtime state
 * ========================================================================= */

/**
 * @brief Demo runtime state.
 *
 * `mode` is the configured sleep depth (set over AT or from the compile-time
 * default) and is not necessarily what is currently in effect. `prev_mode` is
 * the value before the last change and only exists so a live session stays
 * traceable when it is queried.
 */
typedef struct {
    demo_sleep_mode_t mode;      /**< Configured sleep depth */
    demo_sleep_mode_t prev_mode; /**< Sleep depth before the last change */
    uint32_t timer_sec;          /**< Armed wake-timer seconds, 0 = not armed */
    uint32_t wake_count;         /**< Timer wake-ups since this power-on */
} demo_sleep_state_t;

/** Boot input: who woke us up, and what is configured */
typedef struct {
    demo_sleep_wake_src_t wake_src;  /**< Mapped result of liot_get_wakeup_src() */
    int32_t timer_id;                /**< Waking timer id, DEMO_SLEEP_TIMER_ID_NONE when unknown */
    demo_sleep_mode_t mode;          /**< Configured sleep depth */
    uint32_t boot_autostart_sec;     /**< Autostart seconds at boot, 0 = stay awake and wait for AT */
} demo_sleep_boot_in_t;

/** Boot plan: the "sleep now or not, how deep, arm the timer or not" answer for the shim */
typedef struct {
    demo_sleep_mode_t mode; /**< Mode to program this time */
    bool apply_mode;        /**< Whether Liot_SleepSetMode should really be called */
    bool arm_timer;         /**< Whether the wake timer should be armed */
    uint32_t timer_sec;     /**< Seconds to use when arm_timer is true */
    bool report_wake;       /**< Whether to log this as a wake-up and stay awake */
} demo_sleep_plan_t;

/* =========================================================================
 * Query / validate
 * ========================================================================= */

/** Readable mode name: "normal" / "low" / "deep_low" / "invalid" */
const char *demo_sleep_mode_name(demo_sleep_mode_t mode);

/** Whether the mode number is inside [NORMAL, DEEP_LOW] */
bool demo_sleep_mode_valid(demo_sleep_mode_t mode);

/** Parse an integer into a mode; out of range returns false and leaves *out untouched */
bool demo_sleep_mode_parse(int32_t value, demo_sleep_mode_t *out);

/** Whether this is deep sleep (RAM loses power, wake-up equals a reboot) */
bool demo_sleep_mode_is_deep(demo_sleep_mode_t mode);

/** Whether the wake-timer seconds are legal: 0 (unused) or [MIN, MAX] */
bool demo_sleep_timer_sec_valid(uint32_t sec);

/** Readable wake-source name (unknown / out of range both return "unknown") */
const char *demo_sleep_wake_name(demo_sleep_wake_src_t src);

/** Whether the wake source is inside [POR, UNKNOWN] */
bool demo_sleep_wake_src_valid(demo_sleep_wake_src_t src);

/* =========================================================================
 * State bookkeeping
 * ========================================================================= */

/** Reset to "normal mode, no timer, zero wake-ups"; NULL safe */
void demo_sleep_state_init(demo_sleep_state_t *st);

/**
 * @brief Set the configured sleep depth.
 * @return DEMO_SLEEP_OK (changed) / DEMO_SLEEP_NOOP (same value) / DEMO_SLEEP_ERR_PARAM
 *
 * Same value returns NOOP rather than OK so the AT layer can tell "the user
 * really changed something" from "sent twice": a repeat must not cost an extra
 * SDK call and an extra log line.
 */
demo_sleep_rc_t demo_sleep_state_set_mode(demo_sleep_state_t *st,
                                          demo_sleep_mode_t mode);

/**
 * @brief Arm / clear the wake-timer seconds (0 = clear).
 * @return DEMO_SLEEP_OK (changed) / DEMO_SLEEP_NOOP (same value) / DEMO_SLEEP_ERR_PARAM
 */
demo_sleep_rc_t demo_sleep_state_arm(demo_sleep_state_t *st, uint32_t sec);

/** Record one timer wake-up (counter + 1); NULL safe */
void demo_sleep_state_note_wake(demo_sleep_state_t *st);

/* =========================================================================
 * Boot decision
 * ========================================================================= */

/**
 * @brief Derive the boot plan from the wake source and the configuration.
 *
 * Rules (each one is covered by a case under test/):
 *   1. Wake source is POR (cold boot):
 *      - autostart seconds == 0 -> stay awake, arm nothing (wait for AT; the
 *        friendliest behaviour for a first test run)
 *      - autostart seconds  > 0 -> arm the timer first, then enter the
 *        configured mode
 *   2. Wake source is not POR: we were just woken up (in deep sleep RAM lost
 *      power and the program ran from the top again). Never go back to sleep
 *      automatically here - always return to NORMAL and set report_wake so the
 *      session can prove that a wake-up actually happened.
 *
 * @return DEMO_SLEEP_OK / DEMO_SLEEP_ERR_PARAM (NULL, bad enum, seconds out of range)
 */
demo_sleep_rc_t demo_sleep_boot_plan(const demo_sleep_boot_in_t *in,
                                     demo_sleep_plan_t *out);

/* =========================================================================
 * Peripheral quiesce plan
 *
 * Before entering sleep this demo switches the board peripherals off, because
 * the chips around the module keep drawing current even while the module itself
 * sleeps. Which of them to touch is a bit mask (one bit per step), so a tester
 * can isolate the contribution of a single peripheral with one AT command
 * instead of a rebuild.
 *
 * The enum order *is* the execution order, and it matters:
 *   - devices must be powered down over their own bus, so the 3.3 V rail may
 *     only be cut last (step RAIL3V3);
 *   - the audio codec and the accelerometer share I2C port 0, so the codec is
 *     released (AUDIO) before the accelerometer step touches that bus;
 *   - the optional rail step always lowers the AON rail LDOAON33_EN (L_GPIO_25);
 *     the main rail LDO33_EN (L_GPIO_27) is cut too only when AT+SLPAON=1 asks.
 *
 * Board facts behind each step, all from this repository's own demos:
 *   audio    - demo_audio_es8375 / the MP3 player / the Xiaozhi assistant:
 *              codec on I2C port 0, fed by L_GPIO_25 (AON_3V3) + L_GPIO_27 (main 3V3);
 *   gsensor  - pinmap.h SDA 38 / SCL 39, sc7a20h_hal_cfg.c I2C port 0;
 *   extflash - demo_extflash_mgr.c: CS pad 64 = L_GPIO_12, same rails;
 *   lcd      - demo_boot_splash_panel.c / demo_lcd.c: backlight module pin 100 on
 *              PWM0, panel reset module pin 78, same rails;
 *   batadc   - pinmap.h BAT_ADC_EN: module pin 25 = pad 51 = L_GPIO_26;
 *   rail3v3  - lower L_GPIO_25 (AON_3V3 / LDOAON33_EN); L_GPIO_27 (main 3V3 /
 *              LDO33_EN) stays high unless AT+SLPAON=1. The control-pin mapping
 *              was corrected by the user 2026-12-22.
 * ========================================================================= */

typedef enum {
    DEMO_SLEEP_PWR_AUDIO = 0,   /**< ES8375 codec: Liot_AudioDeInit() (shares I2C port 0) */
    DEMO_SLEEP_PWR_GSENSOR,     /**< SC7A20H accelerometer: CTRL1=0 (power down) + release I2C */
    DEMO_SLEEP_PWR_EXTFLASH,    /**< External flash: liot_flash_deinit_ext() releases the bus */
    DEMO_SLEEP_PWR_LCD,         /**< LCD: backlight PWM off, backlight pin low, panel reset low */
    DEMO_SLEEP_PWR_BAT_ADC,     /**< Battery divider switch low (module pin 25, open = no leakage) */
    DEMO_SLEEP_PWR_RAIL3V3,     /**< AON rail (L_GPIO_25) low; main 3V3 (L_GPIO_27) stays high */
    DEMO_SLEEP_PWR_MAX
} demo_sleep_pwr_step_t;

/** Bit mask helpers: one bit per step, bit index == step value */
#define DEMO_SLEEP_PWR_BIT(step) ((unsigned)1u << (unsigned)(step))
#define DEMO_SLEEP_PWR_ALL_MASK \
    (((unsigned)1u << (unsigned)DEMO_SLEEP_PWR_MAX) - (unsigned)1u)
/** Everything except the 3.3 V rail: the sane default, it keeps AT alive */
#define DEMO_SLEEP_PWR_DEFAULT_MASK \
    (DEMO_SLEEP_PWR_ALL_MASK & ~DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_RAIL3V3))

/** Readable step name: "audio" / "gsensor" / "extflash" / "lcd" / "batadc" / "rail3v3" / "invalid" */
const char *demo_sleep_pwr_step_name(demo_sleep_pwr_step_t step);

/** Whether the step number is inside [AUDIO, RAIL3V3] */
bool demo_sleep_pwr_step_valid(demo_sleep_pwr_step_t step);

/** Whether the mask has no bit outside [0, MAX) */
bool demo_sleep_pwr_mask_valid(unsigned mask);

/** Whether one step is enabled in the mask; false for an invalid step */
bool demo_sleep_pwr_mask_has(unsigned mask, demo_sleep_pwr_step_t step);

/**
 * @brief Which rail actions a single rail3v3 step may take.
 *
 * The hardware mapping lives in demo_sleep_periph.c. This pure decision keeps
 * the legacy combinations and the DEEP_LOW constraints testable on the host.
 */
typedef struct {
    bool lower_main_3v3; /**< Drive LDO33_EN (L_GPIO_27) low */
    bool lower_aon_3v3;  /**< Drive LDOAON33_EN (L_GPIO_25) low */
    bool aon_power_off;  /**< Call Liot_AonPowerCtl(false) */
} demo_sleep_pwr_rail_decision_t;

/**
 * @brief Decide the rail actions for the pending sleep target.
 * @param main_cut   AT+SLPAON lever: true = cut the main 3V3 rail
 * @param keep_aon33 AT+SLPKEEPAON lever: true = keep AON_3V3 high in SLEEP1
 * @param deep_target Whether the pending sleep is DEEP_LOW
 * @return Rail actions. DEEP_LOW always uses the legacy result: main stays
 *         high, AON is cut and Liot_AonPowerCtl(false) is still called.
 */
demo_sleep_pwr_rail_decision_t demo_sleep_pwr_rail_decision(bool main_cut,
                                                             bool keep_aon33,
                                                             bool deep_target);

/**
 * @brief Expand a mask into the ordered step list to execute.
 * @param[out] out Caller-owned array of at least `cap` entries
 * @param[in]  cap Capacity of `out`, must be >= the number of enabled steps
 * @return Number of steps written (0 is legal: everything disabled),
 *         DEMO_SLEEP_ERR_PARAM on a bad mask / NULL, DEMO_SLEEP_ERR_BUFFER if `cap` is too small
 *
 * Expanding here (instead of walking bits in the shim) keeps the ordering rule
 * on the host-tested side: a mask can never produce the rail cut before the
 * device power-downs.
 */
int demo_sleep_pwr_plan(unsigned mask, demo_sleep_pwr_step_t *out, size_t cap);

/**
 * @brief Format the mask as "mask=%u,audio=%u,gsensor=%u,extflash=%u,lcd=%u,batadc=%u,rail=%u".
 * @return Bytes written excluding the terminator, negative on bad args / short buffer
 *
 * Every field is printed as a 0/1 flag instead of one hex number, because the AT
 * reply is meant to be readable without opening this header.
 */
/** Worst-case "mask=63,audio=1,...,rail=1" string is 58 bytes; 80 leaves headroom */
#define DEMO_SLEEP_PWR_TEXT_MAX 80u

int demo_sleep_format_pwr(unsigned mask, char *out, size_t cap);

/* =========================================================================
 * Formatting (AT reply text; pure functions, no global state)
 * ========================================================================= */

/**
 * @brief Format the status string "mode=%u,sec=%u,wake=%u,prev=%u".
 * @return Bytes written excluding the terminator; negative on bad args or a short buffer
 */
int demo_sleep_format_status(const demo_sleep_state_t *st, char *out, size_t cap);

/** Format the mode range "(0-2)"; returns bytes written or a negative value */
int demo_sleep_format_mode_range(char *out, size_t cap);

/** Format the timer-seconds range "(0,1-3600)"; returns bytes written or a negative value */
int demo_sleep_format_timer_range(char *out, size_t cap);

#ifdef __cplusplus
}
#endif

#endif /* DEMO_SLEEP_CORE_H */
