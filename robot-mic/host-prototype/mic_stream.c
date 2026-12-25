#include "mic_stream.h"

#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#else
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

#include <string.h>
#include <time.h>

/* Linux 上防止向已断开 socket 写数据触发 SIGPIPE 杀掉宿主进程（Windows 无 SIGPIPE，传 0） */
#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

#ifdef _WIN32
typedef SOCKET sock_t;
#define SOCK_INVALID INVALID_SOCKET
static int sock_close(sock_t s) { return closesocket(s); }
static int sock_last_err(void) { return WSAGetLastError(); }
static int err_would_block(int e) { return e == WSAEWOULDBLOCK; }
static void sleep_ms(unsigned ms) { Sleep(ms); }
static int set_nonblock(sock_t s, int on) { u_long m = on ? 1ul : 0ul; return ioctlsocket(s, FIONBIO, &m); }
#else
typedef int sock_t;
#define SOCK_INVALID (-1)
static int sock_close(sock_t s) { return close(s); }
static int sock_last_err(void) { return errno; }
static int err_would_block(int e) { return e == EAGAIN || e == EWOULDBLOCK; }
static void sleep_ms(unsigned ms) { usleep(ms * 1000u); }
static int set_nonblock(sock_t s, int on) {
    int f = fcntl(s, F_GETFL, 0);
    return f < 0 ? -1 : fcntl(s, F_SETFL, on ? (f | O_NONBLOCK) : (f & ~O_NONBLOCK));
}
#endif

static int is_stop(mic_server_t *srv)
{
    return __atomic_load_n(&srv->stop_flag, __ATOMIC_ACQUIRE);
}

/* 真实单调时钟（毫秒），不受 CLOCK_REALTIME 跳变影响 */
static uint64_t now_ms_monotonic(void)
{
#ifdef _WIN32
    static LARGE_INTEGER freq = {0};
    LARGE_INTEGER c;
    if (!freq.QuadPart) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&c);
    return (uint64_t)((double)c.QuadPart * 1000.0 / (double)freq.QuadPart);
#else
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0u;
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)(ts.tv_nsec / 1000000L);
#endif
}

void mic_server_config_default(mic_server_config_t *cfg)
{
    memset(cfg, 0, sizeof(*cfg));
    cfg->port = (uint16_t)MIC_STREAM_DEFAULT_PORT;
    cfg->sample_rate = ZMIC_DEFAULT_RATE;
    cfg->channels = ZMIC_DEFAULT_CH;
    cfg->bits = ZMIC_DEFAULT_BITS;
    cfg->frame_bytes = ZMIC_FRAME_BYTES;
    cfg->max_stall_ms = 500u;
}

int mic_server_open(mic_server_t *srv, spsc_ring_t *ring, const mic_server_config_t *cfg)
{
    sock_t fd;
    struct sockaddr_in addr;
    int one = 1;

    if (!srv || !ring || !cfg || cfg->frame_bytes == 0u) return -1;
    memset(srv, 0, sizeof(*srv));
    srv->ring = ring;
    srv->cfg = *cfg;
    srv->listen_sock = (uintptr_t)SOCK_INVALID;

#ifdef _WIN32
    {
        WSADATA wsa;
        if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) return -1;
    }
#endif

    fd = (sock_t)socket(AF_INET, SOCK_STREAM, 0);
    if (fd == SOCK_INVALID) goto fail;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, (const char *)&one, sizeof(one));

    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons(cfg->port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK); /* 只监听回环 */

    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) != 0) goto fail;
    if (listen(fd, 4) != 0) goto fail;
    if (set_nonblock(fd, 1) != 0) goto fail;

    srv->listen_sock = (uintptr_t)fd;
    return 0;

fail:
    if (fd != SOCK_INVALID) sock_close(fd);
#ifdef _WIN32
    WSACleanup();
#endif
    return -1;
}

void mic_server_close(mic_server_t *srv)
{
    if (!srv) return;
    if (srv->listen_sock != (uintptr_t)SOCK_INVALID) {
        sock_close((sock_t)srv->listen_sock);
        srv->listen_sock = (uintptr_t)SOCK_INVALID;
    }
#ifdef _WIN32
    WSACleanup();
#endif
}

void mic_server_stop(mic_server_t *srv)
{
    __atomic_store_n(&srv->stop_flag, 1, __ATOMIC_RELEASE);
}

/* 非阻塞发送完整帧；遇对端断开或超过 stall_budget_ms 返回 -1 */
static int send_full_nonblock(mic_server_t *srv, sock_t cfd,
                              const uint8_t *data, size_t len)
{
    size_t off = 0;
    const uint32_t stall_max = srv->cfg.max_stall_ms ? srv->cfg.max_stall_ms : 500u;
    const uint64_t deadline = now_ms_monotonic() + (uint64_t)stall_max;
    while (off < len) {
        int n;
        if (is_stop(srv)) return -1;
        n = (int)send(cfd, (const char *)(data + off), (int)(len - off), MSG_NOSIGNAL);
        if (n > 0) {
            off += (size_t)n;
            continue;
        }
        if (n < 0 && err_would_block(sock_last_err())) {
            uint64_t now = now_ms_monotonic();
            if (now >= deadline) return -1; /* 慢客户端超时 */
            {
                uint64_t rem = deadline - now;
                sleep_ms(rem < 10u ? (unsigned)rem : 10u);
            }
            continue;
        }
        return -1;
    }
    return 0;
}

static void serve_client(mic_server_t *srv, sock_t cfd)
{
    uint8_t *pcm = srv->pcm;
    uint8_t *frame = srv->frame;
    zmic_meta_t meta;
    int one = 1;

    if (srv->cfg.frame_bytes > sizeof(srv->pcm)) return;
    setsockopt(cfd, IPPROTO_TCP, TCP_NODELAY, (const char *)&one, sizeof(one));
    set_nonblock(cfd, 1);

    /* 丢掉连接前积压在 ring 里的旧数据，只发实时新数据 */
    spsc_ring_flush(srv->ring);

    meta.sample_rate = srv->cfg.sample_rate;
    meta.channels = srv->cfg.channels;
    meta.bits = srv->cfg.bits;
    meta.payload_bytes = srv->cfg.frame_bytes;

    while (!is_stop(srv)) {
        size_t n;
        if (spsc_ring_used(srv->ring) < srv->cfg.frame_bytes) {
            sleep_ms(10);
            continue;
        }
        n = spsc_ring_pop_exact(srv->ring, pcm, srv->cfg.frame_bytes);
        if (n != srv->cfg.frame_bytes) continue;
        if (zmic_pack_frame(frame, sizeof(srv->frame), &meta, pcm, (uint32_t)n) == 0u)
            break;
        if (send_full_nonblock(srv, cfd, frame, ZMIC_HEADER_SIZE + n) != 0)
            break;
        __atomic_add_fetch(&srv->frames_sent, 1u, __ATOMIC_RELAXED);
    }
    sock_close(cfd);
}

void mic_server_run(mic_server_t *srv)
{
    sock_t lfd = (sock_t)srv->listen_sock;
    while (!is_stop(srv)) {
        fd_set rfds;
        struct timeval tv;
        sock_t cfd;

        /* 无客户端时清空环内数据，避免 16KB 缓冲塞满后无意义丢帧/陈旧积压 */
        spsc_ring_flush(srv->ring);

        FD_ZERO(&rfds);
        FD_SET(lfd, &rfds);
        tv.tv_sec = 0;
        tv.tv_usec = 100000; /* 100ms 检查一次 stop_flag */
        if (select((int)(lfd + 1), &rfds, NULL, NULL, &tv) <= 0)
            continue;

        cfd = (sock_t)accept(lfd, NULL, NULL);
        if (cfd == SOCK_INVALID) continue;
        __atomic_add_fetch(&srv->clients_accepted, 1u, __ATOMIC_RELAXED);
        serve_client(srv, cfd);
    }
}
