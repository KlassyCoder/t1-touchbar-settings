/* Emit an fprintd file-storage FP3 print blob for a T1Bridge identity.
 * usage: gcc -o fp3gen fp3gen.c $(pkg-config --cflags --libs glib-2.0)
 *        ./fp3gen <out> <32-hex-id> <finger 1-10> <username>
 * finger codes: 1 left-thumb 2 left-index 3 left-middle 4 left-ring
 * 5 left-little 6 right-thumb 7 right-index 8 right-middle 9 right-ring
 * 10 right-little
 * Based on the T1Bridge stack's fp3gen.c with the username taken from
 * argv[4] instead of being hardcoded.
 */
#include <glib.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv)
{
    if (argc < 5) { fprintf(stderr, "usage: fp3gen out idhex finger username\n"); return 1; }
    guint8 id[16];
    for (int i = 0; i < 16; i++) {
        char b[3] = { argv[2][i*2], argv[2][i*2+1], 0 };
        id[i] = (guint8) strtol(b, NULL, 16);
    }
    guint8 finger = (guint8) atoi(argv[3]);
    const char *username = argv[4];

    GVariantBuilder b;
    g_variant_builder_init(&b, G_VARIANT_TYPE("(issbymsmsia{sv}v)"));
    g_variant_builder_add(&b, "i", 1);              /* FPI_PRINT_RAW (0=UNDEFINED crash-loops fprintd) */
    g_variant_builder_add(&b, "s", "t1bridge");     /* driver */
    g_variant_builder_add(&b, "s", "0");            /* device id */
    g_variant_builder_add(&b, "b", TRUE);           /* device_stored */
    g_variant_builder_add(&b, "y", finger);         /* finger */
    g_variant_builder_add(&b, "ms", username);      /* username */
    g_variant_builder_add(&b, "ms", "");            /* description */
    g_variant_builder_add(&b, "i", G_MININT32);     /* enroll date: none */
    g_variant_builder_open(&b, G_VARIANT_TYPE_VARDICT);
    g_variant_builder_close(&b);
    g_variant_builder_add(&b, "v",
        g_variant_new_variant(
            g_variant_new_fixed_array(G_VARIANT_TYPE_BYTE, id, 16, 1)));

    GVariant *v = g_variant_builder_end(&b);
    gsize len;
    const guchar *data = g_variant_get_data(v);
    len = g_variant_get_size(v);

    FILE *f = fopen(argv[1], "wb");
    if (!f) { perror("fopen"); return 1; }
    fwrite("FP3", 1, 3, f);
    fwrite(data, 1, len, f);
    fclose(f);
    g_print("wrote %s (%lu bytes, finger %u, id ", argv[1], (unsigned long)(len + 3), finger);
    for (int i = 0; i < 16; i++) g_print("%02x", id[i]);
    g_print(")\n");
    return 0;
}