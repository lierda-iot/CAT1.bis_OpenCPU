#ifndef SALARY_PAGE_H
#define SALARY_PAGE_H

#ifdef __cplusplus
extern "C" {
#endif

/*
 * The salary calculator's pages: the settings screen with its keyboard and
 * rollers, and the earning screen with the coin burst.
 *
 * Moved out of demo/src/demo_salary_calculator in stage S4 step 2 - it is a
 * product page (the menu opens it, single-app mode boots into it, long-press
 * returns to the generated poster). What stays in demo/ is the coin audio and
 * the demo thread; the RTC/config/arithmetic half already lives in
 * app/src/services/salary (step 1).
 */
void salary_calculator_page_enter(void);
void salary_calculator_page_enter_async(void);
/* Drawer-mode leave: stop timers and drop the pages without loading a poster. */
void salary_calculator_page_stop(void);

#ifdef __cplusplus
}
#endif

#endif /* SALARY_PAGE_H */
