#ifndef SC7A20H_SERVICE_H
#define SC7A20H_SERVICE_H

/* ================= Structure definitions ================= */
/**
 * @brief Shake feature configuration structure
 */
typedef struct {
    uint8_t enable;     // Feature switch (0 = off, 1 = on)
    uint8_t level;      // Sensitivity threshold level (0-128); the actual threshold is level * 32 mg
    uint8_t times;      // Number of shakes required
    uint32_t timeout;   // Shake timeout (ms)
} sc7a20h_shake_config_t;

/**
 * @brief Click feature configuration structure
 */
typedef struct {
    uint8_t enable;     // Feature switch (0 = off, 1 = on)
    uint8_t level;      // Sensitivity threshold level (0-128); the actual threshold is level * 32 mg
    uint8_t times;      // Number of clicks (1-3)
} sc7a20h_click_config_t;

/* This enum defines the shake wake-up and shake interrupt events */
typedef enum {
    SC7A20H_SHAKE_WAKEUP = 0,
    SC7A20H_SHAKE_INTERRUPT,
    SC7A20H_SHAKE_EVENT_DEBUG,
    SC7A20H_SHAKE_EVENT_MAX
} sc7a20h_shake_event_E;


/* ================= Forward declarations ================= */
struct sc7a20h_dev_t;
typedef struct sc7a20h_dev_t sc7a20h_dev_t;

/**
 *  @brief Sensor service initialization interface
 */
void sc7a20h_sensor_init(void);


/**
 *  @brief Sensor service release interface
 */
void sc7a20h_sensor_release(void);

/**
 * @brief Get the sensor device pointer
 * @return Pointer to the sensor device structure
 */
sc7a20h_dev_t *get_sensor_device(void);

/**
 * @brief Set the shake feature state
 * @param enable Shake feature switch state (0 = off, 1 = on)
 */
void sc7a20h_sensor_set_shake_state(bool enable);

/**
 * @brief Set the shake feature configuration
 * @param event Shake event enum value
 * @param config Shake configuration structure
 */
void sc7a20h_sensor_set_shake_config(sc7a20h_shake_event_E event, const sc7a20h_shake_config_t *config);

/**
 * @brief Get the shake feature configuration
 * @param event Shake event enum value
 * @param config Pointer to the shake configuration structure that receives the configuration
 */
void sc7a20h_sensor_get_shake_config(sc7a20h_shake_event_E event, sc7a20h_shake_config_t *config);

/**
 * @brief Set the shake event
 * @param event Shake event enum value
 */
void sc7a20h_sensor_set_shake_event(sc7a20h_shake_event_E event);

/**
 * @brief Set the click feature state
 * @param enable Click feature switch state (0 = off, 1 = on)
 */
void sc7a20h_sensor_set_click_state(bool enable);

/**
 * @brief Set the click feature configuration
 * @param config Click configuration structure
 */
void sc7a20h_sensor_set_click_config(const sc7a20h_click_config_t *config);

/**
 * @brief Get the click feature configuration
 * @param config Pointer to the click configuration structure that receives the configuration
 */
void sc7a20h_sensor_get_click_config(sc7a20h_click_config_t *config);

#endif /* SC7A20H_SERVICE_H */
