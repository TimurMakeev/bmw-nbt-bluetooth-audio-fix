/* QNX/x86 reversible RAM experiment. No firmware/config writes, playback commands
 * or shutdown. Reviewed PAUSED normalization and timer patch, full context guards.
 * /proc interface: QNX 6.5 Programmer's Guide, process.html. */
#define _LARGEFILE64_SOURCE 1
#define ENABLE_DEPRECATED_SYSPAGE_SECTIONS 1
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <unistd.h>
#include <fcntl.h>
#include <dirent.h>
#include <signal.h>
#include <time.h>
#include <sys/wait.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/procfs.h>
#include <sys/neutrino.h>
#include <devctl.h>
#include "audio_payload.h"

#define MAX_PATCHES 2
#define CONTEXT 128
#define LOCKDIR "/fs/ram3/nbt-ram-patch.lock"
#define STOPFILE LOCKDIR "/stop"
#define ENABLEFILE "/var/opt/hmi/data/rw/NbtBtAudioPatch/enabled"
typedef struct {
    char module[64];
    uint32_t va, index;
    unsigned char before[CONTEXT], replacement[CONTEXT];
    unsigned length, width;
    pid_t pid;
    uint64_t start_time, address;
    uint64_t page;
    unsigned protection;
    int fd;
} Patch;
static volatile sig_atomic_t interrupted;
static int require_enabled;
static int identity_only;
/* Private per-launch pipe inherited by the guardian. Never a shared FIFO/log. */
static int event_fd=-1;
static int session_event(char event) {
    ssize_t n;
    if(event_fd<0)return 0;
    do {n=write(event_fd,&event,1);} while(n<0&&errno==EINTR);
    return n==1?0:-1;
}
static void on_signal(int s) { interrupted=s; }
static int stop_requested(void) {
    return access(STOPFILE,F_OK)==0 || (require_enabled && access(ENABLEFILE,F_OK)!=0);
}
static void release_lock(void) {unlink(STOPFILE);rmdir(LOCKDIR);}
static double monotonic(void) {
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)) return -1;
    return t.tv_sec+t.tv_nsec/1000000000.0;
}
static int command(int fd,int cmd,void *data,size_t size,int *info) {
    int rc;
    alarm(3);
    rc=devctl(fd,cmd,data,size,info);
    alarm(0);
    if(rc) fprintf(stderr,"devctl %08x: %s\n",(unsigned)cmd,strerror(rc));
    return rc;
}
static int memory(int fd,uint64_t address,void *data,size_t size,int writing) {
    ssize_t n;
    if(address>0xffffffffULL || size>0x1000 || address+size>0x100000000ULL) return -1;
    alarm(3);
    if(lseek64(fd,(off64_t)address,SEEK_SET)!=(off64_t)address) {alarm(0);perror("memory lseek64");return -1;}
    n=writing?write(fd,data,size):read(fd,data,size);
    alarm(0);
    if(n!=(ssize_t)size) fprintf(stderr,"MEMORY_%s address=%llx requested=%u result=%d errno=%d %s\n",writing?"WRITE":"READ",(unsigned long long)address,(unsigned)size,(int)n,errno,strerror(errno));
    return n==(ssize_t)size?0:-1;
}
static const char *base(const char *p) {
    const char *q=strrchr(p,'/');return q?q+1:p;
}
static int hexval(char c) {
    if(c>='0'&&c<='9') return c-'0';
    if(c>='a'&&c<='f') return c-'a'+10;
    return -1;
}
static int plan(const char *path,Patch *p) {
    FILE *f=fopen(path,"r");char line[640],hex[257],repl[257],extra;unsigned count=0,v,i,n;
    if(!f) return -1;
    if(!fgets(line,sizeof(line),f)||strcmp(line,"NBT_RAM_PATCH_V2\n")) {fclose(f);return -1;}
    while(fgets(line,sizeof(line),f)) {
        Patch *a;
        if(count>=MAX_PATCHES) {fclose(f);return -1;}
        a=&p[count];memset(a,0,sizeof(*a));a->fd=-1;
        if(sscanf(line,"%63s %x %u %256s %256s %c",a->module,&v,&i,repl,hex,&extra)!=5) {fclose(f);return -1;}
        if(strcmp(a->module,"libNmeAvrcp.so")&&strcmp(a->module,"NBTMediaMainApp")) {fclose(f);return -1;}
        n=strlen(hex);
        if(n<12||n>256||n%2||i>=n/2||!strlen(repl)||strlen(repl)%2) {fclose(f);return -1;}
        a->va=v;a->index=i;a->length=n/2;a->width=strlen(repl)/2;
        if(a->index+a->width>a->length) {fclose(f);return -1;}
        for(i=0;i<n;i+=2) {
            int h=hexval(hex[i]),l=hexval(hex[i+1]);
            if(h<0||l<0) {fclose(f);return -1;}
            a->before[i/2]=(h<<4)|l;
        }
        for(i=0;i<a->width*2;i+=2) {
            int h=hexval(repl[i]),l=hexval(repl[i+1]);
            if(h<0||l<0) {fclose(f);return -1;}
            a->replacement[i/2]=(h<<4)|l;
        }
        /* Permit only the reviewed audio block and terminal timer JMP -> RET. */
        if(!strcmp(a->module,"NBTMediaMainApp")) {
            if(a->width!=1||a->index<1||a->index+4>=a->length||a->before[a->index-1]!=0xc9||
               a->before[a->index]!=0xe9||a->replacement[0]!=0xc3) {fclose(f);return -1;}
        } else if(a->index||a->width!=sizeof(NBT_AUDIO_REPLACEMENT)||
                  a->length!=sizeof(NBT_AUDIO_CONTEXT)||
                  memcmp(a->before,NBT_AUDIO_CONTEXT,a->length)||
                  memcmp(a->replacement,NBT_AUDIO_REPLACEMENT,a->width)) {fclose(f);return -1;}
        if(count && !strcmp(p[0].module,a->module)) {fclose(f);return -1;}
        ++count;
    }
    fclose(f);return count? (int)count:-1;
}
static int process_fd(pid_t pid,int mode) {
    char path[64];snprintf(path,sizeof(path),"/proc/%d/as",(int)pid);return open(path,mode);
}
static int context(Patch *p,int modified) {
    unsigned char actual[CONTEXT],expected[CONTEXT];
    memcpy(expected,p->before,p->length);
    if(modified) memcpy(expected+p->index,p->replacement,p->width);
    if(memory(p->fd,p->address,actual,p->length,0)) return -1;
    if(memcmp(actual,expected,p->length)) {
        unsigned i;
        fprintf(stderr,"CONTEXT_%s %s actual=",modified?"MODIFIED":"ORIGINAL",p->module);
        for(i=0;i<p->length;++i) fprintf(stderr,"%02x",actual[i]);
        fputs("\n",stderr);return -1;
    }
    return 0;
}
static int locate_in_process(Patch *p,int fd,uint64_t *address) {
    struct {procfs_debuginfo info;char path[1024];} d;
    procfs_mapinfo *maps;int n=0,count,rc,k,found=0;uint64_t a;
    memset(&d,0,sizeof(d));
    if(devctl(fd,DCMD_PROC_MAPDEBUG_BASE,&d,sizeof(d),NULL)) return 0;
    d.path[sizeof(d.path)-1]=0;
    if(!strcmp(p->module,"NBTMediaMainApp")) {
        if(strcmp(base(d.info.path),"NBTMediaMainApp")) return 0;
    } else if(strcmp(base(d.info.path),"io-media-cinemo")&&strcmp(base(d.info.path),"io-nme")) return 0;
    if(devctl(fd,DCMD_PROC_MAPINFO,NULL,0,&n)||n<1||n>8192) return -1;
    maps=calloc(n,sizeof(*maps));if(!maps) return -1;
    count=n;rc=devctl(fd,DCMD_PROC_MAPINFO,maps,n*sizeof(*maps),&count);
    if(rc||count<0||count>n) {free(maps);return -1;}
    for(k=0;k<count;++k) {
        if(!(maps[k].flags&PROT_EXEC)) continue;
        /* This reviewed main executable is ET_EXEC. QNX can replace a text
         * page with a private anonymous page when the debugger writes it.
         * After rollback MAPDEBUG no longer names that page, although its
         * absolute VA and original bytes are unchanged. Verify those bytes
         * in the already identity-checked process before accepting the map. */
        if(!strcmp(p->module,"NBTMediaMainApp")&&
           (maps[k].flags&MAP_TYPE)==MAP_PRIVATE&&
           (uint64_t)p->va>=maps[k].vaddr&&
           (uint64_t)p->va+p->length<=maps[k].vaddr+maps[k].size) {
            unsigned char actual[CONTEXT];
            a=p->va;
            if(memory(fd,a,actual,p->length,0)||memcmp(actual,p->before,p->length)) continue;
            if(found && *address!=a) {free(maps);return -1;}
            *address=a;found=1;
            fprintf(identity_only?stderr:stdout,"VERIFIED_PRIVATE_EXEC_CONTEXT address=%llx bytes=%u\n",(unsigned long long)a,p->length);
            continue;
        }
        memset(&d,0,sizeof(d));d.info.vaddr=maps[k].vaddr;
        rc=devctl(fd,DCMD_PROC_MAPDEBUG,&d,sizeof(d),NULL);
        if(rc) continue;
        d.path[sizeof(d.path)-1]=0;
        if(!strcmp(p->module,"libNmeAvrcp.so")&&!strcmp(d.info.path,"/dev/zero")&&
           (maps[k].flags&MAP_TYPE)==MAP_PRIVATE) {
            /* BMW's compressed DSO loader exposes anonymous code pages. The
             * reviewed 101-byte block must match at its exact ELF offset. */
            unsigned char actual[CONTEXT];
            if((uint64_t)p->va+p->length>maps[k].size) continue;
            a=maps[k].vaddr+p->va;
            if(memory(fd,a,actual,p->length,0)||memcmp(actual,p->before,p->length)) continue;
            fprintf(identity_only?stderr:stdout,"VERIFIED_ANON_CONTEXT base=%llx address=%llx bytes=%u\n",(unsigned long long)maps[k].vaddr,(unsigned long long)a,p->length);
        } else {
            if(strcmp(base(d.info.path),p->module)||p->va<d.info.vaddr) continue;
            a=maps[k].vaddr+p->va-d.info.vaddr;
        }
        if(a<maps[k].vaddr||a+p->length>maps[k].vaddr+maps[k].size||a>0xffffffffULL) continue;
        if(found && *address!=a) {free(maps);return -1;}
        *address=a;found=1;
    }
    free(maps);return found;
}
static int resolve(Patch *p) {
    DIR *dir=opendir("/proc");struct dirent *ent;int matches=0;
    if(!dir) return -1;
    while((ent=readdir(dir))) {
        char *end;long id=strtol(ent->d_name,&end,10);int fd,found;
        uint64_t address=0;procfs_info info;
        if(*end||id<=1||id==getpid()) continue;
        fd=process_fd((pid_t)id,O_RDONLY);if(fd<0) continue;
        found=locate_in_process(p,fd,&address);
        if(found<0) {close(fd);closedir(dir);return -1;}
        if(found) {
            memset(&info,0,sizeof(info));
            if(devctl(fd,DCMD_PROC_INFO,&info,sizeof(info),NULL)||info.pid!=id) {close(fd);closedir(dir);return -1;}
            p->pid=id;p->start_time=info.start_time;p->address=address;p->fd=fd;
            if(context(p,0)) {close(fd);p->fd=-1;closedir(dir);return -1;}
            ++matches;
        }
        close(fd);p->fd=-1;
    }
    closedir(dir);
    if(matches!=1) {fprintf(stderr,"%s: expected one live mapping, found %d\n",p->module,matches);return -1;}
    fprintf(identity_only?stderr:stdout,"VERIFIED module=%s pid=%d address=%llx bytes=%u\n",p->module,(int)p->pid,(unsigned long long)p->address,p->length);
    return 0;
}
/* A supervisor must never turn a readiness observation for one generation
 * into writes to a replacement process that appeared during the selftest. */
static int generation(Patch *p,int n,const char *expected_path) {
    char text[512],expected[512];int i,used=0,rc;size_t got;FILE *f;
    for(i=0;i<n;++i) {
        rc=snprintf(text+used,sizeof(text)-used,"%s %d %llx %llx\n",p[i].module,(int)p[i].pid,
            (unsigned long long)p[i].start_time,(unsigned long long)p[i].address);
        if(rc<0||rc>=(int)sizeof(text)-used)return -1;
        used+=rc;
    }
    if(!expected_path)return fwrite(text,1,used,stdout)==(size_t)used?0:-1;
    f=fopen(expected_path,"r");if(!f)return -1;
    got=fread(expected,1,sizeof(expected),f);rc=ferror(f);fclose(f);
    return !rc&&got==(size_t)used&&!memcmp(text,expected,used)?0:-1;
}
static int page_info(Patch *p,procfs_mapinfo *out) {
    procfs_mapinfo *maps;int n=0,count,i,found=0;
    if(command(p->fd,DCMD_PROC_MAPINFO,NULL,0,&n)||n<1||n>8192) return -1;
    maps=calloc(n,sizeof(*maps));if(!maps) return -1;
    count=n;
    if(command(p->fd,DCMD_PROC_MAPINFO,maps,n*sizeof(*maps),&count)||count<0||count>n) {free(maps);return -1;}
    for(i=0;i<count;++i) if(maps[i].vaddr<=p->page&&maps[i].vaddr+maps[i].size>=p->page+4096) {*out=maps[i];++found;}
    free(maps);return found==1?0:-1;
}
/* QNX's MEM_PEER + MEM_CTRL/PROTECT protocol. Tested on an isolated child
 * before live use; this sends a permission-checked request to procnto, not
 * injected instructions. Only the single private page of our patch is changed. */
static int page_protect(Patch *p,unsigned protection) {
    struct {uint16_t type,size;uint32_t pid;uint64_t reserved;
            uint16_t inner,subtype;uint32_t prot;uint64_t addr,len;} msg;
    procfs_mapinfo map;int rc;
    if(sizeof(msg)!=40||page_info(p,&map)) return -1;
    if((map.flags&PROT_MASK)==protection) return 0;
    if((protection&PROT_WRITE)&&(map.flags&MAP_TYPE)!=MAP_PRIVATE) return -1;
    memset(&msg,0,sizeof(msg));msg.type=0x47;msg.size=16;msg.pid=p->pid;
    msg.inner=0x41;msg.subtype=1;msg.prot=protection;msg.addr=p->page;msg.len=4096;
    alarm(3);rc=MsgSend(SYSMGR_COID,&msg,sizeof(msg),NULL,0);alarm(0);
    if(rc) {perror("MEM_PEER_PROTECT");return -1;}
    return page_info(p,&map)||(map.flags&PROT_MASK)!=protection?-1:0;
}
static int clear_own_break(Patch *p) {
    procfs_break list[8],b;int count=0,i;
    memset(list,0,sizeof(list));
    if(command(p->fd,DCMD_PROC_GET_BREAKLIST,list,sizeof(list),&count)||count<0||count>8) return -1;
    for(i=0;i<count;++i) {
        if(list[i].addr!=p->address+p->index||(list[i].type&_DEBUG_BREAK_MASK)!=_DEBUG_BREAK_EXEC) return -1;
        memset(&b,0,sizeof(b));b.type=_DEBUG_BREAK_EXEC;b.size=-1;b.addr=list[i].addr;
        if(command(p->fd,DCMD_PROC_BREAK,&b,sizeof(b),NULL)) return -1;
    }
    return 0;
}
static int page_writable(Patch *p) {
    procfs_mapinfo map;procfs_break b;
    if(clear_own_break(p)||page_info(p,&map)) return -1;
    if((map.flags&MAP_TYPE)==MAP_SHARED) {
        /* QNX SMP's debugger makes a shared text page private when an EXEC
         * breakpoint is registered. Remove it while ALL threads are stopped,
         * before any RUN. Never write into a shared/file-backed mapping. */
        memset(&b,0,sizeof(b));b.type=_DEBUG_BREAK_EXEC;b.addr=p->address+p->index;
        if(command(p->fd,DCMD_PROC_BREAK,&b,sizeof(b),NULL)||clear_own_break(p)||page_info(p,&map)) return -1;
        printf("PRIVATE_CODE_PAGE %s flags=%x\n",p->module,map.flags);
    }
    if((map.flags&MAP_TYPE)!=MAP_PRIVATE) return -1;
    return page_protect(p,p->protection|PROT_WRITE);
}
static int page_restore(Patch *p) {
    if(clear_own_break(p)||page_protect(p,p->protection)) return -1;
    return 0;
}
static int open_writer(Patch *p) {
    procfs_info info;procfs_status status;procfs_mapinfo map;procfs_break b;
    uint32_t flag=_DEBUG_FLAG_RLC;int count=0;
    p->fd=process_fd(p->pid,O_RDWR);if(p->fd<0) return -1;
    memset(&info,0,sizeof(info));memset(&status,0,sizeof(status));
    if(command(p->fd,DCMD_PROC_INFO,&info,sizeof(info),NULL)||info.pid!=p->pid||
       info.start_time!=p->start_time||command(p->fd,DCMD_PROC_STATUS,&status,sizeof(status),NULL)||
       (status.flags&(_DEBUG_FLAG_STOPPED|_DEBUG_FLAG_ISTOP|_DEBUG_FLAG_KLC))||
       command(p->fd,DCMD_PROC_SET_FLAG,&flag,sizeof(flag),NULL)) {
        close(p->fd);p->fd=-1;return -1;
    }
    p->page=(p->address+p->index)&~4095ULL;
    if(sysconf(_SC_PAGESIZE)!=4096||p->address+p->index+p->width>p->page+4096||
       page_info(p,&map)||(map.flags&(PROT_READ|PROT_EXEC|PROT_WRITE))!=(PROT_READ|PROT_EXEC)||
       command(p->fd,DCMD_PROC_GET_BREAKLIST,&b,sizeof(b),&count)||count) {
        close(p->fd);p->fd=-1;return -1;
    }
    p->protection=map.flags&PROT_MASK;
    return 0;
}
/* A killed writer can leave a prefix containing old and new bytes. The guard
 * inherits the same debug FDs BEFORE any write, so RLC cannot resume the target
 * merely because the writer dies. Restore only our own original/new byte set. */
static int owned_context(Patch *p) {
    unsigned char actual[CONTEXT];unsigned i;
    if(memory(p->fd,p->address,actual,p->length,0)) return -1;
    for(i=0;i<p->length;++i) {
        if(actual[i]==p->before[i]) continue;
        if(i<p->index||i>=p->index+p->width||actual[i]!=p->replacement[i-p->index]) return -1;
    }
    return 0;
}
static int threads_clear(Patch *p) {
    procfs_info info;procfs_status s;unsigned n=0;pthread_t next=1;
    if(command(p->fd,DCMD_PROC_INFO,&info,sizeof(info),NULL)||info.pid!=p->pid||
       info.start_time!=p->start_time||!info.num_threads||info.num_threads>1024) return -1;
    while(n<info.num_threads) {
        memset(&s,0,sizeof(s));s.tid=next;
        if(command(p->fd,DCMD_PROC_TIDSTATUS,&s,sizeof(s),NULL)||s.pid!=p->pid||s.tid<next) return -1;
        if(s.ip>=p->address+p->index && s.ip<p->address+p->index+p->width) return 1;
        next=s.tid+1;++n;
    }
    return 0;
}
static int resume_target(Patch *p) {
    procfs_run run;memset(&run,0,sizeof(run));
    return command(p->fd,DCMD_PROC_RUN,&run,sizeof(run),NULL);
}
static int change(Patch *p,int apply) {
    procfs_status status;int attempt,clear,rc,failed;
    if(apply?context(p,0):owned_context(p)) {
        fprintf(stderr,"CONTEXT_MISMATCH %s; no write\n",p->module);return -1;
    }
    for(attempt=0;attempt<50;++attempt) {
        memset(&status,0,sizeof(status));
        if(command(p->fd,DCMD_PROC_STOP,&status,sizeof(status),NULL)) return -1;
        if(!(status.flags&_DEBUG_FLAG_STOPPED)) {resume_target(p);return -1;}
        if(apply?context(p,0):owned_context(p)) {resume_target(p);return -1;}
        clear=threads_clear(p);
        if(clear) {
            if(resume_target(p)||clear<0) return -1;
            usleep(2000);continue;
        }
        /* The 88-byte audio prefix contains no calls. Existing calls, return
         * addresses and external branch targets are outside the changed range. */
        rc=0;
        if(apply||context(p,0)) {
            rc=page_writable(p);
            if(!rc&&(apply?context(p,0):owned_context(p))) rc=-1;
            if(!rc) rc=memory(p->fd,p->address+p->index,apply?p->replacement:p->before+p->index,p->width,1);
        }
        failed=rc||context(p,apply);
        if(failed) {
            /* Keep stopped until a complete original block is verified. */
            for(rc=0;rc<3 && context(p,0);++rc) {
                if(owned_context(p)) break;
                if(!page_writable(p)) memory(p->fd,p->address+p->index,p->before+p->index,p->width,1);
            }
            if(context(p,0)) {
                fputs("RESTORE_PENDING_TARGET_STOPPED_GUARD_OWNS_FD\n",stderr);return -1;
            }
        }
        if(page_restore(p)) {fputs("PROTECTION_RESTORE_PENDING_TARGET_STOPPED\n",stderr);return -1;}
        if(resume_target(p)) failed=1;
        printf("%s %s bytes=%u %s\n",apply?"APPLY":"RESTORE",p->module,p->width,failed?"FAILED":"OK");
        return failed?-1:0;
    }
    fprintf(stderr,"PATCH_REGION_BUSY %s; no write\n",p->module);return -1;
}
static int original_process_gone(Patch *p) {
    int fd,rc;procfs_info info;
    fd=process_fd(p->pid,O_RDONLY);
    if(fd<0) return (errno==ENOENT||errno==ESRCH)?1:-1;
    memset(&info,0,sizeof(info));
    rc=command(fd,DCMD_PROC_INFO,&info,sizeof(info),NULL);close(fd);
    if(rc) return rc==ESRCH?1:-1;
    return info.pid!=p->pid||info.start_time!=p->start_time;
}
static int restore_all(Patch *p,int n) {
    int i,gone,failed=0;
    for(i=n-1;i>=0;--i) {
        gone=original_process_gone(&p[i]);
        if(gone<0) {failed=1;continue;}
        if(gone) {
            if(p[i].fd>=0) close(p[i].fd);
            p[i].fd=-1;
            printf("TARGET_EXITED_NO_OLD_MEMORY %s\n",p[i].module);continue;
        }
        if(p[i].fd<0 && open_writer(&p[i])) {failed=1;continue;}
        if(change(&p[i],0)) {failed=1;continue;}
        close(p[i].fd);p[i].fd=-1;
    }
    return failed?-1:0;
}
static pid_t watchdog(Patch *p,int n,int *notify_fd) {
    int pipefd[2];pid_t child,owner=getpid();
    if(pipe(pipefd)) return -1;
    child=fork();
    if(child<0) {close(pipefd[0]);close(pipefd[1]);return -1;}
    if(child==0) {
        double stop_at=-1;char c;int ok=0;
        close(pipefd[1]);signal(SIGHUP,SIG_IGN);signal(SIGINT,SIG_IGN);signal(SIGTERM,SIG_IGN);
        fcntl(pipefd[0],F_SETFL,O_NONBLOCK);
        for(;;) {
            ssize_t r=read(pipefd[0],&c,1);double t=monotonic();
            if(r==1 && c=='D') {ok=1;break;}
            if(r==0) break;
            /* No lifetime limit. A manual stop gets a bounded graceful wait. */
            if(stop_requested()) {
                if(stop_at<0) {stop_at=t;kill(owner,SIGTERM);}
                if(t<0 || t-stop_at>10) break;
            }
            usleep(100000);
        }
        close(pipefd[0]);
        if(!ok) {
            /* Only kill this utility's own stuck parent, NEVER a media process. */
            if(getppid()==owner) {kill(owner,SIGTERM);sleep(1);if(getppid()==owner) kill(owner,SIGKILL);}
            /* Do not race a dying writer on the inherited seek offset. */
            while(getppid()==owner) usleep(100000);
            fputs("WATCHDOG_RESTORE\n",stderr);
            while(restore_all(p,n)) {
                /* Retain debug FDs: last-close must never release partially
                 * written instructions. A failed restore needs intervention. */
                fputs("WATCHDOG_RESTORE_RETRY_FDS_AND_LOCK_RETAINED\n",stderr);
                sleep(1);
            }
        } else {
            int i;for(i=0;i<n;++i) if(p[i].fd>=0) close(p[i].fd);
        }
        release_lock();
        puts("ROLLBACK_CONFIRMED_BY_GUARD");
        /* All debug descriptors are closed and rollback has finished. The
         * receiver also waits for EOF: neither writer may remain alive. */
        session_event('R');
        _exit(0);
    }
    close(pipefd[0]);*notify_fd=pipefd[1];return child;
}

/* A harmless child validates STOP/RUN, text writes, instruction visibility,
 * restoration and procfs ABI on this QNX before any media process is touched. */
extern int nbt_patch_fixture(void);
__asm__(".text\n.globl nbt_patch_fixture\nnbt_patch_fixture:\n.byte 0xb8,17,0,0,0,0xc3\n");
static int fixture_query(int writefd,int readfd,int expected) {
    char c='Q';int value=0;ssize_t r;
    alarm(3);
    r=write(writefd,&c,1);
    if(r==1) r=read(readfd,&value,sizeof(value));
    alarm(0);
    return r==sizeof(value)&&value==expected?0:-1;
}
static int orphaned_write_test(Patch *p,int write_prefix) {
    pid_t writer;int status;procfs_status state;
    writer=fork();if(writer<0) return -1;
    if(writer==0) {
        memset(&state,0,sizeof(state));
        if(command(p->fd,DCMD_PROC_STOP,&state,sizeof(state),NULL)||
           !(state.flags&_DEBUG_FLAG_STOPPED)||threads_clear(p)||page_writable(p)||
           (write_prefix&&memory(p->fd,p->address,p->replacement,2,1))) _exit(1);
        /* Simulate abrupt writer death after an incomplete block write. */
        _exit(0);
    }
    while(waitpid(writer,&status,0)<0) if(errno!=EINTR) return -1;
    if(!WIFEXITED(status)||WEXITSTATUS(status)) return -1;
    memset(&state,0,sizeof(state));
    if(command(p->fd,DCMD_PROC_STATUS,&state,sizeof(state),NULL)||
       !(state.flags&_DEBUG_FLAG_STOPPED)||owned_context(p)||change(p,0)) return -1;
    return 0;
}
static int selftest(void) {
    int req[2],reply[2],status,failed=1;pid_t child;Patch p;procfs_info info;
    if(pipe(req)||pipe(reply)) return 1;
    child=fork();if(child<0) return 1;
    if(child==0) {
        char c;int value;
        close(req[1]);close(reply[0]);
        while(read(req[0],&c,1)==1) {
            value=nbt_patch_fixture();if(write(reply[1],&value,sizeof(value))!=sizeof(value)) break;
        }
        _exit(0);
    }
    close(req[0]);close(reply[1]);memset(&p,0,sizeof(p));p.fd=-1;
    strcpy(p.module,"selftest-child");p.pid=child;p.address=(uintptr_t)nbt_patch_fixture;
    p.length=6;p.index=0;p.width=5;memcpy(p.replacement,"\xb8\x56\x34\x12\0",5);
    memcpy(p.before,"\xb8\x11\0\0\0\xc3",6);
    p.fd=process_fd(child,O_RDONLY);memset(&info,0,sizeof(info));
    if(p.fd<0||command(p.fd,DCMD_PROC_INFO,&info,sizeof(info),NULL)) goto done;
    p.start_time=info.start_time;close(p.fd);p.fd=-1;
    if(open_writer(&p)||fixture_query(req[1],reply[0],17)||change(&p,1)||nbt_patch_fixture()!=17||
       fixture_query(req[1],reply[0],0x123456)||change(&p,0)||fixture_query(req[1],reply[0],17)) goto done;
    /* Deliberately leave only a 2-byte prefix written; restore with full width. */
    p.width=2;
    if(change(&p,1)) goto done;
    p.width=5;
    if(owned_context(&p)||change(&p,0)||fixture_query(req[1],reply[0],17)) goto done;
    if(orphaned_write_test(&p,1)||fixture_query(req[1],reply[0],17)||
       orphaned_write_test(&p,0)||fixture_query(req[1],reply[0],17)) goto done;
    failed=0;
done:
    if(p.fd>=0) close(p.fd);
    close(req[1]);close(reply[0]);kill(child,SIGKILL);waitpid(child,&status,0);
    puts(failed?"SELFTEST_FAILED_NO_MEDIA_CHANGES":"SELFTEST_OK");return failed;
}
static int daemon_start(const char *logfile) {
    pid_t pid;int fd,in;
    fd=open(logfile,O_WRONLY|O_CREAT|O_EXCL,0600);
    if(fd<0) return -1;
    pid=fork();
    if(pid<0) {close(fd);return -1;}
    if(pid>0) {close(fd);printf("START_REQUESTED pid=%d\n",(int)pid);return 1;}
    if(setsid()<0) _exit(2);
    in=open("/dev/null",O_RDONLY);
    if(in<0||dup2(in,0)<0||dup2(fd,1)<0||dup2(fd,2)<0) _exit(2);
    if(in>2) close(in);
    if(fd>2) close(fd);
    signal(SIGHUP,SIG_IGN);
    return 0;
}
int main(int argc,char **argv) {
    Patch patches[MAX_PATCHES];int count,i,failed=0,notify=-1,status,restored;pid_t guard;unsigned tick=0;
    struct sigaction sa;
    memset(&sa,0,sizeof(sa));sa.sa_handler=on_signal;sigemptyset(&sa.sa_mask);
    sigaction(SIGINT,&sa,NULL);sigaction(SIGTERM,&sa,NULL);sigaction(SIGHUP,&sa,NULL);sigaction(SIGALRM,&sa,NULL);
    signal(SIGPIPE,SIG_IGN);setvbuf(stdout,NULL,_IONBF,0);
    if(argc==2 && !strcmp(argv[1],"--selftest")) return selftest();
    if(argc==2 && !strcmp(argv[1],"--stop")) {
        int fd;
        if(access(LOCKDIR,F_OK)) {puts("NO_ACTIVE_PATCH_LOCK");return 0;}
        fd=open(STOPFILE,O_WRONLY|O_CREAT,0600);
        if(fd<0) return 2;
        close(fd);puts("STOP_REQUESTED");return 0;
    }
    if(!((argc==3 && (!strcmp(argv[1],"--check")||!strcmp(argv[1],"--identity")||!strcmp(argv[1],"--apply")||!strcmp(argv[1],"--apply-enabled")))||
         (argc==4 && (!strcmp(argv[1],"--start")||!strcmp(argv[1],"--apply-enabled-identity")))||
         (argc==5 && !strcmp(argv[1],"--apply-enabled-event")))) {
        fputs("Usage: ram_patch --selftest | --stop | --check plan | --identity plan | --apply plan | --apply-enabled plan | --apply-enabled-identity plan identity | --apply-enabled-event plan identity fd | --start plan log\n",stderr);return 2;
    }
    if(argc==5) {
        char *end;long fd=strtol(argv[4],&end,10);struct stat st;int flags;
        if(*end||fd<3||fd>1023||fstat((int)fd,&st)||!S_ISFIFO(st.st_mode))return 2;
        flags=fcntl((int)fd,F_GETFL);
        if(flags<0||(flags&O_ACCMODE)!=O_WRONLY)return 2;
        event_fd=(int)fd;
    }
    require_enabled=!strcmp(argv[1],"--apply-enabled")||!strcmp(argv[1],"--apply-enabled-identity")||event_fd>=0;
    identity_only=!strcmp(argv[1],"--identity");
    if(require_enabled && access(ENABLEFILE,F_OK)!=0) {puts("AUTOSTART_DISABLED_NO_CHANGES");return 2;}
    count=plan(argv[2],patches);if(count<0) {fputs("INVALID_PLAN\n",stderr);return 2;}
    for(i=0;i<count;++i) if(resolve(&patches[i])) {fputs("PREFLIGHT_FAILED_NO_CHANGES\n",stderr);return 2;}
    if(identity_only)return generation(patches,count,NULL)?2:0;
    if((!strcmp(argv[1],"--apply-enabled-identity")||event_fd>=0)&&generation(patches,count,argv[3])) {
        fputs("GENERATION_CHANGED_NO_WRITES\n",stderr);return 2;
    }
    if(!strcmp(argv[1],"--check")) {puts("CHECK_OK_NO_CHANGES");return 0;}
    if(interrupted||monotonic()<0) return 2;
    if(!strcmp(argv[1],"--start")) {
        int result=daemon_start(argv[3]);
        if(result) return result>0?0:2;
    }
    if(mkdir(LOCKDIR,0700)) {fputs("ANOTHER_TEST_OR_UNRESOLVED_RESTORE_LOCK\n",stderr);return 2;}
    for(i=0;i<count;++i) if(open_writer(&patches[i])) {
        while(i>0) close(patches[--i].fd);
        release_lock();return 2;
    }
    /* Both processes hold every debug FD for the entire transaction. */
    guard=watchdog(patches,count,&notify);
    if(guard<0) {for(i=0;i<count;++i) close(patches[i].fd);release_lock();return 2;}
    for(i=0;i<count;++i) {
        if(interrupted||stop_requested()||change(&patches[i],1)) {failed=1;break;}
    }
    if(!failed&&session_event('A'))failed=1;
    if(!failed) {
        puts("PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK");
        while(!interrupted&&!stop_requested()) {
            sleep(1);
            for(i=0;i<count;++i) if(original_process_gone(&patches[i])==1) {
                puts("MEDIA_PROCESS_EXITED_ENDING_TEST");interrupted=1;break;
            }
            /* A library may be reloaded without replacing its owning process.
             * Read only while active; all writes still go through rollback and
             * a fresh stable-generation preflight in the supervisor. */
            if(!interrupted&&!(++tick%5))for(i=0;i<count;++i) {
                if(context(&patches[i],1)) {
                    puts("ACTIVE_CONTEXT_CHANGED_ENDING_SESSION");interrupted=1;break;
                }
            }
        }
    } else failed=1;
    restored=!restore_all(patches,count);
    if(!restored) failed=1;
    if(restored) {
        if(write(notify,"D",1)!=1) failed=1;
    }
    close(notify);
    while(waitpid(guard,&status,0)<0) if(errno!=EINTR) {status=-1;break;}
    if(!WIFEXITED(status)||WEXITSTATUS(status)) failed=1;
    puts(failed?"TEST_FAILED_CHECK_RESTORE_LOG":"ALL_ORIGINAL_BYTES_RESTORED");
    return failed?3:0;
}
