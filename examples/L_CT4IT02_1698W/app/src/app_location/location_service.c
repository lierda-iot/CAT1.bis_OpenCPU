/**
 * @file location_service.c
 * @brief The location service: GNSS source, data call, AGNSS, reverse geocode.
 *
 * Split out of demo/src/demo_location/demo_location.c, which used to hold this
 * and the page in one file behind one context struct that both sides wrote.
 * The bodies below are the originals; what changed is ownership:
 *
 *   - the network, the request task and the last result are private here;
 *   - the page polls take_network_result() / take_result() from its own timer,
 *     which is what the old shared flags did, except taking one now clears it;
 *   - the request reads the fix itself (source_get) instead of copying whatever
 *     the page happened to refresh last - same value, one second fresher at
 *     worst, and it removes the last piece of state the page and the task both
 *     touched.
 */
#include "location_service.h"

#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "cJSON.h"
#include "liot_datacall.h"
#include "liot_http.h"
#include "liot_log.h"
#include "liot_os.h"
#include "liot_sockets.h"

#include "agnss_config.h"
#include "location_core_utils.h"
#ifdef HWDEMO_GNSS_EN
#include "gnss_service.h"
#endif

#define LOCATION_TASK_STACK       (8 * 1024)
#define LOCATION_RESPONSE_SIZE    2048
#define LOCATION_HTTP_TIMEOUT_MS  30000
#define LOCATION_REGISTER_RETRIES  5
#define LOCATION_API_URL          "https://ai.iwg.senthink.com/api/reverse-geocode"
#define AGNSS_RESPONSE_SIZE          8192
#define AGNSS_FIX_TIMEOUT_MS         60000
#define AGNSS_SOCKET_HEADER_SIZE      2048
#define AGNSS_REQUEST_BODY \
    "[{\"rtAssistance\":{\"format\":\"rtcm\",\"msgs\":[\"GPS:1NAF\",\"BDS:2NAF\"]}}]"

typedef struct {
    char response[LOCATION_RESPONSE_SIZE];
    int response_len;
    int http_status;
    int event_type;
    int event_result;
    volatile bool done;
    volatile bool closed;
} location_http_ctx_t;

static char g_description[LOCATION_DESC_SIZE];
static int g_request_result;
static volatile bool g_result_pending;
static volatile bool g_request_active;
static liot_task_t g_request_task;
static uint32_t g_generation;
static bool g_network_ready;
static volatile bool g_network_result_pending;
static int g_network_result;
static bool g_bg_started;

/* ------------------------------------------------------------- fix source */

bool location_service_source_get(location_fix_t *fix)
{
    if (fix == NULL) return false;
#ifdef HWDEMO_GNSS_EN
    if (!gnss_service_get_location(&fix->latitude_e7, &fix->longitude_e7)) {
        fix->valid = false;
        return false;
    }
#else
    fix->latitude_e7 = 302741500;   /* 30.2741500 N */
    fix->longitude_e7 = 1201551000; /* 120.1551000 E */
#endif
    fix->accuracy_m = 15;
    fix->valid = true;
    return true;
}

/* ------------------------------------------------------------------- HTTP */

static int location_http_write(liot_http_client_t *client, void *argument,
                               char *data, int size, unsigned char end)
{
    location_http_ctx_t *ctx = (location_http_ctx_t *)argument;
    int available;
    (void)client;
    (void)end;
    if (ctx == NULL || data == NULL || size <= 0) return 0;
    available = (int)sizeof(ctx->response) - 1 - ctx->response_len;
    if (size > available) size = available;
    if (size > 0) {
        memcpy(ctx->response + ctx->response_len, data, (size_t)size);
        ctx->response_len += size;
        ctx->response[ctx->response_len] = '\0';
    }
    return size;
}

static void location_http_event(liot_http_client_t *client, int event,
                                int event_code, void *argument)
{
    location_http_ctx_t *ctx = (location_http_ctx_t *)argument;
    if (ctx == NULL) return;
    ctx->event_type = event;
    liot_trace("%s HTTP callback type=%d code=0x%x\n", LOCATION_LOG_PREFIX,
               event, event_code);
    switch (event) {
    case LIOT_HTTPC_RESPONSE_STATUS:
        if (event_code == LIOT_HTTPC_SUCCESS) {
            liot_httpc_getinfo(client, LIOT_HTTPC_STATUS_CODE, &ctx->http_status);
        }
        break;
    case LIOT_HTTPC_RESPONSE_COMPLETE:
    case LIOT_HTTPC_RESPONSE_TIMEOUT:
        ctx->event_result = event_code;
        ctx->done = true;
        break;
    case LIOT_HTTPC_SESSION_OPEN:
        if (event_code != LIOT_HTTPC_SUCCESS) {
            ctx->event_result = event_code;
            ctx->done = true;
        }
        break;
    case LIOT_HTTPC_SESSION_CLOSE:
        ctx->closed = true;
        break;
    default:
        break;
    }
}

/* ------------------------------------------------------------------ AGNSS */

static int agnss_socket_send_all(int socket_fd, const uint8_t *data, int size)
{
    int offset = 0;

    while (offset < size) {
        int sent = lwip_send(socket_fd, data + offset, (size_t)(size - offset), 0);
        if (sent <= 0) return -1;
        offset += sent;
    }
    return offset;
}

int location_service_agnss_download_and_inject(void)
{
#ifdef HWDEMO_GNSS_EN
    struct addrinfo hints;
    struct addrinfo *addresses = NULL;
    struct addrinfo *address;
    struct timeval timeout;
    uint8_t *rtcm = NULL;
    char *header = NULL;
    char request[768];
    char *header_end;
    char *content_length_text;
    int socket_fd = -1;
    int request_len;
    int header_len = 0;
    int rtcm_len = 0;
    int content_length = -1;
    int http_status = 0;
    int result = -30;
    int ret;
    int waited;
    uint32_t gen = g_generation;

    memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    ret = lwip_getaddrinfowithcid(DEMO_AGNSS_HOST, "80", &hints,
                                  &addresses, 1);
    liot_trace("%s AGNSS socket DNS ret=%d addresses=%p\n",
               LOCATION_LOG_PREFIX, ret, addresses);
    if (ret != 0 || addresses == NULL) return -31;

    for (address = addresses; address != NULL; address = address->ai_next) {
        socket_fd = lwip_socket(address->ai_family, address->ai_socktype,
                                address->ai_protocol);
        if (socket_fd < 0) continue;
        timeout.tv_sec = 30;
        timeout.tv_usec = 0;
        lwip_setsockopt(socket_fd, SOL_SOCKET, SO_RCVTIMEO,
                        &timeout, sizeof(timeout));
        lwip_setsockopt(socket_fd, SOL_SOCKET, SO_SNDTIMEO,
                        &timeout, sizeof(timeout));
        ret = lwip_connect(socket_fd, address->ai_addr, address->ai_addrlen);
        liot_trace("%s AGNSS socket connect fd=%d ret=%d errno=%d\n",
                   LOCATION_LOG_PREFIX, socket_fd, ret, errno);
        if (ret == 0) break;
        lwip_close(socket_fd);
        socket_fd = -1;
    }
    lwip_freeaddrinfo(addresses);
    addresses = NULL;
    if (socket_fd < 0) return -32;

    request_len = snprintf(
        request, sizeof(request),
        "POST %s HTTP/1.1\r\n"
        "Host: %s\r\n"
        "Authorization: RXN-BASIC cId=%s,mId=%s,pw=%s\r\n"
        "Content-Type: application/json\r\n"
        "Accept: application/octet-stream\r\n"
        "Content-Length: %u\r\n"
        "Connection: close\r\n\r\n%s",
        DEMO_AGNSS_PATH, DEMO_AGNSS_HOST, DEMO_AGNSS_CID,
        DEMO_AGNSS_MID, DEMO_AGNSS_PASSWORD,
        (unsigned int)strlen(AGNSS_REQUEST_BODY), AGNSS_REQUEST_BODY);
    if (request_len <= 0 || request_len >= (int)sizeof(request)) {
        result = -33;
        goto cleanup;
    }
    ret = agnss_socket_send_all(socket_fd, (const uint8_t *)request,
                                request_len);
    liot_trace("%s AGNSS socket request sent=%d/%d\n",
               LOCATION_LOG_PREFIX, ret, request_len);
    if (ret != request_len) {
        result = -34;
        goto cleanup;
    }

    rtcm = liot_rtos_malloc(AGNSS_RESPONSE_SIZE);
    header = liot_rtos_malloc(AGNSS_SOCKET_HEADER_SIZE);
    if (rtcm == NULL || header == NULL) {
        result = -35;
        goto cleanup;
    }
    while (header_len < AGNSS_SOCKET_HEADER_SIZE - 1) {
        ret = lwip_recv(socket_fd, header + header_len,
                        (size_t)(AGNSS_SOCKET_HEADER_SIZE - 1 - header_len), 0);
        if (ret <= 0) {
            result = -36;
            goto cleanup;
        }
        header_len += ret;
        header[header_len] = '\0';
        header_end = strstr(header, "\r\n\r\n");
        if (header_end != NULL) {
            int body_in_buffer;
            int header_bytes = (int)(header_end + 4 - header);

            sscanf(header, "HTTP/%*s %d", &http_status);
            content_length_text = strstr(header, "Content-Length:");
            if (content_length_text != NULL) {
                sscanf(content_length_text, "Content-Length: %d", &content_length);
            }
            body_in_buffer = header_len - header_bytes;
            if (body_in_buffer > AGNSS_RESPONSE_SIZE) body_in_buffer = AGNSS_RESPONSE_SIZE;
            if (body_in_buffer > 0) {
                memcpy(rtcm, header + header_bytes, (size_t)body_in_buffer);
                rtcm_len = body_in_buffer;
            }
            break;
        }
    }
    liot_trace("%s AGNSS socket HTTP status=%d content_length=%d initial_body=%d\n",
               LOCATION_LOG_PREFIX, http_status, content_length, rtcm_len);
    if (http_status != 200 || content_length <= 0 ||
        content_length > AGNSS_RESPONSE_SIZE) {
        if (rtcm_len > 0) {
            liot_trace("%s AGNSS socket error body=%.*s\n",
                       LOCATION_LOG_PREFIX, rtcm_len, (char *)rtcm);
        }
        result = -37;
        goto cleanup;
    }
    while (rtcm_len < content_length) {
        ret = lwip_recv(socket_fd, rtcm + rtcm_len,
                        (size_t)(content_length - rtcm_len), 0);
        if (ret <= 0) {
            result = -38;
            goto cleanup;
        }
        rtcm_len += ret;
    }
    liot_trace("%s AGNSS socket RTCM bytes=%d head=%02X %02X %02X %02X\n",
               LOCATION_LOG_PREFIX, rtcm_len, rtcm[0], rtcm[1], rtcm[2], rtcm[3]);
    if (rtcm_len < 4 || rtcm[0] != 0xD3U) {
        result = -39;
        goto cleanup;
    }

    if (g_generation != gen) {
        result = -43;
        goto cleanup;
    }
    if (!gnss_service_uart_ready()) {
        result = -40;
        goto cleanup;
    }
    result = gnss_service_inject_assistance(rtcm, (size_t)rtcm_len);
    if (result == 0) {
        liot_rtos_task_sleep_ms(500);
        gnss_service_query_assistance();
        waited = 0;
        while (!gnss_service_has_fix() && waited < AGNSS_FIX_TIMEOUT_MS) {
            if (g_generation != gen) {
                result = -43;
                break;
            }
            liot_rtos_task_sleep_ms(1000);
            waited += 1000;
        }
        if (gnss_service_has_fix()) {
            liot_trace("%s AGNSS fix acquired after %d ms sats=%d\n",
                       LOCATION_LOG_PREFIX, waited,
                       gnss_service_visible_satellites());
        } else {
            liot_trace("%s AGNSS no fix after %d ms sats=%d result=%d\n",
                       LOCATION_LOG_PREFIX, AGNSS_FIX_TIMEOUT_MS,
                       gnss_service_visible_satellites(), result);
            result = -41;
        }
    }
cleanup:
    if (socket_fd >= 0) lwip_close(socket_fd);
    if (header != NULL) liot_rtos_free(header);
    if (rtcm != NULL) liot_rtos_free(rtcm);
    liot_trace("%s AGNSS socket result=%d\n", LOCATION_LOG_PREFIX, result);
    return result;
#else
    return -42;
#endif
}

/* ------------------------------------------------------------ data call */

int location_service_network_prepare(void)
{
    liot_data_call_info_t info;
    int ret;
    int attempts = 0;
    uint32_t gen = g_generation;

    liot_trace("%s SDK network register wait start\n", LOCATION_LOG_PREFIX);
    do {
        if (g_generation != gen) {
            liot_trace("%s network prepare cancelled\n", LOCATION_LOG_PREFIX);
            return -12;
        }
        ret = liot_network_register_wait(0, 60);
        if (ret == LIOT_DATACALL_SUCCESS) break;
        attempts++;
        if (attempts == 1 || (attempts % 10) == 0) {
            liot_trace("%s SDK register retry=%d ret=0x%x\n",
                       LOCATION_LOG_PREFIX, attempts, ret);
        }
        liot_rtos_task_sleep_s(1);
    } while (attempts < LOCATION_REGISTER_RETRIES);
    if (ret != LIOT_DATACALL_SUCCESS) {
        g_network_result = -10;
        g_network_result_pending = true;
        return -10;
    }
    liot_trace("%s SDK network registered attempts=%d\n", LOCATION_LOG_PREFIX, attempts);

    liot_set_data_call_asyn_mode(0, 1, false);
    ret = liot_start_data_call(0, 1, LIOT_DATA_TYPE_IPV4V6,
                               "APNTEST", "", "", LIOT_DATA_AUTH_TYPE_NONE);
    liot_trace("%s SDK data call ret=0x%x\n", LOCATION_LOG_PREFIX, ret);
    if (ret != LIOT_DATACALL_SUCCESS &&
        ret != LIOT_DATACALL_REPEAT_ACTIVE_ERR) {
        g_network_result = -11;
        g_network_result_pending = true;
        return -11;
    }

    /* Match demo_zhongyi_ai: the synchronous start result is authoritative. */
    liot_rtos_task_sleep_s(4);
    if (g_generation != gen) {
        liot_trace("%s network prepare cancelled after data call\n",
                   LOCATION_LOG_PREFIX);
        return -12;
    }
    memset(&info, 0, sizeof(info));
    ret = liot_get_data_call_info(0, 1, &info);
    liot_trace("%s PDP info ret=0x%x cid=%d ipver=%d v4state=%d v6state=%d\n",
               LOCATION_LOG_PREFIX, ret, info.cid, info.ip_version,
               info.v4.state, info.v6.state);
    liot_trace("%s PDP info cid=%d ipver=%d v4state=%d\n",
               LOCATION_LOG_PREFIX, info.cid, info.ip_version, info.v4.state);
    liot_trace("%s PDP IPv4=%s\n", LOCATION_LOG_PREFIX,
               liot_ip4addr_ntoa(&info.v4.addr.ip));
    liot_trace("%s PDP DNS1=%s\n", LOCATION_LOG_PREFIX,
               liot_ip4addr_ntoa(&info.v4.addr.pri_dns));
    liot_trace("%s PDP DNS2=%s\n", LOCATION_LOG_PREFIX,
               liot_ip4addr_ntoa(&info.v4.addr.sec_dns));
    g_network_ready = true;
    g_network_result = 0;
    g_network_result_pending = true;
    return 0;
}

static int location_parse_response(const char *json, char *description, size_t size)
{
    cJSON *root = NULL;
    cJSON *success;
    cJSON *data;
    cJSON *display_name;
    int result = -1;
    if (json == NULL || description == NULL || size == 0) return -1;
    root = cJSON_Parse(json);
    if (root == NULL) goto exit;
    success = cJSON_GetObjectItemCaseSensitive(root, "success");
    data = cJSON_GetObjectItemCaseSensitive(root, "data");
    display_name = cJSON_IsObject(data) ?
        cJSON_GetObjectItemCaseSensitive(data, "displayName") : NULL;
    if (!cJSON_IsTrue(success) || !cJSON_IsString(display_name) ||
        display_name->valuestring == NULL) goto exit;
    snprintf(description, size, "%s", display_name->valuestring);
    result = 0;
exit:
    cJSON_Delete(root);
    return result;
}

static int location_transport_request(const location_fix_t *fix,
                                      char *description, size_t size)
{
    location_http_ctx_t ctx;
    liot_http_client_t client = 0;
    liot_httpc_url_s parsed_url;
    char url[256];
    char longitude[32];
    char latitude[32];
    int waited = 0;
    int result = -1;
    int perform_result;
    if (fix == NULL || !fix->valid) return -1;
    if (!g_network_ready) return -10;
    memset(&ctx, 0, sizeof(ctx));
    memset(&parsed_url, 0, sizeof(parsed_url));
    location_format_coordinate_compact(longitude, sizeof(longitude), fix->longitude_e7);
    location_format_coordinate_compact(latitude, sizeof(latitude), fix->latitude_e7);
    snprintf(url, sizeof(url), "%s?longitude=%s&latitude=%s",
             LOCATION_API_URL, longitude, latitude);
    liot_trace("%s GET %s\n", LOCATION_LOG_PREFIX, url);
    if (!liot_httpc_url_parse(url, &parsed_url)) return -2;
    if (liot_httpc_new(&client, location_http_event, &ctx) != LIOT_HTTPC_SUCCESS) return -3;
    liot_httpc_setopt(&client, LIOT_HTTP_CLIENT_OPT_SIM_ID, 0);
    liot_httpc_setopt(&client, LIOT_HTTP_CLIENT_OPT_PDPCID, 1);
    liot_httpc_setopt(&client, LIOT_HTTP_CLIENT_OPT_METHOD, LIOT_HTTPC_METHOD_GET);
    liot_httpc_setopt(&client, LIOT_HTTP_CLIENT_OPT_URL, &parsed_url);
    liot_httpc_setopt(&client, LIOT_HTTP_CLIENT_OPT_WRITE_FUNC, location_http_write);
    liot_httpc_setopt(&client, LIOT_HTTP_CLIENT_OPT_WRITE_DATA, &ctx);
    liot_httpc_setopt(&client, LIOT_HTTP_CLIENT_OPT_REQUEST_HEADER,
                      "Accept: application/json\r\nAccept-Charset: utf-8");
#ifdef FEATURE_HTTP_TLS_ENABLE
    liot_httpc_setopt(&client, LIOT_HTTP_CLIENT_OPT_SSLCTXID, 2);
    liot_httpc_setopt(&client, LIOT_HTTP_CLIENT_OPT_SSL_VERSION, LIOT_SSL_VERSION_3);
    liot_httpc_setopt(&client, LIOT_HTTP_CLIENT_OPT_SSL_HS_TIMEOUT, 300);
    liot_httpc_setopt(&client, LIOT_HTTP_CLIENT_OPT_SSL_VERIFY_LEVEL, LIOT_HTTPS_VERIFY_NONE);
#endif
    perform_result = liot_httpc_perform(&client);
    if (perform_result != LIOT_HTTPC_SUCCESS) goto cleanup;
    while (!ctx.done && waited < LOCATION_HTTP_TIMEOUT_MS) {
        liot_rtos_task_sleep_ms(100);
        waited += 100;
    }
    liot_trace("%s HTTP done=%d type=%d code=0x%x perform=0x%x status=%d bytes=%d\n",
               LOCATION_LOG_PREFIX, ctx.done ? 1 : 0, ctx.event_type,
               ctx.event_result, perform_result, ctx.http_status, ctx.response_len);
    if (ctx.done && ctx.event_result == LIOT_HTTPC_SUCCESS &&
        ctx.http_status >= 200 && ctx.http_status < 300) {
        result = location_parse_response(ctx.response, description, size);
    }
cleanup:
    if (client != 0) {
        liot_httpc_stop(&client);
        waited = 0;
        while (!ctx.closed && waited < 2000) {
            liot_rtos_task_sleep_ms(100);
            waited += 100;
        }
        liot_httpc_release(&client);
    }
    return result;
}

static void location_request_task(void *argument)
{
    uint32_t generation = (uint32_t)(uintptr_t)argument;
    location_fix_t fix;
    char description[LOCATION_DESC_SIZE];
    int result;

    memset(&fix, 0, sizeof(fix));
    (void)location_service_source_get(&fix);
    memset(description, 0, sizeof(description));
    result = location_transport_request(&fix, description, sizeof(description));
    if (generation == g_generation) {
        g_request_result = result;
        if (result == 0) {
            snprintf(g_description, sizeof(g_description), "%s", description);
        }
        g_result_pending = true;
    }
    g_request_active = false;
    g_request_task = NULL;
    liot_rtos_task_delete(NULL);
}

/* ------------------------------------------------------------- public API */

int location_service_request_start(void)
{
    LiotOSStatus_t result;

    if (g_request_active || !g_network_ready) return -1;
    g_request_active = true;
    result = liot_rtos_task_create(&g_request_task, LOCATION_TASK_STACK,
                                   LIOT_APP_TASK_PRIORITY, "location_req",
                                   location_request_task,
                                   (void *)(uintptr_t)g_generation);
    liot_trace("%s request task ret=%d handle=%p\n", LOCATION_LOG_PREFIX,
               (int)result, g_request_task);
    if (result != LIOT_OSI_SUCCESS) {
        g_request_active = false;
        g_request_task = NULL;
        return -1;
    }
    return 0;
}

bool location_service_request_active(void)
{
    return g_request_active;
}

bool location_service_network_ready(void)
{
    return g_network_ready;
}

void location_service_generation_bump(void)
{
    ++g_generation;
}

uint32_t location_service_generation(void)
{
    return g_generation;
}

bool location_service_take_network_result(int *result)
{
    if (!g_network_result_pending) return false;
    g_network_result_pending = false;
    if (result != NULL) *result = g_network_result;
    return true;
}

bool location_service_take_result(int *result, char *description, size_t size)
{
    if (!g_result_pending) return false;
    g_result_pending = false;
    if (result != NULL) *result = g_request_result;
    if (description != NULL && size > 0) {
        snprintf(description, size, "%s", g_description);
    }
    return true;
}

void location_service_thread(void *argument)
{
    int result;
    uint32_t gen;
    (void)argument;
    gen = g_generation;
    liot_trace("%s background network service start\n", LOCATION_LOG_PREFIX);
    do {
        if (g_generation != gen) {
            liot_trace("%s background service cancelled\n", LOCATION_LOG_PREFIX);
            goto exit;
        }
        result = location_service_network_prepare();
        liot_trace("%s background network result=%d\n", LOCATION_LOG_PREFIX,
                   result);
        if (g_generation != gen) goto exit;
        if (result != 0) liot_rtos_task_sleep_s(10);
    } while (result != 0);
    liot_trace("%s AGNSS start after network ready\n", LOCATION_LOG_PREFIX);
    result = location_service_agnss_download_and_inject();
    liot_trace("%s AGNSS result=%d fix=%d sats=%d\n", LOCATION_LOG_PREFIX,
               result, gnss_service_has_fix() ? 1 : 0,
               gnss_service_visible_satellites());
exit:
    g_bg_started = false;
    liot_rtos_task_delete(NULL);
}

void location_service_start_background(void)
{
    liot_task_t task = NULL;

    if (g_bg_started) return;
    if (liot_rtos_task_create(&task, 16 * 1024, LIOT_APP_TASK_PRIORITY + 1,
                              "location_network", location_service_thread,
                              NULL) != LIOT_OSI_SUCCESS) {
        liot_trace("%s background task create failed\n", LOCATION_LOG_PREFIX);
        return;
    }
    g_bg_started = true;
}
