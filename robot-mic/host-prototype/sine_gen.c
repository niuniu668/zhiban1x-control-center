#include "sine_gen.h"

#include <math.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

void sine_gen_init(sine_gen_t *g, double sample_rate, double freq_hz, double amplitude)
{
    g->sample_rate = sample_rate;
    g->freq_hz = freq_hz;
    g->amplitude = amplitude;
    g->phase = 0.0;
}

void sine_gen_fill_s16le(sine_gen_t *g, unsigned char *out, size_t n_samples)
{
    double step = 2.0 * M_PI * g->freq_hz / g->sample_rate;
    size_t i;
    for (i = 0; i < n_samples; i++) {
        double v = g->amplitude * sin(g->phase);
        int s = (int)(v >= 0.0 ? v + 0.5 : v - 0.5);
        g->phase += step;
        if (g->phase >= 2.0 * M_PI) g->phase -= 2.0 * M_PI;
        out[i * 2u] = (unsigned char)((unsigned int)(unsigned short)s & 0xffu);
        out[i * 2u + 1u] = (unsigned char)(((unsigned int)(unsigned short)s >> 8) & 0xffu);
    }
}
