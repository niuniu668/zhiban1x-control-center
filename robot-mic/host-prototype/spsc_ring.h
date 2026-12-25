#ifndef SPSC_RING_H
#define SPSC_RING_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* 默认 16KB：16kHz/16bit/mono 下约 512ms 音频 */
#define SPSC_RING_DEFAULT_CAPACITY 16384u

/*
 * 单生产者单消费者（SPSC）无锁字节环缓冲。
 *
 * 内存序假设（GCC/Clang __atomic 内建，兼容 mingw gcc 与 zig cc）：
 * - head 只由生产者写（release 发布已写入的数据）；消费者以 acquire 读 head。
 * - tail 只由消费者写（release 发布已消费的空间）；生产者以 acquire 读 tail。
 * - 消费者可通过 spsc_ring_flush() 把 tail 推进到当前 head（仅丢弃本消费者视角的旧数据），
 *   生产者绝不调用 reset/flush。
 * - 除 reset（要求外部保证静止状态）外，push/pop/used/free 均无锁且不睡眠。
 *
 * 丢帧策略：整批“丢弃本次写入”（drop-new）。
 * 当剩余空间 free < n 时，本次 push 一个字节也不写，直接增加 drop_pushes/drop_bytes
 * 计数并返回 0，绝不部分写入（保证上层 640B 音频帧在环内永远字节对齐、不被切碎），
 * 绝不覆盖未读旧数据，绝不阻塞或自旋等待消费者。
 */
typedef struct {
    uint8_t *buf;               /* 外部提供的存储（可静态分配，模块内部零 malloc） */
    uint32_t capacity;          /* 必须是 2 的幂 */
    uint32_t mask;              /* capacity - 1 */
    uint32_t head;              /* 单调递增写位置（仅生产者写） */
    uint32_t tail;              /* 单调递增读位置（仅消费者写） */
    uint32_t drop_pushes;       /* 仅生产者递增：因空间不足被整批丢弃的 push 次数 */
    uint32_t drop_bytes;        /* 仅生产者累加：被丢弃的字节总数（32-bit，无 64-bit 原子依赖） */
} spsc_ring_t;

/* 初始化；buf 由调用者提供，capacity 须为 >=2 的 2 的幂。成功返回 0，失败返回 -1。 */
int spsc_ring_init(spsc_ring_t *rb, uint8_t *buf, uint32_t capacity);

/* 仅用于初始化或外部已停止生产/消费后的复位（并发运行中请勿调用）。 */
void spsc_ring_reset(spsc_ring_t *rb);

/* 生产者：推入 n 字节；成功返回 n，空间不足整批丢弃返回 0。绝不阻塞。 */
size_t spsc_ring_push(spsc_ring_t *rb, const void *data, size_t n);

/* 消费者：最多弹出 n 字节到 out（可为 NULL 仅丢弃），返回实际弹出字节数。 */
size_t spsc_ring_pop(spsc_ring_t *rb, void *out, size_t n);

/* 消费者：仅当可读字节 >= n 时一次性弹出 n 字节并返回 n，否则不弹出并返回 0。 */
size_t spsc_ring_pop_exact(spsc_ring_t *rb, void *out, size_t n);

/* 消费者：丢弃当前已入队的全部字节（等价于 tail = 当前 head）。 */
void spsc_ring_flush(spsc_ring_t *rb);

size_t spsc_ring_used(const spsc_ring_t *rb);
size_t spsc_ring_free(const spsc_ring_t *rb);
uint32_t spsc_ring_drop_pushes(const spsc_ring_t *rb);
uint32_t spsc_ring_drop_bytes(const spsc_ring_t *rb);

#ifdef __cplusplus
}
#endif
#endif /* SPSC_RING_H */
