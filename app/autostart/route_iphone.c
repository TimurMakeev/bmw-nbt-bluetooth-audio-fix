/* SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
 * Required Notice: Copyright (c) 2026 the NBT Android Auto contributors
 * Required Notice: Copyright (c) 2026 nanaisu - NBT-AAD (https://github.com/Sq00ky/Supra-iDrive6-Android-Auto)
 * Local Bluephone client. Adapter derived from nbt-open-toolchain dsi_client.cpp.
 * No external address space, persistent configuration or media driver access.
 */
#include "route.h"
#include "paths.h"
#include <sys/stat.h>
#define MIC_OFF NBT_PACKAGE "/route.disabled"
#define MIC_LOCK "/fs/ram3/route017-session.lock"
#define MIC_LOG NBT_RAM "/route.log"
#include <errno.h>
#include <unistd.h>
static int enabled(void) {
    if(access(NBT_ENABLED,F_OK))return 0;
    return access(MIC_OFF,F_OK)<0 && errno==ENOENT;
}
#ifdef SESSION
#include "multiple.h"
#include <fcntl.h>
static Watch watch;
#endif
#include <stdio.h>
#include <unistd.h>
#include <stdlib.h>
#include <time.h>
#include <dlfcn.h>
#include <signal.h>
#include <pthread.h>
#ifndef MOCK
typedef char qnx32only[sizeof(void*)==4 && sizeof(int)==4 ? 1 : -1];
#endif
static Route state;
static int attached;
static unsigned char *client;
static unsigned long origin;
static void (*new_conn)(void*);
static int (*add)(void*,void*);
static void (*start)(void*);
static void (*new_client)(void*,const char*,const char*,int,int);
static void (*subscribe)(void*,unsigned);
#ifdef TRIAL
static void (*new_stream)(void*,void*,void*,unsigned,unsigned,unsigned,const void*,const void*,int);
static void (*put_int)(void*,const int*);
static int (*send_stream)(void*,int);
static void (*drop_stream)(void*);
#endif
static unsigned long millis(void) {
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)) _exit(70);
    return 1000UL*t.tv_sec+t.tv_nsec/1000000UL;
}
static void finish(int code,const char* why) {
    printf("END %s sent=%d matched=%d blocked=%d\n",why,state.sent,state.matched,state.blocked);
    fflush(NULL);
    _exit(code);
}
static uint32_t word(const unsigned char *p) {
    uint32_t n;
    memcpy(&n,p,4);
    return n;
}
static void ready(void *self) {
    if(self!=client || attached) finish(12,"UNEXPECTED_ATTACH");
    alarm(0);
    attached=1;
    puts("ATTACHED BLUE1"); fflush(NULL);
    subscribe(self,SG_AUDIO);
    subscribe(self,SG_HF);
    subscribe(self,SG_CALLS);
}
static void lost(void *self) {
    (void)self;
    finish(13,"DETACHED");
}
#ifdef TRIAL
static int armed(void) {
#ifdef MOCK
    return 1;
#else
    return enabled();
#endif
}
static void once(int route) {
    uint64_t storage[128];
    int rc;
    if(!armed() || route!=IPHONE || state.desired!=IPHONE || !state.sent || !attached ||
       state.blocked || !live_bmw(&state) )
        finish(21,"SKIP");
    memset(storage,0,sizeof storage);
    new_stream(storage,client+0x130,client+0x138,0x100u,7,SET_HF,client+0x110,client+0x118,0);
    put_int(storage,&route);
    puts("REQUEST SetHandsfree OFF"); fflush(NULL);
    rc=send_stream(storage,-1);
    drop_stream(storage);
    printf("SEND_RESULT %d\n",rc); fflush(NULL);
    if(rc<0) finish(22,"SEND_ERROR");
}
#endif
static void data(void *self,void *stream) {
    const unsigned char *s=(const unsigned char *)stream;
    const unsigned char *p;
    uint32_t type,id,n;
    unsigned long elapsed;
    int action;
    if(!attached || !s || self!=client) finish(14,"BAD_CLIENT");
    type=word(s+0x44); id=word(s+0x48); n=word(s+8);
    memcpy(&p,s+0x10,sizeof p);
    elapsed=millis()-origin;
    if(id==RESULT_HF && type==0x200) {puts("RESPONSE SetHandsfree");fflush(NULL);return;}
    if(id==SET_HF && (type==0x204 || type==0x205)) finish(15,"REFUSED");
    if(id!=SG_AUDIO && id!=SG_HF && id!=SG_CALLS) return;
    /* Only the count of calls, never contact data. */
    printf("RX %lu %x %x %u",elapsed,type,id,n);
    if(p && n>=4 && n<=65536) printf(" first=%u",word(p));
    if(p && n==12 && id!=SG_CALLS) printf(" second=%u third=%u",word(p+4),word(p+8));
    if(id==SG_CALLS && p && n>=72 && n<=65536 && word(p)==8 && word(p+36)==8) {
        unsigned i;
        printf(" states=");
        for(i=0;i<8;i++) {unsigned v=word(p+40+i*4);printf("%c",v<=7?(int)(48+v):63);}
    }
    puts(""); fflush(NULL);
#ifdef SESSION
    action=next_action(&watch,&state,elapsed,type,id,p,n);
#else
    action=feed(&state,type,id,p,n);
#endif
    if(state.blocked) {
#ifdef TRIAL
        finish(16,"UNSUPPORTED_FRAME");
#else
        puts("UNSUPPORTED_FRAME"); fflush(NULL);
        return;
#endif
    }
    printf("STATE %lu audio=%d hf=%d calls=%d idle=%d\n",elapsed,state.audio,state.hf,state.calls,state.idle_seen);
    fflush(NULL);
#ifdef TRIAL
    if(action!=OBSERVE) once(action);
#ifdef SESSION
    if(state.idle_seen && !watch.announced){
        watch.announced=1;puts("READY BLUE1");fflush(NULL);
    }
#else
    if(state.matched) finish(0,"ROUTE_OBSERVED");
    if(state.finished) finish(17,"IDLE_NO_PROOF");
#endif
#else
    (void)action;
    if(state.finished) {
        puts("SESSION_ENDED"); fflush(NULL);
        state.finished=state.seen_live=state.idle_seen=0;
        if(idle(&state)) state.idle_seen=1;
    }
#endif
}
#ifndef MOCK
static void *expiry(void *unused) {
    (void)unused;
    while(enabled()) {
        struct stat st;
        if(!fstat(1,&st) && st.st_size>65536) ftruncate(1,0);
        sleep(1);
    }
    puts("STOP");fflush(NULL);_exit(20);
}
static void *symbol(void *lib,const char *name) {
    void *x=dlsym(lib,name);
    if(!x) finish(11,"INCOMPATIBLE_DSI");
    return x;
}
int main(int argc,char **argv) {
    void *lib,*conn;
    pthread_t timer;
    void **callbacks,**base;
    int fd;
    struct flock lock;
    if(argc!=2 || (strcmp(argv[1],"iphone") && strcmp(argv[1],"status"))) return 2;
    memset(&lock,0,sizeof lock);
    lock.l_type=F_WRLCK;
    lock.l_whence=SEEK_SET;
    fd=open(MIC_LOCK,O_RDWR|O_CREAT,0600);
    if(fd<0) return 7;
    if(!strcmp(argv[1],"status")) {
        if(fcntl(fd,F_GETLK,&lock)<0) return 7;
        if(lock.l_type==F_UNLCK){puts("ROUTE_STOPPED");return 1;}
        printf("ROUTE_LOCK_OWNER %d\n",(int)lock.l_pid);return 0;
    }
    if(!enabled()) return 20;
    if(fcntl(fd,F_SETLK,&lock)<0) return 7;
    if(!enabled())return 20;
    {
        int out=open(MIC_LOG,O_WRONLY|O_CREAT|O_TRUNC|O_APPEND,0600);
        if(out<0||dup2(out,1)<0||dup2(out,2)<0)return 9;
        if(out>2)close(out);
    }
    init_route(&state,IPHONE);
    printf("MODE 0\nPID %d\n",(int)getpid());fflush(NULL);
    signal(SIGALRM,SIG_DFL);
    alarm(45);
    origin=millis();
    if(pthread_create(&timer,NULL,expiry,NULL)) return 8;
    lib=dlopen("/opt/sys/lib/libsys_dsi_colibry.so.3",RTLD_NOW|RTLD_GLOBAL);
    if(!lib) finish(10,"NO_DSI");
    new_conn=symbol(lib,"_ZN14CDSIConnectionC1Ev");
    add=symbol(lib,"_ZN14CDSIConnection3addER10CDSIClient");
    start=symbol(lib,"_ZN14CDSIConnection5startEv");
    new_client=symbol(lib,"_ZN10CDSIClientC1EPKcS1_ii");
    subscribe=symbol(lib,"_ZN10CDSIClient15setNotificationEj");
#ifdef TRIAL
    new_stream=symbol(lib,"_ZN11CDSIOStreamC1ER11CDSIChannelR13CDSITCPSocketN3DSI11RequestTypeENS4_7CommandEjRK8SPartyIDS9_i");
    put_int=symbol(lib,"_ZN11CDSIOStream5writeIiEEvRKT_");
    send_stream=symbol(lib,"_ZN11CDSIOStream4sendEi");
    drop_stream=symbol(lib,"_ZN11CDSIOStreamD1Ev");
#endif
    base=(void**)symbol(lib,"_ZTV10CDSIClient")+2;
    client=calloc(1,4096); conn=calloc(1,4096); callbacks=calloc(34,sizeof(void*));
    if(!client || !conn || !callbacks) finish(9,"NO_MEMORY");
    new_conn(conn);
    new_client(client,"SGPhone","Bluephone",12,0);
    /* Client-local callback table only. Leave the library's original table intact. */
    memcpy(callbacks,base-2,10*sizeof(void*));
    callbacks+=2;
    callbacks[3]=ready;
    callbacks[4]=lost;
    callbacks[7]=data;
    memcpy(client,&callbacks,sizeof callbacks);
    printf("START %s add=%d\n",argv[1],add(conn,client)); fflush(NULL);
    start(conn);
    finish(18,"LOOP_EXIT");
    return 18;
}
#endif
