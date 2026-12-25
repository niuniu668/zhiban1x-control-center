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
#include <pthread.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#endif

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "mic_tee.h"

#ifdef _WIN32
typedef SOCKET sock_t;
#define SOCK_INVALID INVALID_SOCKET
static int sock_close(sock_t s) { return closesocket(s); }
static void sleep_ms(unsigned ms) { Sleep(ms); }
static double now_ms(void)
{
    static LARGE_INTEGER freq = {0};
    LARGE_INTEGER c;
    if (!freq.QuadPart) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&c);
    return (double)c.QuadPart * 1000.0 / (double)freq.QuadPart;
}
typedef HANDLE thread_t;
#define THREAD_RET DWORD WINAPI
static thread_t thread_create(THREAD_RET (*fn)(LPVOID), LPVOID arg)
{
    return CreateThread(NULL, 0, fn, arg, 0, NULL);
}
static void thread_join(thread_t t) { WaitForSingleObject(t, 5000); CloseHandle(t); }
#else
typedef int sock_t;
#define SOCK_INVALID (-1)
static int sock_close(sock_t s) { return close(s); }
static void sleep_ms(unsigned ms) { usleep(ms * 1000u); }
static double now_ms(void)
{
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (double)tv.tv_sec * 1000.0 + (double)tv.tv_usec / 1000.0;
}
typedef pthread_t thread_t;
#define THREAD_RET void *
static thread_t thread_create(THREAD_RET (*fn)(void *), void *arg)
{
    thread_t t;
    pthread_create(&t, NULL, fn, arg);
    return t;
}
static void thread_join(thread_t t) { pthread_join(t, NULL); }
#endif

static int g_failures = 0;
static int g_passes = 0;

#define CHECK(cond, ...) do { \
    if (cond) { g_passes++; } \
    else { g_failures++; printf("  [FAIL] line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } \
} while (0)

static int set_nonblock(sock_t s, int on)
{
#ifdef _WIN32
    u_long m = on ? 1ul : 0ul;
    return ioctlsocket(s, FIONBIO, &m);
#else
    int f = fcntl(s, F_GETFL, 0);
    return f < 0 ? -1 : fcntl(s, F_SETFL, on ? (f | O_NONBLOCK) : (f & ~O_NONBLOCK));
#endif
}

static sock_t connect_loopback(uint16_t port, int timeout_ms)
{
    sock_t s = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons(port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (s == SOCK_INVALID) return SOCK_INVALID;
    (void)set_nonblock(s, 1);
    (void)connect(s, (struct sockaddr *)&addr, sizeof(addr));
    {
#ifdef _WIN32
        fd_set wfds;
        struct timeval tv;
        FD_ZERO(&wfds);
        FD_SET(s, &wfds);
        tv.tv_sec = timeout_ms / 1000;
        tv.tv_usec = (long)(timeout_ms % 1000) * 1000L;
        if (select(0, NULL, &wfds, NULL, &tv) <= 0) { sock_close(s); return SOCK_INVALID; }
        {
            int err = 0;
            int len = sizeof(err);
            getsockopt(s, SOL_SOCKET, SO_ERROR, (char *)&err, &len);
            if (err != 0) { sock_close(s); return SOCK_INVALID; }
        }
#else
        struct timeval tv;
        fd_set wfds;
        int err = 0;
        socklen_t len = sizeof(err);
        tv.tv_sec = timeout_ms / 1000;
        tv.tv_usec = (timeout_ms % 1000) * 1000;
        FD_ZERO(&wfds);
        FD_SET(s, &wfds);
        if (select((int)s + 1, NULL, &wfds, NULL, &tv) <= 0) { sock_close(s); return SOCK_INVALID; }
        if (getsockopt(s, SOL_SOCKET, SO_ERROR, &err, &len) != 0 || err != 0) {
            sock_close(s);
            return SOCK_INVALID;
        }
#endif
    }
    (void)set_nonblock(s, 0);
#ifdef _WIN32
    {
        DWORD to = (DWORD)timeout_ms;
        setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, (const char *)&to, sizeof(to));
        setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, (const char *)&to, sizeof(to));
    }
#else
    {
        struct timeval to;
        to.tv_sec = timeout_ms / 1000;
        to.tv_usec = (timeout_ms % 1000) * 1000;
        setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &to, sizeof(to));
        setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &to, sizeof(to));
    }
#endif
    return s;
}

static int make_notify_pair(sock_t *local, sock_t *remote)
{
    sock_t l = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in addr;
    socklen_t alen = sizeof(addr);
    int one = 1;
    if (l == SOCK_INVALID) return -1;
    (void)setsockopt(l, SOL_SOCKET, SO_REUSEADDR, (const char *)&one, sizeof(one));
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = 0;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(l, (struct sockaddr *)&addr, sizeof(addr)) != 0 || listen(l, 1) != 0) {
        sock_close(l);
        return -1;
    }
    if (getsockname(l, (struct sockaddr *)&addr, &alen) != 0) {
        sock_close(l);
        return -1;
    }
    *local = connect_loopback(ntohs(addr.sin_port), 1000);
    if (*local == SOCK_INVALID) { sock_close(l); return -1; }
    *remote = accept(l, NULL, NULL);
    sock_close(l);
    if (*remote == SOCK_INVALID) { sock_close(*local); return -1; }
    (void)set_nonblock(*remote, 1);
    return 0;
}

static int count_notify_bytes(sock_t s)
{
    char buf[64];
    int total = 0;
    int n;
    while ((n = recv(s, buf, sizeof(buf), 0)) > 0) total += n;
    return total;
}

static int wait_notify(sock_t s, int want, int timeout_ms)
{
    double deadline = now_ms() + (double)timeout_ms;
    int total = 0;
    while (now_ms() < deadline) {
        total += count_notify_bytes(s);
        if (total >= want) return total;
        sleep_ms(10);
    }
    return total;
}

static int wait_active(int want, int timeout_ms)
{
    double deadline = now_ms() + (double)timeout_ms;
    while (now_ms() < deadline) {
        if (mic_tee_is_client_active() == want) return 1;
        sleep_ms(10);
    }
    return 0;
}

static uint32_t wait_frames_sent(uint32_t want, int timeout_ms)
{
    double deadline = now_ms() + (double)timeout_ms;
    while (now_ms() < deadline) {
        uint32_t n = mic_tee_frames_sent();
        if (n >= want) return n;
        sleep_ms(10);
    }
    return mic_tee_frames_sent();
}

static void close_reset(sock_t s)
{
    struct linger lg;
    lg.l_onoff = 1;
    lg.l_linger = 0;
    (void)setsockopt(s, SOL_SOCKET, SO_LINGER, (const char *)&lg, sizeof(lg));
    sock_close(s);
}

static int16_t sine_sample(uint32_t idx)
{
    double t = (double)idx / 16000.0;
    return (int16_t)(12000.0 * sin(2.0 * 3.14159265358979323846 * 440.0 * t));
}

typedef struct {
    volatile int stop;
    uint32_t sample_idx;
    int fast_drop;
    double elapsed_ms;
} prod_ctx_t;

#ifdef _WIN32
static DWORD WINAPI producer_thread(LPVOID arg)
#else
static void *producer_thread(void *arg)
#endif
{
    prod_ctx_t *ctx = (prod_ctx_t *)arg;
    const int batch_sizes[] = {7, 5, 1, 11, 2, 4, 13, 3};
    int step = 0;
    double t0 = now_ms();
    int16_t batch[64];

    while (!ctx->stop) {
        int b = batch_sizes[step++ % (int)(sizeof(batch_sizes) / sizeof(batch_sizes[0]))];
        for (int i = 0; i < b; i++) {
            uint32_t s = ctx->sample_idx + (uint32_t)i;
            batch[i * 3 + 0] = sine_sample(s);
            batch[i * 3 + 1] = 0x5555;
            batch[i * 3 + 2] = 0xAAAA;
        }
        (void)mic_tee_on_audio(batch, b * 3, NULL);
        ctx->sample_idx += (uint32_t)b;
        if (ctx->fast_drop) {
            if (ctx->sample_idx > 200000u) break;
        } else {
            sleep_ms(20);
        }
    }
    ctx->elapsed_ms = now_ms() - t0;
    return 0;
}

static int recv_exact(sock_t s, uint8_t *buf, size_t n)
{
    size_t off = 0;
    while (off < n) {
        int r = recv(s, (char *)(buf + off), (int)(n - off), 0);
        if (r <= 0) return -1;
        off += (size_t)r;
    }
    return 0;
}

static int read_and_verify_frames(sock_t s, int count, uint32_t *expected_start)
{
    uint8_t frame[MIC_TEE_HEADER_SIZE + MIC_TEE_FRAME_BYTES];
    for (int i = 0; i < count; i++) {
        if (recv_exact(s, frame, sizeof(frame)) != 0) return -1;
        if (memcmp(frame, "ZMIC", 4) != 0) return -2;
        uint32_t rate = (uint32_t)frame[4] | ((uint32_t)frame[5] << 8) |
                        ((uint32_t)frame[6] << 16) | ((uint32_t)frame[7] << 24);
        uint16_t ch = (uint16_t)(frame[8] | (frame[9] << 8));
        uint16_t bits = (uint16_t)(frame[10] | (frame[11] << 8));
        uint32_t plen = (uint32_t)frame[12] | ((uint32_t)frame[13] << 8) |
                        ((uint32_t)frame[14] << 16) | ((uint32_t)frame[15] << 24);
        if (rate != MIC_TEE_SAMPLE_RATE || ch != MIC_TEE_CHANNELS ||
            bits != MIC_TEE_BITS || plen != MIC_TEE_FRAME_BYTES) return -3;
        for (uint32_t k = 0; k < MIC_TEE_FRAME_SAMPLES; k++) {
            int16_t got;
            int16_t want;
            memcpy(&got, frame + MIC_TEE_HEADER_SIZE + k * 2, 2);
            want = sine_sample((*expected_start) + k);
            if ((int)got == 0x5555 || (int)got == -21846) return -4;
            if (abs((int)got - (int)want) > 1) {
                printf("  [diag] sample idx=%u got=%d want=%d\n",
                       (*expected_start) + k, (int)got, (int)want);
                return -5;
            }
        }
        *expected_start += MIC_TEE_FRAME_SAMPLES;
    }
    return 0;
}

int main(void)
{
#ifdef _WIN32
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) { printf("WSAStartup failed\n"); return 2; }
#endif
    sock_t notify_local = SOCK_INVALID, notify_remote = SOCK_INVALID;
    prod_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));

    printf("[TEST 1] mic_tee_start + no-client callback fast return...\n");
    CHECK(make_notify_pair(&notify_local, &notify_remote) == 0, "notify socket pair failed");
    CHECK(mic_tee_start((int)notify_local) == 0, "mic_tee_start failed");
    CHECK(wait_active(0, 500), "initial client_active should be 0");
    {
        int16_t dummy[1536];
        double t0, dt;
        memset(dummy, 0x22, sizeof(dummy));
        t0 = now_ms();
        for (int i = 0; i < 500; i++) (void)mic_tee_on_audio(dummy, 1536, NULL);
        dt = now_ms() - t0;
        CHECK(dt < 100.0, "no-client callback too slow: %.2f ms", dt);
    }

    printf("[TEST 2] connect -> active edge + notify + 3ch residual aligned 440Hz mic0...\n");
    sock_t c1 = connect_loopback(MIC_TEE_PORT, 2000);
    CHECK(c1 != SOCK_INVALID, "client1 connect failed");
    CHECK(wait_active(1, 2000), "client_active should become 1");
    int n1 = wait_notify(notify_remote, 1, 1000);
    CHECK(n1 >= 1, "connect notification missing (got %d)", n1);

    thread_t th = thread_create(producer_thread, &ctx);
    uint32_t expected = 0;
    int rc1 = (c1 != SOCK_INVALID) ? read_and_verify_frames(c1, 15, &expected) : -99;
    CHECK(rc1 == 0, "client1 3ch-aligned mic0 verification failed rc=%d", rc1);
    uint32_t frames_before = wait_frames_sent(15u, 1000);
    CHECK(frames_before >= 15u, "frames_sent=%u < 15", frames_before);

    printf("[TEST 3] disconnect -> inactive edge + notify + reconnect...\n");
    if (c1 != SOCK_INVALID) close_reset(c1);
    CHECK(wait_active(0, 2000), "client_active should return to 0 after disconnect");
    int n2 = wait_notify(notify_remote, 1, 1000);
    CHECK(n2 >= 1, "disconnect notification missing (got %d)", n2);

    __atomic_store_n(&ctx.stop, 1, __ATOMIC_RELEASE);
    thread_join(th);
    ctx.stop = 0;
    ctx.sample_idx = 0;
    expected = 0;

    sock_t c2 = connect_loopback(MIC_TEE_PORT, 2000);
    CHECK(c2 != SOCK_INVALID, "client2 reconnect failed");
    CHECK(wait_active(1, 2000), "client_active should be 1 after reconnect");
    int n3 = wait_notify(notify_remote, 1, 1000);
    CHECK(n3 >= 1, "reconnect notification missing (got %d)", n3);
    th = thread_create(producer_thread, &ctx);
    int rc2 = (c2 != SOCK_INVALID) ? read_and_verify_frames(c2, 5, &expected) : -99;
    CHECK(rc2 == 0, "client2 reconnect frames failed rc=%d", rc2);
    CHECK(mic_tee_clients_accepted() >= 2u, "clients_accepted=%u < 2", mic_tee_clients_accepted());

    printf("[TEST 4] wakeup self-heal guard (main-loop side)...\n");
    {
        int wakeup_started = 1;
        int paused = 1;
        if (wakeup_started && !mic_tee_is_client_active()) paused = 0;
        CHECK(paused == 1, "self-heal must not resume wakeup while client active");
    }
    if (c2 != SOCK_INVALID) close_reset(c2);
    CHECK(wait_active(0, 2000), "client_active should be 0 after client2 close");
    {
        int wakeup_started = 1;
        int paused = 1;
        if (wakeup_started && !mic_tee_is_client_active()) paused = 0;
        CHECK(paused == 0, "self-heal should resume wakeup when client gone");
    }

    printf("[TEST 5] full-ring drop-new non-blocking (slow consumer)...\n");
    {
        sock_t c3 = connect_loopback(MIC_TEE_PORT, 2000);
        CHECK(c3 != SOCK_INVALID, "client3 connect failed");
        CHECK(wait_active(1, 2000), "client3 active");
        __atomic_store_n(&ctx.stop, 1, __ATOMIC_RELEASE);
        thread_join(th);
        ctx.fast_drop = 1;
        ctx.stop = 0;
        thread_t th2 = thread_create(producer_thread, &ctx);
        sleep_ms(400);
        __atomic_store_n(&ctx.stop, 1, __ATOMIC_RELEASE);
        thread_join(th2);
        CHECK(mic_tee_drop_frames() > 0u, "expected drop_frames>0 with stalled consumer, got %u",
              mic_tee_drop_frames());
        CHECK(ctx.elapsed_ms < 1000.0, "fast-drop producer blocked: %.2f ms", ctx.elapsed_ms);
        if (c3 != SOCK_INVALID) close_reset(c3);
    }

    mic_tee_stop();
    if (notify_local != SOCK_INVALID) sock_close(notify_local);
    if (notify_remote != SOCK_INVALID) sock_close(notify_remote);
#ifdef _WIN32
    WSACleanup();
#endif

    printf("===============================================\n");
    printf("SUMMARY: passes=%d failures=%d -> %s\n", g_passes, g_failures,
           g_failures == 0 ? "ALL PASS" : "FAILED");
    return g_failures == 0 ? 0 : 1;
}
