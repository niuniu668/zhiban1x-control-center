#include "spsc_ring.h"

#include <string.h>

/* 使用 GCC/Clang 32-bit 原子内建而非 <stdatomic.h>，
 * 兼容 C99/C11 及 uClibc 老工具链，避免 ARMv7 上 __atomic_load_8 依赖 libatomic */
#define ATOMIC_LOAD_ACQ(p)  __atomic_load_n((p), __ATOMIC_ACQUIRE)
#define ATOMIC_LOAD_REL(p)  __atomic_load_n((p), __ATOMIC_RELAXED)
#define ATOMIC_STORE_REL(p, v) __atomic_store_n((p), (v), __ATOMIC_RELEASE)

static void ring_copy_in(uint8_t *buf, uint32_t mask, uint32_t pos,
                         const uint8_t *src, size_t n)
{
    uint32_t off = pos & mask;
    size_t first = (size_t)((mask + 1u) - off);
    if (first > n) first = n;
    memcpy(buf + off, src, first);
    if (n > first) memcpy(buf, src + first, n - first);
}

static void ring_copy_out(uint8_t *dst, const uint8_t *buf, uint32_t mask,
                          uint32_t pos, size_t n)
{
    uint32_t off = pos & mask;
    size_t first = (size_t)((mask + 1u) - off);
    if (first > n) first = n;
    if (dst) {
        memcpy(dst, buf + off, first);
        if (n > first) memcpy(dst + first, buf, n - first);
    }
}

int spsc_ring_init(spsc_ring_t *rb, uint8_t *buf, uint32_t capacity)
{
    if (!rb || !buf || capacity < 2u || (capacity & (capacity - 1u)) != 0u)
        return -1;
    rb->buf = buf;
    rb->capacity = capacity;
    rb->mask = capacity - 1u;
    spsc_ring_reset(rb);
    return 0;
}

void spsc_ring_reset(spsc_ring_t *rb)
{
    ATOMIC_STORE_REL(&rb->head, 0u);
    ATOMIC_STORE_REL(&rb->tail, 0u);
    rb->drop_pushes = 0u;
    rb->drop_bytes = 0u;
}

size_t spsc_ring_push(spsc_ring_t *rb, const void *data, size_t n)
{
    uint32_t head, tail;
    size_t free_bytes;
    if (n == 0u) return 0u;
    if (!data || n > rb->capacity) {
        rb->drop_pushes++;
        rb->drop_bytes += (uint32_t)n;
        return 0u;
    }
    head = ATOMIC_LOAD_ACQ(&rb->head);
    tail = ATOMIC_LOAD_ACQ(&rb->tail); /* acquire：确保读到消费者释放的空间 */
    free_bytes = (size_t)(rb->capacity - (head - tail));
    if (n > free_bytes) {
        /* 核心策略：丢弃本次写入，绝不阻塞、绝不覆盖未读数据 */
        rb->drop_pushes++;
        rb->drop_bytes += (uint32_t)n;
        return 0u;
    }
    ring_copy_in(rb->buf, rb->mask, head, (const uint8_t *)data, n);
    /* release：先写完环形区数据，再发布新的 head */
    ATOMIC_STORE_REL(&rb->head, head + (uint32_t)n);
    return n;
}

size_t spsc_ring_pop_exact(spsc_ring_t *rb, void *out, size_t n)
{
    uint32_t tail, head;
    if (n == 0u || n > rb->capacity) return 0u;
    tail = ATOMIC_LOAD_ACQ(&rb->tail);
    head = ATOMIC_LOAD_ACQ(&rb->head); /* acquire：确保读到的数据已完整写入 */
    if ((size_t)(head - tail) < n) return 0u;
    ring_copy_out((uint8_t *)out, rb->buf, rb->mask, tail, n);
    ATOMIC_STORE_REL(&rb->tail, tail + (uint32_t)n);
    return n;
}

size_t spsc_ring_pop(spsc_ring_t *rb, void *out, size_t n)
{
    uint32_t tail, head;
    size_t avail;
    if (n == 0u) return 0u;
    tail = ATOMIC_LOAD_ACQ(&rb->tail);
    head = ATOMIC_LOAD_ACQ(&rb->head);
    avail = (size_t)(head - tail);
    if (avail == 0u) return 0u;
    if (n > avail) n = avail;
    ring_copy_out((uint8_t *)out, rb->buf, rb->mask, tail, n);
    ATOMIC_STORE_REL(&rb->tail, tail + (uint32_t)n);
    return n;
}

void spsc_ring_flush(spsc_ring_t *rb)
{
    uint32_t head = ATOMIC_LOAD_ACQ(&rb->head);
    ATOMIC_STORE_REL(&rb->tail, head);
}

size_t spsc_ring_used(const spsc_ring_t *rb)
{
    uint32_t head = ATOMIC_LOAD_ACQ(&rb->head);
    uint32_t tail = ATOMIC_LOAD_ACQ(&rb->tail);
    return (size_t)(head - tail);
}

size_t spsc_ring_free(const spsc_ring_t *rb)
{
    return (size_t)rb->capacity - spsc_ring_used(rb);
}

uint32_t spsc_ring_drop_pushes(const spsc_ring_t *rb)
{
    return ATOMIC_LOAD_REL(&rb->drop_pushes);
}

uint32_t spsc_ring_drop_bytes(const spsc_ring_t *rb)
{
    return ATOMIC_LOAD_REL(&rb->drop_bytes);
}
