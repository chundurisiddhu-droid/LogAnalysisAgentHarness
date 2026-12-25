# The Python sandbox image

LUMINA runs every Python script (the agent's own, `run_python`, and the approved
project scripts) in a short-lived container made from this image: Python 3.12 and the
libraries in [requirements.txt](requirements.txt), nothing else. Each run gets:

- no network (`--network=none`), a read-only root (`--read-only`) and a small `/tmp`
- the workspace read-only at the same paths the agent sees (`/inputs`, `/notes`,
  `/history`, `/scripts`, `/skills`, `/docs`, `/graph`)
- only its own output folder writable: `/out/<call number>/` (also in `$LUMINA_OUT`)
- no capabilities, no new privileges, the service user's own ids (`--userns=keep-id`)
- the time, memory, CPU and process limits set in LUMINA Admin (H-2 proposal: 10 minutes,
  4 GB, 2 CPUs, 256 processes)

The sandbox is **off** until the LUMINA Admin turns it on (LUMINA Admin, *Python scripts*, *Where scripts run*).
Until then the agent has no `run_python` and no script tools. Every release zip carries
this folder as `sandbox/`.

## Build the image (on a machine with internet access)

```bash
cd deploy/sandbox                # or lumina-<version>/sandbox from the release zip
./build.sh                      # podman build + podman save -> lumina-sandbox-1.tar
```

The base is Red Hat's UBI 9 Python 3.12 image. Another base: `BASE=python:3.12-slim ./build.sh`.
With Docker: `ENGINE=docker ./build.sh`.

## Load it on the server

As the user the LUMINA service runs as (rootless Podman needs `subuid`/`subgid` entries
for that user, and `loginctl enable-linger <user>` so it works without a login):

```bash
podman load -i lumina-sandbox-1.tar
podman images localhost/lumina-sandbox
```

Then in LUMINA Admin, *Python scripts*, *Where scripts run*: engine **Podman**, image
`localhost/lumina-sandbox:1`, the limits, and **Test the sandbox**. The test runs a small
script and reports the Python version, whether every library is there, that there is no
network and that the inputs are read-only.

SELinux (RHEL): the read-only mounts are relabelled (`:z`) so the container may read
them. If the test says a file can't be read, check `ausearch -m avc -ts recent`.

## A new set of libraries

Change `requirements.txt`, build with a new tag (`TAG=localhost/lumina-sandbox:2
./build.sh`), load it, and change the image name in LUMINA Admin. Investigations record
the run's output, not the image, so keep the old image until no one needs to re-run old
scripts.
