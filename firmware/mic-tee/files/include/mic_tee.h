#ifndef MIC_TEE_H
#define MIC_TEE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define MIC_TEE_PORT              19876u
#define MIC_TEE_SAMPLE_RATE       16000u
#define MIC_TEE_CHANNELS          1u
#define MIC_TEE_BITS              16u
#define MIC_TEE_FRAME_SAMPLES     320u
#define MIC_TEE_FRAME_BYTES       640u
#define MIC_TEE_HEADER_SIZE       16u
#define MIC_TEE_STALL_MS          500u
#define MIC_TEE_STACK_SIZE        (32u * 1024u)

int mic_tee_start(int notify_fd);
void mic_tee_stop(void);
int mic_tee_is_client_active(void);
void mic_tee_on_audio(const int16_t *data, int len, void *user_data);
uint32_t mic_tee_drop_frames(void);
uint32_t mic_tee_frames_sent(void);
uint32_t mic_tee_clients_accepted(void);

#ifdef __cplusplus
}
#endif
#endif
