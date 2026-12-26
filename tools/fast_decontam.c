/*
 * Fast streaming UTF-8 n-gram decontamination scanner for ime-bench.
 *
 * Usage: fast_decontam <targets_8.txt> <targets_10.txt> <corpus_file1> [corpus_file2 ...]
 * Reads target UTF-8 8-char and 10-char Han n-grams, hashes them into a 64-bit
 * FNV-1a open-addressed table, and streams gigabyte corpus files in 1 MB chunks,
 * emitting every matched n-gram (prefixed with "8\t" or "10\t") plus total lines
 * scanned ("LINES\t<N>") on stdout.
 */

#if !defined(__APPLE__) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

typedef struct {
    uint64_t hash;
    char* str;
    uint16_t len;
    uint8_t hit;
} Slot;

typedef struct {
    Slot* slots;
    size_t cap; /* power of 2 */
    size_t count;
} HashSet;

static inline uint64_t fnv1a(const char* s, size_t len) {
    uint64_t h = 14695981039346656037ULL;
    for (size_t i = 0; i < len; i++) {
        h ^= (uint8_t)s[i];
        h *= 1099511628211ULL;
    }
    return h ? h : 1;
}

static void hs_init(HashSet* hs, size_t cap_pow2) {
    hs->slots = (Slot*)calloc(cap_pow2, sizeof(Slot));
    if (!hs->slots) {
        fprintf(stderr, "fast_decontam: out of memory\n");
        exit(1);
    }
    hs->cap = cap_pow2;
    hs->count = 0;
}

static void hs_insert(HashSet* hs, const char* s, size_t len) {
    if (len == 0 || len > 65535) return;
    if ((hs->count + 1) * 4 > hs->cap * 3) {
        size_t ncap = hs->cap * 2;
        Slot* ns = (Slot*)calloc(ncap, sizeof(Slot));
        if (!ns) {
            fprintf(stderr, "fast_decontam: out of memory\n");
            exit(1);
        }
        for (size_t i = 0; i < hs->cap; i++) {
            if (hs->slots[i].hash) {
                size_t idx = (size_t)(hs->slots[i].hash & (ncap - 1));
                while (ns[idx].hash) idx = (idx + 1) & (ncap - 1);
                ns[idx] = hs->slots[i];
            }
        }
        free(hs->slots);
        hs->slots = ns;
        hs->cap = ncap;
    }
    uint64_t h = fnv1a(s, len);
    size_t mask = hs->cap - 1;
    size_t idx = (size_t)(h & mask);
    while (hs->slots[idx].hash) {
        if (hs->slots[idx].hash == h && hs->slots[idx].len == len &&
            memcmp(hs->slots[idx].str, s, len) == 0) {
            return;
        }
        idx = (idx + 1) & mask;
    }
    char* copy = (char*)malloc(len + 1);
    if (!copy) {
        fprintf(stderr, "fast_decontam: out of memory\n");
        exit(1);
    }
    memcpy(copy, s, len);
    copy[len] = '\0';
    hs->slots[idx].hash = h;
    hs->slots[idx].str = copy;
    hs->slots[idx].len = (uint16_t)len;
    hs->slots[idx].hit = 0;
    hs->count++;
}

static inline void hs_mark(HashSet* hs, const char* s, size_t len) {
    if (hs->count == 0) return;
    uint64_t h = fnv1a(s, len);
    size_t mask = hs->cap - 1;
    size_t idx = (size_t)(h & mask);
    while (hs->slots[idx].hash) {
        if (hs->slots[idx].hash == h && hs->slots[idx].len == len &&
            memcmp(hs->slots[idx].str, s, len) == 0) {
            hs->slots[idx].hit = 1;
            return;
        }
        idx = (idx + 1) & mask;
    }
}

static void load_targets(const char* path, HashSet* hs) {
    FILE* f = fopen(path, "r");
    if (!f) return;
    char buf[512];
    while (fgets(buf, sizeof(buf), f)) {
        size_t n = strlen(buf);
        while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == '\r')) buf[--n] = '\0';
        if (n > 0) hs_insert(hs, buf, n);
    }
    fclose(f);
}

static inline size_t utf8_char_len(unsigned char b) {
    if (b < 0x80) return 1;
    if ((b & 0xE0) == 0xC0) return 2;
    if ((b & 0xF0) == 0xE0) return 3;
    if ((b & 0xF8) == 0xF0) return 4;
    return 1;
}

int main(int argc, char** argv) {
    if (argc < 4) {
        fprintf(stderr, "Usage: %s <targets_8.txt> <targets_10.txt> <corpus1> [corpus2 ...]\n", argv[0]);
        return 2;
    }
    HashSet hs8, hs10;
    hs_init(&hs8, 1 << 17);
    hs_init(&hs10, 1 << 17);
    load_targets(argv[1], &hs8);
    load_targets(argv[2], &hs10);

    size_t cap = 65536;
    size_t offs_cap = cap;
    char* line = (char*)malloc(cap);
    size_t* offs = (size_t*)malloc(offs_cap * sizeof(size_t));
    if (!line || !offs) {
        fprintf(stderr, "fast_decontam: out of memory\n");
        free(offs);
        free(line);
        return 1;
    }
    uint64_t total_lines = 0;

    for (int fi = 3; fi < argc; fi++) {
        FILE* f = fopen(argv[fi], "rb");
        if (!f) continue;
        static char io_buf[1 << 20];
        setvbuf(f, io_buf, _IOFBF, sizeof(io_buf));

        ssize_t r;
        while ((r = getline(&line, &cap, f)) >= 0) {
            total_lines++;
            while (r > 0 && (line[r - 1] == '\n' || line[r - 1] == '\r')) r--;
            if (r < 24) continue; /* 8 CJK UTF-8 chars require >= 24 bytes */
            if ((size_t)r + 2 > offs_cap) {
                size_t new_cap = (size_t)r + 16;
                if (new_cap < (size_t)r || new_cap > SIZE_MAX / sizeof(size_t)) {
                    fprintf(stderr, "fast_decontam: line too long\n");
                    fclose(f);
                    free(offs);
                    free(line);
                    return 1;
                }
                size_t* new_offs = (size_t*)realloc(offs, new_cap * sizeof(size_t));
                if (!new_offs) {
                    fprintf(stderr, "fast_decontam: out of memory\n");
                    fclose(f);
                    free(offs);
                    free(line);
                    return 1;
                }
                offs = new_offs;
                offs_cap = new_cap;
            }
            size_t nch = 0;
            size_t pos = 0;
            while (pos < (size_t)r) {
                offs[nch++] = pos;
                size_t cl = utf8_char_len((unsigned char)line[pos]);
                pos += (pos + cl <= (size_t)r) ? cl : 1;
            }
            offs[nch] = (size_t)r;
            if (nch < 8) continue;
            for (size_t i = 0; i + 8 <= nch; i++) {
                hs_mark(&hs8, line + offs[i], offs[i + 8] - offs[i]);
                if (i + 10 <= nch) {
                    hs_mark(&hs10, line + offs[i], offs[i + 10] - offs[i]);
                }
            }
        }
        fclose(f);
    }

    for (size_t i = 0; i < hs8.cap; i++) {
        if (hs8.slots[i].hash && hs8.slots[i].hit) {
            printf("8\t%s\n", hs8.slots[i].str);
        }
        free(hs8.slots[i].str);
    }
    for (size_t i = 0; i < hs10.cap; i++) {
        if (hs10.slots[i].hash && hs10.slots[i].hit) {
            printf("10\t%s\n", hs10.slots[i].str);
        }
        free(hs10.slots[i].str);
    }
    printf("LINES\t%llu\n", (unsigned long long)total_lines);

    free(hs8.slots);
    free(hs10.slots);
    free(offs);
    free(line);
    return 0;
}
