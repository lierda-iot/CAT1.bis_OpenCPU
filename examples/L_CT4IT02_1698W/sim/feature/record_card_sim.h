/**
 * @file record_card_sim.h
 * @brief Simulator-only entry point for the record card page.
 */
#ifndef RECORD_CARD_SIM_H
#define RECORD_CARD_SIM_H

#ifdef __cplusplus
extern "C" {
#endif

void record_card_service_thread(void *argv);

#ifdef __cplusplus
}
#endif

#endif /* RECORD_CARD_SIM_H */
