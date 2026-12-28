/* Steam's own window program is 32-bit, and the owner's Windows offers no 32-bit 3D library.
 * This library is loaded by 32-bit programs only and makes their Mesa use the processor;
 * 64-bit games keep GALLIUM_DRIVER=d3d12, so they use the leased card. */
#include <stddef.h>
#include <string.h>
extern char **environ;
static char *lookup(const char *name) {
    if (strcmp(name, "GALLIUM_DRIVER") == 0) return "llvmpipe";
    size_t length = strlen(name);
    for (char **entry = environ; entry && *entry; entry++)
        if (strncmp(*entry, name, length) == 0 && (*entry)[length] == '=') return *entry + length + 1;
    return NULL;
}
char *getenv(const char *name) { return lookup(name); }
char *secure_getenv(const char *name) { return lookup(name); }
