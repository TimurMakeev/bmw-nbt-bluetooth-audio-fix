"""Exercise actual factory/worker control flow in a host DLL with fake BMW/spawn.
No QNX ABI or actual head-unit behavior is claimed by this test.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE=Path(__file__).resolve().parent

@unittest.skipIf(os.name=='nt','Native host compiler exercised on macOS/Linux')
class NativeTests(unittest.TestCase):
    def test_factory_destroy_and_unload_while_spawn_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'enabled').touch()
            cpp=root/'probe.cpp';lib=root/('probe.dylib' if sys.platform=='darwin' else 'probe.so')
            cpp.write_text(r'''
#include <pthread.h>
#include <signal.h>
#include <sched.h>
#include <unistd.h>
#include <assert.h>
#include <stdlib.h>
struct inheritance { unsigned flags;pid_t pgroup;sigset_t sigdefault,sigmask;int policy;struct sched_param param; };
#define SPAWN_SETGROUP 1
#define SPAWN_SETSIGDEF 2
#define SPAWN_SETSIGMASK 4
#define SPAWN_NOZOMBIE 8
#define SPAWN_EXPLICIT_SCHED 16
#define SPAWN_NEWPGROUP 0
static pthread_mutex_t gate=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
static int entered,released,thread_count,destroy_count;
static int fake_spawn(const char*,int,const int*,const struct inheritance*,char* const*,char* const*) {
 pthread_mutex_lock(&gate);entered=1;pthread_cond_broadcast(&cv);
 while(!released)pthread_cond_wait(&cv,&gate);
 pthread_mutex_unlock(&gate);return 123;
}
static int host_thread(pthread_t* t,const pthread_attr_t* a,void*(*f)(void*),void* p) {
 int detached;pthread_attr_getdetachstate(a,&detached);assert(detached==PTHREAD_CREATE_DETACHED);
 pthread_attr_t host;pthread_attr_init(&host);pthread_attr_setdetachstate(&host,PTHREAD_CREATE_DETACHED);
 int rc=pthread_create(t,&host,f,p);pthread_attr_destroy(&host);if(!rc)++thread_count;return rc;
}
static unsigned host_self(){return 1;}
#define spawn fake_spawn
#define pthread_create host_thread
#define pthread_self host_self
#define NBT_PLUGIN_HOST_TEST 1
#include "boot_plugin.cpp"
namespace bmw {
class IDispatcher {};class Bundle {};
template<class T> BasicString<T>::BasicString(const T* x):data((T*)x){}
template<class T> BasicString<T>::~BasicString(){}
PluginApp::PluginApp(IDispatcher&,BasicString<char>,const Bundle&,const Bundle&){}
PluginApp::~PluginApp(){++destroy_count;}
}
extern "C" int probe_create(){static bmw::IDispatcher d;static bmw::Bundle b;return create(d,"probe",b,b)!=0;}
extern "C" int probe_destroy(){destroy(reinterpret_cast<bmw::IPluginApp*>(instance));return destroy_count;}
extern "C" int probe_entered(){pthread_mutex_lock(&gate);int r=entered;pthread_mutex_unlock(&gate);return r;}
extern "C" int probe_threads(){return thread_count;}
extern "C" int probe_pinned(){return pinned_image!=0;}
extern "C" void probe_release(){pthread_mutex_lock(&gate);released=1;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&gate);}
''')
            cmd=['c++','-std=c++11','-D_GNU_SOURCE','-shared','-fPIC','-pthread','-I'+str(HERE),
                 '-DNBT_PACKAGE="'+str(root)+'"','-DNBT_RAM="'+str(root)+'"','-DNBT_SUPERVISOR_LOCK="'+str(root/'lock')+'"',str(cpp),'-o',str(lib)]
            if sys.platform!='darwin':cmd+=['-ldl']
            build=subprocess.run(cmd,capture_output=True,text=True,timeout=30)
            self.assertEqual(build.returncode,0,build.stderr)
            driver=r'''
import ctypes,_ctypes,time,json,sys
x=ctypes.CDLL(sys.argv[1]);create=x.probe_create;destroy=x.probe_destroy;entered=x.probe_entered;release=x.probe_release;threads=x.probe_threads;pinned=x.probe_pinned
start=time.monotonic();assert create()==1;elapsed=time.monotonic()-start
assert elapsed<.5 and pinned()==1
end=time.monotonic()+2
while not entered() and time.monotonic()<end:time.sleep(.001)
assert entered()==1 and threads()==1
start=time.monotonic();assert destroy()==1;destroy_elapsed=time.monotonic()-start
assert destroy_elapsed<.5
assert create()==1 and threads()==1 and destroy()==2
_ctypes.dlclose(x._handle)
# Function pointer must still be callable; the worker's image is pinned.
assert pinned()==1 and entered()==1;release()
print(json.dumps(dict(factory_returned_while_spawn_blocked=True,destroy_did_not_join=True,pinned_after_dlclose=True,single_worker=True,create_seconds=elapsed,destroy_seconds=destroy_elapsed)))
'''
            run=subprocess.run([sys.executable,'-c',driver,str(lib)],capture_output=True,text=True,timeout=8)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)
            self.assertTrue(json.loads(run.stdout)['pinned_after_dlclose'])
    def test_native_generation_gate_rejects_reused_pid_and_changed_address(self):
        src=(HERE.parent/'ram_patch.c').read_text()
        ptype=src[src.index('typedef struct {'):src.index('static volatile sig_atomic_t')]
        fun=src[src.index('static int generation('):src.index('static int page_info(')]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);c=root/'generation.c';exe=root/'generation'
            c.write_text('#include <sys/types.h>\n#include <stdio.h>\n#include <stdint.h>\n#include <string.h>\n#include <assert.h>\n#define CONTEXT 128\n'+ptype+fun+r'''
int main(int argc,char**argv){Patch p[2];FILE*f;assert(argc==2);memset(p,0,sizeof(p));strcpy(p[0].module,"NBTMediaMainApp");strcpy(p[1].module,"libNmeAvrcp.so");p[0].pid=100;p[0].start_time=0x1234;p[0].address=0x82ad14e;p[1].pid=200;p[1].start_time=0x5678;p[1].address=0xb9039939;
f=fopen(argv[1],"w");assert(f);fputs("NBTMediaMainApp 100 1234 82ad14e\nlibNmeAvrcp.so 200 5678 b9039939\n",f);fclose(f);assert(generation(p,2,argv[1])==0);
p[0].start_time++;assert(generation(p,2,argv[1])==-1);p[0].start_time--;p[1].address++;assert(generation(p,2,argv[1])==-1);p[1].address--;p[0].pid++;assert(generation(p,2,argv[1])==-1);p[0].pid--;
f=fopen(argv[1],"a");fputs("extra\n",f);fclose(f);assert(generation(p,2,argv[1])==-1);puts("GENERATION_GATE_OK");return 0;}
''')
            subprocess.run(['cc','-Wall','-Wextra','-Werror',str(c),'-o',str(exe)],capture_output=True,check=True,timeout=30)
            r=subprocess.run([str(exe),str(root/'identity')],capture_output=True,text=True,timeout=5)
            self.assertEqual(r.returncode,0,r.stderr);self.assertIn('GENERATION_GATE_OK',r.stdout)

if __name__=='__main__':unittest.main(verbosity=2)
