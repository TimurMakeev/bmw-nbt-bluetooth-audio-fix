/* Isolated load/metadata/residency probe. Never calls the factory. */
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
struct Info {uint16_t major,minor;const char* name;const char* vendor;void* create;void* destroy;};

static int failed(const char *stage,const char *error) {
    fprintf(stderr,"PLUGIN_PIN_FAILED stage=%s detail=%s\n",stage,error?error:"unexpected symbol or handle");
    return 4;
}

int main(int argc,char** argv) {
    void *h,*pin,*resident;
    struct Info *p;
    const char *error;
    int rc;
    if(argc!=2||sizeof(struct Info)!=20)return 2;
    alarm(10);
    h=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);
    if(!h){fprintf(stderr,"PLUGIN_LOAD_FAILED %s\n",dlerror());return 2;}
    p=(struct Info*)dlsym(h,"pluginAppInfo");
    if(!p||p->major!=1||p->minor||!p->name||strcmp(p->name,"NbtBtAudioPatch")||
       !p->vendor||strcmp(p->vendor,"NBT-Project")||!p->create||!p->destroy)return 3;
    dlerror();
    pin=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL|RTLD_NOLOAD|RTLD_NODELETE);
    if(!pin)return failed("pin",dlerror());
    if(dlsym(pin,"pluginAppInfo")!=p)return failed("pin-symbol",dlerror());

    /* On NBT QNX 6.5, releasing the original group while another handle
     * holds the DSO can report -1 even though the original handle was
     * consumed. Never retry it. Verify both the surviving handle and the
     * NODELETE mapping independently before declaring success. */
    dlerror();
    rc=dlclose(h);
    if(rc!=0) {
        error=dlerror();
        if(rc!=-1||!error||strcmp(error,"Shared objects still referenced"))
            return failed("close-original",error);
        puts("PLUGIN_ORIGINAL_CLOSE_STILL_REFERENCED");
    }
    if(dlsym(pin,"pluginAppInfo")!=p)return failed("after-close",dlerror());
    if(dlclose(pin)!=0)return failed("close-pin",dlerror());

    /* NOLOAD alone must still find the exact descriptor after both closes.
     * This check cannot reload the plugin or newly mark it NODELETE. */
    resident=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL|RTLD_NOLOAD);
    if(!resident)return failed("resident",dlerror());
    if(dlsym(resident,"pluginAppInfo")!=p)return failed("resident-symbol",dlerror());
    if(dlclose(resident)!=0)return failed("close-resident",dlerror());
    puts("PLUGIN_NOLOAD_PIN_OK_FACTORY_NOT_TESTED");
    puts("PLUGIN_LINKAGE_OK_FACTORY_NOT_TESTED");return 0;
}
