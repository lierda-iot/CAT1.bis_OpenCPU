#ifndef LIOT_NV_H
#define LIOT_NV_H

#include <stddef.h>

int liot_nvm_fread(const char *name, void *buffer, size_t size, size_t num);
int liot_nvm_fwrite(const char *name, void *buffer, size_t size, size_t num);

#endif /* LIOT_NV_H */
