# K9D-v2 rerun image. Build from this folder's parent (Benchmarks/LIBERO-PRO/K9D-v2):
#   docker build -f rerun/Dockerfile -t k9d-v2-rerun .
# The LIBERO-PRO task files are mounted at run time (step 2 of RERUN.md).
FROM ubuntu:22.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3.10 python3.10-venv git unzip ca-certificates libegl1 libgl1 libgles2 \
    && rm -rf /var/lib/apt/lists/*
COPY code /k9d/code
COPY proof /k9d/proof
COPY results/manifest_start.json results/official_eval.jsonl /k9d/results/
COPY rerun /k9d/rerun
RUN bash /k9d/rerun/setup.sh /work
WORKDIR /work/K9D-v2_frozen_code
CMD ["bash", "-c", ". /work/env.sh && exec bash"]
