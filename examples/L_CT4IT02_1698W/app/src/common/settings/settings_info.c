/**
 * @file settings_info.c
 * @brief Device information reader for the Settings About page.
 */
#include "settings_info.h"

#include <stdio.h>
#include <string.h>

#include "liot_dev.h"

static void settings_copy_unavailable(char *dst, size_t dst_len)
{
    if (dst != NULL && dst_len > 0u) {
        (void)snprintf(dst, dst_len, "Unavailable");
    }
}

static void settings_copy_or_unavailable(char *dst, size_t dst_len,
                                         const char *src)
{
    if (dst == NULL || dst_len == 0u) {
        return;
    }
    if (src == NULL || src[0] == '\0') {
        settings_copy_unavailable(dst, dst_len);
        return;
    }
    (void)snprintf(dst, dst_len, "%s", src);
}

void settings_info_load(settings_info_t *out)
{
    char firmware[64];
    char subversion[48];
    char model[40];
    char product_id[40];

    if (out == NULL) {
        return;
    }
    memset(out, 0, sizeof(*out));

    settings_copy_or_unavailable(out->project, sizeof(out->project),
                                 APP_BUILD_PROJECT);
    (void)snprintf(out->build, sizeof(out->build), "%s %s",
                   APP_BUILD_GIT_SHORT, APP_BUILD_MODE);

    memset(firmware, 0, sizeof(firmware));
    memset(subversion, 0, sizeof(subversion));
    if (liot_dev_get_firmware_version(firmware, sizeof(firmware)) != 0) {
        firmware[0] = '\0';
    }
    if (liot_dev_get_firmware_subversion(subversion, sizeof(subversion)) != 0) {
        subversion[0] = '\0';
    }
    if (firmware[0] == '\0') {
        settings_copy_unavailable(out->version, sizeof(out->version));
    } else if (subversion[0] != '\0') {
        (void)snprintf(out->version, sizeof(out->version), "%s / %s",
                       firmware, subversion);
    } else {
        (void)snprintf(out->version, sizeof(out->version), "%s", firmware);
    }

    memset(model, 0, sizeof(model));
    memset(product_id, 0, sizeof(product_id));
    if (liot_dev_get_model(model, sizeof(model)) != 0) {
        model[0] = '\0';
    }
    if (liot_dev_get_product_id(product_id, sizeof(product_id)) != 0) {
        product_id[0] = '\0';
    }
    settings_copy_or_unavailable(out->product_id, sizeof(out->product_id),
                                 product_id);
    settings_copy_or_unavailable(out->module, sizeof(out->module),
                                 model[0] != '\0' ? model : product_id);

    memset(out->serial, 0, sizeof(out->serial));
    if (liot_dev_get_sn(out->serial, sizeof(out->serial), 0) != 0 ||
        out->serial[0] == '\0') {
        settings_copy_unavailable(out->serial, sizeof(out->serial));
    }

    memset(out->imei, 0, sizeof(out->imei));
    if (liot_dev_get_imei(out->imei, sizeof(out->imei), 0) != 0 ||
        out->imei[0] == '\0') {
        settings_copy_unavailable(out->imei, sizeof(out->imei));
    }
}
