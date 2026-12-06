/* Isolated load/metadata/unload. NEVER calls the factory or starts a patch. */
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
struct Info {uint16_t major,minor;const char* name;const char* vendor;void* create;void* destroy;};
int main(int argc,char** argv) {
    void* h;void* pin;struct Info* p;
    if(argc!=2||sizeof(struct Info)!=20)return 2;
    alarm(10);
    h=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);
    if(!h){fprintf(stderr,"PLUGIN_LOAD_FAILED %s\n",dlerror());return 2;}
    p=(struct Info*)dlsym(h,"pluginAppInfo");
    if(!p||p->major!=1||p->minor||!p->name||strcmp(p->name,"NbtBtAudioPatch")||
       !p->vendor||strcmp(p->vendor,"NBT-Project")||!p->create||!p->destroy)return 3;
    pin=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL|RTLD_NOLOAD|RTLD_NODELETE);
    if(!pin||dlsym(pin,"pluginAppInfo")!=p)return 4;
    if(dlclose(h)||dlclose(pin))return 4;
    puts("PLUGIN_NOLOAD_PIN_OK_FACTORY_NOT_TESTED");
    puts("PLUGIN_LINKAGE_OK_FACTORY_NOT_TESTED");return 0;
}
