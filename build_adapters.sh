#!/usr/bin/env bash
# Build native ime-bench binaries (fast_decontam, rime_adapter, optional MacNativeHost).
#
# Usage:
#   ./build_adapters.sh [--rime-lib-dir <dir>] [--rime-inc-dir <dir>] [--with-mac-native]
#
# Environment overrides:
#   CC                      C11 compiler (default: clang on macOS, cc on Linux)
#   IME_BENCH_RIME_LIB_DIR  Directory containing librime.1.dylib / librime.so
#   IME_BENCH_RIME_INC_DIR  Directory containing rime_api.h
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
OUT_DIR="${SCRIPT_DIR}/bin"
mkdir -p "${OUT_DIR}"

OS="$(uname -s)"
CC_BIN="${CC:-}"
if [[ -z "${CC_BIN}" ]]; then
    if [[ "${OS}" == "Darwin" ]]; then
        CC_BIN="clang"
    else
        CC_BIN="cc"
    fi
fi

RIME_LIB_DIR="${IME_BENCH_RIME_LIB_DIR:-}"
RIME_INC_DIR="${IME_BENCH_RIME_INC_DIR:-}"
BUILD_MAC_NATIVE=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --rime-lib-dir)    RIME_LIB_DIR="$2"; shift 2 ;;
        --rime-inc-dir)    RIME_INC_DIR="$2"; shift 2 ;;
        --with-mac-native) BUILD_MAC_NATIVE=1; shift ;;
        -h|--help)
            sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *) echo "Unknown arg: $1" >&2; exit 2 ;;
    esac
done

needs_build() {
    local out="$1"
    shift
    [[ ! -x "${out}" ]] && return 0
    local dep
    for dep in "$@"; do
        [[ -e "${dep}" && "${dep}" -nt "${out}" ]] && return 0
    done
    return 1
}

# Auto-discover librime on macOS (Squirrel / Homebrew) or Linux
if [[ -z "${RIME_LIB_DIR}" ]]; then
    if [[ "${OS}" == "Darwin" ]]; then
        for d in \
            "/Library/Input Methods/Squirrel.app/Contents/Frameworks" \
            "/opt/homebrew/lib" \
            "/usr/local/lib"; do
            if [[ -f "${d}/librime.1.dylib" ]]; then
                RIME_LIB_DIR="${d}"
                break
            fi
        done
    else
        for d in \
            "/usr/lib/x86_64-linux-gnu" \
            "/usr/lib/aarch64-linux-gnu" \
            "/usr/lib64" \
            "/usr/lib" \
            "/usr/local/lib"; do
            if [[ -f "${d}/librime.so" || -f "${d}/librime.so.1" ]]; then
                RIME_LIB_DIR="${d}"
                break
            fi
        done
    fi
fi

if [[ -z "${RIME_INC_DIR}" ]]; then
    for d in \
        "/opt/homebrew/include" \
        "/usr/local/include" \
        "/usr/include"; do
        if [[ -f "${d}/rime_api.h" ]]; then
            RIME_INC_DIR="${d}"
            break
        fi
    done
fi

PIDS=()

# 1. High-speed C11 decontamination scanner (always built)
DECONTAM_OUT="${OUT_DIR}/fast_decontam"
if needs_build "${DECONTAM_OUT}" "${SCRIPT_DIR}/tools/fast_decontam.c"; then
    (
        echo "[build_adapters] Building fast_decontam -> ${DECONTAM_OUT}"
        "${CC_BIN}" -O3 -std=c11 -Wall -Wextra \
            "${SCRIPT_DIR}/tools/fast_decontam.c" \
            -o "${DECONTAM_OUT}"
        echo "[build_adapters] Built ${DECONTAM_OUT}"
    ) &
    PIDS+=($!)
else
    echo "[build_adapters] Up-to-date ${DECONTAM_OUT}"
fi

# 2. librime adapter (built if librime library + header are available)
RIME_FOUND=0
if [[ -n "${RIME_LIB_DIR}" && -n "${RIME_INC_DIR}" && -f "${RIME_INC_DIR}/rime_api.h" ]]; then
    if [[ "${OS}" == "Darwin" && -f "${RIME_LIB_DIR}/librime.1.dylib" ]]; then
        RIME_FOUND=1
        RIME_LINK_FLAGS=(-L"${RIME_LIB_DIR}" -lrime.1 -Wl,-rpath,"${RIME_LIB_DIR}")
    elif [[ "${OS}" != "Darwin" && ( -f "${RIME_LIB_DIR}/librime.so" || -f "${RIME_LIB_DIR}/librime.so.1" ) ]]; then
        RIME_FOUND=1
        RIME_LINK_FLAGS=(-L"${RIME_LIB_DIR}" -lrime -Wl,-rpath,"${RIME_LIB_DIR}")
    fi
fi

if [[ "${RIME_FOUND}" -eq 1 ]]; then
    RIME_OUT="${OUT_DIR}/rime_adapter"
    if needs_build "${RIME_OUT}" \
        "${SCRIPT_DIR}/adapters/rime_adapter.c" \
        "${SCRIPT_DIR}/adapters/json_lite.h" \
        "${SCRIPT_DIR}/adapters/mem_macos.h" \
        "${RIME_INC_DIR}/rime_api.h"; then
        (
            echo "[build_adapters] Building rime_adapter -> ${RIME_OUT}"
            "${CC_BIN}" -O3 -std=c11 -Wall -Wextra \
                -I"${RIME_INC_DIR}" \
                "${SCRIPT_DIR}/adapters/rime_adapter.c" \
                "${RIME_LINK_FLAGS[@]}" \
                -o "${RIME_OUT}"
            echo "[build_adapters] Built ${RIME_OUT}"
        ) &
        PIDS+=($!)
    else
        echo "[build_adapters] Up-to-date ${RIME_OUT}"
    fi
else
    echo "[build_adapters] Skipping rime_adapter (install librime or pass --rime-lib-dir and --rime-inc-dir)"
fi

# 3. Opt-in macOS Native Pinyin sandbox host
if [[ "${BUILD_MAC_NATIVE}" -eq 1 ]]; then
    if [[ "${OS}" != "Darwin" ]]; then
        echo "[build_adapters] --with-mac-native is only supported on macOS" >&2
        exit 1
    fi
    HOST_OUT="${OUT_DIR}/MacNativeHost"
    if needs_build "${HOST_OUT}" "${SCRIPT_DIR}/adapters/MacNativeHost.swift"; then
        (
            echo "[build_adapters] Building MacNativeHost -> ${HOST_OUT}"
            swiftc -O "${SCRIPT_DIR}/adapters/MacNativeHost.swift" -framework Cocoa -o "${HOST_OUT}"
            echo "[build_adapters] Built ${HOST_OUT}"
        ) &
        PIDS+=($!)
    else
        echo "[build_adapters] Up-to-date ${HOST_OUT}"
    fi
fi

STATUS=0
for pid in ${PIDS[@]+"${PIDS[@]}"}; do
    wait "${pid}" || STATUS=$?
done
exit "${STATUS}"
