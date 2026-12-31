/**
 * @file boot_splash_asset.c
 * @brief Embed the default GIF or static full frame verbatim in .rodata instead
 *        of rewriting it as a C array.
 *
 * The assembler resolves .incbin paths via `-Wa,-I$(TOP)`, so the paths below
 * are relative to the repository root. Another translation unit (splash or gif)
 * must reference the symbols, otherwise --gc-sections drops this section.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

__asm__(
    ".section .rodata.boot_splash,\"a\",%progbits\n"
    ".balign 4\n"
    ".global boot_splash_asset_data\n"
    "boot_splash_asset_data:\n"
#ifdef BOOT_SPLASH_ASSET
    ".incbin \"" BOOT_SPLASH_ASSET "\"\n"
#elif defined(BOOT_SPLASH_MODE_STATIC)
    ".incbin \"examples/L_CT4IT02_1698W/app/src/app_boot_splash/assets/lierda_logo_360x360.rgb565\"\n"
#else
    ".incbin \"examples/L_CT4IT02_1698W/app/src/app_boot_splash/assets/lierda_boot_360x360_30f.gif\"\n"
#endif
    ".global boot_splash_asset_end\n"
    "boot_splash_asset_end:\n"
    ".previous\n");
