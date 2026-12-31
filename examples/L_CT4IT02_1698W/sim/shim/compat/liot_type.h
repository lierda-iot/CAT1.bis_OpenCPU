/*
 * Shadow of components/kernel/lierda_api/liot_service/liot_type.h for the host.
 *
 * Why this file exists: the SDK header guards every typedef with `#ifndef
 * int32_t` and friends, which only works when those names are macros. Under
 * stdint.h they are typedefs, so the SDK header re-types them: signed long on
 * a 32-bit target is fine, int on the host collides with stdint.h. Any
 * translation unit that includes both lvgl.h and an SDK header therefore fails
 * to compile, and worse, two translation units could agree on the size while
 * disagreeing on the type.
 *
 * This shadow sits first on the include path, claims the same guard and maps
 * every alias onto stdint.h, so the product sources compile unchanged with one
 * consistent type set. Only aliases that stdint/stddef do not already provide
 * are declared here; bool, size_t, int32_t and friends come from the standard
 * headers.
 */
#ifndef __LIOT_TYPE_H__
#define __LIOT_TYPE_H__

#include <stddef.h>
#include <stdint.h>

#ifndef FALSE
#define FALSE 0
#endif

#ifndef TRUE
#define TRUE 1
#endif

typedef unsigned char BOOLEAN;
typedef unsigned char BOOL;

typedef int8_t int8;
typedef int8_t INT8;
typedef uint8_t uint8;
typedef uint8_t UINT8;

typedef int16_t int16;
typedef int16_t INT16;
typedef uint16_t uint16;
typedef uint16_t UINT16;

typedef int32_t int32;
typedef int32_t INT32;
typedef uint32_t uint32;
typedef uint32_t UINT32;

typedef int64_t int64;
typedef int64_t INT64;
typedef uint64_t uint64;
typedef uint64_t UINT64;

typedef void *PVOID;
typedef char TCHAR;
typedef char CHAR;

typedef uint8_t u8;
typedef int8_t s8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
typedef int32_t s32;
typedef uint64_t u64;
typedef int64_t s64;

typedef unsigned int ticks;
typedef unsigned int uint;
typedef unsigned int UINT;

#endif /* __LIOT_TYPE_H__ */
