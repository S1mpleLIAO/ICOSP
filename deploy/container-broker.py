"""Socket-activated Docker adapter for ICOSP's fixed local workspace image."""
import json
import logging
import re
import socket
import subprocess

IMAGE = "icosp-local-busybox:1"
LABEL = "io.icosp.local-container"
PREFIX = "icosp-local-"
MAX_CPU, MAX_MEMORY_MB = 4, 2048


def docker(*args):
    return subprocess.run(
        ["/usr/bin/docker", "--host=unix:///run/docker.sock", *args],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20, check=True,
    ).stdout.strip()


def inventory():
    form = ('{{.Names}} {{.State}} {{.Label "' + LABEL + '.cpu"}} '
            '{{.Label "' + LABEL + '.memory"}}')
    rows = docker("ps", "-a", "--filter", f"label={LABEL}=1", "--format", form)
    items = {}
    for line in rows.splitlines():
        name, state, cpu, memory = line.split()
        if name.startswith(PREFIX) and re.fullmatch(r"[0-9a-f]{32}", name[len(PREFIX):]):
            items[name[len(PREFIX):]] = (state, int(cpu), int(memory))
    return items


def dispatch(request):
    action = request["action"]
    if action == "list":
        return {key: item[0] for key, item in inventory().items()}
    job = request["id"]
    if not isinstance(job, str) or not re.fullmatch(r"[0-9a-f]{32}", job):
        raise ValueError("作业编号无效")
    name = PREFIX + job
    items = inventory()
    if action == "stop":
        if job in items:
            docker("rm", "-f", name)
        return True
    if action != "start":
        raise ValueError("容器操作无效")
    cpu, memory = request["cpu"], request["memory_mb"]
    if type(cpu) is not int or type(memory) is not int or not (1 <= cpu <= MAX_CPU and 6 <= memory <= MAX_MEMORY_MB):
        raise ValueError("容器规格超出节点范围")
    if job in items:
        if items[job] != ("running", cpu, memory):
            raise ValueError("容器状态或规格不匹配")
        return True
    if cpu + sum(i[1] for i in items.values()) > MAX_CPU or memory + sum(i[2] for i in items.values()) > MAX_MEMORY_MB:
        raise ValueError("本地容器资源已满")
    docker("run", "--detach", "--pull=never", "--name", name,
           "--label", LABEL + "=1", "--label", f"{LABEL}.cpu={cpu}", "--label", f"{LABEL}.memory={memory}",
           "--network=none", "--read-only", "--user=65534:65534", "--cap-drop=ALL", "--security-opt=no-new-privileges",
           "--pids-limit=16", "--cpus", str(cpu), "--memory", f"{memory}m", "--memory-swap", f"{memory}m",
           "--log-driver=none", "--entrypoint=/usr/bin/busybox", IMAGE, "sleep", "2147483647")
    if inventory().get(job) != ("running", cpu, memory):
        raise ValueError("容器进程未能启动")
    return True


def main():
    listener = socket.socket(fileno=3)
    while True:
        client, _ = listener.accept()
        with client:
            client.settimeout(5)
            try:
                with client.makefile("rb") as stream:
                    line = stream.readline(1025)
                if len(line) > 1024 or not line.endswith(b"\n"):
                    raise ValueError("无效的容器请求")
                response = {"data": dispatch(json.loads(line))}
            except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError) as exc:
                logging.exception("Container request failed")
                response = {"error": str(exc) if isinstance(exc, ValueError) else "本机容器运行时暂不可用"}
            try:
                client.sendall(json.dumps(response).encode() + b"\n")
            except OSError:
                pass


if __name__ == "__main__":
    main()
