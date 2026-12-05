/* Tiny QNX replacements for utilities omitted from the NBT filesystem.
 * rmdir can remove only our two EMPTY lock directories; no recursive removal. */
#include <stdio.h>
#include <string.h>
#include <unistd.h>
int main(int argc,char **argv) {
    if(argc==2&&!strcmp(argv[1],"sync")) {sync();return 0;}
    if(argc==3&&!strcmp(argv[1],"rmdir")&&
       (!strcmp(argv[2],"/var/opt/hmi/data/rw/.NbtBtAudioPatch-install.lock")||
        !strcmp(argv[2],"/fs/ram3/nbt-bt-autostart.lock"))) {
        if(rmdir(argv[2])) {perror("rmdir own empty lock");return 1;}
        return 0;
    }
    fputs("Unsupported operation or path\n",stderr);return 2;
}
