/* Original NBT x86 plugin factory ABI from nbt-android-auto.
 * No UI callbacks, detached threads, timers, or work on dlopen.
 * The factory only constructs the native base and spawns our guarded boot script.
 * Framework linkage still requires an on-car isolated loader check.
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
#if !defined(__QNXNTO__) || !defined(__i386__)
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
static void note(const char* event,int value) {
    int fd=open("/fs/ram3/nbt-bt-plugin.log",O_WRONLY|O_CREAT|O_APPEND,0600);
    if(fd<0)return;
    char text[96];int n=snprintf(text,sizeof(text),"%s %d\n",event,value);
    if(n>0&&n<(int)sizeof(text))write(fd,text,(size_t)n);
    close(fd);
}
static void launch() {
    const char* boot="/var/opt/hmi/data/rw/NbtBtAudioPatch/boot.sh";
    if(access("/var/opt/hmi/data/rw/NbtBtAudioPatch/enabled",F_OK)||access(boot,R_OK))return;
    int fd=open("/dev/null",O_RDWR);if(fd<0)return;
    int map[3]={fd,fd,fd};struct inheritance inh;
    memset(&inh,0,sizeof(inh));
    inh.flags=SPAWN_SETGROUP|SPAWN_SETSIGDEF|SPAWN_SETSIGMASK|SPAWN_NOZOMBIE;
    inh.pgroup=SPAWN_NEWPGROUP;sigfillset(&inh.sigdefault);sigemptyset(&inh.sigmask);
    char* args[]={(char*)"/bin/sh",(char*)boot,0};
    char* env[]={(char*)"PATH=/bin:/usr/bin:/sbin:/usr/sbin:/opt/sys/bin",0};
    int pid=spawn("/bin/sh",3,map,&inh,args,env);
    note(pid<0?"BOOT_SPAWN_FAILED":"BOOT_SPAWNED",pid<0?errno:pid);close(fd);
}
static bmw::IPluginApp* create(bmw::IDispatcher& d,const char* name,const bmw::Bundle& p,const bmw::Bundle& c) {
    if(instance)return 0;
    note("FACTORY_ENTER",0);
    void* memory=malloc(sizeof(bmw::PluginApp));if(!memory)return 0;
    instance=new(memory) bmw::PluginApp(d,bmw::BasicString<char>(name),p,c);
    note("BASE_CONSTRUCTED",0);
    launch();
    return reinterpret_cast<bmw::IPluginApp*>(instance);
}
static void destroy(bmw::IPluginApp* value) {
    if(!instance||value!=reinterpret_cast<bmw::IPluginApp*>(instance))return;
    instance->~PluginApp();free(instance);instance=0;
}
struct PluginAppInfo {
    uint16_t major,minor;const char* name;const char* vendor;
    bmw::IPluginApp*(*create)(bmw::IDispatcher&,const char*,const bmw::Bundle&,const bmw::Bundle&);
    void(*destroy)(bmw::IPluginApp*);
};
typedef char CheckInfoSize[sizeof(PluginAppInfo)==20?1:-1];
extern "C" {PluginAppInfo pluginAppInfo={1,0,"NbtBtAudioPatch","NBT-Project",create,destroy};}
