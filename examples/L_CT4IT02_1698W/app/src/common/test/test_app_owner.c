#include <stdio.h>
#include <string.h>

#include "app_owner.h"

static int expect(int condition, const char *name)
{
    if (!condition) {
        fprintf(stderr, "FAIL: %s\n", name);
        return 1;
    }
    return 0;
}

int main(void)
{
    int failures = 0;
    const char owner_a[] = "codec-a";
    const char owner_a_copy[] = "codec-a";
    const char owner_b[] = "codec-b";

    failures += expect(app_owner_claim(APP_OWNER_CODEC, owner_a), "first claim");
    failures += expect(app_owner_claim(APP_OWNER_CODEC, owner_a_copy),
                       "same owner string can re-enter");
    failures += expect(!app_owner_claim(APP_OWNER_CODEC, owner_b),
                       "different owner is denied");
    failures += expect(strcmp(app_owner_holder(APP_OWNER_CODEC), owner_a) == 0,
                       "holder remains first owner");
    app_owner_release(APP_OWNER_CODEC, owner_b);
    failures += expect(app_owner_holder(APP_OWNER_CODEC) != NULL,
                       "foreign release is ignored");
    app_owner_release(APP_OWNER_CODEC, owner_a_copy);
    failures += expect(app_owner_holder(APP_OWNER_CODEC) == NULL,
                       "matching string release clears holder");
    failures += expect(app_owner_claim(APP_OWNER_NVRAM_WINDOW, owner_b),
                       "resources have independent holders");
    app_owner_release(APP_OWNER_NVRAM_WINDOW, owner_b);

    if (failures != 0) return 1;
    puts("app_owner tests passed");
    return 0;
}
