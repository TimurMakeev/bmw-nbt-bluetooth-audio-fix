/* Original NBT x86 factory ABI from nbt-android-auto.
 * Factory does no file I/O or spawn. One low-priority worker monitors the
 * independent supervisor. It NEVER accesses PluginApp or dispatcher objects.
 * Pin this already loaded image before creating the worker: HMI may destroy
 * the app and dlclose the library while the worker is sleeping or in spawn.
 */
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <dlfcn.h>
#include <time.h>
#include <sys/stat.h>
#include "paths.h"
#if !defined(NBT_PLUGIN_HOST_TEST) && (!defined(__QNXNTO__) || !defined(__i386__))
#error Original NBT QNX x86 only
#endif
inline void* operator new(size_t,void* p) {return p;}
namespace bmw {
class IDispatcher;class Bundle;class IPluginApp;
template<class T> class BasicString {
public: BasicString(const T*);BasicString(const BasicString&);~BasicString();
private:T* data;
};
class PluginApp {
public:PluginApp(IDispatcher&,BasicString<char>,const Bundle&,const Bundle&);~PluginApp();
private:uint32_t opaque[1024];
};
}
static bmw::PluginApp* instance;
static void* pinned_image;
static volatile unsigned worker_started;
static void note(const char* event,int value) {
    int fd=open(NBT_RAM "/plugin.log",O_WRONLY|O_CREAT|O_APPEND,0600);
    if(fd<0)return;
    struct stat st;if(!fstat(fd,&st)&&st.st_size>65536)ftruncate(fd,0);
    struct timespec t;memset(&t,0,sizeof(t));clock_gettime(CLOCK_MONOTONIC,&t);
    char text[160];int n=snprintf(text,sizeof(text),"%ld pid=%d tid=%u %s %d\n",
        (long)t.tv_sec,(int)getpid(),(unsigned)pthread_self(),event,value);
    if(n>0&&n<(int)sizeof(text))write(fd,text,(size_t)n);
    close(fd);
}
static int supervisor_running() {
    struct flock l;int fd=open(NBT_SUPERVISOR_LOCK,O_RDWR),rc;
    if(fd<0)return errno==ENOENT?0:-1;
    memset(&l,0,sizeof(l));l.l_type=F_WRLCK;l.l_whence=SEEK_SET;
    rc=fcntl(fd,F_GETLK,&l);close(fd);
    return rc<0?-1:(l.l_type==F_UNLCK?0:1);
}
static void launch() {
    if(access(NBT_ENABLED,F_OK)||supervisor_running()!=0)return;
    int fd=open("/dev/null",O_RDWR);if(fd<0)return;
    int map[3]={fd,fd,fd};struct inheritance inh;
    memset(&inh,0,sizeof(inh));
    inh.flags=SPAWN_SETGROUP|SPAWN_SETSIGDEF|SPAWN_SETSIGMASK|SPAWN_NOZOMBIE|SPAWN_EXPLICIT_SCHED;
    inh.pgroup=SPAWN_NEWPGROUP;sigfillset(&inh.sigdefault);sigemptyset(&inh.sigmask);
    inh.policy=SCHED_RR;inh.param.sched_priority=10;
    char* args[]={(char*)(NBT_PACKAGE "/supervisor"),(char*)"--run",0};
    char* env[]={(char*)"PATH=/bin:/usr/bin:/sbin:/usr/sbin:/opt/sys/bin",0};
    int pid=spawn(args[0],3,map,&inh,args,env);
    note(pid<0?"SUPERVISOR_SPAWN_FAILED":"SUPERVISOR_SPAWNED",pid<0?errno:pid);close(fd);
}
static void* worker(void*) {
    unsigned tick=0;
    for(;;){launch();sleep(15);if(!(tick++%40))note("WORKER_ALIVE",0);}
    return 0;
}
static bool pin_self() {
    if(pinned_image)return true;
    Dl_info info;memset(&info,0,sizeof(info));
    // NOLOAD only promotes the image already mapped by HMI; no disk loading.
#ifdef __QNXNTO__
    if(!_dladdr((void*)&pin_self,&info)||!info.dli_fname)return false;
#else
    if(!dladdr((void*)&pin_self,&info)||!info.dli_fname)return false;
#endif
    pinned_image=dlopen(info.dli_fname,RTLD_LAZY|RTLD_LOCAL|RTLD_NOLOAD|RTLD_NODELETE);
    return pinned_image!=0; // Intentionally held until this HMI process exits.
}
static void start_worker() {
    if(!__sync_bool_compare_and_swap(&worker_started,0,1))return;
    if(!pin_self()){__sync_lock_release(&worker_started);return;}
    pthread_attr_t at;pthread_t th;struct sched_param sp;
    memset(&sp,0,sizeof(sp));sp.sched_priority=10;
    if(pthread_attr_init(&at)){__sync_lock_release(&worker_started);return;}
    int rc=pthread_attr_setdetachstate(&at,PTHREAD_CREATE_DETACHED);
    if(!rc)rc=pthread_attr_setstacksize(&at,128*1024);
    if(!rc)rc=pthread_attr_setschedpolicy(&at,SCHED_RR);
    if(!rc)rc=pthread_attr_setschedparam(&at,&sp);
    if(!rc)rc=pthread_attr_setinheritsched(&at,PTHREAD_EXPLICIT_SCHED);
    if(!rc)rc=pthread_create(&th,&at,worker,0);
    pthread_attr_destroy(&at);
    if(rc)__sync_lock_release(&worker_started);
}
static bmw::IPluginApp* create(bmw::IDispatcher& d,const char* name,const bmw::Bundle& p,const bmw::Bundle& c) {
    if(instance)return 0;
    void* memory=malloc(sizeof(bmw::PluginApp));if(!memory)return 0;
    instance=new(memory) bmw::PluginApp(d,bmw::BasicString<char>(name),p,c);
    start_worker();
    return reinterpret_cast<bmw::IPluginApp*>(instance);
}
static void destroy(bmw::IPluginApp* value) {
    if(!instance||value!=reinterpret_cast<bmw::IPluginApp*>(instance))return;
    // No join, cancel or wait here. Worker owns no reference to this object.
    bmw::PluginApp* old=instance;instance=0;old->~PluginApp();free(old);
}
struct PluginAppInfo {
    uint16_t major,minor;const char* name;const char* vendor;
    bmw::IPluginApp*(*create)(bmw::IDispatcher&,const char*,const bmw::Bundle&,const bmw::Bundle&);
    void(*destroy)(bmw::IPluginApp*);
};
#ifndef NBT_PLUGIN_HOST_TEST
typedef char CheckInfoSize[sizeof(PluginAppInfo)==20?1:-1];
#endif
extern "C" {PluginAppInfo pluginAppInfo={1,0,"NbtBtAudioPatch","NBT-Project",create,destroy};}
