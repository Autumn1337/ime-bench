/*
 * librime adapter for ime-bench-proto v1 (macOS / POSIX).
 *
 * Exposes the standard ime-bench-proto/1 JSONL black-box protocol, in-process
 * nanosecond timing (CLOCK_UPTIME_RAW / CLOCK_MONOTONIC), and OS memory stats,
 * supporting Top-K candidates (candidate_list_begin/next), interactive
 * select/commit/backspace/delete_candidate, and clean session reset.
 */

#if !defined(__APPLE__) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

#include "rime_api.h"
#include "json_lite.h"
#include "mem_macos.h"

#define XK_BackSpace 0xff08
#define XK_Return    0xff0d

static bool rime_is_composing(RimeApi* rime, RimeSessionId sess) {
    RIME_STRUCT(RimeStatus, st);
    bool comp = false;
    if (rime->get_status(sess, &st)) {
        comp = (st.is_composing != False);
        rime->free_status(&st);
    }
    return comp;
}

static char* rime_take_commit(RimeApi* rime, RimeSessionId sess) {
    RIME_STRUCT(RimeCommit, commit);
    char* out = NULL;
    if (rime->get_commit(sess, &commit)) {
        if (commit.text) {
            out = strdup(commit.text);
        }
        rime->free_commit(&commit);
    }
    return out;
}

static void emit_rime_candidates(FILE* out, RimeApi* rime, RimeSessionId sess, size_t max_k) {
    fputs(",\"candidates\":[", out);
    size_t count = 0;
    RimeCandidateListIterator iter;
    memset(&iter, 0, sizeof(iter));
    if (max_k > 0 && rime->candidate_list_begin(sess, &iter)) {
        while (count < max_k && rime->candidate_list_next(&iter)) {
            if (count > 0) fputc(',', out);
            fputs("{\"text\":", out);
            json_write_cstr(out, iter.candidate.text ? iter.candidate.text : "");
            fputc('}', out);
            count++;
        }
        rime->candidate_list_end(&iter);
    }
    fputs("],\"preedit\":", out);
    RIME_STRUCT(RimeContext, ctx);
    if (rime->get_context(sess, &ctx)) {
        json_write_cstr(out, ctx.composition.preedit ? ctx.composition.preedit : "");
        rime->free_context(&ctx);
    } else {
        json_write_cstr(out, "");
    }
    fprintf(out, ",\"is_composing\":%s", rime_is_composing(rime, sess) ? "true" : "false");
}

static char* rime_top1_copy(RimeApi* rime, RimeSessionId sess) {
    RIME_STRUCT(RimeContext, ctx);
    char* out = NULL;
    if (rime->get_context(sess, &ctx)) {
        if (ctx.menu.num_candidates > 0 && ctx.menu.candidates[0].text) {
            out = strdup(ctx.menu.candidates[0].text);
        }
        rime->free_context(&ctx);
    }
    return out;
}

static void usage(const char* prog) {
    fprintf(stderr,
            "Usage: %s --user-dir <dir> --shared-dir <dir> --schema <id> [--log-dir <dir>] [--name <label>]\n",
            prog);
}

int main(int argc, char** argv) {
    const char* user_dir = NULL;
    const char* shared_dir = NULL;
    const char* schema = NULL;
    const char* log_dir = "";
    const char* name = "rime";

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--user-dir") == 0 && i + 1 < argc) {
            user_dir = argv[++i];
        } else if (strcmp(argv[i], "--shared-dir") == 0 && i + 1 < argc) {
            shared_dir = argv[++i];
        } else if (strcmp(argv[i], "--schema") == 0 && i + 1 < argc) {
            schema = argv[++i];
        } else if (strcmp(argv[i], "--log-dir") == 0 && i + 1 < argc) {
            log_dir = argv[++i];
        } else if (strcmp(argv[i], "--name") == 0 && i + 1 < argc) {
            name = argv[++i];
        } else {
            usage(argv[0]);
            return 2;
        }
    }
    if (!user_dir || !shared_dir || !schema) {
        usage(argv[0]);
        return 2;
    }

    uint64_t peak_mem = 0;
    uint64_t t_open0 = bench_now_ns();
    RimeApi* rime = rime_get_api();
    if (!rime) {
        fprintf(stderr, "[rime_adapter] rime_get_api() returned NULL\n");
        return 1;
    }
    RIME_STRUCT(RimeTraits, traits);
    traits.user_data_dir = user_dir;
    traits.shared_data_dir = shared_dir;
    traits.app_name = "rime.ime_bench";
    traits.min_log_level = 3; /* FATAL only */
    traits.log_dir = log_dir;
    rime->setup(&traits);
    rime->initialize(&traits);

    RimeSessionId sess = rime->create_session();
    if (!sess || !rime->select_schema(sess, schema)) {
        fprintf(stderr, "[rime_adapter] failed to select schema: %s\n", schema);
        if (sess) rime->destroy_session(sess);
        rime->finalize();
        return 1;
    }
    uint64_t open_ns = bench_now_ns() - t_open0;
    bool has_delete = RIME_API_AVAILABLE(rime, delete_candidate);
    bool warned_reset_userdb = false;
    char* line = NULL;
    size_t line_cap = 0;
    ssize_t line_len = 0;

    while ((line_len = getline(&line, &line_cap, stdin)) >= 0) {
        while (line_len > 0 && (line[line_len - 1] == '\n' || line[line_len - 1] == '\r')) {
            line[--line_len] = '\0';
        }
        if (line_len == 0) continue;

        char* op = json_get_string(line, "op", NULL, NULL);
        if (!op) {
            fputs("{\"ok\":false,\"error\":\"missing op\"}\n", stdout);
            fflush(stdout);
            continue;
        }

        if (strcmp(op, "ping") == 0) {
            BenchMemStats ms = bench_read_mem(&peak_mem);
            fputs("{\"ok\":true,\"protocol\":\"ime-bench-proto/1\",\"name\":", stdout);
            json_write_cstr(stdout, name);
            fprintf(stdout,
                    ",\"open_ns\":%llu,\"capabilities\":{"
                    "\"context\":false,\"fuzzy\":false,\"forget\":%s,"
                    "\"app_bucket\":false,\"push_external\":false},\"mem\":",
                    (unsigned long long)open_ns,
                    has_delete ? "true" : "false");
            bench_print_mem_json(stdout, &ms);
            fputs("}\n", stdout);
        } else if (strcmp(op, "reset_session") == 0) {
            /* librime holds LevelDB .userdb open for the process initialize..finalize lifetime;
             * recreating the session clears composition state only. Callers needing clean userdb
             * isolation (e.g., ux_sys after person_safe) spawn a fresh process with a fresh userdir. */
            if (!warned_reset_userdb) {
                fprintf(stderr, "[rime_adapter] note: reset_session resets composition session only; "
                                "librime retains .userdb for process lifetime\n");
                warned_reset_userdb = true;
            }
            uint64_t t0 = bench_now_ns();
            if (sess) {
                rime->destroy_session(sess);
                sess = 0;
            }
            RimeSessionId next_sess = rime->create_session();
            bool ok = (next_sess != 0) && (rime->select_schema(next_sess, schema) != False);
            if (ok) {
                sess = next_sess;
            } else if (next_sess) {
                rime->destroy_session(next_sess);
            }
            uint64_t dt = bench_now_ns() - t0;
            if (!ok) {
                fprintf(stdout,
                        "{\"ok\":false,\"error\":\"reset_session failed\",\"userdb_cleared\":false,\"lat_ns\":%llu}\n",
                        (unsigned long long)dt);
            } else {
                fprintf(stdout, "{\"ok\":true,\"userdb_cleared\":false,\"lat_ns\":%llu}\n",
                        (unsigned long long)dt);
            }
        } else if (strcmp(op, "set_context") == 0 || strcmp(op, "push_external") == 0 ||
                   strcmp(op, "set_fuzzy") == 0) {
            /* librime standard schemas do not expose host-text context prefill or runtime fuzzy mask. */
            fputs("{\"ok\":true,\"supported\":false,\"lat_ns\":0}\n", stdout);
        } else if (strcmp(op, "mem_stats") == 0) {
            BenchMemStats ms = bench_read_mem(&peak_mem);
            fputs("{\"ok\":true,\"mem\":", stdout);
            bench_print_mem_json(stdout, &ms);
            fputs("}\n", stdout);
        } else if (strcmp(op, "quit") == 0) {
            fputs("{\"ok\":true}\n", stdout);
            fflush(stdout);
            free(op);
            break;
        } else if (!sess) {
            fputs("{\"ok\":false,\"error\":\"no active session\"}\n", stdout);
        } else if (strcmp(op, "push_key") == 0) {
            char* ch = json_get_string(line, "ch", NULL, NULL);
            bool absorbed = false;
            uint64_t dt = 0;
            if (ch && ch[0] != '\0') {
                uint64_t t0 = bench_now_ns();
                absorbed = (rime->process_key(sess, (int)(unsigned char)ch[0], 0) != False);
                dt = bench_now_ns() - t0;
            }
            free(ch);
            fprintf(stdout, "{\"ok\":true,\"absorbed\":%s,\"lat_ns\":%llu}\n",
                    absorbed ? "true" : "false", (unsigned long long)dt);
        } else if (strcmp(op, "push_keys") == 0) {
            char* text = json_get_string(line, "text", NULL, NULL);
            int64_t top_k = json_get_int(line, "top_k", 10);
            if (top_k < 0) top_k = 0;
            bool trace_top1 = json_get_bool(line, "trace_top1", false);
            size_t len = text ? strlen(text) : 0;
            uint64_t* lats = len > 0 ? (uint64_t*)malloc(len * sizeof(uint64_t)) : NULL;
            char** trace = (trace_top1 && len > 0) ? (char**)calloc(len, sizeof(char*)) : NULL;
            if ((len > 0 && !lats) || (trace_top1 && len > 0 && !trace)) {
                free(trace);
                free(lats);
                free(text);
                fputs("{\"ok\":false,\"error\":\"out of memory\"}\n", stdout);
            } else {
                size_t absorbed_cnt = 0;
                for (size_t i = 0; i < len; i++) {
                    uint64_t t0 = bench_now_ns();
                    bool ok = (rime->process_key(sess, (int)(unsigned char)text[i], 0) != False);
                    lats[i] = bench_now_ns() - t0;
                    if (ok) absorbed_cnt++;
                    if (trace) {
                        trace[i] = rime_top1_copy(rime, sess);
                    }
                }
                fprintf(stdout, "{\"ok\":true,\"absorbed_count\":%zu,\"key_lats_ns\":[", absorbed_cnt);
                for (size_t i = 0; i < len; i++) {
                    if (i > 0) fputc(',', stdout);
                    fprintf(stdout, "%llu", (unsigned long long)lats[i]);
                }
                fputc(']', stdout);
                if (trace) {
                    fputs(",\"top1_trace\":[", stdout);
                    for (size_t i = 0; i < len; i++) {
                        if (i > 0) fputc(',', stdout);
                        json_write_cstr(stdout, trace[i] ? trace[i] : "");
                        free(trace[i]);
                    }
                    fputc(']', stdout);
                    free(trace);
                }
                emit_rime_candidates(stdout, rime, sess, (size_t)top_k);
                fputs("}\n", stdout);
                free(lats);
                free(text);
            }
        } else if (strcmp(op, "backspace") == 0) {
            uint64_t t0 = bench_now_ns();
            bool handled = (rime->process_key(sess, XK_BackSpace, 0) != False);
            uint64_t dt = bench_now_ns() - t0;
            fprintf(stdout, "{\"ok\":true,\"handled\":%s,\"lat_ns\":%llu}\n",
                    handled ? "true" : "false", (unsigned long long)dt);
        } else if (strcmp(op, "clear") == 0) {
            uint64_t t0 = bench_now_ns();
            rime->clear_composition(sess);
            uint64_t dt = bench_now_ns() - t0;
            fprintf(stdout, "{\"ok\":true,\"lat_ns\":%llu}\n", (unsigned long long)dt);
        } else if (strcmp(op, "candidates") == 0) {
            int64_t max_k = json_get_int(line, "max_k", 30);
            if (max_k < 0) max_k = 0;
            fputs("{\"ok\":true", stdout);
            emit_rime_candidates(stdout, rime, sess, (size_t)max_k);
            fputs("}\n", stdout);
        } else if (strcmp(op, "select") == 0) {
            int64_t idx = json_get_int(line, "index", 0);
            if (idx < 0) idx = 0;
            uint64_t t0 = bench_now_ns();
            rime->select_candidate(sess, (size_t)idx);
            char* committed = rime_take_commit(rime, sess);
            uint64_t dt = bench_now_ns() - t0;
            fputs("{\"ok\":true,\"committed\":", stdout);
            json_write_cstr(stdout, committed);
            fprintf(stdout, ",\"is_composing\":%s,\"lat_ns\":%llu}\n",
                    rime_is_composing(rime, sess) ? "true" : "false",
                    (unsigned long long)dt);
            free(committed);
        } else if (strcmp(op, "commit") == 0) {
            int64_t idx = json_get_int(line, "index", 0);
            if (idx < 0) idx = 0;
            uint64_t t0 = bench_now_ns();
            rime->select_candidate(sess, (size_t)idx);
            char* committed = rime_take_commit(rime, sess);
            if (!committed && rime_is_composing(rime, sess)) {
                rime->commit_composition(sess);
                committed = rime_take_commit(rime, sess);
            }
            uint64_t dt = bench_now_ns() - t0;
            fputs("{\"ok\":true,\"committed\":", stdout);
            json_write_cstr(stdout, committed);
            fprintf(stdout, ",\"is_composing\":%s,\"lat_ns\":%llu}\n",
                    rime_is_composing(rime, sess) ? "true" : "false",
                    (unsigned long long)dt);
            free(committed);
        } else if (strcmp(op, "commit_raw") == 0) {
            uint64_t t0 = bench_now_ns();
            rime->process_key(sess, XK_Return, 0);
            char* committed = rime_take_commit(rime, sess);
            uint64_t dt = bench_now_ns() - t0;
            fputs("{\"ok\":true,\"committed\":", stdout);
            json_write_cstr(stdout, committed);
            fprintf(stdout, ",\"is_composing\":%s,\"lat_ns\":%llu}\n",
                    rime_is_composing(rime, sess) ? "true" : "false",
                    (unsigned long long)dt);
            free(committed);
        } else if (strcmp(op, "forget") == 0) {
            int64_t idx = json_get_int(line, "index", 0);
            if (idx < 0) idx = 0;
            uint64_t t0 = bench_now_ns();
            bool changed = has_delete && (rime->delete_candidate(sess, (size_t)idx) != False);
            uint64_t dt = bench_now_ns() - t0;
            fprintf(stdout, "{\"ok\":true,\"changed\":%s,\"lat_ns\":%llu}\n",
                    changed ? "true" : "false", (unsigned long long)dt);
        } else {
            fputs("{\"ok\":false,\"error\":\"unknown op\"}\n", stdout);
        }

        fflush(stdout);
        free(op);
    }

    free(line);
    if (sess) rime->destroy_session(sess);
    rime->finalize();
    return 0;
}
