/**
 * @file demo_atcmd.h
 * @brief Public entry point of the demo-wide AT command table.
 *
 * @details
 * The OpenCPU SDK keeps exactly one AT table per firmware: a second
 * liot_atcmd_register() call replaces the whole table. This module owns that
 * single registration and exposes every demo command from one place. Each
 * command is compiled in only when both its demo and its HWDEMO_ATCMD_* switch
 * are enabled.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

#ifndef DEMO_ATCMD_H
#define DEMO_ATCMD_H

/**
 * @brief Register the one demo AT table and print the enabled command banners.
 *
 * Call once from user_main() before the demo tasks start. Safe to call only
 * when HWDEMO_ATCMD_EN is defined (the Makefile then also compiles this file).
 */
void demo_atcmd_init(void);

#endif /* DEMO_ATCMD_H */
