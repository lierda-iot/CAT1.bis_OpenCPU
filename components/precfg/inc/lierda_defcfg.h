#ifndef __LIOT_DEFCFG_H__
#define __LIOT_DEFCFG_H__

typedef struct 
{
    /*pdp auth, only support cid = 1*/
    uint8_t apniptype;
    uint8_t authType;
    uint8_t apn[100];
    uint8_t userName[64];
    uint8_t pwd[64];
} app_apncfg_t;

typedef struct
{
    uint8_t datacount;
    uint8_t simslot;
} app_pscfg_t;

typedef struct
{
    /*PaltConfig :20bit*/
    uint32_t faultAction :3;
    uint32_t pwrKeyMode :3;
    uint32_t logControl :2;
    uint32_t logPortSel :2;
    uint32_t usbCtrl :2;
    uint32_t usbNet :3;
    uint32_t usbSlpMask :1;
    uint32_t usbVBUSModeEn :1;
    uint32_t usbVBUSWkupPad :3;

    /* NetCfg :8bit*/
    uint32_t netcid :5;
    uint32_t AutoDial :1;
    uint32_t NetDevCtlUrc :1;
    uint32_t NatEnable :1;

    /*Mics :4bit*/
    uint32_t cfun :1;
    uint32_t AutoApn :1;
    uint32_t dataCont :1;
    uint32_t reservedMisc :1;

    /*AT :32bit*/
    uint32_t uart1At :1;
    uint32_t uart2At :1;
    uint32_t atEcho :1;
    uint32_t appLogPort:2;
    uint32_t uartbootloader :24;
    uint32_t reservedAt :3;

    /*IP Type:32bit*/
    uint32_t iptype :3;         /* 1-IP_V4, 2-IP_V6, 3-IP_V4V6, 4-UNUSED, 5-NONIP */
    uint32_t pwrkeyDelay :16;   /* powerkey Debounce */
    uint32_t reserved :13;

    /*PDP Config :32bit*/
    uint32_t pdpcfg_addr;
    uint32_t pscfg_addr;
} appcfg_t;

/*
 * 应用侧回调注册机制，应用与底包共用。
 * 应用只向 app_header_t.getAppFuncs 填入一个函数 getAppFuncs(name)，
 * 该函数在应用内的"名称 -> 函数地址"向量表中查找并返回回调地址，未找到返回 0。
 * 底包按名称字符串查询，新增回调只需在两侧增加名称，无需修改头部或结构体布局。
 */

/* 应用注册的查询函数：按名称返回回调函数地址，未找到返回 0 */
typedef uint32_t (*app_get_funcs_t)(const char *name);

/* 所有回调共用的通用函数类型：参数含义由名称决定，指针参数按 uint32_t 地址传递 */
typedef int32_t (*app_func_t)(uint32_t arg1, uint32_t arg2);

/* 应用回调表项：名称 -> 回调函数地址，放入 .app_funcs 段由 getAppFuncs 遍历查询 */
typedef struct
{
    const char *name;
    app_func_t func;
} app_func_entry_t;

#define APP_FUNC_ENTRY_SECTION __attribute__((section(".app_funcs"), used))

/* 注册应用回调表项到 .app_funcs 段，用法：STATEMENT_APPFUNS("名称", 回调函数); */
#define STATEMENT_APPFUNS_IMPL(name, func, id) \
    static const app_func_entry_t s_appFuncEntry##id APP_FUNC_ENTRY_SECTION = {name, func}
#define STATEMENT_APPFUNS_IMPL2(name, func, id) STATEMENT_APPFUNS_IMPL(name, func, id)
#define STATEMENT_APPFUNS(name, func) STATEMENT_APPFUNS_IMPL2(name, func, __LINE__)


/**
 * @brief  Query application callback address by name
 * @param[in] name Callback name string
 * @return Callback function address; return 0 if not loaded or not registered
 */
uint32_t Liot_GetAppFuncs(const char *name);


#endif
