#ifndef IME_BENCH_MEM_MACOS_H
#define IME_BENCH_MEM_MACOS_H

#include <stdint.h>
#include <stdio.h>
#include <time.h>

#ifdef __APPLE__
#include <libproc.h>
#include <mach/mach.h>
#include <mach/task_info.h>
#include <unistd.h>
#elif defined(__linux__)
#include <string.h>
#endif

typedef struct {
    uint64_t phys_footprint;
    uint64_t peak_phys_footprint;
    uint64_t dirty;       /* internal + compressed (anonymous/heap/KV/compressed) */
    uint64_t clean_mmap;  /* external (reclaimable file-backed mmap pages) */
    uint64_t resident;    /* total resident_size */
} BenchMemStats;

static inline uint64_t bench_now_ns(void) {
#ifdef __APPLE__
    return clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
#else
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
#endif
}

static inline BenchMemStats bench_read_mem(uint64_t* tracked_peak) {
    BenchMemStats st = {0, 0, 0, 0, 0};
#ifdef __APPLE__
    task_vm_info_data_t vm;
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    if (task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&vm, &count) == KERN_SUCCESS) {
        st.phys_footprint = (uint64_t)vm.phys_footprint;
        st.dirty = (uint64_t)vm.internal + (uint64_t)vm.compressed;
        st.clean_mmap = (uint64_t)vm.external;
        st.resident = (uint64_t)vm.resident_size;
    }
    struct rusage_info_v4 ru;
    if (proc_pid_rusage(getpid(), RUSAGE_INFO_V4, (rusage_info_t*)&ru) == 0) {
        if (ru.ri_phys_footprint > 0 && st.phys_footprint == 0) {
            st.phys_footprint = ru.ri_phys_footprint;
        }
        st.peak_phys_footprint = ru.ri_lifetime_max_phys_footprint;
    }
#elif defined(__linux__)
    FILE* f = fopen("/proc/self/status", "r");
    if (f) {
        char buf[256];
        while (fgets(buf, sizeof(buf), f)) {
            unsigned long long kb = 0;
            if (strncmp(buf, "VmRSS:", 6) == 0 && sscanf(buf + 6, "%llu", &kb) == 1) {
                st.resident = kb * 1024ULL;
                st.phys_footprint = st.resident;
            } else if (strncmp(buf, "VmHWM:", 6) == 0 && sscanf(buf + 6, "%llu", &kb) == 1) {
                st.peak_phys_footprint = kb * 1024ULL;
            } else if (strncmp(buf, "RssAnon:", 8) == 0 && sscanf(buf + 8, "%llu", &kb) == 1) {
                st.dirty = kb * 1024ULL;
            } else if (strncmp(buf, "RssFile:", 8) == 0 && sscanf(buf + 8, "%llu", &kb) == 1) {
                st.clean_mmap = kb * 1024ULL;
            }
        }
        fclose(f);
    }
#endif
    if (tracked_peak) {
        if (st.phys_footprint > *tracked_peak) {
            *tracked_peak = st.phys_footprint;
        }
        if (st.peak_phys_footprint < *tracked_peak) {
            st.peak_phys_footprint = *tracked_peak;
        }
    } else if (st.peak_phys_footprint < st.phys_footprint) {
        st.peak_phys_footprint = st.phys_footprint;
    }
    return st;
}

static inline void bench_print_mem_json(FILE* out, const BenchMemStats* st) {
    fprintf(out,
            "{\"phys_footprint\":%llu,\"peak_phys_footprint\":%llu,"
            "\"dirty\":%llu,\"clean_mmap\":%llu,\"resident\":%llu}",
            (unsigned long long)st->phys_footprint,
            (unsigned long long)st->peak_phys_footprint,
            (unsigned long long)st->dirty,
            (unsigned long long)st->clean_mmap,
            (unsigned long long)st->resident);
}

#endif /* IME_BENCH_MEM_MACOS_H */
