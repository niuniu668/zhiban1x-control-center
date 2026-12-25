#include "mic_tee.h"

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
#include <poll.h>
#include <sched.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>
#endif

#include <pthread.h>
#include <string.h>

#ifdef _WIN32
typedef SOCKET sock_t;
#define SOCK_INVALID INVALID_SOCKET
static int sock_close(sock_t s) { return closesocket(s); }
static int sock_last_err(void) { return WSAGetLastError(); }
static int err_would_block(int e) { return e == WSAEWOULDBLOCK; }
static void sleep_ms(unsigned ms) { Sleep(ms); }
static int set_nonblock(sock_t s, int on) { u_long m = on ? 1ul : 0ul; return ioctlsocket(s, FIONBIO, &m); }
static uint64_t now_ms_monotonic(void)
{
    static LARGE_INTEGER freq = {0};
    LARGE_INTEGER c;
    if (!freq.QuadPart) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&c);
    return (uint64_t)((double)c.QuadPart * 1000.0 / (double)freq.QuadPart);
}
#else
typedef int sock_t;
#define SOCK_INVALID (-1)
static int sock_close(sock_t s) { return close(s); }
static int sock_last_err(void) { return errno; }
static int err_would_block(int e) { return e == EAGAIN || e == EWOULDBLOCK; }
static void sleep_ms(unsigned ms) { usleep(ms * 1000u); }
static int set_nonblock(sock_t s, int on)
{
    int f = fcntl(s, F_GETFL, 0);
    return f < 0 ? -1 : fcntl(s, F_SETFL, on ? (f | O_NONBLOCK) : (f & ~O_NONBLOCK));
}
static uint64_t now_ms_monotonic(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0u;
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)(ts.tv_nsec / 1000000L);
}
#endif

#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

#define MIC_TEE_RING_CAPACITY 16384u
#define MIC_TEE_RING_MASK     (MIC_TEE_RING_CAPACITY - 1u)

static uint8_t s_ring_buf[MIC_TEE_RING_CAPACITY];
static volatile uint32_t s_wr;
static volatile uint32_t s_rd;
static volatile uint32_t s_drop_frames;
static volatile uint32_t s_drop_bytes;
static volatile uint32_t s_frames_sent;
static volatile uint32_t s_clients_accepted;
static volatile uint32_t s_client_gen;
static volatile int s_client_active;
static volatile int s_stop;
static volatile int s_notify_fd = -1;
static sock_t s_listen_fd = SOCK_INVALID;
static pthread_t s_tid;
static int s_thread_started;

static int16_t s_residual[2];
static int s_residual_n;
static int16_t s_frame[MIC_TEE_FRAME_SAMPLES];
static int s_frame_n;
static uint32_t s_last_gen;

static void ring_flush(void)
{
    uint32_t wr = __atomic_load_n(&s_wr, __ATOMIC_ACQUIRE);
    __atomic_store_n(&s_rd, wr, __ATOMIC_RELEASE);
}

static size_t ring_push(const uint8_t *data, size_t n)
{
    uint32_t wr = __atomic_load_n(&s_wr, __ATOMIC_ACQUIRE);
    uint32_t rd = __atomic_load_n(&s_rd, __ATOMIC_ACQUIRE);
    uint32_t off;
    size_t first;

    if (n == 0u || n > MIC_TEE_RING_CAPACITY) return 0u;
    if (n > (size_t)(MIC_TEE_RING_CAPACITY - (wr - rd))) {
        __atomic_add_fetch(&s_drop_frames, 1u, __ATOMIC_RELAXED);
        __atomic_add_fetch(&s_drop_bytes, (uint32_t)n, __ATOMIC_RELAXED);
        return 0u;
    }
    off = wr & MIC_TEE_RING_MASK;
    first = (size_t)(MIC_TEE_RING_CAPACITY - off);
    if (first > n) first = n;
    memcpy(s_ring_buf + off, data, first);
    if (n > first) memcpy(s_ring_buf, data + first, n - first);
    __atomic_store_n(&s_wr, wr + (uint32_t)n, __ATOMIC_RELEASE);
    return n;
}

static size_t ring_pop_exact(uint8_t *out, size_t n)
{
    uint32_t rd = __atomic_load_n(&s_rd, __ATOMIC_ACQUIRE);
    uint32_t wr = __atomic_load_n(&s_wr, __ATOMIC_ACQUIRE);
    uint32_t off;
    size_t first;

    if (n == 0u || n > MIC_TEE_RING_CAPACITY) return 0u;
    if ((size_t)(wr - rd) < n) return 0u;
    off = rd & MIC_TEE_RING_MASK;
    first = (size_t)(MIC_TEE_RING_CAPACITY - off);
    if (first > n) first = n;
    memcpy(out, s_ring_buf + off, first);
    if (n > first) memcpy(out + first, s_ring_buf, n - first);
    __atomic_store_n(&s_rd, rd + (uint32_t)n, __ATOMIC_RELEASE);
    return n;
}

static void put_u16_le(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & 0xffu);
    p[1] = (uint8_t)((v >> 8) & 0xffu);
}

static void put_u32_le(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xffu);
    p[1] = (uint8_t)((v >> 8) & 0xffu);
    p[2] = (uint8_t)((v >> 16) & 0xffu);
    p[3] = (uint8_t)((v >> 24) & 0xffu);
}

static void zmic_pack_frame(uint8_t out[MIC_TEE_HEADER_SIZE + MIC_TEE_FRAME_BYTES],
                            const uint8_t pcm[MIC_TEE_FRAME_BYTES])
{
    out[0] = 'Z';
    out[1] = 'M';
    out[2] = 'I';
    out[3] = 'C';
    put_u32_le(out + 4, MIC_TEE_SAMPLE_RATE);
    put_u16_le(out + 8, MIC_TEE_CHANNELS);
    put_u16_le(out + 10, MIC_TEE_BITS);
    put_u32_le(out + 12, MIC_TEE_FRAME_BYTES);
    memcpy(out + MIC_TEE_HEADER_SIZE, pcm, MIC_TEE_FRAME_BYTES);
}

static void notify_main_loop(void)
{
    int fd = __atomic_load_n(&s_notify_fd, __ATOMIC_ACQUIRE);
    if (fd < 0) return;
#ifdef _WIN32
    {
        char c = 'N';
        (void)send((sock_t)fd, &c, 1, 0);
    }
#else
    {
        uint8_t b = 1u;
        ssize_t r = write(fd, &b, 1);
        (void)r;
    }
#endif
}

static void mic_tee_push_sample(int16_t s)
{
    s_frame[s_frame_n++] = s;
    if (s_frame_n == MIC_TEE_FRAME_SAMPLES) {
        (void)ring_push((const uint8_t *)s_frame, MIC_TEE_FRAME_BYTES);
        s_frame_n = 0;
    }
}

void mic_tee_on_audio(const int16_t *data, int len, void *user_data)
{
    int idx = 0;
    int frames;
    int used;
    int i;

    (void)user_data;
    {
        uint32_t gen = __atomic_load_n(&s_client_gen, __ATOMIC_ACQUIRE);
        if (gen != s_last_gen) {
            s_last_gen = gen;
            s_residual_n = 0;
            s_frame_n = 0;
        }
    }
    if (!__atomic_load_n(&s_client_active, __ATOMIC_ACQUIRE)) {
        s_residual_n = 0;
        s_frame_n = 0;
        return;
    }
    if (!data || len <= 0) return;

    if (s_residual_n > 0) {
        int need = 3 - s_residual_n;
        int avail = need < len ? need : len;
        int16_t group[3];
        for (i = 0; i < s_residual_n; i++) group[i] = s_residual[i];
        for (i = 0; i < avail; i++) group[s_residual_n + i] = data[i];
        if (avail == need) {
            mic_tee_push_sample(group[0]);
            idx = avail;
            s_residual_n = 0;
        } else {
            int total = s_residual_n + avail;
            for (i = 0; i < total; i++) s_residual[i] = group[i];
            s_residual_n = total;
            return;
        }
    }

    frames = (len - idx) / 3;
    for (i = 0; i < frames; i++) mic_tee_push_sample(data[idx + i * 3]);
    used = idx + frames * 3;
    s_residual_n = len - used;
    for (i = 0; i < s_residual_n; i++) s_residual[i] = data[used + i];
}

static int send_frame_nonblock(sock_t cfd, const uint8_t *data, size_t len)
{
    size_t off = 0;
    const uint64_t deadline = now_ms_monotonic() + (uint64_t)MIC_TEE_STALL_MS;
    while (off < len) {
        int n;
        if (__atomic_load_n(&s_stop, __ATOMIC_ACQUIRE)) return -1;
        n = (int)send(cfd, (const char *)(data + off), (int)(len - off), MSG_NOSIGNAL);
        if (n > 0) {
            off += (size_t)n;
            continue;
        }
        if (n < 0 && err_would_block(sock_last_err())) {
            uint64_t now = now_ms_monotonic();
            uint64_t rem;
            if (now >= deadline) return -1;
            rem = deadline - now;
            sleep_ms(rem < 10u ? (unsigned)rem : 10u);
            continue;
        }
        return -1;
    }
    return 0;
}

static void serve_client(sock_t cfd)
{
    uint8_t pcm[MIC_TEE_FRAME_BYTES];
    uint8_t frame[MIC_TEE_HEADER_SIZE + MIC_TEE_FRAME_BYTES];
    int one = 1;

    (void)set_nonblock(cfd, 1);
    (void)setsockopt(cfd, IPPROTO_TCP, TCP_NODELAY, (const char *)&one, sizeof(one));

    ring_flush();
    __atomic_add_fetch(&s_client_gen, 1u, __ATOMIC_RELEASE);
    __atomic_store_n(&s_client_active, 1, __ATOMIC_RELEASE);
    notify_main_loop();

    while (!__atomic_load_n(&s_stop, __ATOMIC_ACQUIRE)) {
        if (ring_pop_exact(pcm, MIC_TEE_FRAME_BYTES) == MIC_TEE_FRAME_BYTES) {
            zmic_pack_frame(frame, pcm);
            if (send_frame_nonblock(cfd, frame, sizeof(frame)) != 0) break;
            __atomic_add_fetch(&s_frames_sent, 1u, __ATOMIC_RELAXED);
        } else {
            sleep_ms(10);
        }
    }

    sock_close(cfd);
    __atomic_store_n(&s_client_active, 0, __ATOMIC_RELEASE);
    notify_main_loop();
    ring_flush();
}

static void *mic_tee_thread_func(void *arg)
{
    (void)arg;
#ifdef __linux__
    (void)prctl(PR_SET_NAME, "mic_tee");
#endif
    while (!__atomic_load_n(&s_stop, __ATOMIC_ACQUIRE)) {
        sock_t cfd;
#ifdef _WIN32
        fd_set rfds;
        struct timeval tv;
        FD_ZERO(&rfds);
        FD_SET(s_listen_fd, &rfds);
        tv.tv_sec = 0;
        tv.tv_usec = 200000L;
        if (select(0, &rfds, NULL, NULL, &tv) <= 0) continue;
#else
        struct pollfd pfd;
        int rc;
        pfd.fd = s_listen_fd;
        pfd.events = POLLIN;
        pfd.revents = 0;
        rc = poll(&pfd, 1, 200);
        if (rc <= 0 || !(pfd.revents & POLLIN)) continue;
#endif
        cfd = accept(s_listen_fd, NULL, NULL);
        if (cfd == SOCK_INVALID) continue;
        __atomic_add_fetch(&s_clients_accepted, 1u, __ATOMIC_RELAXED);
        serve_client(cfd);
    }
    return NULL;
}

int mic_tee_start(int notify_fd)
{
    sock_t fd;
    struct sockaddr_in addr;
    int one = 1;
    pthread_attr_t attr;
    struct sched_param sp;
    int rc;

    if (s_thread_started) return 0;
#ifdef _WIN32
    {
        WSADATA wsa;
        if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) return -1;
    }
#endif
    __atomic_store_n(&s_stop, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&s_client_active, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&s_notify_fd, notify_fd, __ATOMIC_RELEASE);
    ring_flush();

    fd = (sock_t)socket(AF_INET, SOCK_STREAM, 0);
    if (fd == SOCK_INVALID) goto fail;
    (void)setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, (const char *)&one, sizeof(one));
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)MIC_TEE_PORT);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) != 0) goto fail;
    if (listen(fd, 1) != 0) goto fail;
    if (set_nonblock(fd, 1) != 0) goto fail;
    s_listen_fd = fd;

    pthread_attr_init(&attr);
    (void)pthread_attr_setstacksize(&attr, MIC_TEE_STACK_SIZE);
    (void)pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
    (void)pthread_attr_setschedpolicy(&attr, SCHED_OTHER);
    memset(&sp, 0, sizeof(sp));
    sp.sched_priority = 0;
    (void)pthread_attr_setschedparam(&attr, &sp);
    rc = pthread_create(&s_tid, &attr, mic_tee_thread_func, NULL);
    pthread_attr_destroy(&attr);
    if (rc != 0) goto fail;
    s_thread_started = 1;
    return 0;

fail:
    if (fd != SOCK_INVALID) sock_close(fd);
    s_listen_fd = SOCK_INVALID;
#ifdef _WIN32
    WSACleanup();
#endif
    return -1;
}

void mic_tee_stop(void)
{
    if (!s_thread_started) return;
    __atomic_store_n(&s_stop, 1, __ATOMIC_RELEASE);
    pthread_join(s_tid, NULL);
    s_thread_started = 0;
    if (s_listen_fd != SOCK_INVALID) {
        sock_close(s_listen_fd);
        s_listen_fd = SOCK_INVALID;
    }
    __atomic_store_n(&s_client_active, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&s_notify_fd, -1, __ATOMIC_RELEASE);
    ring_flush();
#ifdef _WIN32
    WSACleanup();
#endif
}

int mic_tee_is_client_active(void)
{
    return __atomic_load_n(&s_client_active, __ATOMIC_ACQUIRE);
}

uint32_t mic_tee_drop_frames(void)
{
    return __atomic_load_n(&s_drop_frames, __ATOMIC_RELAXED);
}

uint32_t mic_tee_frames_sent(void)
{
    return __atomic_load_n(&s_frames_sent, __ATOMIC_RELAXED);
}

uint32_t mic_tee_clients_accepted(void)
{
    return __atomic_load_n(&s_clients_accepted, __ATOMIC_RELAXED);
}
