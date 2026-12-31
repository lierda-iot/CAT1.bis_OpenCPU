/**
 * @file explore_page.h
 * @brief Explore page: a static QR code for the public repository.
 */
#ifndef EXPLORE_PAGE_H
#define EXPLORE_PAGE_H

/* The QR content is fixed at compile time.  Keep the exact case, underscore
   and lack of a trailing slash: this is the public repository URL. */
#define EXPLORE_QR_URL "https://github.com/lierda-iot/CAT1.bis_OpenCPU"

void explore_page_enter(void);
void explore_page_enter_async(void);
void explore_page_leave(void);

#endif /* EXPLORE_PAGE_H */
