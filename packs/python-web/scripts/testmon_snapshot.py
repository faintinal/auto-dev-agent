"""把主仓库的挑测试记录做成临时目录里的一致副本, 供功能工作区的 coverage-gate.sh --touched 使用.

用法: testmon_snapshot.py <主仓库 .testmondata> <空的临时目录>
成功时打印副本路径、exit 0; 取不到一致副本时 exit 2.

不经 SQLite 打开主仓库那份 (只读打开 WAL 库也会在旁边建 -shm / -wal), 只按字节复制主文件与 -wal;
复制前后两份文件的大小与修改时刻都没变才算拿到同一时刻的状态, 变了重来, 最多 SNAPSHOT_TRIES 次.
副本在临时目录里用 sqlite3 命令行打开: 回放 -wal 并合并进主文件, 再做完整性核对.
"""
import os
import shutil
import subprocess
import sys

SNAPSHOT_TRIES = 5
CHECK_TIMEOUT_S = 60
ARGC = 3


def _stat(path):
    if not os.path.exists(path):
        return None
    st = os.stat(path)
    return st.st_size, st.st_mtime_ns


def _copy_stable(src, dst):
    pairs = ((src, dst), (src + '-wal', dst + '-wal'))
    for _ in range(SNAPSHOT_TRIES):
        before = [_stat(s) for s, _ in pairs]
        for s, d in pairs:
            if os.path.exists(d):
                os.remove(d)
            if os.path.exists(s):
                shutil.copyfile(s, d)
        if [_stat(s) for s, _ in pairs] == before:
            return True
    return False


def main(argv):
    if len(argv) != ARGC:
        print('用法: testmon_snapshot.py <主仓库 .testmondata> <空的临时目录>', file=sys.stderr)
        return 2
    src, dst_dir = argv[1], argv[2]
    if not os.path.isfile(src):
        print(f'挑测试记录不存在: {src}', file=sys.stderr)
        return 2
    dst = os.path.join(dst_dir, os.path.basename(src))
    if not _copy_stable(src, dst):
        print(f'挑测试记录 {SNAPSHOT_TRIES} 次复制期间都在被改写 (主仓库可能正在跑全量), 取不到一致副本', file=sys.stderr)
        return 2
    cli = shutil.which('sqlite3')
    if cli is None:
        print('找不到 sqlite3 命令行, 核不了副本', file=sys.stderr)
        return 2
    out = subprocess.run([cli, dst, 'PRAGMA wal_checkpoint(TRUNCATE);', 'PRAGMA integrity_check;'],
                         capture_output=True, text=True, timeout=CHECK_TIMEOUT_S, check=False)
    verdict = out.stdout.strip().splitlines()[-1] if out.returncode == 0 and out.stdout.strip() else out.stderr.strip()
    if verdict != 'ok':
        print(f'挑测试记录副本完整性核对不通过: {verdict}', file=sys.stderr)
        return 2
    print(dst)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
