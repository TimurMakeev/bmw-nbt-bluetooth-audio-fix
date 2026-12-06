/* Disposable QNX guest only. HMI supplies the actual dispatcher and bundles.
 * Keep all app callbacks on the factory thread, before handing the final app
 * to HMI. Never substitute this diagnostic adapter into a release package. */
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#define PLUGIN "/var/opt/hmi/data/rw/Plugins/NbtBtAudioPatch/libNbtBtAudioPatch.so"
struct Info {
    uint16_t major, minor;
    const char *name, *vendor;
    void *(*create)(void *, const char *, const void *, const void *);
    void (*destroy)(void *);
};
_Static_assert(sizeof(struct Info) == 20, "QNX x86 plugin ABI");
static struct Info *target;
static void *handle;

static void mark(const char *event, int step) {
    char line[96];
    int n = snprintf(line, sizeof(line), "APP_CYCLE %d %s %d\n", (int)getpid(), event, step);
    if (n > 0 && n < (int)sizeof(line)) write(1, line, n);
}

static void *create(void *dispatcher, const char *name, const void *params, const void *config) {
    int i;
    mark("BEGIN", 0);
    handle = dlopen(PLUGIN, RTLD_NOW | RTLD_LOCAL);
    if (!handle) goto fail;
    target = dlsym(handle, "pluginAppInfo");
    if (!target || target->major != 1 || target->minor || !target->create ||
        target->create == create || !target->destroy || strcmp(target->name, "NbtBtAudioPatch"))
        goto fail;
    for (i = 1; i <= 3; i++) {
        void *app = target->create(dispatcher, name, params, config);
        if (!app) goto fail;
        mark("CREATED", i);
        if (target->create(dispatcher, name, params, config)) goto fail;
        mark("DUPLICATE_REFUSED", i);
        if (i == 3) return app;
        target->destroy(app);
        mark("DESTROY_RETURNED", i);
        dlerror();
        int rc = dlclose(handle);
        if (rc) {
            const char *error = dlerror();
            if (rc != -1 || !error || strcmp(error, "Shared objects still referenced")) goto fail;
        }
        handle = dlopen(PLUGIN, RTLD_NOW | RTLD_LOCAL | RTLD_NOLOAD);
        if (!handle || dlsym(handle, "pluginAppInfo") != target) goto fail;
        mark("RESIDENT", i);
    }
fail:
    mark("FAILED", 0);
    return 0;
}

static void destroy(void *app) {
    if (target && app) target->destroy(app);
}

struct Info pluginAppInfo = {1, 0, "NbtBtAudioPatch", "NBT-Project", create, destroy};
