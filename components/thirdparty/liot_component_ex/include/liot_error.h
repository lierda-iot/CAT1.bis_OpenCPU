#pragma once

#ifdef __cplusplus
extern "C" {
#endif

typedef int liot_err_t;

#define LIOT_OK                    ((liot_err_t)0)
#define LIOT_ERR_FAIL              ((liot_err_t)-1)
#define LIOT_ERR_NO_MEM            ((liot_err_t)-2)
#define LIOT_ERR_INVALID_ARG       ((liot_err_t)-3)
#define LIOT_ERR_INVALID_STATE     ((liot_err_t)-4)
#define LIOT_ERR_INVALID_SIZE      ((liot_err_t)-5)
#define LIOT_ERR_INVALID_RESPONSE  ((liot_err_t)-6)
#define LIOT_ERR_NOT_SUPPORTED     ((liot_err_t)-7)
#define LIOT_ERR_TIMEOUT           ((liot_err_t)-8)
#define LIOT_ERR_NOT_FOUND         ((liot_err_t)-9)
#define LIOT_ERR_NOT_READY         ((liot_err_t)-10)

const char* liot_err_to_name(liot_err_t err);

#ifdef __cplusplus
}
#endif
