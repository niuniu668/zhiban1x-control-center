#ifndef ZMIC_PROTO_H
#define ZMIC_PROTO_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * ZMIC 线协议（全部多字节字段小端）：
 *   [0..3]   "ZMIC" (4B magic)
 *   [4..7]   u32 sample_rate   (默认 16000)
 *   [8..9]   u16 channels      (默认 1)
 *   [10..11] u16 bits          (默认 16)
 *   [12..15] u32 payload_bytes (20ms @16k/16bit/mono = 640)
 *   紧跟 payload_bytes 字节裸 PCM。
 *   v1 唯一线协议标准：每个 640B PCM 帧前均带 16B ZMIC 头（656B/帧），
 *   不使用“首包 meta + 后续裸 PCM”模式。
 */
#define ZMIC_MAGIC_0 'Z'
#define ZMIC_MAGIC_1 'M'
#define ZMIC_MAGIC_2 'I'
#define ZMIC_MAGIC_3 'C'

#define ZMIC_HEADER_SIZE    16u
#define ZMIC_DEFAULT_RATE   16000u
#define ZMIC_DEFAULT_CH     1u
#define ZMIC_DEFAULT_BITS   16u
#define ZMIC_FRAME_MS       20u
#define ZMIC_FRAME_SAMPLES  320u                        /* 16000 * 0.020 */
#define ZMIC_FRAME_BYTES    (ZMIC_FRAME_SAMPLES * 2u)   /* 640 */

typedef struct {
    uint32_t sample_rate;
    uint16_t channels;
    uint16_t bits;
    uint32_t payload_bytes;
} zmic_meta_t;

void zmic_pack_header(uint8_t out[ZMIC_HEADER_SIZE], const zmic_meta_t *meta);
/* 返回 0 成功，-1 表示 magic 不匹配或参数为空 */
int zmic_parse_header(const uint8_t in[ZMIC_HEADER_SIZE], zmic_meta_t *meta);

/* 打包 header + payload 到 out；成功返回总字节数(16+payload_len)，空间不足/参数错误返回 0 */
size_t zmic_pack_frame(uint8_t *out, size_t out_cap,
                       const zmic_meta_t *meta,
                       const void *payload, uint32_t payload_len);

#ifdef __cplusplus
}
#endif
#endif /* ZMIC_PROTO_H */
