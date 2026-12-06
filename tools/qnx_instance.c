/* Standalone, read-only observer for the verified V2 library in the private VM.
 * Never loaded into HMI. No stop, debugger attachment or process writes. */
#define _LARGEFILE64_SOURCE 1
#define ENABLE_DEPRECATED_SYSPAGE_SECTIONS 1
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/procfs.h>
#include <devctl.h>

static procfs_mapinfo maps[8192];
static int locate(int fd, uint64_t *base) {
    struct { procfs_debuginfo info; char path[1024]; } d;
    int count = 0, seen = 0;
    int r = devctl(fd, DCMD_PROC_MAPDEBUG_BASE, &d, sizeof(d), NULL);
    if (r) { printf("MAPDEBUG_BASE error=%d\n", r); return 1; }
    printf("BMW_EXE %s\n", d.info.path);
    if (strcmp(d.info.path, "boot/bin/HmiMain3D")) return 1;
    if (devctl(fd, DCMD_PROC_MAPINFO, maps, sizeof(maps), &count) ||
        count < 1 || count >= 8192) return 2;
    for (int i = 0; i < count; ++i) {
        if (!(maps[i].flags & PROT_EXEC)) continue;
        d.info.vaddr = maps[i].vaddr;
        if (devctl(fd, DCMD_PROC_MAPDEBUG, &d, sizeof(d), NULL)) continue;
        if (strcmp(d.info.path, "libNbtBtAudioPatch.so")) continue;
        printf("BMW_MAP %s\n", d.info.path);
        *base = maps[i].vaddr - d.info.vaddr;
        ++seen;
    }
    return seen == 1 ? 0 : 3;
}

int main(int argc, char **argv) {
    char path[64];
    uint64_t base = 0;
    uint32_t state[3];
    if (argc != 2 || atoi(argv[1]) <= 1) return 2;
    snprintf(path, sizeof(path), "/proc/%d/as", atoi(argv[1]));
    int fd = open(path, O_RDONLY);
    if (fd < 0) return 3;
    int rc = locate(fd, &base);
    if (rc) { printf("BMW_MAP_ERROR %d\n", rc); return 4; }
    for (int i = 0; i < 33; ++i) {
        /* Consecutive instance, worker_started and pinned_image symbols.
         * qnx_hmi.py verifies the exact .so digest before booting this image. */
        off64_t pos = base + 0x2488;
        if (lseek64(fd, pos, SEEK_SET) != pos || read(fd, state, sizeof(state)) != sizeof(state))
            return 5;
        printf("BMW_STATE %d instance=%d worker=%u pinned=%d\n", i,
               !!state[0], (unsigned)state[1], !!state[2]);
        sleep(1);
    }
    close(fd);
    return 0;
}
