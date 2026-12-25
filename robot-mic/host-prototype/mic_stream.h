#ifndef MIC_STREAM_H
#define MIC_STREAM_H

#include <stdint.h>
#include "spsc_ring.h"
#include "zmic_proto.h"

#ifdef __cplusplus
extern "C" {
#endif

#define MIC_STREAM_DEFAULT_PORT 19876u

typedef struct {
    uint16_t port;            /* 默认 19876，仅绑定 127.0.0.1 */
    uint32_t sample_rate;     /* 16000 */
    uint16_t channels;        /* 1 */
    uint16_t bits;            /* 16 */
    uint32_t frame_bytes;     /* 每帧 payload 字节数，默认 640（20ms） */
    uint32_t max_stall_ms;    /* 单帧向客户端发送的最长容忍时间，默认 500ms，超时踢掉慢客户端 */
} mic_server_config_t;

typedef struct {
    spsc_ring_t *ring;
    mic_server_config_t cfg;
    uintptr_t listen_sock;    /* 内部 socket 句柄（跨平台用 uintptr_t 隐藏 SOCKET） */
    volatile int stop_flag;   /* __atomic 访问 */
    volatile uint32_t clients_accepted;
    volatile uint32_t frames_sent;
    uint8_t pcm[2048];                       /* 移出线程栈，随实例静态/全局分配 */
    uint8_t frame[2048 + ZMIC_HEADER_SIZE];  /* 移出线程栈，避免 32KB 栈偏紧 */
} mic_server_t;

/* 配置默认值：port=19876, 16kHz/1ch/16bit, frame_bytes=640, max_stall_ms=500 */
void mic_server_config_default(mic_server_config_t *cfg);

/*
 * 创建监听 socket（127.0.0.1:cfg.port，SO_REUSEADDR，非阻塞 listen）。
 * 内部处理 Winsock2 WSAStartup。成功返回 0，失败返回 -1（调用方可立即换端口重试）。
 */
int mic_server_open(mic_server_t *srv, spsc_ring_t *ring, const mic_server_config_t *cfg);

/*
 * 服务主循环（在调用线程或独立线程中运行，直到 mic_server_stop）：
 * - 无客户端：select 100ms 超时轮询 stop_flag，并 flush 环缓冲避免无意义积压（生产者永远不阻塞）。
 * - 客户端连入：TCP_NODELAY + 非阻塞 socket，先 flush 一次只发新数据；按 frame_bytes 凑帧，
 *   每帧前加 16B ZMIC 头发送；凑不够一帧时 10ms 短睡不空转。
 * - 断开/写阻塞超过 max_stall_ms：关闭该客户端并回到 accept（重连后可继续接收）。
 */
void mic_server_run(mic_server_t *srv);

void mic_server_stop(mic_server_t *srv);
void mic_server_close(mic_server_t *srv); /* 关闭 listen socket 并 WSACleanup（幂等） */

#ifdef __cplusplus
}
#endif
#endif /* MIC_STREAM_H */
