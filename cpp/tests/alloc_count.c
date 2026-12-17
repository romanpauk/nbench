//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

/* Preloaded, it counts every allocation call of the process and prints the
 * count at exit: "allocations N". It serves them from a bump arena and never
 * frees, which is enough for the short programs the tests run. */
#define _GNU_SOURCE
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

static char *arena;
static size_t used;
static unsigned long count;
static const size_t arena_size = (size_t)1 << 30;

static void *take(size_t size, size_t alignment) {
  if (arena == NULL) {
    void *p = mmap(NULL, arena_size, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
    if (p == MAP_FAILED) {
      return NULL;
    }
    arena = p;
  }
  if (alignment < 16) {
    alignment = 16;
  }
  size_t start = (used + sizeof(size_t) + alignment - 1) & ~(alignment - 1);
  if (start + size > arena_size) {
    return NULL;
  }
  memcpy(arena + start - sizeof(size_t), &size, sizeof size);
  used = start + size;
  __atomic_add_fetch(&count, 1, __ATOMIC_RELAXED);
  return arena + start;
}

void *malloc(size_t size) { return take(size, 16); }
void free(void *p) { (void)p; }
void *calloc(size_t n, size_t size) {
  void *p = take(n * size, 16); /* the arena is fresh, zeroed memory */
  return p;
}
void *realloc(void *old, size_t size) {
  void *p = take(size, 16);
  if (p != NULL && old != NULL) {
    size_t was;
    memcpy(&was, (char *)old - sizeof(size_t), sizeof was);
    memcpy(p, old, was < size ? was : size);
  }
  return p;
}
void *aligned_alloc(size_t alignment, size_t size) {
  return take(size, alignment);
}
void *memalign(size_t alignment, size_t size) { return take(size, alignment); }
int posix_memalign(void **out, size_t alignment, size_t size) {
  void *p = take(size, alignment);
  if (p == NULL) {
    return ENOMEM;
  }
  *out = p;
  return 0;
}
void *valloc(size_t size) { return take(size, 4096); }

__attribute__((destructor)) static void report(void) {
  char text[48] = "allocations ";
  size_t n = strlen(text);
  char digits[24];
  int k = 0;
  unsigned long value = count;
  do {
    digits[k++] = (char)('0' + value % 10);
    value /= 10;
  } while (value != 0);
  while (k > 0) {
    text[n++] = digits[--k];
  }
  text[n++] = '\n';
  (void)write(2, text, n);
}
