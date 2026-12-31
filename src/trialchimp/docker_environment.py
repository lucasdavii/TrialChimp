import asyncio
import hashlib
import io
import ipaddress
import json
import os
import re
import shutil
import sys
import tarfile
import time
import warnings
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import docker
import httpx
from docker.errors import DockerException, NotFound
from requests.exceptions import RequestException

from trialchimp.http_client import response_origin

DEMO_FILES = ("Dockerfile", "app.py", "requirements.txt", "requirements.lock")
DEMO_DIGEST = "cdd59caec7310fb57b91987bc7fda6fa5fe05c8a584545ab8fe431c56e1e5d45"
IMAGE_TAG = "trialchimp-demo:" + DEMO_DIGEST[:16]
SOURCE_LABEL = "org.trialchimp.demo.source"
RUN_LABEL = "org.trialchimp.demo.run"
PORT = "8080/tcp"
MEMORY = 256 * 1024**2
NANO_CPUS = 500_000_000
PIDS = 64
TMPFS = "rw,noexec,nosuid,nodev,size=16m"
STARTUP_SECONDS = 15
RUN_SECONDS = 120
MIN_ENGINE_VERSION = (28, 0, 0)
MIN_ENGINE_VERSION_TEXT = ".".join(map(str, MIN_ENGINE_VERSION))
STABLE_VERSION = re.compile(
    r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
USER = "10001:10001"
COMMAND = [
    "timeout",
    "--signal=KILL",
    f"{RUN_SECONDS}s",
    "python",
    "-m",
    "uvicorn",
    "app:app",
    "--host",
    "0.0.0.0",
    "--port",
    "8000",
    "--no-access-log",
]
PROXY_DIR = Path(__file__).with_name("proxy")
PROXY_FILES = ("Dockerfile", "haproxy.cfg")
PROXY_COMMAND = [
    "timeout",
    "--signal=KILL",
    f"{RUN_SECONDS}s",
    "haproxy",
    "-db",
    "-f",
    "/usr/local/etc/haproxy/haproxy.cfg",
]
NETWORK_MODE = "com.docker.network.bridge.gateway_mode_ipv4"


@dataclass(frozen=True)
class ContainerPolicy:
    command: list[str]
    cpu: int
    memory: int
    pids: int


API = ContainerPolicy(COMMAND, NANO_CPUS, MEMORY, PIDS)
PROXY = ContainerPolicy(PROXY_COMMAND, 250_000_000, 64 * 1024**2, 16)


class DockerEnvironmentError(Exception):
    pass


class DockerSessionError(DockerEnvironmentError):
    def __init__(self, primary: BaseException, cleanup_failure: DockerEnvironmentError):
        super().__init__("The Docker session and its cleanup both failed.")
        self.primary = primary
        self.cleanup_failure = cleanup_failure


def build_context(project: Path, files: tuple[str, ...]) -> tuple[io.BytesIO, str]:
    digest = hashlib.sha256()
    context = io.BytesIO()
    try:
        with tarfile.open(fileobj=context, mode="w") as archive:
            for name in files:
                path = project / name
                if path.is_symlink() or not path.is_file():
                    raise DockerEnvironmentError(
                        "Select the trusted TrialChimp demo directory."
                    )
                content = path.read_bytes().replace(b"\r\n", b"\n")
                digest.update(name.encode() + b"\0" + content + b"\0")
                entry = tarfile.TarInfo(name)
                entry.size = len(content)
                archive.addfile(entry, io.BytesIO(content))
    except OSError as error:
        raise DockerEnvironmentError(
            "Could not read the trusted demo files."
        ) from error
    context.seek(0)
    return context, digest.hexdigest()


def trusted_context(project: Path) -> io.BytesIO:
    context, digest = build_context(project, DEMO_FILES)
    if digest != DEMO_DIGEST:
        context.close()
        raise DockerEnvironmentError(
            "The selected directory does not match the trusted demo."
        )
    return context


def local_client(*, timeout: int) -> docker.DockerClient:
    # Usa o Engine Linux local, sem herdar endpoints remotos de DOCKER_HOST.
    endpoint = (
        "npipe:////./pipe/dockerDesktopLinuxEngine"
        if sys.platform == "win32"
        else "unix:///var/run/docker.sock"
    )
    return docker.DockerClient(base_url=endpoint, timeout=timeout)


def verify_engine_version(client: docker.DockerClient) -> None:
    metadata = client.version()
    version = metadata.get("Version") if isinstance(metadata, dict) else None
    match = STABLE_VERSION.fullmatch(version) if isinstance(version, str) else None
    if match is None:
        raise DockerEnvironmentError("Could not verify a stable Docker Engine version.")
    if tuple(map(int, match.groups())) < MIN_ENGINE_VERSION:
        raise DockerEnvironmentError(
            f"Docker Engine {MIN_ENGINE_VERSION_TEXT} or newer is required for loopback publishing."
        )


@contextmanager
def desktop_helper_path():
    # O SDK usa shutil.which no ambiente do processo, antes de chamar o helper.
    helper = "docker-credential-desktop.exe"
    if sys.platform != "win32" or shutil.which(helper):
        yield
        return
    install_paths = (
        ("LOCALAPPDATA", "Programs/DockerDesktop/resources/bin"),
        ("ProgramFiles", "Docker/Docker/resources/bin"),
    )
    for variable, relative_path in install_paths:
        root = os.environ.get(variable)
        if root and (Path(root) / relative_path / helper).is_file():
            directory = Path(root) / relative_path
            previous = os.environ.get("PATH")
            os.environ["PATH"] = os.pathsep.join(
                filter(None, (str(directory), previous))
            )
            try:
                yield
            finally:
                if previous is None:
                    os.environ.pop("PATH", None)
                else:
                    os.environ["PATH"] = previous
            return
    yield


def build_demo(project: Path) -> str:
    with (
        trusted_context(project) as context,
        desktop_helper_path(),
        closing(local_client(timeout=300)) as client,
        warnings.catch_warnings(),
    ):
        verify_engine_version(client)
        warnings.filterwarnings(
            "ignore",
            message=r"docker-credential-.* not installed or not available in PATH",
            category=UserWarning,
            module=r"docker\.credentials\.store",
        )
        client.images.build(
            fileobj=context,
            custom_context=True,
            tag=IMAGE_TAG,
            pull=True,
            rm=True,
            forcerm=True,
            use_config_proxy=False,
            labels={SOURCE_LABEL: DEMO_DIGEST},
        )
        proxy_context, proxy_digest = build_context(PROXY_DIR, PROXY_FILES)
        proxy_tag = "trialchimp-proxy:" + proxy_digest[:16]
        with proxy_context:
            client.images.build(
                fileobj=proxy_context,
                custom_context=True,
                tag=proxy_tag,
                pull=True,
                rm=True,
                forcerm=True,
                use_config_proxy=False,
                labels={SOURCE_LABEL: proxy_digest},
            )
    return f"{IMAGE_TAG}, {proxy_tag}"


def verify_container(container, network, policy: ContainerPolicy) -> None:
    config = container.attrs["Config"]
    host = container.attrs["HostConfig"]
    expected = {
        "NanoCpus": policy.cpu,
        "Memory": policy.memory,
        "MemorySwap": policy.memory,
        "PidsLimit": policy.pids,
        "ReadonlyRootfs": True,
        "Privileged": False,
        "CapDrop": ["ALL"],
        "SecurityOpt": ["no-new-privileges"],
        "RestartPolicy": {"Name": "no", "MaximumRetryCount": 0},
        "Tmpfs": {"/tmp": TMPFS},
        "NetworkMode": network.name,
    }
    for key, value in expected.items():
        if host.get(key) != value:
            raise DockerEnvironmentError(
                f"Docker did not apply the required setting: {key}."
            )
    expected_ports = (
        {PORT: [{"HostIp": "127.0.0.1", "HostPort": "0"}]} if policy == PROXY else {}
    )
    if (host.get("PortBindings") or {}) != expected_ports:
        raise DockerEnvironmentError("Docker did not apply the required port bindings.")
    if (
        config.get("User") != USER
        or config.get("Cmd") != policy.command
        or config.get("Entrypoint")
    ):
        raise DockerEnvironmentError(
            "Docker did not apply the required user or lifetime command."
        )
    if any(
        host.get(key) for key in ("Binds", "Mounts", "Devices", "CapAdd", "VolumesFrom")
    ):
        raise DockerEnvironmentError(
            "Docker applied an unexpected mount, device or capability."
        )
    if config.get("Volumes") or container.attrs.get("Mounts"):
        raise DockerEnvironmentError("Docker applied an unexpected filesystem mount.")


def verify_networks(container, *networks) -> dict:
    attached = container.attrs["NetworkSettings"].get("Networks") or {}
    if {name: data.get("NetworkID") for name, data in attached.items()} != {
        network.name: network.id for network in networks
    }:
        raise DockerEnvironmentError(
            "Docker did not attach the expected session networks."
        )
    return attached


def loopback_url(container, *networks) -> httpx.URL:
    verify_networks(container, *networks)
    settings = container.attrs["NetworkSettings"]
    bindings = (settings.get("Ports") or {}).get(PORT)
    if not bindings or len(bindings) != 1 or bindings[0].get("HostIp") != "127.0.0.1":
        raise DockerEnvironmentError(
            "Docker did not publish a loopback port for the demo proxy."
        )
    port = bindings[0].get("HostPort", "")
    if not port.isascii() or not port.isdecimal() or not 0 < int(port) < 65536:
        raise DockerEnvironmentError("Docker did not allocate a valid loopback port.")
    if any(key != PORT and value for key, value in settings["Ports"].items()):
        raise DockerEnvironmentError("Docker published an unexpected port.")
    return httpx.URL(f"http://127.0.0.1:{port}/health")


# Mede o processo e os cgroups no contêiner confiável, além da configuração do Engine.
RUNTIME_PROBE = """
import json
import os
from pathlib import Path

cgroup = Path("/sys/fs/cgroup")
status = dict(line.split(":", 1) for line in Path("/proc/1/status").read_text().splitlines())
mounts = [line.split() for line in Path("/proc/self/mountinfo").read_text().splitlines()]
tmp = next(row for row in mounts if row[4] == "/tmp")
routes = Path("/proc/net/route").read_text().splitlines()[1:]
print(json.dumps({
    "uid": os.getuid(),
    "pid1_uid": int(status["Uid"].split()[1]),
    "pid1_command": [p.decode() for p in Path("/proc/1/cmdline").read_bytes().split(bytes([0])) if p],
    "capabilities": [int(status[key].strip(), 16) for key in ("CapEff", "CapPrm", "CapBnd")],
    "nonewprivs": int(status["NoNewPrivs"]),
    "seccomp": int(status["Seccomp"]),
    "root_ro": any(row[4] == "/" and "ro" in row[5].split(",") for row in mounts),
    "tmpfs": tmp[tmp.index("-") + 1] == "tmpfs",
    "tmp_flags": sorted(set(tmp[5].split(",")) & {"noexec", "nosuid", "nodev"}),
    "tmp_size": os.statvfs("/tmp").f_blocks * os.statvfs("/tmp").f_frsize,
    "memory": (cgroup / "memory.max").read_text().strip(),
    "swap": (cgroup / "memory.swap.max").read_text().strip(),
    "cpu": (cgroup / "cpu.max").read_text().split(),
    "pids": (cgroup / "pids.max").read_text().strip(),
    "default_route": any(row.split()[1] == "00000000" for row in routes),
    "global_ipv6": any(
        fields[3] == "00"
        for line in Path("/proc/net/if_inet6").read_text().splitlines()
        if (fields := line.split())
    ) if Path("/proc/net/if_inet6").exists() else False,
    "docker_socket": any(Path(p).exists() for p in ("/var/run/docker.sock", "/run/docker.sock")),
}))
"""


def verify_runtime(container) -> dict:
    result = container.exec_run(["python", "-c", RUNTIME_PROBE], user=USER)
    if result.exit_code != 0:
        raise DockerEnvironmentError(
            "Could not verify the running container protections."
        )
    try:
        measured = json.loads(result.output)
        quota, period = map(int, measured["cpu"])
    except (KeyError, TypeError, ValueError) as error:
        raise DockerEnvironmentError(
            "Could not read effective container protections."
        ) from error
    expected = {
        "uid": 10001,
        "pid1_uid": 10001,
        "capabilities": [0, 0, 0],
        "pid1_command": COMMAND,
        "nonewprivs": 1,
        "seccomp": 2,
        "root_ro": True,
        "tmpfs": True,
        "tmp_flags": ["nodev", "noexec", "nosuid"],
        "tmp_size": 16 * 1024**2,
        "memory": str(MEMORY),
        "swap": "0",
        "pids": str(PIDS),
        "default_route": False,
        "global_ipv6": False,
        "docker_socket": False,
    }
    for key, value in expected.items():
        if measured.get(key) != value:
            raise DockerEnvironmentError(
                f"Runtime protection could not be verified: {key}."
            )
    if quota * 2 != period:
        raise DockerEnvironmentError(
            "Runtime protection could not be verified: CPU quota."
        )
    return measured


PROXY_PROBE = r"""
set -eu
printf 'uid=%s\n' "$(id -u)"
awk '/^(Uid|CapEff|CapPrm|CapBnd|NoNewPrivs|Seccomp):/ { sub(/:$/, "", $1); print $1 "=" $2 }' /proc/1/status
awk '$5 == "/" || $5 == "/tmp" { print $5 "=" $6 }' /proc/self/mountinfo
printf 'tmpfs=%s\n' "$(stat -f -c '%T %b %S' /tmp)"
for control in cpu.max memory.max memory.swap.max pids.max; do
    printf '%s=%s\n' "$control" "$(cat "/sys/fs/cgroup/$control")"
done
printf 'forwarding=%s\n' "$(cat /proc/sys/net/ipv4/ip_forward)"
printf 'command=%s\n' "$(tr '\000' ' ' </proc/1/cmdline)"
for socket_table in /proc/net/tcp /proc/net/tcp6; do
    if test -r "$socket_table"; then
        awk '$4 == "0A" && $2 ~ /:1F90$/ { print "listener=" $2 }' "$socket_table"
    fi
done
test ! -e /run/docker.sock && test ! -e /var/run/docker.sock
"""


def verify_proxy_runtime(container, frontend: str) -> dict:
    result = container.exec_run(["sh", "-c", PROXY_PROBE], user=USER)
    if result.exit_code != 0:
        raise DockerEnvironmentError("Could not verify the running proxy protections.")
    try:
        rows = [line.split("=", 1) for line in result.output.decode().splitlines()]
        measured = dict(rows)
        listeners = [value for key, value in rows if key == "listener"]
        quota, period = map(int, measured["cpu.max"].split())
        kind, blocks, size = measured["tmpfs"].split()
        tmp_size = int(blocks) * int(size)
        root_flags = set(measured["/"].split(","))
        tmp_flags = set(measured["/tmp"].split(","))
    except (KeyError, TypeError, ValueError) as error:
        raise DockerEnvironmentError(
            "Could not read effective proxy protections."
        ) from error
    expected = {
        "uid": "10001",
        "Uid": "10001",
        "CapEff": "0000000000000000",
        "CapPrm": "0000000000000000",
        "CapBnd": "0000000000000000",
        "NoNewPrivs": "1",
        "Seccomp": "2",
        "memory.max": str(PROXY.memory),
        "memory.swap.max": "0",
        "pids.max": str(PROXY.pids),
        "forwarding": "0",
        "command": " ".join(PROXY.command) + " ",
    }
    for key, value in expected.items():
        if measured.get(key) != value:
            raise DockerEnvironmentError(
                f"Runtime proxy protection could not be verified: {key}."
            )
    if (
        quota * 4 != period
        or kind != "tmpfs"
        or tmp_size != 16 * 1024**2
        or "ro" not in root_flags
        or not {"noexec", "nosuid", "nodev"}.issubset(tmp_flags)
    ):
        raise DockerEnvironmentError(
            "Runtime proxy CPU or filesystem protections could not be verified."
        )
    listener = ipaddress.IPv4Address(frontend).packed[::-1].hex().upper() + ":1F90"
    if listeners != [listener]:
        raise DockerEnvironmentError(
            "The proxy is not listening exclusively on its frontend interface."
        )
    return measured


async def readiness_status(
    client: httpx.AsyncClient, url: httpx.URL, budget: float
) -> tuple[int, str | None]:
    async with client.stream("GET", url, timeout=budget) as response:
        return response.status_code, response_origin(response.headers)


async def wait_until_ready(url: httpx.URL, deadline: float) -> None:
    async with httpx.AsyncClient(
        verify=True, trust_env=False, follow_redirects=False
    ) as client:
        while (remaining := deadline - time.monotonic()) > 0:
            budget = min(1.0, remaining)
            try:
                # O timeout do HTTPX é por operação. Este também limita a sondagem inteira.
                async with asyncio.timeout(budget):
                    result = await readiness_status(client, url, budget)
                if result == (200, "api") and time.monotonic() <= deadline:
                    return
            except (TimeoutError, httpx.RequestError):
                pass
            remaining = deadline - time.monotonic()
            if remaining > 0:
                await asyncio.sleep(min(0.2, remaining))
    raise DockerEnvironmentError(
        f"The demo API did not become ready through the proxy within {STARTUP_SECONDS} seconds."
    )


def cleanup(client, name: str) -> None:
    failed = []
    resources = (
        ("proxy", client.containers),
        ("api", client.containers),
        ("front", client.networks),
        ("back", client.networks),
    )
    for suffix, collection in resources:
        try:
            resource = collection.get(f"{name}-{suffix}")
            attrs = resource.attrs
            is_container = suffix in ("proxy", "api")
            labels = attrs["Config"]["Labels"] if is_container else attrs["Labels"]
            if not labels or labels.get(RUN_LABEL) != name:
                failed.append(suffix)
                continue
            if is_container:
                resource.remove(force=True, v=True)
            else:
                resource.remove()
        except NotFound:
            pass
        except (DockerException, RequestException):
            failed.append(suffix)
    if failed:
        raise DockerEnvironmentError(f"Could not clean up {', '.join(failed)}: {name}.")


def session_network(client, name: str, labels: dict, *, internal: bool):
    mode = "isolated" if internal else "nat"
    network = client.networks.create(
        name,
        driver="bridge",
        internal=internal,
        enable_ipv6=False,
        labels=labels,
        options={NETWORK_MODE: mode},
    )
    network.reload()
    attrs = network.attrs
    if (
        attrs.get("Driver") != "bridge"
        or attrs.get("Internal") is not internal
        or attrs.get("EnableIPv6") is not False
        or attrs.get("Options", {}).get(NETWORK_MODE) != mode
    ):
        raise DockerEnvironmentError(
            "Docker did not apply the required session network restrictions."
        )
    return network


def protected_container(
    client, image, name, labels, network, policy: ContainerPolicy, **options
):
    container = client.containers.create(
        image.id,
        name=name,
        labels=labels,
        user=USER,
        command=policy.command,
        nano_cpus=policy.cpu,
        mem_limit=policy.memory,
        memswap_limit=policy.memory,
        pids_limit=policy.pids,
        privileged=False,
        cap_drop=["ALL"],
        security_opt=["no-new-privileges"],
        read_only=True,
        tmpfs={"/tmp": TMPFS},
        restart_policy={"Name": "no"},
        network=network.name,
        use_config_proxy=False,
        **options,
    )
    container.reload()
    verify_container(container, network, policy)
    return container


def local_image(client, tag, digest):
    try:
        image = client.images.get(tag)
    except NotFound:
        raise DockerEnvironmentError(
            "Build the trusted images first with build-demo."
        ) from None
    if image.labels.get(SOURCE_LABEL) != digest:
        raise DockerEnvironmentError("A local image does not match the trusted build.")
    return image


def front_address(network) -> str:
    for config in network.attrs["IPAM"]["Config"]:
        subnet = ipaddress.ip_network(config["Subnet"])
        if isinstance(subnet, ipaddress.IPv4Network):
            gateway = ipaddress.IPv4Address(config["Gateway"])
            for address in subnet.hosts():
                if (
                    address != gateway
                    and str(address)
                    not in (config.get("AuxiliaryAddresses") or {}).values()
                ):
                    return str(address)
    raise DockerEnvironmentError(
        "Docker did not allocate a usable frontend IPv4 network."
    )


@contextmanager
def session_lifetime(client: docker.DockerClient, name: str):
    try:
        yield
    except BaseException as primary:
        try:
            cleanup(client, name)
        except DockerEnvironmentError as cleanup_failure:
            raise DockerSessionError(primary, cleanup_failure) from primary
        raise
    else:
        cleanup(client, name)


@contextmanager
def _post_session(url: httpx.URL, deadline: float = float("inf")):
    lease = _PostSession(url.copy_with(path="/"), deadline)
    token = _active_post_session.set(lease)
    try:
        yield
    finally:
        lease.active = False
        _active_post_session.reset(token)


@dataclass
class _PostSession:
    origin: httpx.URL
    deadline: float
    active: bool = True
    used: bool = False


_active_post_session: ContextVar[_PostSession | None] = ContextVar("demo_post_session", default=None)


def demo_session_deadline(origin: httpx.URL) -> float:
    lease = _active_post_session.get()
    if lease is not None and lease.origin == origin:
        return lease.deadline if lease.active else time.monotonic()
    return float("inf")


def claim_post_session(origin: httpx.URL) -> _PostSession | None:
    lease = _active_post_session.get()
    if lease is None or not lease.active or lease.used or lease.origin != origin:
        return None
    lease.used = True
    return lease


@contextmanager
def run_demo(project: Path):
    with trusted_context(project), closing(local_client(timeout=5)) as client:
        verify_engine_version(client)
        info = client.info()
        if (
            info.get("OSType") != "linux"
            or info.get("CgroupVersion") != "2"
            or "name=seccomp,profile=builtin" not in info.get("SecurityOptions", [])
        ):
            raise DockerEnvironmentError(
                "A local Linux Engine with cgroup v2 and built-in seccomp is required."
            )
        context, proxy_digest = build_context(PROXY_DIR, PROXY_FILES)
        context.close()
        image = local_image(client, IMAGE_TAG, DEMO_DIGEST)
        proxy_image = local_image(
            client, "trialchimp-proxy:" + proxy_digest[:16], proxy_digest
        )
        name = "trialchimp-demo-" + uuid4().hex
        labels = {RUN_LABEL: name}
        with session_lifetime(client, name):
            back = session_network(client, f"{name}-back", labels, internal=True)
            front = session_network(client, f"{name}-front", labels, internal=False)
            container = protected_container(
                client, image, f"{name}-api", labels, back, API
            )
            started = time.monotonic()
            container.start()
            container.reload()
            attached = verify_networks(container, back)
            if any((container.attrs["NetworkSettings"].get("Ports") or {}).values()):
                raise DockerEnvironmentError(
                    "Docker unexpectedly published an API port."
                )
            verify_runtime(container)
            api_ip = str(ipaddress.IPv4Address(attached[back.name]["IPAddress"]))
            proxy_ip = front_address(front)
            proxy = protected_container(
                client,
                proxy_image,
                f"{name}-proxy",
                labels,
                front,
                PROXY,
                networking_config={
                    front.name: client.api.create_endpoint_config(
                        ipv4_address=proxy_ip
                    ),
                    back.name: client.api.create_endpoint_config(),
                },
                sysctls={"net.ipv4.ip_forward": "0"},
                environment={
                    "TRIALCHIMP_FRONTEND": proxy_ip,
                    "TRIALCHIMP_BACKEND": api_ip,
                },
                ports={PORT: ("127.0.0.1", 0)},
            )
            proxy.start()
            proxy.reload()
            url = loopback_url(proxy, front, back)
            asyncio.run(wait_until_ready(url, started + STARTUP_SECONDS))
            verify_proxy_runtime(proxy, proxy_ip)
            with _post_session(url, started + RUN_SECONDS):
                yield url
