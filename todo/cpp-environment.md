# C++23 environment for `smlq_sfw`, `tpl`, `tobus` and `template_cpp`

**Status: implemented 2026-12-16; ccache added 2026-12-17; owner push/deploy and production verification pending.** Owner decisions, 2026-12-16: public ConanCenter is the registry;
reserve worst-case resources for vLooper up front instead of tuning in several rounds.
The final design is project-agnostic: target repositories are not prewarmed into the
shared image; vLooper's persistent Conan cache is filled by the first project build.
The plan spans `vlooper`, `template_cpp` and `vpsqa`; no application source changes are
planned in `smlq_sfw`, `tpl` or `tobus`.

## Why

vLooper's current image is Ubuntu 24.04 with Python/uv, Node 22 and Rust, but no
Clang, Ninja, Conan or the C++ test/lint tools. The four target repositories use Ubuntu
26.04 images with GCC 15 and Clang 22 (libstdc++ and libc++), CMake 4.5, Ninja and Conan
2. Their tests are driven by Make/CMake presets, which vLooper's automatic check
detection does not know.

ConanCenter is the only configured remote. `aw_tpl` and `aw_tobus` are first-party
recipes built from the sibling checkouts, and `smlq_sfw` also carries the local `tdlib`
recipe. There is no private Conan server and no registry credentials to add.

The GitHub CI log of the green
[run 49124932367](https://github.com/ai-warevo/smlq_sfw/actions/runs/49124932367) shows
that the user's caching works: after checkout, `conan create ../tpl`, `conan create
../tobus` and `conan install` finish in under a second, and the remaining time is the
compilation of 321 objects. The `clang-22-libcxx-debug` job takes about 7 minutes
(`make build` 5m26s, 812 tests 54.9s); the other Linux variants take 7–13 minutes. A
separate lint job takes about 29 minutes and must not become the default check. No OOM
appears in the inspected logs; GitHub logs do not report peak memory, so the first real
task is the measurement point.

## Target state

One vLooper image, with its final OS on Ubuntu 26.04, that can build and check all four
repositories without root, Docker-in-Docker or direct egress. The image contains:

- GCC 15 and Clang 22 with libstdc++ and libc++ support, matching the project presets;
- CMake 4.5, Ninja, Make, pkg-config, gperf, ccache, gcovr, gdb, libssl-dev, zlib1g-dev;
- `clang-format-22`, `clang-tidy-22`, `lld-22`, LLVM tools and `libclang-rt-22-dev`;
- Conan 2 with a writable, persistent cache on public ConanCenter, filled by project builds;
- ccache on a persistent `/opt/ccache` cache, enabled through CMake launchers; per-task
  `CCACHE_BASEDIR` lets objects be reused across the unique task workspace paths;
- the existing Node 22/OpenCode 2.5.1, Python/uv, Rust, git and gh. Go is not
  installed: the owner does not use it, and no managed target needs it.

The final image runs as uid 10001, with read-only root and the existing `/data` volume.
The Node builder stage may remain separate; the deployed runtime layer is 26.04. The
vLooper application stays on Python 3.12 (installed through uv, not `/usr/bin/python3.12`)
unless the application's Python version is deliberately upgraded in a separate task.
The target repository scripts only need a working `python3` on PATH; the image supplies
one, and their checks do not depend on the vLooper application's interpreter version.

## Resource reservation (worst case)

The host has 8 vCPU, 16 GB nominal RAM (15 GiB usable) and 4.5 GiB swap. Reserve for the
`vlooper` service, in both the vpsqa production manifest and the local development
compose file:

```yaml
mem_limit: 12g
pids_limit: 2048
```

Do not set a CPU quota: vLooper is the primary load and should be able to use all 8
vCPU. Keep the host's existing 4.5 GiB swap as the emergency reserve; the container
ceiling is RAM, and the host swap remains available to it. Do not add a separate
`memswap_limit` in this change.

At 12 GiB, the currently enabled service limits (vLooper, PostgreSQL, egress, Huefy
llama and Huefy bot) sum to about 15.1 GiB. That deliberately uses vLooper as the
primary service; the ceiling is not a reservation, and the current services do not all
peak together. If additional services from the vpsqa plan are enabled later, re-budget
the stack then. Even 12 GiB is at the edge of the host once every current service is at
its limit, so the host swap is the deliberate buffer and the ceilings must not be read
as reservations. Going to 14–16 GiB would make that overcommit much larger and pressure
the host even while other services are active; 12 GiB is the practical ceiling on this
host. If the first real `smlq_sfw` task shows memory pressure, the first lever is a
lower CMake/Ninja parallelism, not another blind increase.

`repos.yaml` check timeouts are part of the reserve: `smlq_sfw` gets 3600 seconds (its CI
build and tests take ~7 minutes with a warm cache), the two libraries and the generator
get 1800 seconds.

## Acceptance criteria

1. The final vLooper image identifies as Ubuntu 26.04 and provides GCC 15, Clang 22,
   CMake >= 4.5, Ninja, Make, Conan 2, `clang-format-22`, `clang-tidy-22`, lld, gcovr,
   sanitizer runtimes and the fuzzer runtime. Existing Node/Python/Rust tools remain;
   Go is removed, as the owner requested.
2. Conan uses only public ConanCenter (`center2.conan.io`) and local recipes; no private
   registry or credential is introduced. `/opt/conan2` is writable on a persistent
   volume; project builds populate the cache once for the profiles they use, and image
   updates do not reset it.
3. `CONAN_HOME` reaches OpenCode and target checks, but the existing secret filtering
   still drops GitHub, Telegram, database and provider credentials. The environment
   tests cover this.
4. `repos.yaml` runs the repository-specific checks below; vLooper does not gain a
   generic C++ detector. Sibling checkouts are configured per repository, refreshed
   before each task, and preserved by workspace retention; repository names are not
   hardcoded in vLooper code or baked into the shared image.
5. The vLooper service has `mem_limit: 12g`, `pids_limit: 2048` and no CPU quota; the
   SPEC resource budget and docs record the resulting trade-off.
6. In a production-like container (uid 10001, read-only root, `/data` volume, allowed
   egress only), each of the four repositories passes its check with a warm Conan cache.
   The C++ toolchain matrix is exercised on at least one library with GCC 15 and both
   Clang 22 standard-library variants.
7. ccache is enabled through the CMake launchers and persistent `/opt/ccache` volume,
   with `CCACHE_BASEDIR` set per task; a second fresh workspace shows cache hits, and
   environment tests prove only the non-secret cache variables reach OpenCode and checks.
8. The plan's docs/changelog and the next-command handoff are updated. The owner pushes
   the commits and performs the live deployment; the agent does not deploy or use the
   vault.

## Implementation

### 1. Toolchain image

- Add a combined C++ toolchain variant to `template_cpp/docker` (or reuse its base plus
  a new multi-compiler Dockerfile). It must contain both compiler families because
  vLooper cannot choose an image per task. Source of truth for the C++ parts stays in
  `template_cpp`.
- Keep CMake 4.5 from the `template_cpp` image rather than the apt version; keep Ninja
  and the existing `CONAN_HOME=/opt/conan2` convention.
- Build the vLooper image from that toolchain image, preserving Node 22, OpenCode
  2.5.1, uv, Rust, git and gh; do not install Go and drop the `go.mod` auto-detection
  that would invoke a missing toolchain. Install Python 3.12 for the vLooper
  application through uv if the 26.04 system Python is 3.14.
- Retain the pinned OpenCode version and all current security settings. GUI/X11/OpenGL
  support is not part of this change.

### 2. Conan and registries

- Pin the tested Conan version in the image and configure the public `conancenter`
  remote at `https://center2.conan.io`. Add `center2.conan.io` to the Squid allowlist in
  `vpsqa`; GitHub hosts are already present.
- Set `CONAN_HOME=/opt/conan2` and mount a vpsqa named volume at that path. The image
  only provides a writable directory and generic compiler profiles; the runtime user must
  own the cache. The first project build fills it and later tasks reuse it. Do not mount
  the cache into the read-only root layer.
- Do not prewarm the shared image with target repositories or their packages: vLooper
  serves arbitrary projects, so the image stays project-agnostic. Project Makefiles still
  run `conan create` from their own checkouts; those package binaries are ordinary cache
  entries.
- If a task needs a dependency that has to be built from source, add only the recipe's
  source host(s) to the allowlist after inspecting a clean build; do not open wildcard
  egress. The first `smlq_sfw` closure needs GitHub release assets and raw files,
  `sqlite.org`, `downloads.xiph.org`/`ftp.osuosl.org`, `distfiles.ariadne.space`,
  `ftp.gnu.org` and `curl.se`; all are named explicitly in Squid's `allowed_domains`.

### 3. vLooper integration

- Pass `CONAN_HOME` through the OpenCode environment and the check environment, add it
  to their tests, and update AGENTS §4. The project profiles/CMake presets carry the
  compiler choices; `CC`/`CXX` are not added globally.
- Use explicit `repos.yaml` overrides instead of a generic CMake detector:

  ```yaml
  overrides:
    smlq_sfw:
      test_command: make ext-deps PRESET=clang-22-libcxx-debug && make test PRESET=clang-22-libcxx-debug && make smoke PRESET=clang-22-libcxx-debug
      check_timeout: 3600
    tpl:
      test_command: make build PRESET=gcc-15-debug && make test PRESET=gcc-15-debug
      check_timeout: 1800
    tobus:
      test_command: make build PRESET=gcc-15-debug && make test PRESET=gcc-15-debug
      check_timeout: 1800
    template_cpp:
      test_command: make selftest
      check_timeout: 1800
  ```

  The values are a starting point for those repository defaults; they are tuneable in
  one place. `tpl`/`tobus` need a build before ctest, `smlq_sfw`'s `make test` builds
  itself but does not package its local `tdlib` recipe, so its check runs `make ext-deps`
  first, and `template_cpp`'s selftest excludes GUI by default.
- Sibling dependencies are per-repository configuration: a `siblings` list in
  `repos.yaml` names checkouts vLooper refreshes before each task, and retention
  preserves those directory names. The projects' own build scripts remain the fallback;
  no repository names are hardcoded in vLooper code. No target-repository changes are
  planned for this.
- OpenCode's `external_directory` check also covers shell working directories inferred
  from commands, so the agent's own build needs access to project-owned siblings. The
  deploy config keeps the deny-all rule and allows the workspace root
  `/data/workspaces` and its contents; `/data` as a whole remains denied.
- Do not add `make lint` to the default check: the lint job is ~29 minutes in CI. The
  default check remains tests plus smoke.

### 4. Resource manifest

- Change the vLooper service limits in `vpsqa/compose.yml` to the 12 GiB / 2048 pids
  values above; keep no CPU quota. Make the same change in `vlooper/deploy/compose.yml`
  for local parity.
- Update the vpsqa SPEC resource-budget paragraph and the documentation that currently
  quotes the old 4 GiB limit. The old limit is also a part of the resource estimate
  that must not be left stale.
- Do not change the other services' limits, the host swap, or the vLooper application
  concurrency limits as part of this task.

### 5. ccache

- The combined image already installs ccache; vLooper enables it with image environment
  `CCACHE_DIR=/opt/ccache`, `CMAKE_C_COMPILER_LAUNCHER=ccache` and
  `CMAKE_CXX_COMPILER_LAUNCHER=ccache`. CMake 4.5 initializes its compiler-launcher
  variables from these environment variables when a project does not set them.
- `/etc/ccache.conf` caps the cache at 20 GiB, enables compression and sets
  `hash_dir=false`. Each task is given `CCACHE_BASEDIR` equal to its workspace, so
  absolute source paths under that workspace are relativized before hashing; without this
  a fresh `--issueN` workspace would miss objects built in `--issueN-1`. The known
  trade-off is that a cached object's debug info can name the workspace that filled the
  cache; checks do not depend on debug paths.
- `vlooper_ccache` is mounted at `/opt/ccache` in both the production and local Compose
  stacks. The image creates the directory owned by uid 10001; the cache survives restarts
  and image updates and is not reset with the image.
- The check runner and the OpenCode runner set `CCACHE_BASEDIR` for their child process
  and pass through only the non-secret cache/launcher variables from their source
  environment. No target repository needs to change.
- The release smoke mounts a temporary ccache volume, checks the environment and the
  effective ccache configuration, and verifies the cache survives a container restart.

## Files

- `vlooper`: `deploy/Dockerfile`, `deploy/compose.yml`, `deploy/ccache.conf`,
  `.env.example`, `repos.yaml`, `src/vlooper/agent/provider.py`,
  `src/vlooper/agent/opencode.py`, `src/vlooper/pipeline/checks.py`,
  `src/vlooper/pipeline/workspace.py`, the environment/check tests, AGENTS/README,
  and the release workflow.
- `template_cpp`: the shared Dockerfile and its image-build workflow for the combined
  toolchain variant.
- `vpsqa`: `compose.yml`, the vLooper env template, the Squid allowlist under
  `ansible/`, `SPEC.md`, and the resource notes/runbook.
- No source changes in `smlq_sfw`, `tpl` or `tobus`.

## Dependencies

- Owner review and the owner's push/deploy steps; no agent SSH or vault access.
- Public ConanCenter and network access from the image-build and check jobs.
- The `tpl` and `tobus` sibling checkouts must be cloneable anonymously when the
  checks run; if they are private, a token for the check would need an explicit
  decision because it changes the secret boundary.
- A successful image build with both compiler families and public ConanCenter
  configuration; the persistent cache is filled by the first project build.

## Out of scope

- A private Conan registry or credentials for one.
- GUI templates (`template_cpp` GUI/X11/OpenGL), Windows/MSVC builds, Docker-in-Docker,
  browsers, and other language stacks.
- A generic C++ check detector.
- Enabling additional vpsqa services; the resource sum must be revisited when any are
  enabled.
- Raising the host size or increasing its swap.
