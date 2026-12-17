/* D0 mock only. Split a regular file into deterministic read completions.
 * The reader itself, including the strict alignment branch, is unchanged.
 */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>

ssize_t __real_read(int, void *, size_t);

ssize_t __wrap_read(int fd, void *buf, size_t size) {
    static int batch;
    struct stat st;
    if (fd < 3 || fstat(fd, &st) || !S_ISREG(st.st_mode)) {
        errno = EBADF;
        return -1;
    }
    const char *invalid = getenv("D0_BAD_BATCH");
    size_t n = (invalid && atoi(invalid) == batch) ? 4096 : 16 * 8032;
    if (size < n) {
        errno = EINVAL;
        return -1;
    }
    ssize_t got = __real_read(fd, buf, n);
    fprintf(stderr, "D0_CHUNK index=%d bytes=%zd\n", batch++, got);
    return got;
}

/* glibc may fortify this call because the reader uses a variable buffer offset. */
ssize_t __wrap___read_chk(int fd, void *buf, size_t size, size_t capacity) {
    if (size > capacity) {
        errno = EOVERFLOW;
        return -1;
    }
    return __wrap_read(fd, buf, size);
}
