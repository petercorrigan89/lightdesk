"""Turn a page of HTML into a PNG with Edge, headless (no window opens). Used by the piece-plan pictures."""
import os, subprocess, tempfile, time

EDGE = r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'


def html_to_png(html, out, w, h):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        tmp, shot = os.path.join(td, 'pic.html'), os.path.join(td, 'pic.png')   # the old picture stays until the new one is done
        open(tmp, 'w', encoding='utf-8').write(html)
        subprocess.run([EDGE, '--headless', '--disable-gpu', '--hide-scrollbars', f'--user-data-dir={td}',
                        f'--window-size={w},{h}', f'--screenshot={shot}', 'file:///' + tmp.replace('\\', '/')],
                       check=True, capture_output=True)
        for _ in range(120):   # Edge can hand off to a child process and return before the file is written
            if os.path.exists(shot) and os.path.getsize(shot) > 0:
                break
            time.sleep(0.25)
        else:
            raise RuntimeError(f'Edge did not write {out}')
        time.sleep(1)
        os.replace(shot, out)
