"""Built-in CPU workloads for the local execution adapter."""
from collections.abc import Callable
from hashlib import pbkdf2_hmac
from math import isqrt
from time import monotonic, process_time


def _is_odd_prime(candidate: int, odd_primes: list[int]) -> bool:
    for divisor in odd_primes:
        if divisor * divisor > candidate:
            break
        if candidate % divisor == 0:
            return False
    return True


def execute(kind: str, limit: int, report: Callable[[str], None], timeout: float) -> dict:
    """Execute a fixed CPU template with bounded inputs and a wall-clock deadline."""
    if kind not in {"prime_count", "cpu_benchmark"} or not 1_000 <= limit <= 5_000_000:
        raise ValueError("作业类型或计算上限不受本机执行器支持")
    deadline = monotonic() + timeout
    start = process_time()
    if kind == "cpu_benchmark":
        target = 4 + 6 * (limit - 1000) / 4_999_000
        digest = b"icosp"
        iterations = 0
        next_report = 1
        while process_time() - start < target:
            if monotonic() >= deadline:
                raise TimeoutError("达到执行时限，计算已停止")
            digest = pbkdf2_hmac("sha256", digest, b"icosp-benchmark-v1", 20_000)
            iterations += 20_000
            elapsed = process_time() - start
            if elapsed >= next_report:
                report(f"基准计算已使用 {elapsed:.1f} CPU 秒，完成 {iterations} 次迭代。")
                next_report += 1
        return {"limit": limit, "cpu_seconds": round(process_time() - start, 6),
                "iterations": iterations, "sha256": digest.hex()}

    divisors = []
    for n in range(3, isqrt(limit) + 1, 2):
        if _is_odd_prime(n, divisors):
            divisors.append(n)

    count, largest = 1, 2
    lower = 3
    for quarter in range(1, 5):
        upper = limit * quarter // 4
        first_odd = lower if lower % 2 else lower + 1
        for candidate in range(first_odd, upper + 1, 2):
            if candidate % 8192 == 1 and monotonic() >= deadline:
                raise TimeoutError("达到执行时限，计算已停止")
            if _is_odd_prime(candidate, divisors):
                count += 1
                largest = candidate
        if monotonic() >= deadline:
            raise TimeoutError("达到执行时限，计算已停止")
        report(f"已检查到 {upper}，累计找到 {count} 个质数。")
        lower = upper + 1
    return {"limit": limit, "prime_count": count, "largest_prime": largest,
            "cpu_seconds": round(process_time() - start, 6)}
