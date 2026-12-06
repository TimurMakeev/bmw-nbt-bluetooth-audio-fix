/* Minimal startup for the standalone C loader probe only (QNX 6.x i386).
 * No constructors, static destructors or C++ runtime. The native SDK build
 * uses its own CRT instead. ldqnx supplies the finalizer in EDX. */
extern void _init_libc(int, char **, char **, void *, void *);
extern int main(int, char **);
extern void exit(int) __attribute__((noreturn));

void start_c(int *stack, void *fini) {
    int argc = *stack;
    char **argv = (char **)(stack + 1);
    char **env = argv + argc + 1;
    char **aux = env;
    while (*aux++) {}
    _init_libc(argc, argv, env, aux, fini);
    exit(main(argc, argv));
}

__asm__(".text\n.global _start\n_start:\n"
        "mov %esp,%eax\nand $-16,%esp\nsub $8,%esp\n"
        "push %edx\npush %eax\ncall start_c\nud2\n");
