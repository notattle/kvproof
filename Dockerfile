# Proves, tests and attacks NoTattle on your own machine:
#
#     docker build -t notattle .
#     docker run --rm --shm-size 2g notattle
#
# It needs an x86-64 processor.
# The exit status is 0 only if every step of verify.sh gives the expected result.
#
# The target "proofs" leaves out vLLM and is smaller. It can run every part except "all", "vllm" and "web":
#
#     docker build -t notattle-proofs --target proofs .
#     docker run --rm notattle-proofs bash verify.sh proofs
#
# The target "wheel" makes only the package for vLLM, and copies it to a folder of yours. See docs/vllm.md.
FROM python:3.12-slim-trixie AS tools

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
      gcc g++ libc6-dev git curl ca-certificates procps libnuma1 libgl1 libglib2.0-0 && \
    rm -rf /var/lib/apt/lists/*

# A wrong checksum stops the build of the image.
RUN set -eu; \
    get() { curl -fsSL --retry 3 -o "$2" "$3"; echo "$1  $2" | sha256sum -c -; }; \
    mkdir /opt/rattle; \
    get 7f775b54bbec487efaf0f49ccda1d2ed02cd34f582edfdd6aeeec76e39ef585c /tmp/bazel \
      https://releases.bazel.build/9.3.1/release/bazel-9.3.1-linux-x86_64 & a=$!; \
    get f7617c3ebba78de26fa8404bbdf28a98fce983dd30350ae16591f0786d5bc47f /tmp/rattle.tar.gz \
      https://github.com/rattle-school/rattle-toolchain/releases/download/3237c14-1/rattle-3237c14-linux-x86_64.tar.gz & b=$!; \
    wait $a; wait $b; \
    install /tmp/bazel /usr/local/bin/bazel; \
    tar -xzf /tmp/rattle.tar.gz -C /opt/rattle --strip-components=1; \
    rm /tmp/bazel /tmp/rattle.tar.gz

FROM tools AS proofs
COPY . /work/notattle
WORKDIR /work/notattle
CMD ["bash", "verify.sh", "proofs"]

FROM proofs AS wheel
RUN bash verify.sh wheel /wheel
CMD ["cp", "-r", "/wheel/.", "/out"]

FROM tools
# The small chat model for the tests with vLLM.
RUN set -eu; mkdir /opt/smol; \
    get() { curl -fsSL --retry 3 -o "$2" "$3"; echo "$1  $2" | sha256sum -c -; }; \
    smol=https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct/resolve/12fd25f77366fa6b3b4b768ec3050bf629380bac; \
    get 5af571cbf074e6d21a03528d2330792e532ca608f24ac70a143f6b369968ab8c /opt/smol/model.safetensors "$smol/model.safetensors"; \
    get 9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c /opt/smol/tokenizer.json "$smol/tokenizer.json"; \
    get 8eb740e8bbe4cff95ea7b4588d17a2432deb16e8075bc5828ff7ba9be94d982a /opt/smol/config.json "$smol/config.json"; \
    get 4ec77d44f62efeb38d7e044a1db318f6a939438425312dfa333b8382dbad98df /opt/smol/tokenizer_config.json "$smol/tokenizer_config.json"
COPY vllm_plugin/packages.txt /opt/packages.txt
# `verify.sh try` sets these for another version of vLLM. Then nobody knows the versions of the packages yet.
ARG VLLM=0.36.0
ARG VLLM_FILE=vllm-0.36.0%2Bcpu-cp311-abi3-manylinux_2_39_x86_64.whl
ARG VLLM_SHA256=e1e801079127b367afb9404728bc55ad78134ad55d0e1b0c463f64e72e08f083
ARG PACKAGES=/opt/packages.txt
RUN set -eu; wheel="/tmp/$(echo "$VLLM_FILE" | sed 's/%2B/+/')"; \
    curl -fsSL --retry 3 -o "$wheel" "https://github.com/vllm-project/vllm/releases/download/v$VLLM/$VLLM_FILE"; \
    echo "$VLLM_SHA256  $wheel" | sha256sum -c -; \
    pip install --no-cache-dir "$wheel" -c "$PACKAGES" --extra-index-url https://download.pytorch.org/whl/cpu; \
    rm "$wheel"

COPY . /work/notattle
WORKDIR /work/notattle
# In the usual image this changes nothing.
RUN sed -i "s/^VLLM = .*/VLLM = \"$VLLM\"/" vllm_plugin/src/notattle_vllm/__init__.py
CMD ["bash", "verify.sh"]
