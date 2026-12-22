# -*- coding: utf-8 -*-
r"""GPU队列.py — 全机通用 GPU 任务串行队列（共享工具，文件票据 FIFO + 租约，无常驻服务）

位置：D:\Code\.config\opencode\tools\GPU队列.py（短剧、小游戏等所有工作区共用这一份，单一事实源）

用途：多会话/多子 Agent 同时发起 GPU 任务（IndexTTS、观片OCR、STTN、Whisper ASR、独立验收 OCR、
     小游戏生图/生视频/音频模型等）时，同一时刻只让一个任务真正使用 GPU 与显存/内存，后到者阻塞等待，
     轮到自己再加载模型。调用方（Agent）无感：命令照常执行，排队时进程等待并周期性往 stderr 打队列状态。

用法一（脚本内置，最常用）：
    import sys, os
    ... 把 D:\Code\.config\opencode\tools 加入 sys.path ...
    from GPU队列 import gpu_slot
    with gpu_slot("阶段5_TTS生成", "ver=V2"):
        ... 加载模型/推理/编码 ...

    # 嵌套调用（外层已持锁，子进程继承 GPU_QUEUE_TOKEN / RES_QUEUE_TOKEN_GPU）会直接放行，避免死锁。

用法二（未内置队列的命令/临时脚本，用 CLI 包裹）：
    python D:\Code\.config\opencode\tools\GPU队列.py run [--task 名称] -- <原命令...>
    python D:\Code\.config\opencode\tools\GPU队列.py status [--json]
    # 兼容旧写法：run/status 接受并忽略 --resource gpu（本队列只管理 GPU 这一种资源）

环境变量：
    GPU_QUEUE_DIR      状态目录（默认系统临时目录下的 gpu_queue；兼容旧名 RES_QUEUE_GPU_DIR；旧默认 D:\Code\temp\gpu_queue 可通过该变量保持）
    GPU_QUEUE_TIMEOUT  排队最长等待秒数；默认 0=不超时（兼容旧名 RES_QUEUE_TIMEOUT）
    GPU_QUEUE_TOKEN    内部使用：持有者写入，子进程继承后跳过重复申请（同时写/认 RES_QUEUE_TOKEN_GPU）
    GPU_QUEUE_POLL     轮询间隔秒，默认 0.5（兼容旧名 RES_QUEUE_POLL）
    FLOW_TIMING_ID     可选：流程耗时条目唯一 token（tools\工具_流程耗时.py run 设置为其 flow_id，子进程继承），写入队列审计日志用于把排队等待精确归属到该子步

状态文件：
    <queue_dir>/tickets/<ns>_<pid>.json   等待票据（按文件名时间戳 FIFO）
    <queue_dir>/holder.json               当前持有者 {pid, job_id, task, cmd, started}
    <queue_dir>/gate.lock                 小区选主互斥（崩溃由 PID 存活检测回收）
    <queue_dir>/history.jsonl             排队审计（只追加；acquire/release/timeout/abort，含 queue_wait_s、ticket_ts、wait_end_ts、flow_id）
                                          供 tools\工具_流程耗时.py 扣减 GPU 排队等待；写日志失败不影响排队行为

自检：
    python D:\Code\.config\opencode\tools\GPU队列.py --selftest
"""
import atexit
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

TOKEN_ENV = "GPU_QUEUE_TOKEN"
TOKEN_ENV_LEGACY = "RES_QUEUE_TOKEN_GPU"
TIMEOUT_ENV = "GPU_QUEUE_TIMEOUT"
TIMEOUT_ENV_LEGACY = "RES_QUEUE_TIMEOUT"
DIR_ENV = "GPU_QUEUE_DIR"
DIR_ENV_LEGACY = "RES_QUEUE_GPU_DIR"
POLL_ENV = "GPU_QUEUE_POLL"
POLL_ENV_LEGACY = "RES_QUEUE_POLL"
FLOW_ID_ENV = "FLOW_TIMING_ID"


def _env_first(primary, legacy, default=None):
    v = os.environ.get(primary)
    if v is None or v == "":
        v = os.environ.get(legacy)
    if v is None or v == "":
        return default
    return v


class GpuQueueTimeout(RuntimeError):
    pass


LEGACY_QUEUE_DIR = r"D:\Code\temp\gpu_queue"
_legacy_warned = False
_ACTIVE_HOLDERS = set()  # 本进程当前活跃持有的 job_id（区分“自己正在持有”与“上次释放残留”）


def queue_dir():
    global _legacy_warned
    d = _env_first(DIR_ENV, DIR_ENV_LEGACY)
    if not d:
        d = os.path.join(tempfile.gettempdir(), "gpu_queue")
        if not _legacy_warned and os.name == "nt" and os.path.isdir(LEGACY_QUEUE_DIR):
            tdir = os.path.join(LEGACY_QUEUE_DIR, "tickets")
            has_tickets = os.path.isdir(tdir) and any(n.endswith(".json") for n in os.listdir(tdir))
            if os.path.exists(os.path.join(LEGACY_QUEUE_DIR, "holder.json")) or has_tickets:
                _legacy_warned = True
                print("[GPU队列] 注意：旧队列目录 %s 里仍有票据/持有者，而本进程用的是 %s；两边互不可见，"
                      "会导致 GPU 任务并发。请统一设 GPU_QUEUE_DIR。" % (LEGACY_QUEUE_DIR, d),
                      file=sys.stderr, flush=True)
    d = os.path.abspath(d)
    os.makedirs(os.path.join(d, "tickets"), exist_ok=True)
    return d


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_ulong), ("dwHighDateTime", ctypes.c_ulong)]


def process_ctime(pid):
    """返回进程创建时间（Unix 秒）；取不到返回 None。用于防止 PID 复用被误判为持有者存活。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return None
        try:
            creation = _FILETIME()
            exit_t = _FILETIME()
            kernel = _FILETIME()
            user = _FILETIME()
            ok = ctypes.windll.kernel32.GetProcessTimes(
                h, ctypes.byref(creation), ctypes.byref(exit_t),
                ctypes.byref(kernel), ctypes.byref(user))
            if not ok:
                return None
            ft = (creation.dwHighDateTime << 32) | creation.dwLowDateTime
            return ft / 1e7 - 11644473600.0
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as f:
            raw = f.read()
        rest = raw.rsplit(")", 1)[-1].split()  # comm 可能含空格/括号，先按最后一个 ) 截断
        return float(rest[19]) / float(os.sysconf("SC_CLK_TCK"))
    except Exception:
        return None


def pid_alive(pid, ctime=None):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            alive = bool(ok) and code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    else:
        try:
            os.kill(pid, 0)
            alive = True
        except OSError:
            alive = False
    if alive and ctime is not None:
        cur = process_ctime(pid)
        try:
            if cur is not None and abs(cur - float(ctime)) > 0.1:
                return False
        except (TypeError, ValueError):
            pass
    return alive


def _holder_alive(holder):
    if not holder:
        return False
    return pid_alive(holder.get("pid"), holder.get("pid_ctime"))


def _atomic_write_json(path, obj, retries=20, delay=0.05):
    """原子写 JSON；Windows 上目标文件被其他进程读取时 os.replace 可能 PermissionError，需重试。"""
    tmp = "%s.%d.tmp" % (path, os.getpid())
    data = json.dumps(obj, ensure_ascii=False, indent=1)
    last_exc = None
    for _ in range(max(1, int(retries))):
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(data)
            os.replace(tmp, path)
            return
        except OSError as exc:
            last_exc = exc
            time.sleep(delay)
    _remove(tmp, retries=3)
    raise last_exc if last_exc is not None else OSError("atomic write failed: %s" % path)


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _remove(path, retries=0, delay=0.05):
    """删除文件；Windows 上文件被其他进程读取时 os.remove 会 PermissionError(WinError 32)，
    按 retries 短重试，不能静默失败。返回文件是否已不存在。"""
    retries = int(retries)
    for i in range(retries + 1):
        try:
            os.remove(path)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            if i < retries:
                time.sleep(delay)
    return not os.path.exists(path)


def _holder_path(qdir):
    return os.path.join(qdir, "holder.json")


def _gate_path(qdir):
    return os.path.join(qdir, "gate.lock")


def _tickets_dir(qdir):
    return os.path.join(qdir, "tickets")


def history_path(qdir=None):
    """排队审计日志路径（<queue_dir>/history.jsonl；只追加 JSONL）。"""
    return os.path.join(qdir or queue_dir(), "history.jsonl")


def _append_history(qdir, rec):
    """向 history.jsonl 追加一行；任何失败都静默忽略，绝不影响排队/执行。"""
    try:
        data = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
        path = history_path(qdir)
        flags = os.O_CREAT | os.O_WRONLY | os.O_APPEND
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        fd = os.open(path, flags, 0o644)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
    except Exception:
        pass


def read_history(qdir=None, max_bytes=4 * 1024 * 1024):
    """读取最近排队审计日志（默认 <queue_dir>/history.jsonl，最多 max_bytes 尾部）；坏行跳过，不抛错。"""
    path = history_path(qdir)
    recs = []
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
            raw = f.read().decode("utf-8", "replace")
    except OSError:
        return recs
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            recs.append(obj)
    return recs


def _try_enter_gate(qdir):
    """短临界区互斥；返回 True 表示已持有 gate。"""
    path = _gate_path(qdir)
    for _ in range(3):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            info = _read_json(path)
            if info and not pid_alive(info.get("pid")):
                _remove(path, retries=3)
                continue
            # gate 临界区只有几毫秒；读不到内容/超过 15s 视为残留
            try:
                if time.time() - os.path.getmtime(path) > 15:
                    _remove(path, retries=3)
                    continue
            except OSError:
                continue
            return False
        except OSError:
            # Windows：gate 正被其他进程并发删除/重建时 os.open 可能抛 PermissionError，按 gate 忙重试
            time.sleep(0.02)
            continue
        try:
            os.write(fd, json.dumps({"pid": os.getpid(), "t": time.time()}).encode("utf-8"))
        except OSError:
            os.close(fd)
            _remove(path, retries=3)
            time.sleep(0.02)
            continue
        os.close(fd)
        return True
    return False


def _leave_gate(qdir):
    path = _gate_path(qdir)
    info = _read_json(path)
    if not info or info.get("pid") != os.getpid():
        return  # 读不到内容或 gate 已被其他进程重建：无法确认是自己的，不删别人的
    _remove(path, retries=5)


def _list_tickets(qdir):
    tdir = _tickets_dir(qdir)
    try:
        names = [n for n in os.listdir(tdir) if n.endswith(".json")]
    except OSError:
        return []
    return sorted(names)


def _create_ticket(qdir, task, cmd):
    tdir = _tickets_dir(qdir)
    os.makedirs(tdir, exist_ok=True)
    for attempt in range(20):
        ns = time.time_ns() + attempt
        job_id = "%020d_%06d_%03d" % (ns, os.getpid() % 1000000, attempt)
        name = job_id + ".json"
        path = os.path.join(tdir, name)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            continue
        try:
            os.write(fd, json.dumps({
                "job_id": job_id, "pid": os.getpid(), "task": task, "cmd": cmd,
                "pid_ctime": process_ctime(os.getpid()),
                "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            }, ensure_ascii=False).encode("utf-8"))
        finally:
            os.close(fd)
        return path, job_id
    raise RuntimeError("无法创建 GPU 队列票据: %s" % tdir)


def _cleanup_stale_tickets(qdir):
    """删除等待票据里 pid 已退出的（被强杀的等待者），避免死票据堵住队首。"""
    removed = []
    for name in _list_tickets(qdir):
        path = os.path.join(_tickets_dir(qdir), name)
        info = _read_json(path)
        if info is None:
            # 可能正被其他进程写入；超过 60s 仍读不出来才当残留清理
            try:
                if time.time() - os.path.getmtime(path) > 60:
                    if _remove(path, retries=3):
                        removed.append({"name": name, "reason": "unreadable"})
            except OSError:
                pass
            continue
        if not pid_alive(info.get("pid"), info.get("pid_ctime")):
            if _remove(path, retries=3):
                removed.append(info)
    return removed


def _cleanup_stale_holder(qdir):
    hp = _holder_path(qdir)
    holder = _read_json(hp)
    if holder is None:
        if os.path.exists(hp):
            if not _remove(hp, retries=4) and os.path.exists(hp):
                return {"task": "(unreadable holder)"}  # 仍被占用/损坏：按“占用中”继续等待，不覆盖
        return None
    if holder.get("pid") == os.getpid():
        if holder.get("job_id") in _ACTIVE_HOLDERS:
            return holder  # 本进程正在持有（多线程窗口）；不能回收
        # 不在活跃持有集合里的 self holder：上次释放删除失败的残留
        _remove(hp, retries=4)
        return None if not os.path.exists(hp) else holder
    if not _holder_alive(holder):
        _remove(hp, retries=4)
        return None if not os.path.exists(hp) else holder
    return holder


def _release_holder(qdir, job_id, attempts=20, interval=0.05):
    """释放 holder.json；拿不到 gate/文件被占用时重试。返回 holder 是否已非本任务持有。"""
    hp = _holder_path(qdir)
    for _ in range(max(1, int(attempts))):
        if _try_enter_gate(qdir):
            try:
                cur = _read_json(hp)
                if cur is None:
                    if os.path.exists(hp):
                        _remove(hp, retries=3)
                    if not os.path.exists(hp):
                        return True
                elif cur.get("pid") == os.getpid() and cur.get("job_id") == job_id:
                    _remove(hp, retries=3)
                    if not os.path.exists(hp):
                        return True
                else:
                    return True  # 已被别的持有者改写，不归我删
            finally:
                _leave_gate(qdir)
        time.sleep(interval)
    return not os.path.exists(hp)


def get_status():
    qdir = queue_dir()
    holder_raw = _read_json(_holder_path(qdir))
    holder_alive = _holder_alive(holder_raw)
    waiting = []
    stale_tickets = []
    for name in _list_tickets(qdir):
        info = _read_json(os.path.join(_tickets_dir(qdir), name))
        if info:
            if pid_alive(info.get("pid"), info.get("pid_ctime")):
                waiting.append(info)
            else:
                stale_tickets.append(info)
    return {
        "resource": "gpu",
        "queue_dir": qdir,
        "holder": holder_raw if holder_alive else None,
        "stale_holder": holder_raw if (holder_raw and not holder_alive) else None,
        "waiting": waiting,
        "stale_tickets": stale_tickets,
    }


@contextmanager
def gpu_slot(task="gpu-task", cmd="", poll=None, status_every=10.0):
    """阻塞式申请全局 GPU 执行槽位；退出时自动释放。

    嵌套（已继承 GPU_QUEUE_TOKEN）直接放行，不重复排队。
    """
    task = str(task or "gpu-task")[:80].replace("\n", " ")
    cmd = str(cmd or "")[:300].replace("\n", " ")
    inherited = os.environ.get(TOKEN_ENV) or os.environ.get(TOKEN_ENV_LEGACY)
    if inherited:
        yield {"acquired": False, "nested": True, "queue_wait_s": 0.0, "job_id": inherited}
        return

    if poll is None:
        try:
            poll = max(0.1, float(_env_first(POLL_ENV, POLL_ENV_LEGACY, "0.5")))
        except ValueError:
            poll = 0.5
    timeout = 0.0
    try:
        timeout = float(_env_first(TIMEOUT_ENV, TIMEOUT_ENV_LEGACY, "0") or 0)
    except ValueError:
        timeout = 0.0

    qdir = queue_dir()
    t0 = time.time()
    flow_id = os.environ.get(FLOW_ID_ENV) or None
    ticket_path, job_id = _create_ticket(qdir, task, cmd)
    acquired = False
    acquired_at = None
    waited = 0.0
    last_status = 0.0
    try:
        while True:
            if _try_enter_gate(qdir):
                try:
                    holder = _cleanup_stale_holder(qdir)
                    if holder is None:
                        _cleanup_stale_tickets(qdir)
                        tickets = _list_tickets(qdir)
                        if tickets and tickets[0] == os.path.basename(ticket_path):
                            acquired_at = time.time()
                            _ACTIVE_HOLDERS.add(job_id)
                            _atomic_write_json(_holder_path(qdir), {
                                "pid": os.getpid(), "job_id": job_id, "task": task,
                                "cmd": cmd, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "started_ts": acquired_at,
                                "pid_ctime": process_ctime(os.getpid()),
                            })
                            if _remove(ticket_path, retries=4):
                                ticket_path = None
                            acquired = True
                finally:
                    _leave_gate(qdir)
            if acquired:
                break
            now = time.time()
            waited = now - t0
            if timeout > 0 and waited > timeout:
                raise GpuQueueTimeout(
                    "[GPU队列] 等待超过 %.0fs 仍未轮到（任务=%s，队列目录=%s；当前占用=%s）。"
                    "可用 GPU_QUEUE_TIMEOUT=秒 调整，或稍后重试。" % (timeout, task, qdir, _describe_holder(qdir))
                )
            if now - last_status >= status_every:
                last_status = now
                print("[GPU队列] 排队中：任务「%s」%s；已等待 %.0fs" % (task, _describe_queue(qdir), waited),
                      file=sys.stderr, flush=True)
            time.sleep(poll)
    except BaseException as exc:
        try:
            end_ts = time.time()
            _append_history(qdir, {
                "event": "timeout" if isinstance(exc, GpuQueueTimeout) else "abort",
                "job_id": job_id, "task": task, "cmd": cmd, "pid": os.getpid(),
                "flow_id": flow_id, "ticket_ts": round(t0, 3),
                "wait_end_ts": round(end_ts, 3), "queue_wait_s": round(max(0.0, end_ts - t0), 3),
            })
        except Exception:
            pass
        _ACTIVE_HOLDERS.discard(job_id)
        if ticket_path:
            _remove(ticket_path, retries=5)
        raise
    if acquired and ticket_path:
        if _remove(ticket_path, retries=20):
            ticket_path = None

    if acquired_at is None:
        acquired_at = time.time()
    waited = acquired_at - t0
    _append_history(qdir, {
        "event": "acquire", "job_id": job_id, "task": task, "cmd": cmd, "pid": os.getpid(),
        "flow_id": flow_id, "ticket_ts": round(t0, 3),
        "wait_end_ts": round(acquired_at, 3), "queue_wait_s": round(waited, 3),
    })
    old_token = os.environ.get(TOKEN_ENV)
    old_token_legacy = os.environ.get(TOKEN_ENV_LEGACY)
    os.environ[TOKEN_ENV] = job_id
    os.environ[TOKEN_ENV_LEGACY] = job_id
    if waited >= 1.0:
        print("[GPU队列] 获得执行权：任务「%s」（排队等待 %.1fs）" % (task, waited), file=sys.stderr, flush=True)
    else:
        print("[GPU队列] 获得执行权：任务「%s」" % task, file=sys.stderr, flush=True)
    try:
        yield {"acquired": True, "nested": False, "queue_wait_s": round(waited, 2), "job_id": job_id}
    finally:
        for _env_name, _old in ((TOKEN_ENV, old_token), (TOKEN_ENV_LEGACY, old_token_legacy)):
            if _old is None:
                os.environ.pop(_env_name, None)
            else:
                os.environ[_env_name] = _old
        if ticket_path:
            if _remove(ticket_path, retries=20):
                ticket_path = None
            else:
                print("[GPU队列] 警告：残留票据未删除：%s（holder 释放后其他等待者可能需等本进程退出后自动清理）"
                      % ticket_path, file=sys.stderr, flush=True)
        holder_removed = False
        try:
            holder_removed = bool(_release_holder(qdir, job_id))
        except Exception:
            holder_removed = False
        _ACTIVE_HOLDERS.discard(job_id)
        released_at = time.time()
        _append_history(qdir, {
            "event": "release", "job_id": job_id, "task": task, "cmd": cmd, "pid": os.getpid(),
            "flow_id": flow_id, "ticket_ts": round(t0, 3), "released_ts": round(released_at, 3),
            "held_s": round(max(0.0, released_at - acquired_at), 3), "queue_wait_s": round(waited, 3),
            "holder_removed": holder_removed,
        })
        if holder_removed:
            print("[GPU队列] 已释放：任务「%s」（用时 %.1fs）" % (task, time.time() - t0 - waited), file=sys.stderr, flush=True)
        else:
            print("[GPU队列] 警告：holder.json 释放未确认（任务=%s，job_id=%s）；下次申请会自动回收" % (task, job_id),
                  file=sys.stderr, flush=True)


def _describe_holder(qdir):
    holder = _read_json(_holder_path(qdir))
    if not holder:
        return "无"
    if not _holder_alive(holder):
        return "残留(已退出)"
    try:
        elapsed = time.time() - float(holder.get("started_ts", time.time()))
    except (TypeError, ValueError):
        elapsed = 0.0
    return "PID %s「%s」已运行 %.0fs" % (holder.get("pid"), str(holder.get("task", ""))[:40], elapsed)


def _describe_queue(qdir):
    tickets = _list_tickets(qdir)
    holder = _read_json(_holder_path(qdir))
    alive = _holder_alive(holder)
    ahead = len(tickets) - 1  # 排除自己
    if ahead < 0:
        ahead = 0
    s = "前面还有 %d 个" % ahead
    if alive:
        s += "，当前占用：%s" % _describe_holder(qdir)
    else:
        s += "，当前占用：无"
    return s


def print_status():
    st = get_status()
    print("队列目录: %s" % st["queue_dir"])
    h = st["holder"]
    if h:
        try:
            elapsed = time.time() - float(h.get("started_ts", time.time()))
        except (TypeError, ValueError):
            elapsed = 0.0
        print("当前持有: PID %s 任务「%s」已运行 %.0fs  cmd=%s" % (h.get("pid"), h.get("task"), elapsed, h.get("cmd")))
    else:
        print("当前持有: 无")
    if st["stale_holder"]:
        print("（发现已退出的残留持有者 PID %s，下一个等待者会自动清理）" % st["stale_holder"].get("pid"))
    ws = st["waiting"]
    if ws:
        print("等待队列 (%d):" % len(ws))
        for i, w in enumerate(ws, 1):
            print("  %d. PID %s 任务「%s」创建于 %s  cmd=%s" % (
                i, w.get("pid"), w.get("task"), w.get("created"), w.get("cmd")))
    else:
        print("等待队列: 空")


def _selftest():
    """在临时队列目录里验证：FIFO 串行、嵌套放行、超时、持有者崩溃回收、
    释放时 holder 被读占用仍能删、死票据不堵队首、同 pid 残留 holder 自愈、CLI。/"""
    base = tempfile.mkdtemp(prefix="gpuq_selftest_")
    os.environ[DIR_ENV] = base
    os.environ.pop(TOKEN_ENV, None)
    os.environ.pop(TOKEN_ENV_LEGACY, None)
    log = os.path.join(base, "events.log")
    code = r'''
import os, sys, time
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass
sys.path.insert(0, os.environ["GPUQ_TOOLS"])
from GPU队列 import gpu_slot
name = sys.argv[1]
with gpu_slot("job-" + name, "selftest"):
    with open(os.environ["GPUQ_LOG"], "a", encoding="utf-8") as f:
        f.write("%s start %.3f\n" % (name, time.time()))
    if name == "A":
        with gpu_slot("nested-inside-A", "nested"):
            pass
    time.sleep(float(sys.argv[2]))
    with open(os.environ["GPUQ_LOG"], "a", encoding="utf-8") as f:
        f.write("%s end %.3f\n" % (name, time.time()))
'''
    env = dict(os.environ)
    env["GPUQ_TOOLS"] = os.path.dirname(os.path.abspath(__file__))
    env["GPUQ_LOG"] = log
    env["GPU_QUEUE_DIR"] = base
    env["GPU_QUEUE_POLL"] = "0.2"
    env["FLOW_TIMING_ID"] = "selftest-flow-token"
    p = []
    for name, dur in (("A", "1.0"), ("B", "0.4"), ("C", "0.2")):
        p.append(subprocess.Popen([sys.executable, "-c", code, name, dur], env=env,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8"))
        time.sleep(0.15)
    # timeout 测试：持有者还在时，另一个短超时调用应非零退出
    env_to = dict(env)
    env_to["GPU_QUEUE_TIMEOUT"] = "0.3"
    p_to = subprocess.run([sys.executable, "-c", code, "T", "0.1"], env=env_to,
                          capture_output=True, text=True, encoding="utf-8", timeout=20)
    assert p_to.returncode != 0, "timeout process should fail"

    # 崩溃回收测试：D 持锁后被杀，E 应接手
    code_hold = r'''
import os, sys, time
sys.path.insert(0, os.environ["GPUQ_TOOLS"])
from GPU队列 import gpu_slot
with gpu_slot("crash-holder", "selftest"):
    print("held", flush=True)
    time.sleep(30)
'''
    ph = subprocess.Popen([sys.executable, "-c", code_hold], env=env,
                          stdout=subprocess.PIPE, text=True, encoding="utf-8")
    assert ph.stdout.readline().strip() == "held"
    pe = subprocess.Popen([sys.executable, "-c", code, "E", "0.1"], env=env,
                          stderr=subprocess.PIPE, text=True, encoding="utf-8")
    time.sleep(0.5)
    ph.kill()
    ph.wait(timeout=10)
    pe.wait(timeout=15)
    assert pe.returncode == 0, "E should inherit after holder killed: %s" % (pe.stderr.read() if pe.stderr else "")

    for proc in p:
        proc.wait(timeout=30)
        assert proc.returncode == 0, "job failed: %s" % (proc.stderr.read() if proc.stderr else "")
    lines = [ln.split() for ln in open(log, encoding="utf-8").read().splitlines()]
    seq = [(name, kind) for name, kind, _ in lines]
    assert seq == [("A", "start"), ("A", "end"), ("B", "start"), ("B", "end"), ("C", "start"), ("C", "end"), ("E", "start"), ("E", "end")], seq

    # 排队审计日志：顶层申请（含被超时拒绝）记 acquire/timeout/release，嵌套 gpu_slot 不重复记
    hist_path = os.path.join(base, "history.jsonl")
    recs = [json.loads(ln) for ln in open(hist_path, encoding="utf-8").read().splitlines() if ln.strip()]
    acq_tasks = [r.get("task") for r in recs if r.get("event") == "acquire"]
    for need in ("job-A", "job-B", "job-C", "job-E"):
        assert need in acq_tasks, (need, acq_tasks)
    assert not any(r.get("task") == "nested-inside-A" for r in recs), recs
    assert any(r.get("event") == "timeout" for r in recs), recs
    for r in recs:
        assert isinstance(r.get("queue_wait_s"), (int, float)), r
        if r.get("event") in ("acquire", "timeout", "abort"):
            assert "ticket_ts" in r and "wait_end_ts" in r, r
        if r.get("event") == "release":
            assert isinstance(r.get("held_s"), (int, float)), r
        if r.get("task") != "crash-holder":
            assert r.get("flow_id") == "selftest-flow-token", r
    rel_tasks = [r.get("task") for r in recs if r.get("event") == "release"]
    assert "job-A" in rel_tasks and "job-B" in rel_tasks and "job-C" in rel_tasks, rel_tasks
    assert "nested-inside-A" not in rel_tasks, rel_tasks

    # 回归：holder.json 被读者持句柄跨过释放瞬间（Windows 上 os.remove 曾被静默吞掉）→ 仍须释放成功
    base2 = tempfile.mkdtemp(prefix="gpuq_selftest_read_")
    code_reader = r'''
import os, sys, threading
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass
sys.path.insert(0, os.environ["GPUQ_TOOLS"])
import GPU队列
from GPU队列 import gpu_slot
with gpu_slot("release-under-read", "selftest"):
    fh = open(GPU队列._holder_path(GPU队列.queue_dir()), encoding="utf-8")
    threading.Timer(0.2, fh.close).start()
hp = GPU队列._holder_path(GPU队列.queue_dir())
assert not os.path.exists(hp), "holder.json should be removed after release"
hist = GPU队列.read_history(GPU队列.queue_dir())
assert hist[-1]["event"] == "release" and hist[-1].get("holder_removed") is True, hist[-1]
print("ok", flush=True)
'''
    e2 = dict(env)
    e2["GPU_QUEUE_DIR"] = base2
    r2 = subprocess.run([sys.executable, "-c", code_reader], env=e2,
                        capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r2.returncode == 0, "release-under-read failed: %s" % (r2.stderr or r2.stdout)

    # 回归：死票据（等待者被强杀）不得堵住队首
    base3 = tempfile.mkdtemp(prefix="gpuq_selftest_dead_")
    p_dead = subprocess.Popen([sys.executable, "-c", "pass"])
    p_dead.wait(timeout=10)
    tdir3 = os.path.join(base3, "tickets")
    os.makedirs(tdir3, exist_ok=True)
    dead_path = os.path.join(tdir3, "00000000000000000000_000000_000.json")
    with open(dead_path, "w", encoding="utf-8") as f:
        json.dump({"job_id": "dead", "pid": p_dead.pid, "task": "dead-waiter", "cmd": "", "created": "x"}, f)
    e3 = dict(env)
    e3["GPU_QUEUE_DIR"] = base3
    r3 = subprocess.run([sys.executable, "-c", code, "F", "0.1"], env=e3,
                        capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r3.returncode == 0, "dead ticket blocked queue: %s" % (r3.stderr or r3.stdout)
    assert not os.path.exists(dead_path), "stale ticket should be removed by next acquirer"

    # 回归：同 pid 残留 holder（上次释放删除失败）不得自己挡自己
    base4 = tempfile.mkdtemp(prefix="gpuq_selftest_self_")
    os.environ[DIR_ENV] = base4
    os.environ.pop(TOKEN_ENV, None)
    _atomic_write_json(_holder_path(base4), {
        "pid": os.getpid(), "job_id": "stale-self", "task": "x",
        "started_ts": time.time(), "pid_ctime": process_ctime(os.getpid()),
    })
    os.environ[POLL_ENV] = "0.1"
    with gpu_slot("self-stale-recover", "selftest") as info:
        assert info.get("acquired") is True, info
    assert not os.path.exists(_holder_path(base4)), "self stale holder should be removed"
    # 回归：本进程正在持有的 holder（_ACTIVE_HOLDERS 记录）不能被 cleanup 误删
    with gpu_slot("active-holder-protect", "selftest"):
        h_act = _cleanup_stale_holder(queue_dir())
        assert h_act is not None and h_act.get("task") == "active-holder-protect", h_act
        assert os.path.exists(_holder_path(base4))
    assert not os.path.exists(_holder_path(base4))
    # 回归：死 pid 的残留 gate 能被清理（不崩溃）
    g4 = _gate_path(base4)
    with open(g4, "w", encoding="utf-8") as f:
        json.dump({"pid": p_dead.pid, "t": time.time()}, f)
    assert _try_enter_gate(base4) is True
    _leave_gate(base4)
    assert not os.path.exists(g4)
    os.environ[DIR_ENV] = base

    # CLI：run（含 --resource gpu 兼容）/ status
    base5 = tempfile.mkdtemp(prefix="gpuq_selftest_cli_")
    e5 = dict(env)
    e5["GPU_QUEUE_DIR"] = base5
    e5["GPU_QUEUE_POLL"] = "0.1"
    e5.pop(TOKEN_ENV, None)
    e5.pop(TOKEN_ENV_LEGACY, None)
    r5 = subprocess.run([sys.executable, os.path.abspath(__file__), "run", "--resource", "gpu",
                         "--task", "cli-smoke", "--", sys.executable, "-c", "print('CLI_OK')"],
                        env=e5, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r5.returncode == 0 and "CLI_OK" in r5.stdout, "CLI run failed: %s %s" % (r5.stdout, r5.stderr)
    hist5 = [json.loads(ln) for ln in open(os.path.join(base5, "history.jsonl"), encoding="utf-8").read().splitlines() if ln.strip()]
    assert any(r.get("task") == "cli-smoke" and r.get("event") == "acquire" for r in hist5), hist5
    r5s = subprocess.run([sys.executable, os.path.abspath(__file__), "status", "--resource", "gpu"],
                         env=e5, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r5s.returncode == 0, r5s.stderr
    r5j = subprocess.run([sys.executable, os.path.abspath(__file__), "status", "--json"], env=e5,
                         capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r5j.returncode == 0, r5j.stderr
    st5 = json.loads(r5j.stdout)
    assert st5.get("resource") == "gpu" and "stale_tickets" in st5, st5
    r_res = subprocess.run([sys.executable, os.path.abspath(__file__), "run", "--resource", "cpu",
                            "--task", "bad-res", "--", sys.executable, "-c", "print('NO')"],
                           env=e5, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r_res.returncode == 2, (r_res.returncode, r_res.stderr)
    r_missing = subprocess.run([sys.executable, os.path.abspath(__file__), "run", "--task", "missing",
                                "--", os.path.join(base5, "no-such-command.exe")],
                               env=e5, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r_missing.returncode == 127, (r_missing.returncode, r_missing.stderr)
    bad_exe = os.path.join(base5, "bad.exe")
    with open(bad_exe, "wb") as f:
        f.write(b"not an executable")
    r_bad = subprocess.run([sys.executable, os.path.abspath(__file__), "run", "--task", "bad-exe",
                            "--", bad_exe], env=e5, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r_bad.returncode == 126, (r_bad.returncode, r_bad.stderr)
    r_missopt = subprocess.run([sys.executable, os.path.abspath(__file__), "run", "--task"],
                               env=e5, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r_missopt.returncode == 2, (r_missopt.returncode, r_missopt.stderr)
    # CLI 超时 124：另起一个持有者占槽
    code_hold_cli = r'''
import os, sys, time
sys.path.insert(0, os.environ["GPUQ_TOOLS"])
from GPU队列 import gpu_slot
with gpu_slot("hold-cli", "selftest"):
    print("held", flush=True)
    time.sleep(10)
'''
    ph_cli = subprocess.Popen([sys.executable, "-c", code_hold_cli], env=e5,
                              stdout=subprocess.PIPE, text=True, encoding="utf-8")
    assert ph_cli.stdout.readline().strip() == "held"
    e5_to = dict(e5)
    e5_to["GPU_QUEUE_TIMEOUT"] = "0.3"
    r_to = subprocess.run([sys.executable, os.path.abspath(__file__), "run", "--task", "cli-timeout",
                           "--", sys.executable, "-c", "print('NO')"],
                          env=e5_to, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r_to.returncode == 124, (r_to.returncode, r_to.stderr)
    ph_cli.kill()
    ph_cli.wait(timeout=10)
    # legacy 环境变量 RES_QUEUE_GPU_DIR 与 list
    base6 = tempfile.mkdtemp(prefix="gpuq_selftest_legacy_")
    e6 = dict(e5)
    e6.pop("GPU_QUEUE_DIR", None)
    e6.pop("GPU_QUEUE_TIMEOUT", None)
    e6["RES_QUEUE_GPU_DIR"] = base6
    r6 = subprocess.run([sys.executable, os.path.abspath(__file__), "run", "--task", "cli-legacy",
                         "--", sys.executable, "-c", "print('LEGACY_OK')"],
                        env=e6, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r6.returncode == 0 and "LEGACY_OK" in r6.stdout, (r6.returncode, r6.stdout, r6.stderr)
    assert os.path.isfile(os.path.join(base6, "history.jsonl")), "legacy env dir not used"
    r6s = subprocess.run([sys.executable, os.path.abspath(__file__), "list"], env=e6,
                         capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r6s.returncode == 0 and "gpu" in r6s.stdout, (r6s.returncode, r6s.stdout, r6s.stderr)

    print("GPU队列 selftest PASS: FIFO 串行 / 嵌套放行 / 超时拒绝 / 持有者崩溃回收 / 排队审计日志 / "
          "释放抗读占用 / 死票据不堵队首 / 同 pid 残留自愈 / 活跃 holder 保护 / CLI / 兼容环境变量")


class _CliError(Exception):
    pass


def _pop_option(argv, name, default=None):
    if name in argv:
        i = argv.index(name)
        if i + 1 >= len(argv):
            raise _CliError("缺少 %s 的参数" % name)
        val = argv[i + 1]
        del argv[i:i + 2]
        return val
    return default


def _reject_other_resource(rest):
    res = _pop_option(rest, "--resource", None)
    if res is not None and str(res).strip().lower() != "gpu":
        print("[GPU队列] 只支持 --resource gpu（收到 %r）" % res, file=sys.stderr, flush=True)
        return True
    return False


def _guess_task(command):
    if not command:
        return "gpu-task"
    exe = os.path.basename(command[0])
    if "python" in exe.lower() and len(command) > 1 and not command[1].startswith("-"):
        return os.path.basename(command[1])
    return exe


def _cmd_run(argv):
    rest = list(argv)
    if "run" in rest[:1]:
        rest = rest[1:]
    if rest and rest[0] == "--":
        rest = rest[1:]
        opts, command = [], rest
    elif "--" in rest:
        idx = rest.index("--")
        opts, command = rest[:idx], rest[idx + 1:]
    else:
        opts, command = rest, []
    if _reject_other_resource(opts):
        return 2
    task = _pop_option(opts, "--task", None)
    if opts:
        print("[GPU队列] 未知参数: %s\n用法: GPU队列.py run [--task 名称] [--resource gpu] -- <命令...>" % " ".join(opts),
              file=sys.stderr, flush=True)
        return 2
    if not command:
        print("[GPU队列] run 需要 `--` 分隔队列选项与实际命令。", file=sys.stderr, flush=True)
        return 2
    task = task or _guess_task(command)
    cmd_str = subprocess.list2cmdline(command)
    try:
        with gpu_slot(task, cmd_str):
            try:
                return subprocess.call(command)
            except FileNotFoundError:
                print("[GPU队列] 找不到命令: %s" % command[0], file=sys.stderr, flush=True)
                return 127
            except PermissionError as exc:
                print("[GPU队列] 无法执行 %s: %s" % (command[0], exc), file=sys.stderr, flush=True)
                return 126
            except OSError as exc:
                print("[GPU队列] 无法执行 %s: %s" % (command[0], exc), file=sys.stderr, flush=True)
                return 126
    except GpuQueueTimeout as exc:
        print(str(exc), file=sys.stderr, flush=True)
        return 124
    except KeyboardInterrupt:
        print("[GPU队列] 等待/执行被中断", file=sys.stderr, flush=True)
        return 130


def _main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    if argv[0] == "--selftest":
        _selftest()
        return 0
    if argv[0] == "status" or "--status" in argv[:1]:
        rest = list(argv[1:])
        as_json = "--json" in rest
        rest = [x for x in rest if x != "--json"]
        if _reject_other_resource(rest):
            return 2
        if rest:
            print("[GPU队列] unknown args: %s" % " ".join(rest), file=sys.stderr, flush=True)
            return 2
        if as_json:
            print(json.dumps(get_status(), ensure_ascii=False, indent=1))
        else:
            print_status()
        return 0
    if argv[0] == "list":
        st = get_status()
        holder = st["holder"]
        print("%-16s 占用: %s  等待: %d  目录: %s" % (
            "gpu", ("PID %s「%s」" % (holder.get("pid"), holder.get("task"))) if holder else "无",
            len(st["waiting"]), st["queue_dir"]))
        return 0
    if argv[0] == "run":
        return _cmd_run(argv)
    if argv[0] == "--":
        return _cmd_run(argv)
    # 未知子命令按原命令兜底（如直接写 python ...
    return _cmd_run(argv)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        return _main(argv)
    except _CliError as exc:
        print("[GPU队列] %s" % exc, file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    sys.exit(main())
