#ifndef IME_BENCH_JSON_LITE_H
#define IME_BENCH_JSON_LITE_H

#include <ctype.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Emit a JSON-escaped valid UTF-8 string with surrounding quotes; invalid sequences become \ufffd. */
static inline void json_write_str(FILE* out, const char* s, size_t len) {
    fputc('"', out);
    size_t i = 0;
    while (i < len) {
        unsigned char c = (unsigned char)s[i];
        if (c < 0x80) {
            switch (c) {
                case '"':  fputs("\\\"", out); break;
                case '\\': fputs("\\\\", out); break;
                case '\b': fputs("\\b", out); break;
                case '\f': fputs("\\f", out); break;
                case '\n': fputs("\\n", out); break;
                case '\r': fputs("\\r", out); break;
                case '\t': fputs("\\t", out); break;
                default:
                    if (c < 0x20) {
                        fprintf(out, "\\u%04x", c);
                    } else {
                        fputc(c, out);
                    }
            }
            i++;
        } else if (c >= 0xC2 && c <= 0xDF && i + 1 < len) {
            unsigned char b1 = (unsigned char)s[i + 1];
            if ((b1 & 0xC0) == 0x80) {
                fwrite(s + i, 1, 2, out);
                i += 2;
            } else {
                fputs("\\ufffd", out);
                i++;
            }
        } else if (c >= 0xE0 && c <= 0xEF && i + 2 < len) {
            unsigned char b1 = (unsigned char)s[i + 1];
            unsigned char b2 = (unsigned char)s[i + 2];
            bool ok = ((b1 & 0xC0) == 0x80) && ((b2 & 0xC0) == 0x80) &&
                      !(c == 0xE0 && b1 < 0xA0) &&
                      !(c == 0xED && b1 > 0x9F);
            if (ok) {
                fwrite(s + i, 1, 3, out);
                i += 3;
            } else {
                fputs("\\ufffd", out);
                i++;
            }
        } else if (c >= 0xF0 && c <= 0xF4 && i + 3 < len) {
            unsigned char b1 = (unsigned char)s[i + 1];
            unsigned char b2 = (unsigned char)s[i + 2];
            unsigned char b3 = (unsigned char)s[i + 3];
            bool ok = ((b1 & 0xC0) == 0x80) && ((b2 & 0xC0) == 0x80) && ((b3 & 0xC0) == 0x80) &&
                      !(c == 0xF0 && b1 < 0x90) &&
                      !(c == 0xF4 && b1 > 0x8F);
            if (ok) {
                fwrite(s + i, 1, 4, out);
                i += 4;
            } else {
                fputs("\\ufffd", out);
                i++;
            }
        } else {
            fputs("\\ufffd", out);
            i++;
        }
    }
    fputc('"', out);
}

static inline void json_write_cstr(FILE* out, const char* s) {
    if (!s) {
        fputs("null", out);
        return;
    }
    json_write_str(out, s, strlen(s));
}

static inline const char* json_skip_ws(const char* p) {
    while (*p && (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')) p++;
    return p;
}

static inline int hex_val(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
    if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
    return -1;
}

static inline size_t encode_utf8(uint32_t cp, char* dst) {
    if (cp <= 0x7F) {
        dst[0] = (char)cp;
        return 1;
    } else if (cp <= 0x7FF) {
        dst[0] = (char)(0xC0 | (cp >> 6));
        dst[1] = (char)(0x80 | (cp & 0x3F));
        return 2;
    } else if (cp <= 0xFFFF) {
        dst[0] = (char)(0xE0 | (cp >> 12));
        dst[1] = (char)(0x80 | ((cp >> 6) & 0x3F));
        dst[2] = (char)(0x80 | (cp & 0x3F));
        return 3;
    } else if (cp <= 0x10FFFF) {
        dst[0] = (char)(0xF0 | (cp >> 18));
        dst[1] = (char)(0x80 | ((cp >> 12) & 0x3F));
        dst[2] = (char)(0x80 | ((cp >> 6) & 0x3F));
        dst[3] = (char)(0x80 | (cp & 0x3F));
        return 4;
    }
    return 0;
}

/* Parse a JSON string starting at '"'. Returns newly allocated UTF-8 buffer (caller frees). */
static inline char* json_parse_string_val(const char** pp, size_t* out_len) {
    const char* p = json_skip_ws(*pp);
    if (*p != '"') return NULL;
    p++;
    size_t cap = 64, len = 0;
    char* buf = (char*)malloc(cap);
    if (!buf) return NULL;
    while (*p && *p != '"') {
        if (len + 8 >= cap) {
            cap *= 2;
            char* nb = (char*)realloc(buf, cap);
            if (!nb) { free(buf); return NULL; }
            buf = nb;
        }
        if (*p == '\\') {
            p++;
            if (!*p) break;
            switch (*p) {
                case '"':  buf[len++] = '"'; p++; break;
                case '\\': buf[len++] = '\\'; p++; break;
                case '/':  buf[len++] = '/'; p++; break;
                case 'b':  buf[len++] = '\b'; p++; break;
                case 'f':  buf[len++] = '\f'; p++; break;
                case 'n':  buf[len++] = '\n'; p++; break;
                case 'r':  buf[len++] = '\r'; p++; break;
                case 't':  buf[len++] = '\t'; p++; break;
                case 'u': {
                    p++;
                    int h0 = hex_val(p[0]), h1 = p[0] ? hex_val(p[1]) : -1,
                        h2 = (p[0] && p[1]) ? hex_val(p[2]) : -1,
                        h3 = (p[0] && p[1] && p[2]) ? hex_val(p[3]) : -1;
                    if (h0 < 0 || h1 < 0 || h2 < 0 || h3 < 0) { free(buf); return NULL; }
                    uint32_t cp = (uint32_t)((h0 << 12) | (h1 << 8) | (h2 << 4) | h3);
                    p += 4;
                    if (cp >= 0xD800 && cp <= 0xDBFF) {
                        bool paired = false;
                        if (p[0] == '\\' && p[1] == 'u') {
                            int l0 = hex_val(p[2]), l1 = p[2] ? hex_val(p[3]) : -1,
                                l2 = (p[2] && p[3]) ? hex_val(p[4]) : -1,
                                l3 = (p[2] && p[3] && p[4]) ? hex_val(p[5]) : -1;
                            if (l0 >= 0 && l1 >= 0 && l2 >= 0 && l3 >= 0) {
                                uint32_t low = (uint32_t)((l0 << 12) | (l1 << 8) | (l2 << 4) | l3);
                                if (low >= 0xDC00 && low <= 0xDFFF) {
                                    cp = 0x10000 + (((cp - 0xD800) << 10) | (low - 0xDC00));
                                    p += 6;
                                    paired = true;
                                }
                            }
                        }
                        if (!paired) {
                            cp = 0xFFFD;
                        }
                    } else if (cp >= 0xDC00 && cp <= 0xDFFF) {
                        cp = 0xFFFD;
                    }
                    len += encode_utf8(cp, buf + len);
                    break;
                }
                default:
                    buf[len++] = *p++;
                    break;
            }
        } else {
            buf[len++] = *p++;
        }
    }
    if (*p != '"') {
        free(buf);
        return NULL;
    }
    p++;
    buf[len] = '\0';
    *pp = p;
    if (out_len) *out_len = len;
    return buf;
}

/* Skip any JSON value cleanly so key scanning never matches inside nested values/strings. */
static inline const char* json_skip_value(const char* p) {
    p = json_skip_ws(p);
    if (*p == '"') {
        p++;
        while (*p && *p != '"') {
            if (*p == '\\' && p[1]) p += 2;
            else p++;
        }
        if (*p == '"') p++;
        return p;
    }
    if (*p == '{' || *p == '[') {
        char open = *p, close = (open == '{') ? '}' : ']';
        int depth = 1;
        p++;
        while (*p && depth > 0) {
            if (*p == '"') {
                p = json_skip_value(p);
                continue;
            }
            if (*p == open) depth++;
            else if (*p == close) depth--;
            p++;
        }
        return p;
    }
    while (*p && *p != ',' && *p != '}' && *p != ']' && !isspace((unsigned char)*p)) p++;
    return p;
}

/* Locate top-level field value pointer inside a JSON object. Returns NULL if absent. */
static inline const char* json_find_field(const char* json, const char* key) {
    const char* p = json_skip_ws(json);
    if (*p != '{') return NULL;
    p++;
    size_t key_len = strlen(key);
    while (*p) {
        p = json_skip_ws(p);
        if (*p == '}' || !*p) return NULL;
        if (*p == ',') { p++; continue; }
        size_t flen = 0;
        char* fname = json_parse_string_val(&p, &flen);
        if (!fname) return NULL;
        p = json_skip_ws(p);
        if (*p != ':') { free(fname); return NULL; }
        p = json_skip_ws(p + 1);
        if (flen == key_len && memcmp(fname, key, key_len) == 0) {
            free(fname);
            return p;
        }
        free(fname);
        p = json_skip_value(p);
    }
    return NULL;
}

static inline bool json_is_delim(char c) {
    return c == '\0' || c == ',' || c == '}' || c == ']' ||
           c == ' ' || c == '\t' || c == '\r' || c == '\n';
}

/* Parse string field. Sets *is_null=true if present and null. Returns heap string or NULL. */
static inline char* json_get_string(const char* json, const char* key, bool* found, bool* is_null) {
    if (found) *found = false;
    if (is_null) *is_null = false;
    const char* v = json_find_field(json, key);
    if (!v) return NULL;
    if (found) *found = true;
    if (strncmp(v, "null", 4) == 0 && json_is_delim(v[4])) {
        if (is_null) *is_null = true;
        return NULL;
    }
    return json_parse_string_val(&v, NULL);
}

static inline int64_t json_get_int(const char* json, const char* key, int64_t def) {
    const char* v = json_find_field(json, key);
    if (!v) return def;
    char* end = NULL;
    long long val = strtoll(v, &end, 10);
    return (end && end != v && json_is_delim(*end)) ? (int64_t)val : def;
}

static inline bool json_get_bool(const char* json, const char* key, bool def) {
    const char* v = json_find_field(json, key);
    if (!v) return def;
    if (strncmp(v, "true", 4) == 0 && json_is_delim(v[4])) return true;
    if (strncmp(v, "false", 5) == 0 && json_is_delim(v[5])) return false;
    return def;
}

#endif /* IME_BENCH_JSON_LITE_H */
