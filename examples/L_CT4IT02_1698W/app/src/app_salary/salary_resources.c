/*
 * salary_resources.c - the salary calculator's own binary material.
 *
 * The coin sample used to be inlined by app_mp3/demo_mp3_resources.c, which made
 * an MP3-only image carry ~8.5 KB it never plays and left the symbols owned by a
 * project that does not use them. Each project embeds what is under its own
 * assets/ now: this file owns the coin sample, app_mp3 owns its two files.
 *
 * The assembler resolves .incbin paths via -Wa,-I$(TOP), so the paths below are
 * repository-relative - no leading ../, which would depend on the assembler's
 * working directory instead of the include path.
 */
__asm__(
    ".section .rodata\n"
    ".balign 4\n"
    ".global g_salary_coin_mp3_start\n"
    ".global g_salary_coin_mp3_end\n"
    "g_salary_coin_mp3_start:\n"
    ".incbin \"examples/L_CT4IT02_1698W/app/src/app_salary/assets/coin_burst_44k.mp3\"\n"
    "g_salary_coin_mp3_end:\n"
    ".balign 4\n"
);
