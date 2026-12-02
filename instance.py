"""OS-owned process lock; released automatically even after a crash."""
import os
from contextlib import contextmanager
@contextmanager
def single_instance(path):
    file=open(path,'a+b')
    try:
        if os.fstat(file.fileno()).st_size==0:file.write(b'0');file.flush()
        file.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(file.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(file,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        file.close();raise RuntimeError('这个版本已经运行，请使用已有窗口，或先关闭原服务。') from None
    try:yield
    finally:
        file.seek(0)
        if os.name=='nt':msvcrt.locking(file.fileno(),msvcrt.LK_UNLCK,1)
        else:fcntl.flock(file,fcntl.LOCK_UN)
        file.close()
