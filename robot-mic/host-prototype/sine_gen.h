#ifndef SINE_GEN_H
#define SINE_GEN_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* 最小正弦波 PCM 源：模拟 16kHz/16bit/mono 麦克风 20ms 分片 */
typedef struct {
    double sample_rate;
    double freq_hz;
    double amplitude;   /* int16 峰值幅度，例如 12000 */
    double phase;       /* 当前相位（弧度） */
} sine_gen_t;

void sine_gen_init(sine_gen_t *g, double sample_rate, double freq_hz, double amplitude);
/* 生成 n 个 int16 小端 PCM 样本写入 out（2*n 字节），推进相位 */
void sine_gen_fill_s16le(sine_gen_t *g, unsigned char *out, size_t n_samples);

#ifdef __cplusplus
}
#endif
#endif /* SINE_GEN_H */
