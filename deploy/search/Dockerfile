# The search (python/search/, modama-search) with the format collections it reads with.
#
# modama-formats and modama-formats-em come from their repositories at the refs below;
# until they are released, build args can point them at a fork's branch, e.g.
#   --build-arg FORMATS=git+https://github.com/uellue-bot/modama-formats@core
#   --build-arg FORMATS_EM=git+https://github.com/uellue-bot/modama-formats-em@port
FROM python:3.14-slim-trixie

ARG FORMATS=git+https://github.com/modama-rdm/modama-formats@main
ARG FORMATS_EM=git+https://github.com/modama-rdm/modama-formats-em@main

# shared-mime-info: update-mime-database builds the MIME database of the enabled
# collections; git: to install the collections from their repositories
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt/lists,sharing=locked \
    apt-get -y update && apt-get -y install --no-install-recommends shared-mime-info git

# Editable, from clones in /src: the sample tree copies the collections' test files,
# which their wheels leave out
# (FORMATS is git+<repository>@<ref>)
RUN --mount=type=cache,target=/root/.cache \
    for spec in "formats ${FORMATS}" "formats-em ${FORMATS_EM}"; do \
        set -- $spec; url=${2#git+}; \
        git clone --quiet --depth 1 --branch "${url##*@}" "${url%@*}" "/src/modama-$1" || exit 1; \
    done && \
    pip install -e /src/modama-formats -e "/src/modama-formats/common[test]" -e /src/modama-formats-em

COPY ./python/search /code/search
RUN --mount=type=cache,target=/root/.cache pip install /code/search

RUN useradd --system --create-home search
USER search
WORKDIR /tmp

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7660/facts', timeout=3)"]

# Test data only until who may see what is settled (docs/search/requirements.md,
# part F): the made-up sample tree is written and indexed at every start.
# In /tmp, so that the service can run as any uid (compose: the owner of the key file).
CMD ["sh", "-c", "rm -rf /tmp/sample && python3 -m modama_formats_common.sampletree /tmp/sample/tree && modama-search index /tmp/sample/tree && exec modama-search serve --host 0.0.0.0"]
