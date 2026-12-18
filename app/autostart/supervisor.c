/* Lock owner becomes the shell via exec: the record lock survives exec and
 * disappears on death. Never unlink the lock inode, never wait for its lock.
 * No media access here. --selftest validates this contract on the actual QNX. */
#include <sys/types.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <fcntl.h>
#include <unistd.h>
#include <signal.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "paths.h"

static int lock_owner(const char *path) {
    struct flock l;int fd,rc,saved;
    fd=open(path,O_RDWR);if(fd<0)return errno==ENOENT?0:-1;
    memset(&l,0,sizeof(l));l.l_type=F_WRLCK;l.l_whence=SEEK_SET;
    rc=fcntl(fd,F_GETLK,&l);saved=errno;close(fd);errno=saved;
    return rc<0?-1:(l.l_type==F_UNLCK?0:(int)l.l_pid);
}
static int take_lock(const char *path) {
    struct flock l;int fd,saved;
    fd=open(path,O_RDWR|O_CREAT,0600);if(fd<0)return -1;
    memset(&l,0,sizeof(l));l.l_type=F_WRLCK;l.l_whence=SEEK_SET;
    if(fcntl(fd,F_SETLK,&l)<0||fcntl(fd,F_SETFD,0)<0){saved=errno;close(fd);errno=saved;return -1;}
    return fd; /* Intentionally not CLOEXEC; shell must keep this fd open. */
}
/* No timer on the recovery path. EOF proves every inherited write end closed;
 * a missing/malformed acknowledgement is never permission to apply again. */
static int await_session(int fd,pid_t child,int *child_status) {
    char buf[32];ssize_t n,i;int phase=0,bad=0;pid_t got;
    /* On QNX the guardian can still see the zombie writer as its parent
     * until we reap it. Waiting for EOF first deadlocks its rollback.
     * This private pipe carries at most two single bytes (A and R), so
     * neither sender needs a reader to drain it before the writer exits.
     * Reaping is NOT a restore acknowledgement. Still require A,R and EOF. */
    do {got=waitpid(child,child_status,0);} while(got<0&&errno==EINTR);
    for(;;) {
        n=read(fd,buf,sizeof(buf));
        if(n<0&&errno==EINTR)continue;
        if(n<=0){if(n<0)bad=1;break;}
        for(i=0;i<n;++i) {
            if(phase==0&&buf[i]=='A')phase=1;
            else if(phase==1&&buf[i]=='R')phase=2;
            else bad=1;
        }
    }
    close(fd);
    return got==child&&!bad&&phase==2?0:2;
}
static int event_selftest(void) {
    int fds[2],status,rc;pid_t child,guard,writer;
    if(pipe(fds))return 2;
    child=fork();
    if(child<0){close(fds[0]);close(fds[1]);return 2;}
    if(!child) {
        close(fds[0]);
        if(write(fds[1],"A",1)!=1)_exit(2);
        writer=getpid();guard=fork();if(guard<0)_exit(2);
        if(!guard){
            /* Probe the orphan handoff without touching the media service. */
            alarm(4);
            while(getppid()==writer)usleep(10000);
            if(write(fds[1],"R",1)!=1)_exit(2);
            close(fds[1]);_exit(0);
        }
        close(fds[1]);_exit(137);
    }
    close(fds[1]);rc=await_session(fds[0],child,&status);
    if(rc||!WIFEXITED(status)||WEXITSTATUS(status)!=137)return 2;
    puts("SESSION_EVENT_SELFTEST_OK");return 0;
}
static int session(const char *plan,const char *identity) {
    int fds[2],status,rc;pid_t child;char number[32];
    if(lock_owner(NBT_SUPERVISOR_LOCK)!=(int)getppid()||access(NBT_ENABLED,F_OK))return 2;
    if(strcmp(plan,NBT_PACKAGE "/plan.txt")||strcmp(identity,NBT_RAM "/identity.new"))return 2;
    if(pipe(fds))return 2;
    if(fcntl(fds[1],F_SETFD,0)){close(fds[0]);close(fds[1]);return 2;}
    child=fork();
    if(child<0){close(fds[0]);close(fds[1]);return 2;}
    if(!child) {
        close(fds[0]);snprintf(number,sizeof(number),"%d",fds[1]);
        execl(NBT_PACKAGE "/ram_patch",NBT_PACKAGE "/ram_patch","--apply-enabled-event",plan,identity,number,(char*)0);
        _exit(2);
    }
    close(fds[1]);
    printf("SESSION_WRITER pid=%d\n",(int)child);fflush(stdout);
    rc=await_session(fds[0],child,&status);
    if(rc){puts("SESSION_EVENT_UNCONFIRMED");return 2;}
    printf("SESSION_RESTORED_EVENT writer_status=%d\n",status);return 0;
}
static int selftest(const char *self) {
    char path[256];pid_t child;int status,fd,owner;
    if(mkdir(NBT_RAM,0700)&&errno!=EEXIST)return 2;
    snprintf(path,sizeof(path),NBT_RAM "/lock-probe-%d",(int)getpid());
    fd=open(path,O_RDWR|O_CREAT|O_EXCL,0600);if(fd<0)return 2;close(fd);
    child=fork();if(child<0){unlink(path);return 2;}
    if(!child){
        alarm(5);fd=take_lock(path);if(fd<0)_exit(2);
        execl("/bin/sh","sh","-c","\"$1\" --probe-lock \"$2\" \"$$\"; rc=$?; exit $rc","sh",self,path,(char*)0);
        _exit(2);
    }
    while(waitpid(child,&status,0)<0)if(errno!=EINTR){unlink(path);return 2;}
    owner=lock_owner(path);unlink(path);
    if(!WIFEXITED(status)||WEXITSTATUS(status)||owner!=0)return 2;
    if(event_selftest())return 2;
    puts("SUPERVISOR_LOCK_EXEC_SELFTEST_OK");return 0;
}
static int run(void) {
    int lock,fd,in;struct stat st;
    if(access(NBT_ENABLED,F_OK))return 0;
    lock=take_lock(NBT_SUPERVISOR_LOCK);
    if(lock<0){if(errno==EACCES||errno==EAGAIN)return 0;perror("SUPERVISOR_LOCK_REFUSED");return 2;}
    if(access(NBT_ENABLED,F_OK)){close(lock);return 0;}
    if(mkdir(NBT_RAM,0700)&&errno!=EEXIST){close(lock);return 2;}
    if(!stat(NBT_RAM "/boot.log",&st)&&st.st_size>65536)
        if(rename(NBT_RAM "/boot.log",NBT_RAM "/boot.previous.log")){close(lock);return 2;}
    fd=open(NBT_RAM "/boot.log",O_WRONLY|O_CREAT|O_APPEND,0600);
    in=open("/dev/null",O_RDONLY);
    if(fd<0||in<0||dup2(in,0)<0||dup2(fd,1)<0||dup2(fd,2)<0)return 2;
    if(in>2)close(in);
    if(fd>2)close(fd);
    execl("/bin/sh","sh",NBT_PACKAGE "/boot.sh","--supervised",(char*)0);
    perror("SUPERVISOR_EXEC_FAILED");return 2;
}
int main(int argc,char **argv) {
    int owner;char *end;long expected;pid_t pid;
    umask(077);
    if(argc==4&&!strcmp(argv[1],"--session"))return session(argv[2],argv[3]);
    if(argc==2&&!strcmp(argv[1],"--selftest"))return selftest(argv[0]);
    if(argc==4&&!strcmp(argv[1],"--probe-lock")) {
        if(strncmp(argv[2],NBT_RAM "/lock-probe-",sizeof(NBT_RAM "/lock-probe-")-1))return 2;
        expected=strtol(argv[3],&end,10);if(*end||expected<=1)return 2;
        return lock_owner(argv[2])==expected?0:2;
    }
    if((argc==2&&!strcmp(argv[1],"--status"))||(argc==3&&!strcmp(argv[1],"--owns"))) {
        owner=lock_owner(NBT_SUPERVISOR_LOCK);
        if(owner<0){perror("SUPERVISOR_LOCK_UNKNOWN");return 2;}
        if(argc==3){expected=strtol(argv[2],&end,10);return !*end&&expected>1&&owner==expected?0:2;}
        if(owner){printf("SUPERVISOR_RUNNING pid=%d\n",owner);return 0;}
        puts("SUPERVISOR_STOPPED");return 1;
    }
    if(argc==2&&!strcmp(argv[1],"--start")) {
        pid=fork();if(pid<0)return 2;
        if(pid){printf("SUPERVISOR_START_REQUESTED pid=%d\n",(int)pid);return 0;}
        if(setsid()<0)_exit(2);
        _exit(run());
    }
    if(argc==2&&!strcmp(argv[1],"--run"))return run();
    fputs("Usage: supervisor --run | --start | --status | --owns pid | --selftest | --session plan identity\n",stderr);return 2;
}
