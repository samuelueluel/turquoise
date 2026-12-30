#!/usr/bin/env bash
# /opt/lemonade/llama/llama-server
# Launch wrapper between Lemonade Server and the one llama.cpp engine it runs:
# halo-box/strix-llama.cpp on Vulkan/RADV. It sets the bundled driver, accepts
# bounded tuning variables, and drops flags this engine does not understand.

# Prioritize llama-server for kernel OOM killer termination over desktop session apps
echo 1000 > /proc/self/oom_score_adj 2>/dev/null || true

ENGINE_DIR=/opt/lemonade/llama/halo-vulkan
CLEAN_CMD=()
HALO_ENV=()

die() {
  echo "llama-dispatch-wrapper: $*" >&2
  exit 2
}

# Keep the experiment surface bounded to backend tuning variables. The loader
# can pass these as: --halo-env NAME=VALUE or --halo-env=NAME=VALUE.
add_halo_env() {
  local assignment="$1"
  local key
  [[ "$assignment" == *=* ]] || die "--halo-env requires NAME=VALUE"
  [[ "$assignment" != *$'\n'* && "$assignment" != *$'\r'* ]] || die "--halo-env cannot contain newlines"
  key="${assignment%%=*}"
  [[ "$key" =~ ^GGML_VK_[A-Za-z0-9_]+$ ]] || die "unsupported --halo-env variable: $key"
  HALO_ENV+=("$assignment")
}

while (($#)); do
  arg="$1"
  shift
  case "$arg" in
    --halo-env)
      (($#)) || die "--halo-env requires NAME=VALUE"
      add_halo_env "$1"
      shift
      ;;
    --halo-env=*)
      add_halo_env "${arg#--halo-env=}"
      ;;
    --halo-draft)
      # Lemonade 2026.52 reserves --spec-draft-model for drafters in its own
      # registry, so the loader names the drafter with this flag instead.
      (($#)) || die "--halo-draft requires a GGUF path"
      [[ "$1" == /root/.cache/huggingface/*.gguf && -f "$1" ]] || die "--halo-draft: no such drafter: $1"
      CLEAN_CMD+=(--spec-draft-model "$1")
      shift
      ;;
    --force-halo-vulkan|--force-vulkan)
      # Older saved recipes still carry these; both now mean the only engine.
      ;;
    --force-rocm|--force-halo-rocm)
      die "$arg: the ROCm engines were removed on 2026-12-30; drop this flag to use halo-box Vulkan"
      ;;
    --tensor-read-lazy)
      # Flags from the retired Nathan fork. halo-box uses --lazy-mode and
      # --load-mode instead.
      (($#)) && shift
      ;;
    --tensor-read-lazy=*|--no-mmap|--no-mmap=*)
      ;;
    *)
      CLEAN_CMD+=("$arg")
      ;;
  esac
done

for assignment in "${HALO_ENV[@]}"; do
  export "$assignment"
done
export TURQUOISE_LLM_ENGINE="halo-vulkan"

# The portable ICD is staged next to the binary by llm-ubuntu26-build-engines.sh.
export VK_ICD_FILENAMES="$ENGINE_DIR/driver/radeon_icd.x86_64.json"
export VK_DRIVER_FILES="$VK_ICD_FILENAMES"
export LD_LIBRARY_PATH="$ENGINE_DIR/bin:$ENGINE_DIR/driver${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$ENGINE_DIR/bin/llama-server-real" "${CLEAN_CMD[@]}"
