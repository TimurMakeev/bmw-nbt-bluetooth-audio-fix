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
    fputs("Usage: supervisor --run | --start | --status | --owns pid | --selftest\n",stderr);return 2;
}
