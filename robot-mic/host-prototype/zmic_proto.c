#include "zmic_proto.h"

#include <string.h>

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

static uint16_t get_u16_le(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static uint32_t get_u32_le(const uint8_t *p)
{
    return (uint32_t)p[0] |
           ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}

void zmic_pack_header(uint8_t out[ZMIC_HEADER_SIZE], const zmic_meta_t *meta)
{
    out[0] = ZMIC_MAGIC_0;
    out[1] = ZMIC_MAGIC_1;
    out[2] = ZMIC_MAGIC_2;
    out[3] = ZMIC_MAGIC_3;
    put_u32_le(out + 4, meta->sample_rate);
    put_u16_le(out + 8, meta->channels);
    put_u16_le(out + 10, meta->bits);
    put_u32_le(out + 12, meta->payload_bytes);
}

int zmic_parse_header(const uint8_t in[ZMIC_HEADER_SIZE], zmic_meta_t *meta)
{
    if (!in || !meta) return -1;
    if (in[0] != ZMIC_MAGIC_0 || in[1] != ZMIC_MAGIC_1 ||
        in[2] != ZMIC_MAGIC_2 || in[3] != ZMIC_MAGIC_3)
        return -1;
    meta->sample_rate = get_u32_le(in + 4);
    meta->channels = get_u16_le(in + 8);
    meta->bits = get_u16_le(in + 10);
    meta->payload_bytes = get_u32_le(in + 12);
    return 0;
}

size_t zmic_pack_frame(uint8_t *out, size_t out_cap,
                       const zmic_meta_t *meta,
                       const void *payload, uint32_t payload_len)
{
    if (!out || !meta || (!payload && payload_len > 0u)) return 0u;
    if (meta->payload_bytes != payload_len) return 0u;
    if (out_cap < ZMIC_HEADER_SIZE + (size_t)payload_len) return 0u;
    zmic_pack_header(out, meta);
    if (payload_len > 0u) memcpy(out + ZMIC_HEADER_SIZE, payload, payload_len);
    return ZMIC_HEADER_SIZE + (size_t)payload_len;
}
