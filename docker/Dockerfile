# pennypound core on top of the pennylane-lightning simulator image.
#
# Base image: built from ./pennylane-lightning with
#   docker build -f docker/Dockerfile --target wheel-lightning-qubit \
#     --build-arg LIGHTNING_VERSION=v0.46.0b1 --build-arg PENNYLANE_VERSION=v0.46.0b1 \
#     -t pennypound/lightning-qubit:v0.46.0b1 .
# (scripts/docker.sh base does exactly that). It provides Python 3.12, PennyLane and Lightning.
#
# This layer adds only the core: Catalyst (+ Backline memcpy transport and CPU decoders), a C
# toolchain (Catalyst links compiled programs; our decoder is built here), and the CLI.
# No FastAPI, no MLX.
ARG BASE=pennypound/lightning-qubit:v0.46.0b1
FROM ${BASE}

ARG CATALYST_VERSION=0.16.0b1
ARG CATALYST_RELEASE=https://github.com/PennyLaneAI/catalyst/releases/download/v0.16.0b1

RUN apt-get update \
    && apt-get install --no-install-recommends -y build-essential \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# Catalyst's Linux wheel for this architecture; its requirements (pennylane, lightning >= 0.46.0b1)
# are already satisfied by the base image, so pip keeps those.
RUN pip install --no-cache-dir \
    "${CATALYST_RELEASE}/pennylane_catalyst-${CATALYST_VERSION}-cp312-abi3-manylinux_2_27_$(uname -m).whl"

WORKDIR /opt/pennypound
COPY demos/hgp_decoder.c src/hgp_decoder.c
RUN mkdir -p lib && gcc -O3 -shared -fPIC -o lib/libhgp_decoder.so src/hgp_decoder.c
ENV PP_DECODER_DIR=/opt/pennypound/lib

COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir --no-deps -e .

# Defaults; scripts/docker.sh mounts the host's circuits/, inputs/ and results/ over these.
COPY circuits ./circuits
COPY inputs ./inputs
RUN mkdir -p results/runs

ENTRYPOINT ["pennypound"]
CMD ["info"]
