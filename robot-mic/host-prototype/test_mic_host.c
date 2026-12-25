/* 纯离线宿主机单元测试：SPSC ring / ZMIC 协议 / SPSC 并发 / TCP 19876 回环推流。
 * 仅使用本机 Winsock2 与 CreateThread，绝不涉及任何 adb/ssh/设备连接。
 */
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#endif

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "mic_stream.h"
#include "sine_gen.h"
#include "spsc_ring.h"
#include "zmic_proto.h"

static int g_failures = 0;
static int g_passes = 0;

#define CHECK(cond, ...) do { \
    if (cond) { g_passes++; } \
    else { g_failures++; printf("  [FAIL] line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } \
} while (0)

static double now_ms(void)
{
    static LARGE_INTEGER freq = {0};
    LARGE_INTEGER c;
    if (!freq.QuadPart) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&c);
    return (double)c.QuadPart * 1000.0 / (double)freq.QuadPart;
}

/* ---------------- 1. ring 空/满/环绕/部分读写 ---------------- */
static void test_ring_basic(void)
{
    printf("[TEST 1] SPSC ring empty/full/wrap/partial...\n");
    uint8_t storage[64];
    spsc_ring_t rb;
    CHECK(spsc_ring_init(&rb, storage, 63) == -1, "non-pow2 capacity must fail");
    CHECK(spsc_ring_init(&rb, storage, 64) == 0, "init 64 failed");

    uint8_t out[128];
    CHECK(spsc_ring_pop(&rb, out, 16) == 0, "pop on empty should be 0");
    CHECK(spsc_ring_pop_exact(&rb, out, 1) == 0, "pop_exact on empty should be 0");
    CHECK(spsc_ring_used(&rb) == 0 && spsc_ring_free(&rb) == 64, "empty used/free mismatch");

    /* 部分写入/部分读取 */
    uint8_t src[100], expect[256];
    for (int i = 0; i < 100; i++) src[i] = (uint8_t)(i + 1);
    CHECK(spsc_ring_push(&rb, src, 40) == 40, "push 40");
    CHECK(spsc_ring_used(&rb) == 40 && spsc_ring_free(&rb) == 24, "used/free after push40");
    CHECK(spsc_ring_pop_exact(&rb, out, 41) == 0 && spsc_ring_used(&rb) == 40, "pop_exact > used must not pop");
    CHECK(spsc_ring_pop(&rb, out, 15) == 15 && memcmp(out, src, 15) == 0, "partial pop 15");
    CHECK(spsc_ring_push(&rb, src + 40, 39) == 39, "push 39 across wrap (used=64 full)");
    CHECK(spsc_ring_used(&rb) == 64 && spsc_ring_free(&rb) == 0, "ring should be full");
    /* 环绕后读出 25 字节验证物理回绕拼接 */
    CHECK(spsc_ring_pop(&rb, out, 25) == 25, "pop 25");
    memcpy(expect, src + 15, 25);
    CHECK(memcmp(out, expect, 25) == 0, "wrap read data mismatch");
    /* 此时环内剩 src[40..78] 共 39B，free=25；再环绕写满 25B 后应恰好 64B */
    uint8_t src2[25];
    memset(src2, 0xA5, sizeof(src2));
    CHECK(spsc_ring_push(&rb, src2, sizeof(src2)) == sizeof(src2), "wrap write 25");
    CHECK(spsc_ring_used(&rb) == 64, "should be full at 64");
    size_t got = spsc_ring_pop(&rb, out, sizeof(out));
    CHECK(got == 64, "expected 64 remaining bytes, got %lu", (unsigned long)got);
    CHECK(memcmp(out, src + 40, 39) == 0 && memcmp(out + 39, src2, 25) == 0,
          "wrapped stream content mismatch");

    spsc_ring_flush(&rb);
    CHECK(spsc_ring_used(&rb) == 0 && spsc_ring_free(&rb) == 64, "flush failed");
    spsc_ring_reset(&rb);
    CHECK(spsc_ring_drop_pushes(&rb) == 0, "reset drop counter");
}

/* ---------------- 2. 满时 push 不阻塞 + 丢弃计数 + 不覆盖旧数据 ---------------- */
static void test_ring_full_nonblock_drop(void)
{
    printf("[TEST 2] Full ring push non-blocking drop policy...\n");
    static uint8_t storage[1024];
    spsc_ring_t rb;
    spsc_ring_init(&rb, storage, sizeof(storage));
    uint8_t fill[1024];
    memset(fill, 0x5A, sizeof(fill));
    CHECK(spsc_ring_push(&rb, fill, sizeof(fill)) == sizeof(fill), "initial fill");

    const int iters = 200000;
    double t0 = now_ms();
    int ok_all_dropped = 1;
    for (int i = 0; i < iters; i++) {
        if (spsc_ring_push(&rb, fill, 640) != 0) ok_all_dropped = 0;
    }
    double elapsed = now_ms() - t0;
    CHECK(ok_all_dropped, "full push must return 0 (dropped)");
    CHECK(elapsed < 500.0, "200k full pushes took too long (blocked?): %.2f ms", elapsed);
    CHECK(spsc_ring_drop_pushes(&rb) == (uint32_t)iters, "drop_pushes=%u", spsc_ring_drop_pushes(&rb));
    CHECK(spsc_ring_drop_bytes(&rb) == (uint32_t)iters * 640u, "drop_bytes mismatch");
    CHECK(spsc_ring_used(&rb) == 1024, "dropped writes must not change used");

    uint8_t verify[1024];
    CHECK(spsc_ring_pop_exact(&rb, verify, 1024) == 1024 && memcmp(verify, fill, 1024) == 0,
          "existing unread data must remain untouched after drops");
    printf("  200000 full pushes took %.3f ms, drop_pushes=%u\n", elapsed, spsc_ring_drop_pushes(&rb));
}

/* ---------------- 3. SPSC 并发冒烟：uint32 序列号严格单调递增 ---------------- */
typedef struct {
    spsc_ring_t *rb;
    volatile int stop;
    volatile uint32_t produced_u32;
} spsc_thread_ctx_t;

static DWORD WINAPI seq_producer_thread(LPVOID arg)
{
    spsc_thread_ctx_t *ctx = (spsc_thread_ctx_t *)arg;
    uint32_t seq = 0;
    uint32_t batch[64];
    while (!__atomic_load_n(&ctx->stop, __ATOMIC_ACQUIRE)) {
        for (int i = 0; i < 64; i++) batch[i] = seq + (uint32_t)i;
        if (spsc_ring_push(ctx->rb, batch, sizeof(batch)) == sizeof(batch))
            seq += 64u;
        /* 若满则整批丢弃，seq 不前进：消费者只会看到保留批次的序列号 */
    }
    return 0;
}

static void test_spsc_concurrency(void)
{
    printf("[TEST 3] SPSC concurrent producer/consumer smoke (sequence monotonic)...\n");
    static uint8_t storage[16384];
    spsc_ring_t rb;
    spsc_ring_init(&rb, storage, sizeof(storage));
    spsc_thread_ctx_t ctx = {&rb, 0, 0};
    HANDLE th = CreateThread(NULL, 0, seq_producer_thread, &ctx, 0, NULL);
    CHECK(th != NULL, "CreateThread producer failed");

    uint8_t buf[4096];
    uint32_t prev = 0;
    int have_prev = 0;
    uint64_t total_u32 = 0;
    int monotonic_ok = 1;
    double t0 = now_ms();
    while (now_ms() - t0 < 500.0) {
        /* 非对齐到单个 uint32 也无妨——pop 字节数恒取 4 的倍数 */
        size_t want = (size_t)((rand() % 128) + 1) * 4u;
        size_t got = spsc_ring_pop(&rb, buf, want);
        for (size_t off = 0; off + 4 <= got; off += 4) {
            uint32_t v;
            memcpy(&v, buf + off, 4);
            if (have_prev && v <= prev) monotonic_ok = 0;
            prev = v;
            have_prev = 1;
            total_u32++;
        }
    }
    __atomic_store_n(&ctx.stop, 1, __ATOMIC_RELEASE);
    WaitForSingleObject(th, 2000);
    CloseHandle(th);

    /* 排空剩余字节再校验一次（尾部不足 4B 不应发生，因所有 push/pop 均 4B 对齐） */
    size_t got;
    while ((got = spsc_ring_pop(&rb, buf, sizeof(buf))) > 0) {
        for (size_t off = 0; off + 4 <= got; off += 4) {
            uint32_t v;
            memcpy(&v, buf + off, 4);
            if (v <= prev) monotonic_ok = 0;
            prev = v;
            total_u32++;
        }
    }
    CHECK(monotonic_ok, "sequence numbers must be strictly increasing (no reorder/dup/corruption)");
    CHECK(total_u32 > 1000u, "consumer received too few items: %llu", (unsigned long long)total_u32);
    printf("  consumer verified %llu uint32 values strictly monotonic, drop_pushes=%u\n",
           (unsigned long long)total_u32, spsc_ring_drop_pushes(&rb));
}

/* ---------------- 4. 帧头打包/解析 round-trip ---------------- */
static void test_zmic_proto(void)
{
    printf("[TEST 4] ZMIC 16B header pack/parse round-trip...\n");
    zmic_meta_t in = {16000u, 1u, 16u, 640u};
    uint8_t hdr[16];
    zmic_pack_header(hdr, &in);
    CHECK(hdr[0] == 'Z' && hdr[1] == 'M' && hdr[2] == 'I' && hdr[3] == 'C', "magic bytes");
    CHECK(hdr[4] == 0x80 && hdr[5] == 0x3E && hdr[6] == 0 && hdr[7] == 0, "16000 LE encoding");
    CHECK(hdr[8] == 1 && hdr[9] == 0 && hdr[10] == 16 && hdr[11] == 0 && hdr[12] == 0x80 && hdr[13] == 0x02,
          "channels/bits/payload LE encoding");

    zmic_meta_t out = {0, 0, 0, 0};
    CHECK(zmic_parse_header(hdr, &out) == 0, "parse valid header");
    CHECK(out.sample_rate == 16000u && out.channels == 1u && out.bits == 16u && out.payload_bytes == 640u,
          "round-trip fields mismatch");

    hdr[3] = 'X';
    CHECK(zmic_parse_header(hdr, &out) == -1, "bad magic must be rejected");
    hdr[3] = 'C';

    uint8_t payload[640], packed[656];
    for (int i = 0; i < 640; i++) payload[i] = (uint8_t)(i & 0xff);
    CHECK(zmic_pack_frame(packed, sizeof(packed), &in, payload, 640) == 656, "pack_frame size");
    CHECK(memcmp(packed + 16, payload, 640) == 0, "pack_frame payload");
    CHECK(zmic_pack_frame(packed, 100, &in, payload, 640) == 0, "small out_cap must fail");
    in.payload_bytes = 320;
    CHECK(zmic_pack_frame(packed, sizeof(packed), &in, payload, 640) == 0, "meta len mismatch must fail");
}

/* ---------------- 5. TCP 本地回环冒烟（带超时、断线重连、不挂死） ---------------- */
static spsc_ring_t g_tcp_rb;
static uint8_t g_tcp_storage[SPSC_RING_DEFAULT_CAPACITY];

typedef struct {
    volatile int stop;
    volatile int running;
    uint32_t pushes;
} tcp_prod_ctx_t;

static DWORD WINAPI sine_producer_thread(LPVOID arg)
{
    tcp_prod_ctx_t *p = (tcp_prod_ctx_t *)arg;
    sine_gen_t gen;
    uint8_t frame[ZMIC_FRAME_BYTES];
    sine_gen_init(&gen, 16000.0, 440.0, 12000.0);
    __atomic_store_n(&p->running, 1, __ATOMIC_RELEASE);
    while (!__atomic_load_n(&p->stop, __ATOMIC_ACQUIRE)) {
        sine_gen_fill_s16le(&gen, frame, ZMIC_FRAME_SAMPLES);
        /* 生产者只调非阻塞 push：满则由 ring 按策略丢弃 */
        if (spsc_ring_push(&g_tcp_rb, frame, sizeof(frame)) == sizeof(frame))
            p->pushes++;
        Sleep(5); /* 比实时 20ms 略快，确保服务端随时有帧可发 */
    }
    return 0;
}

static SOCKET connect_with_timeout(uint16_t port, int timeout_ms)
{
    SOCKET s = socket(AF_INET, SOCK_STREAM, 0);
    if (s == INVALID_SOCKET) return -1;
    u_long mode = 1;
    ioctlsocket(s, FIONBIO, &mode);
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons(port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    connect(s, (struct sockaddr *)&addr, sizeof(addr)); /* 非阻塞触发 */

    fd_set wfds;
    FD_ZERO(&wfds);
    FD_SET(s, &wfds);
    struct timeval tv;
    tv.tv_sec = timeout_ms / 1000;
    tv.tv_usec = (long)(timeout_ms % 1000) * 1000L;
    if (select(0, NULL, &wfds, NULL, &tv) <= 0) {
        closesocket(s);
        return -1;
    }
    int err = 0;
    int len = sizeof(err);
    getsockopt(s, SOL_SOCKET, SO_ERROR, (char *)&err, &len);
    if (err != 0) {
        closesocket(s);
        return -1;
    }
    /* 切回阻塞模式并设 2s 收发超时 */
    mode = 0;
    ioctlsocket(s, FIONBIO, &mode);
    DWORD rcv_to = 2000, snd_to = 2000;
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, (const char *)&rcv_to, sizeof(rcv_to));
    setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, (const char *)&snd_to, sizeof(snd_to));
    return (int)s;
}

static int recv_exact(SOCKET s, uint8_t *buf, size_t n)
{
    size_t off = 0;
    while (off < n) {
        int r = recv(s, (char *)(buf + off), (int)(n - off), 0);
        if (r <= 0) return -1;
        off += (size_t)r;
    }
    return 0;
}

static int read_zmic_frames(SOCKET s, int count)
{
    for (int i = 0; i < count; i++) {
        uint8_t hdr[16], payload[640];
        if (recv_exact(s, hdr, 16) != 0) return -1;
        zmic_meta_t m;
        if (zmic_parse_header(hdr, &m) != 0) return -2;
        if (m.sample_rate != 16000u || m.channels != 1u || m.bits != 16u || m.payload_bytes != 640u)
            return -3;
        if (m.payload_bytes > sizeof(payload)) return -4;
        if (recv_exact(s, payload, m.payload_bytes) != 0) return -5;
        int nonzero = 0;
        for (uint32_t k = 0; k < m.payload_bytes; k++) if (payload[k]) { nonzero = 1; break; }
        if (!nonzero) return -6; /* 440Hz 正弦不应全零 */
    }
    return 0;
}

static DWORD WINAPI server_thread_main(LPVOID arg)
{
    mic_server_t *srv = (mic_server_t *)arg;
    mic_server_run(srv);
    return 0;
}

static void test_tcp_loopback(void)
{
    printf("[TEST 5] TCP 127.0.0.1:19876 loopback push smoke (with timeouts)...\n");
    spsc_ring_init(&g_tcp_rb, g_tcp_storage, sizeof(g_tcp_storage));

    mic_server_t srv;
    mic_server_config_t cfg;
    mic_server_config_default(&cfg);
    cfg.port = (uint16_t)MIC_STREAM_DEFAULT_PORT;
    int open_rc = mic_server_open(&srv, &g_tcp_rb, &cfg);
    CHECK(open_rc == 0, "mic_server_open on 127.0.0.1:%u failed", cfg.port);
    if (open_rc != 0) return;

    HANDLE h_srv = CreateThread(NULL, 0, server_thread_main, &srv, 0, NULL);
    tcp_prod_ctx_t pctx = {0, 0, 0};
    HANDLE h_prod = CreateThread(NULL, 0, sine_producer_thread, &pctx, 0, NULL);
    CHECK(h_srv != NULL && h_prod != NULL, "failed to start server/producer threads");

    /* 先无客户端运行 120ms：验证生产者不阻塞、空闲不积压逻辑生效 */
    Sleep(120);
    CHECK(pctx.pushes > 5u, "producer should keep pushing without client (pushes=%u)", pctx.pushes);

    SOCKET c1 = (SOCKET)connect_with_timeout(cfg.port, 2000);
    CHECK(c1 != INVALID_SOCKET, "client1 connect timeout/failure");
    int rc1 = (c1 != INVALID_SOCKET) ? read_zmic_frames(c1, 25) : -99;
    CHECK(rc1 == 0, "client1 read/verify 25 frames failed rc=%d", rc1);
    if (c1 != INVALID_SOCKET) closesocket(c1);

    /* 断开后重连，验证 accept 循环可继续服务 */
    Sleep(50);
    SOCKET c2 = (SOCKET)connect_with_timeout(cfg.port, 2000);
    CHECK(c2 != INVALID_SOCKET, "client2 reconnect timeout/failure");
    int rc2 = (c2 != INVALID_SOCKET) ? read_zmic_frames(c2, 5) : -99;
    CHECK(rc2 == 0, "client2 read/verify 5 frames failed rc=%d", rc2);
    if (c2 != INVALID_SOCKET) closesocket(c2);

    CHECK(__atomic_load_n(&srv.clients_accepted, __ATOMIC_RELAXED) >= 2u, "server should have accepted >=2 clients");

    __atomic_store_n(&pctx.stop, 1, __ATOMIC_RELEASE);
    DWORD wp = WaitForSingleObject(h_prod, 2000);
    CHECK(wp == WAIT_OBJECT_0, "producer thread join timeout");

    mic_server_stop(&srv);
    DWORD ws = WaitForSingleObject(h_srv, 3000);
    CHECK(ws == WAIT_OBJECT_0, "server thread did not stop within 3s");
    if (ws != WAIT_OBJECT_0) TerminateThread(h_srv, 1); /* 仅兜底防测试进程挂死 */
    CloseHandle(h_srv);
    CloseHandle(h_prod);
    mic_server_close(&srv);
    printf("  received 25+5 frames OK, server frames_sent=%u\n",
           __atomic_load_n(&srv.frames_sent, __ATOMIC_RELAXED));
}

int main(void)
{
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
        printf("WSAStartup failed\n");
        return 2;
    }
    srand(12345u);
    test_ring_basic();
    test_ring_full_nonblock_drop();
    test_spsc_concurrency();
    test_zmic_proto();
    test_tcp_loopback();
    WSACleanup();

    printf("===============================================\n");
    printf("SUMMARY: passes=%d failures=%d -> %s\n", g_passes, g_failures,
           g_failures == 0 ? "ALL PASS" : "FAILED");
    return g_failures == 0 ? 0 : 1;
}
