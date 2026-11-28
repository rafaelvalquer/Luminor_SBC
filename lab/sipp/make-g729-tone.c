/* Generate the UAS reference signal as raw G.729 speech frames. */
#include <bcg729/encoder.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>

enum { SAMPLE_RATE = 8000, SAMPLES_PER_FRAME = 80, FRAME_COUNT = 400 };

int main(void)
{
    bcg729EncoderChannelContextStruct *encoder = initBcg729EncoderChannel(0);
    if (encoder == NULL) {
        fputs("could not initialize G.729 encoder\n", stderr);
        return 1;
    }
    const double radians_per_sample = 2 * acos(-1.0) * 880 / SAMPLE_RATE;
    for (int frame = 0; frame < FRAME_COUNT; frame++) {
        int16_t samples[SAMPLES_PER_FRAME];
        for (int i = 0; i < SAMPLES_PER_FRAME; i++) {
            samples[i] = (int16_t)lround(4000 * sin(radians_per_sample *
                                                  (frame * SAMPLES_PER_FRAME + i)));
        }
        uint8_t encoded[10];
        uint8_t bytes = 0;
        bcg729Encoder(encoder, samples, encoded, &bytes);
        if (bytes != sizeof encoded || fwrite(encoded, 1, bytes, stdout) != bytes) {
            fputs("could not write a complete G.729 speech frame\n", stderr);
            closeBcg729EncoderChannel(encoder);
            return 1;
        }
    }
    closeBcg729EncoderChannel(encoder);
    return fflush(stdout) == 0 ? 0 : 1;
}
