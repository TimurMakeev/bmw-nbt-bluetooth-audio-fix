/* Read-only native status/codec sampler. No proxy and no playback commands.
 * Output layouts verified against installed libNmeAvrcp.so call sites.
 * Runtime validation on NBT remains required.
 */
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <signal.h>
#include <time.h>
#include <devctl.h>
#include <errno.h>

static volatile sig_atomic_t stopped;
static void stop(int s) { (void)s; stopped=1; }
static double now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) return -1;
    return t.tv_sec + t.tv_nsec / 1000000000.0;
}
static uint32_t word(const unsigned char *p) {
    uint32_t v; memcpy(&v,p,4); return v;
}
static void hex(const unsigned char *p, unsigned n) {
    unsigned i; for(i=0;i<n;++i) printf("%02x",p[i]);
}
int main(int argc,char **argv) {
    int fd, a, b, info, duration=60, stream_supported=1;
    char *end;
    unsigned char status[64], stream[32];
    double start, t;
    struct sigaction action;
    if(argc>2) return 2;
    if(argc==2) {
        long value=strtol(argv[1],&end,10);
        if(*end || value<1 || value>120) return 2;
        duration=(int)value;
    }
    memset(&action,0,sizeof(action)); action.sa_handler=stop; sigemptyset(&action.sa_mask);
    sigaction(SIGINT,&action,NULL); sigaction(SIGTERM,&action,NULL);
    sigaction(SIGHUP,&action,NULL); sigaction(SIGALRM,&action,NULL);
    setvbuf(stdout,NULL,_IONBF,0);
    start=now(); if(start<0) return 1;
    t=start;
    fd=open("/fs/avrcp0/.FS_info./control",O_RDONLY);
    if(fd<0) { perror("open avrcp control"); return 1; }
    printf("READ_ONLY_TRACE: %ds, 250ms interval; no Play/Pause or property writes\n",duration);
    while(!stopped) {
        t=now(); if(t<0 || t-start>=duration) break;
        if(fd<0) {
            fd=open("/fs/avrcp0/.FS_info./control",O_RDONLY);
            if(fd<0) {
                if(errno!=ENOENT&&errno!=ENODEV) {perror("reopen avrcp control");return 1;}
                usleep(250000);continue;
            }
            printf("t=%.3f CONTROL_REOPENED\n",t-start);
        }
        memset(status,0,sizeof(status)); memset(stream,0,sizeof(stream));
        alarm(2);
        info=0; a=devctl(fd,(int)0x40400e19U,status,sizeof(status),&info);
        alarm(0);
        printf("t=%.3f status_rc=%d status_info=%d",t-start,a,info);
        if(!a) {
            printf(" flags=%08x state=%u raw_speed=%u status_hex=",
                   (unsigned)word(status),(unsigned)word(status+4),(unsigned)word(status+8));
            hex(status,sizeof(status));
        }
        if(stopped) break;
        alarm(2);
        info=0; b=stream_supported?devctl(fd,(int)0x40200520U,stream,sizeof(stream),&info):ENOTTY;
        alarm(0);
        printf(" stream_rc=%d stream_info=%d",b,info);
        if(!b) { printf(" stream_hex="); hex(stream,sizeof(stream)); }
        printf("\n");
        if(b==ENOTTY) stream_supported=0;
        if(a==EBADF||a==ENODEV) {
            /* Source changes invalidate the driver's old control handle. */
            close(fd);fd=-1;usleep(250000);continue;
        }
        if(a || (b&&b!=ENOTTY)) { fputs("Read failed; stopping without changes\n",stderr); close(fd); return 1; }
        usleep(250000);
    }
    if(fd>=0) close(fd);
    return t<0 ? 1 : 0;
}
