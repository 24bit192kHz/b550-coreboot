#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Does Linux under coreboot do everything it does under the stock BIOS? Run as root on the board.

  score.py run OUT.json [--net HOST:PORT]        measure this start (about 1 minute; drives are only read)
  score.py compare BASE.json NEW.json [--fast]   one line per item, PASS or FAIL; --fast: PCIe speeds, Resizable BAR and drive speeds must match too
  score.py serve PORT                            the other end of the network test, on another computer

Restart and power off cannot be measured from inside: add them with --note restart=ok --note poweroff=ok to "compare".
Not judged: TPM, S3, Secure Boot, RGB.
"""
import sys, os, re, json, glob, struct, subprocess, time, socket, hashlib, threading, tempfile
def rd(p, d=''):
    try: return open(p).read().strip()
    except OSError: return d
def sh(c, t=60):
    try: r = subprocess.run(c, shell=True, capture_output=True, text=True, errors='replace', timeout=t); return r.stdout + r.stderr
    except subprocess.TimeoutExpired: return 'TIMEOUT'
def rate(host, port, cmd, size=400 << 20):
    s = socket.create_connection((host, port), 5); s.settimeout(20); t = time.time(); n = 0; buf = bytes(1 << 20)
    s.sendall(cmd + size.to_bytes(8, 'big'))
    if cmd == b'G':
        while n < size:
            b = s.recv(1 << 20)
            if not b: raise OSError('cut off')
            n += len(b)
    else:
        while n < size: s.sendall(buf); n += len(buf)
        s.recv(1)
    return round(size * 8 / (time.time() - t) / 1e6)
def cable(host, port, cmd):
    """Bytes the server's network cards have sent (T) or received (R) since its start, whoever it was for."""
    with socket.create_connection((host, port), 5) as s: s.settimeout(5); s.sendall(cmd + bytes(8)); return int.from_bytes(s.recv(8, socket.MSG_WAITALL), 'big')
def serve(port):
    l = socket.create_server(('', port)); buf = bytes(1 << 20)
    def one(c):
        with c:
            h = c.recv(9, socket.MSG_WAITALL)
            if len(h) != 9: return
            n = min(int.from_bytes(h[1:], 'big'), 4 << 30)
            if h[:1] in b'TR': c.sendall(sum(int(rd(x + f"/statistics/{'tx' if h[:1] == b'T' else 'rx'}_bytes", '0')) for x in glob.glob('/sys/class/net/*') if os.path.exists(x + '/device')).to_bytes(8, 'big'))
            elif h[:1] == b'G':
                while n > 0: c.sendall(buf); n -= len(buf)
            else:
                while n > 0:
                    b = c.recv(1 << 20)
                    if not b: return
                    n -= len(b)
                c.sendall(b'k')
    while 1: threading.Thread(target=one, args=(l.accept()[0],), daemon=True).start()
MEM = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <time.h>
#define N (256ul<<20)
#define T 16
static char *a[T]; static void *f(void *p){long i=(long)p;unsigned long s=0;for(int r=0;r<6;r++){unsigned long*q=(void*)a[i];for(size_t k=0;k<N/8;k+=8)s+=q[k]+q[k+3]+q[k+7];}return(void*)s;}
int main(){pthread_t t[T];struct timespec x,y;for(int i=0;i<T;i++){a[i]=aligned_alloc(4096,N);memset(a[i],i,N);}clock_gettime(1,&x);
for(long i=0;i<T;i++)pthread_create(t+i,0,f,(void*)i);for(int i=0;i<T;i++)pthread_join(t[i],0);clock_gettime(1,&y);printf("%.1f\n",6.0*T*N/((y.tv_sec-x.tv_sec)+(y.tv_nsec-x.tv_nsec)/1e9)/1e9);}
'''
def ghz(cmd):
    o = sh(f'perf stat -x, -e cycles,task-clock -- {cmd} 2>&1 >/dev/null'); v = {}
    for l in o.splitlines():
        p = l.split(',')
        if len(p) > 3 and re.fullmatch(r'[\d.]+', p[0]): v[p[2].split(':')[0]] = float(p[0])
    c, t = v.get('cycles'), v.get('task-clock'); return round(c / t / (1e6 if t < 1e7 else 1), 2) if c and t else None
def clock_limit(khz=None):
    """Set the clock limit of every thread (without a number: the CPU's highest clock) and return the old ones."""
    old = {}
    for p in glob.glob('/sys/devices/system/cpu/cpufreq/policy*'):
        old[p] = rd(p + '/scaling_max_freq'); open(p + '/scaling_max_freq', 'w').write((khz or {}).get(p) or rd(p + '/cpuinfo_max_freq'))
    return old
def settle(limit=240):
    """Wait until the work after the login is over: less than one busy thread on average over ten seconds. Return the seconds waited."""
    t0 = time.time()
    while time.time() - t0 < limit:
        a = busy(); time.sleep(10)
        if busy() - a < 10 * os.sysconf('SC_CLK_TCK'): break
    return round(time.time() - t0)
def busy():
    """Clock ticks that all threads together have worked since the start."""
    v = [int(x) for x in rd('/proc/stat').splitlines()[0].split()[1:9]]; return sum(v) - v[3] - v[4]
def wait_quiet(limit=120):
    """Wait until all threads together are busy for less than half of one thread, three seconds long. Return the seconds waited.
    Busy neighbours cost one core up to 0.3 GHz (start 161, work after the login)."""
    t0 = time.time(); good = 0
    while good < 3 and time.time() - t0 < limit:
        a = busy(); time.sleep(1); good = good + 1 if busy() - a < os.sysconf('SC_CLK_TCK') / 2 else 0
    return round(time.time() - t0)
def hardware_errors():
    """Errors waiting in the CPU's machine check banks. Linux reads them only every five minutes, later than the score."""
    sh('modprobe msr'); out = set(); e = lambda f, a: struct.unpack('<Q', os.pread(f, 8, a))[0]
    for p in glob.glob('/dev/cpu/*/msr'):
        f = os.open(p, os.O_RDONLY)
        for b in range(e(f, 0x179) & 0xff):
            v = e(f, 0xc0002001 + 16 * b)
            if v >> 63: out.add(f'bank {b} status {v:016x}')
        os.close(f)
    return sorted(out)
def link(d): return f"{rd(d + '/current_link_speed').split(' ')[0]} GT/s x{rd(d + '/current_link_width')}"
# not compared: the ACPI thermal zones of the stock BIOS always say 16.8 C, whatever the temperature is
NOT_COMPARED = {'acpitz': 'a constant 16.8 C in the stock BIOS, not a measurement'}
def boot_times():
    """seconds per phase. Firmware and boot loader: the CPU's time stamp counter starts at the reset, Linux' clock when the kernel starts; the difference is
    the time before Linux. systemd's own number needs a table that only some firmware has."""
    o = sh('systemd-analyze').split('\n')[0]; sec = lambda m, s, ms: int(m or 0) * 60 + float(s or 0) + float(ms or 0) / 1000
    r = {k: round(sec(*v), 2) for *v, k in re.findall(r'(?:(\d+)min )?(?:([\d.]+)s|(\d+)ms) \((\w+)\)', o)}
    if not r: return r
    mhz = re.findall(r'tsc: (?:Refined TSC clocksource calibration|Detected): ?([\d.]+) MHz', sh('journalctl -k -b -o cat --no-pager'))
    with tempfile.TemporaryDirectory(dir='/dev/shm') as d:
        open(d + '/t.c', 'w').write('#include <stdio.h>\n#include <time.h>\n#include <x86intrin.h>\nint main(){struct timespec t;unsigned long c=__rdtsc();clock_gettime(CLOCK_BOOTTIME,&t);printf("%lu %.3f\\n",c,t.tv_sec+t.tv_nsec/1e9);}')
        sh(f'gcc -O2 -o {d}/t {d}/t.c'); c = sh(f'{d}/t').split()
    before = {'before_linux': round(int(c[0]) / float(mhz[-1]) / 1e6 - float(c[1]), 2)} if mhz and len(c) == 2 else {}
    return before | {k: v for k, v in r.items() if k not in ('firmware', 'loader')}
def run(out, net):
    r = {'bios': rd('/sys/class/dmi/id/bios_vendor'), 'bios_version': rd('/sys/class/dmi/id/bios_version'), 'time': time.strftime('%F %T'), 'kernel': os.uname().release, 'cmdline': rd('/proc/cmdline')}
    for _ in range(60):
        if boot_times(): break
        time.sleep(2)
    r['boot'] = boot_times()
    r['settled_after_s'] = settle()
    r['system'] = {'loader': 'GRUB' if r['cmdline'].startswith('BOOT_IMAGE=') else 'other', 'root': sh('findmnt -no FSTYPE /').strip(),
                   'limine': [x for x in ('/boot/limine.conf', '/boot/EFI/limine', '/usr/bin/limine') if os.path.exists(x)], 'snapshots': os.path.exists('/usr/bin/snapper')}
    # drives: serial number -> size, way in, read test
    D = r['drives'] = {}
    def disk(n, b):
        p = os.path.realpath(b); ser = rd(b + '/device/serial') or sh(f'udevadm info -q property -n /dev/{n} | sed -n s/^ID_SERIAL_SHORT=//p').strip()
        # NVMe: the best of eight places, five rounds with pauses (the system starts its services from one of them). One place alone says more about the drive than about the BIOS: its first gigabyte read 2200 to 3300 MB/s
        # under the stock BIOS alone (2026-12-24), and the system runs from one of the drives and may be reading at the same moment.
        size = int(rd(b + '/size')) // 2048; at = [size * i // 8 for i in range(8)] * 5 if n.startswith('nvme') else [0] * 3 if '/ata' in p else [0]     # SATA: the best of three, for the same reason
        m = [x for j, k in enumerate(at) if (time.sleep(3) if j and j % 8 == 0 else None) is None and (x := re.search(r', ([\d.]+) (G|M|k)B/s', sh(f'dd if=/dev/{n} of=/dev/null bs=1M count={256 if n.startswith('nvme') else 1024} skip={k} iflag=direct 2>&1', 60)))]
        runs = [round(float(x[1]) * {'G': 1000, 'M': 1, 'k': .001}[x[2]]) for x in m]
        D[hashlib.sha256(ser.encode()).hexdigest()[:12]] = {'name': n, 'model': rd(b + '/device/model'), 'sectors': int(rd(b + '/size')), 'path': '/'.join(x for x in p.split('/') if re.fullmatch(r'0000:.*|ata\d+|\d-[\d.]+', x)),
            'read_MB_s': max(runs, default=0), 'runs': runs}
    for b in sorted(glob.glob('/sys/block/*')):
        if '/pci0000' in os.path.realpath(b): disk(os.path.basename(b), b)
    # PCI devices and links
    r['pci'] = {os.path.basename(d): {'id': rd(d + '/vendor')[2:] + ':' + rd(d + '/device')[2:], 'driver': os.path.basename(os.path.realpath(d + '/driver')) if os.path.exists(d + '/driver') else '', 'link': link(d) if rd(d + '/current_link_width', '0') not in ('0', '') else ''}
                for d in sorted(glob.glob('/sys/bus/pci/devices/*'))}
    # USB: controllers with their root hubs, and what is plugged in where
    r['usb_controllers'] = {os.path.basename(os.path.dirname(os.path.realpath(h)))+ ' ' + rd(h + '/version'): f"{rd(h + '/speed')} Mb/s, {rd(h + '/maxchild')} ports" for h in sorted(glob.glob('/sys/bus/usb/devices/usb*'))}
    r['usb_devices'] = sorted(f"{re.sub('^.*?(0000:[0-9a-f:.]+)/usb.*', chr(92) + '1', os.path.realpath(d))} port {os.path.basename(d).split('-')[1]} {rd(d + '/idVendor')}:{rd(d + '/idProduct')} {rd(d + '/speed')} Mb/s" for d in glob.glob('/sys/bus/usb/devices/*-*') if ':' not in os.path.basename(d))
    # network
    n = next((os.path.basename(x) for x in glob.glob('/sys/class/net/*') if os.path.basename(os.path.realpath(x + '/device/driver')) == 'r8169'), None); N = r['network'] = {'name': n}
    if n:
        N.update(speed=rd(f'/sys/class/net/{n}/speed'), address=re.findall(r'inet (\S+)', sh(f'ip -4 a show {n}')))
        if net:
            h, p = net.split(':')
            for k, c, q in (('receive_Mb_s', b'G', b'T'), ('send_Mb_s', b'P', b'R')):
                # the best of up to five, because the server has other users; 941 Mb/s is all that gigabit Ethernet can carry
                for m in range(5):
                    try: a, t0 = cable(h, int(p), q), time.time(); v = rate(h, int(p), c); l = round((cable(h, int(p), q) - a) * 8 / (time.time() - t0) / 1e6)
                    except OSError as e: v = l = 0; N['error'] = str(e)
                    N.setdefault('runs_' + k, []).append([v, l])
                    if v > 930: break
                    time.sleep(8)
                N[k], N['server_cable_' + k] = max(N['runs_' + k])
        N['wol'] = (re.search(r'^\s*Wake-on: (\w+)', sh(f'ethtool {n}'), re.M) or [0, '?'])[1]
        N['errors'] = sum(int(rd(f'/sys/class/net/{n}/statistics/{k}', '0')) for k in ('rx_errors', 'tx_errors', 'tx_carrier_errors'))
    # graphics
    q = sh('nvidia-smi --query-gpu=name,driver_version,memory.total,pcie.link.gen.max,pcie.link.width.max,temperature.gpu --format=csv,noheader', 60).strip()
    r['nvidia'] = q if 'RTX' in q else 'NOT WORKING ' + q[:100]; r['bar1'] = (re.search(r'BAR1 Memory Usage\s+Total\s*: (.*)', sh('nvidia-smi -q -d MEMORY')) or [0, '?'])[1]
    r['monitors'] = {os.path.basename(c).split('-', 1)[1]: [rd(c + '/modes').split('\n')[0], hashlib.sha256(open(c + '/edid', 'rb').read()).hexdigest()[:12]] for c in sorted(glob.glob('/sys/class/drm/card*-*')) if rd(c + '/status') == 'connected'}
    # sound
    S = r['sound'] = {}
    for c in glob.glob('/proc/asound/card[0-9]*'):
        i = rd(c + '/id'); pins = ''.join(sorted(re.findall(r'Pin Default (0x\w+)', ''.join(rd(x) for x in glob.glob(c + '/codec#*')))))
        dev = next((x[-2] for x in sorted(glob.glob(c + '/pcm*p'))), None)
        o = sh(f'aplay -q -D plughw:{i},{dev} -f S16_LE -r 48000 -c 2 -d 1 /dev/zero', 10).strip() if dev and i != 'NVidia' else ''
        S[i] = {'codec': ' '.join(re.findall(r'Codec: (.*)', ''.join(rd(x) for x in glob.glob(c + '/codec#*')))), 'pins': hashlib.sha256(pins.encode()).hexdigest()[:12], 'play': 'busy' if 'busy' in o else o[-80:] or 'ok'}
    # CPU, RAM
    r['threads'] = int(rd('/proc/cpuinfo').count('processor\t')); r['cpufreq'] = rd('/sys/devices/system/cpu/cpu0/cpufreq/scaling_driver')
    r['boost_rounds'] = []
    old = clock_limit()         # a limit for quiet work must not count against the BIOS
    while len(r['boost_rounds']) < 3 and max(r['boost_rounds'], default=0) < 4.9:   # another program that wakes up in these eight seconds costs up to 0.3 GHz
        wait_quiet(); r['boost_rounds'].append(max(ghz(f'taskset -c {c} openssl speed -seconds 1 -bytes 16384 sha256') or 0 for c in range(0, 16, 2)))
    r['boost_one_GHz'] = max(r['boost_rounds']); wait_quiet(); r['boost_all_GHz'] = ghz('openssl speed -seconds 6 -bytes 16384 -multi 32 sha256')
    r['temp_load'] = max((int(rd(x, '0')) / 1000 for h in glob.glob('/sys/class/hwmon/hwmon*') if rd(h + '/name') == 'k10temp' for x in glob.glob(h + '/temp*_input')), default=None)
    clock_limit(old)
    m = sh('dmidecode -t 17'); r['ram'] = sorted(re.findall(r'Configured Memory Speed: (.*)', m)); r['ram_GB'] = round(int(re.search(r'MemTotal:\s+(\d+)', rd('/proc/meminfo'))[1]) / 1048576, 1)
    with tempfile.TemporaryDirectory(dir='/dev/shm') as t:
        open(t + '/m.c', 'w').write(MEM); sh(f'gcc -O2 -o {t}/m {t}/m.c -lpthread'); wait_quiet()
        # the best of eight: single runs in one and the same start gave 76.5 to 88.2 GB/s (2026-12-24)
        v = [float(x) for x in (sh(f'{t}/m').strip() for _ in range(8)) if re.fullmatch(r'[\d.]+', x)]; r['ram_GB_s'], r['ram_runs'] = max(v, default=0), v
    # SATA drives a second time: cheap ones are slow for some seconds now and then (starts 163 and 174: 337 and 266 instead of 400 MB/s)
    for d in D.values():
        if '/ata' in d['path']:
            x = [re.search(r', ([\d.]+) MB/s', sh(f"dd if=/dev/{d['name']} of=/dev/null bs=1M count=1024 iflag=direct 2>&1", 60)) for _ in range(3)]
            d['runs'] += [round(float(m[1])) for m in x if m]; d['read_MB_s'] = max(d['runs'], default=0)
    # sensors
    H = r['sensors'] = {}
    for h in sorted(glob.glob('/sys/class/hwmon/hwmon*')):
        k = re.sub(r'_\d+$|_0_500:00', '', rd(h + '/name')); H.setdefault(k, {}); H[k] |= {f'{os.path.basename(x)}': int(rd(x, '0') or 0) for x in glob.glob(h + '/fan*_input') + glob.glob(h + '/temp*_input')}
    s = next((h for h in glob.glob('/sys/class/hwmon/hwmon*') if rd(h + '/name').startswith('it8688')), '')
    r['pump_rpm'] = int(rd(s + '/fan5_input', '0') or 0); r['fan_control'] = {os.path.basename(x): rd(x) for x in sorted(glob.glob(s + '/pwm[1-5]_enable'))} if s else {}
    # kernel errors: numbers, addresses and times taken out. Facility 0 is the kernel itself; Android's init in Waydroid writes into the same log with facility 1
    norm = lambda s: re.sub(r'\b(0x)?[0-9a-f]*\d[0-9a-f]*\b', '#', re.sub(r'^\[[^\]]*\] ', '', s))
    r['errors'] = sorted({norm(l) for l in sh('journalctl -k -b -p err -o cat --no-pager SYSLOG_FACILITY=0').splitlines() if l.strip()}); r['warnings'] = sorted({norm(l) for l in sh('journalctl -k -b -p warning..warning -o cat --no-pager SYSLOG_FACILITY=0').splitlines() if l.strip()})
    # desktop: it crashed in start 175 and nothing else in this list noticed. Programs inside Waydroid have their own paths
    c = json.loads(sh('coredumpctl list --json=short --no-pager -q _BOOT_ID=' + rd('/proc/sys/kernel/random/boot_id').replace('-', '')) or '[]')
    r['desktop'] = {'runs': bool(sh('pgrep -x Hyprland').strip()), 'crashed': sorted({x['exe'] for x in c if str(x.get('exe')).startswith(('/usr/', '/opt/', '/home/'))})}
    r['hardware_errors'] = hardware_errors(); r['android_restarts'] = len(re.findall(r"Service 'zygote' .*received signal", sh('journalctl -k -b -o cat --no-pager SYSLOG_FACILITY=1')))
    r['failed_units'] = sorted(l.split()[0] for l in sh('systemctl --failed --plain --no-legend').splitlines() if l.strip()); r['mem_sleep'] = rd('/sys/power/mem_sleep')
    json.dump(r, open(out, 'w'), indent=1); print('saved', out)
def compare(b, n, fast, notes):
    b, n = json.load(open(b)), json.load(open(n)); bad = 0; print(f"stock: {b['time']}, {b['bios_version']}    now: {n['time']}, {n['bios']} {n['bios_version']}")
    def t(name, ok, now, want=''):
        nonlocal bad; bad += not ok; print(f"{'PASS' if ok else 'FAIL'}  {name}: {now}" + ('' if ok else f'   (stock: {want})'))
    for k, d in b['drives'].items():
        x = n['drives'].get(k); t(f"drive {d['model']}", bool(x) and x['sectors'] == d['sectors'] and x['read_MB_s'] > 0 and (not fast or x['read_MB_s'] > .8 * d['read_MB_s']), f"{x['read_MB_s']} MB/s" if x else 'missing', f"{d['read_MB_s']} MB/s")
    a, c = b['network'], n['network']; t('network link', c.get('speed') == a['speed'] and c.get('name') == a['name'] and bool(c.get('address')), f"{c.get('name')} {c.get('speed')} Mb/s {c.get('address')}", f"{a['name']} {a['speed']} Mb/s")
    # The server has other users. If its cable was full (984 Mb/s is all that gigabit Ethernet carries), the PC took what was left. A receiver slowed down on purpose left the cable at 947 and 537.
    for k in ('receive_Mb_s', 'send_Mb_s'):
        v, w, l = c.get(k, 0), a.get(k, 0), c.get('server_cable_' + k, 0); full = l >= 955 and v >= .7 * w
        t('network ' + k.split('_')[0], w > 0 and (v >= .9 * w or full), f'{v} Mb/s' + (f", the server's cable was full ({l} Mb/s)" if full and v < .9 * w else ''), f'{w} Mb/s')
    t('PCI devices with their drivers', all(n['pci'].get(k, {}).get('id') == v['id'] and n['pci'][k]['driver'] == v['driver'] for k, v in b['pci'].items() if v['driver']),
      'all there' if all(k in n['pci'] for k in b['pci']) else 'missing or other driver: ' + ', '.join(k for k, v in b['pci'].items() if v['driver'] and (n['pci'].get(k, {}).get('id'), n['pci'].get(k, {}).get('driver')) != (v['id'], v['driver'])), 'complete')
    for k, v in b['usb_controllers'].items(): t(f'USB controller {k}', n['usb_controllers'].get(k) == v, n['usb_controllers'].get(k, 'missing'), v)
    lost = [x for x in b['usb_devices'] if x not in n['usb_devices']]; t('USB devices', not lost, f"{len(n['usb_devices'])} there" + (', missing: ' + '; '.join(lost) if lost else ''), len(b['usb_devices']))
    t('NVIDIA driver', n['nvidia'].split(', ')[:3] == b['nvidia'].split(', ')[:3], n['nvidia'], b['nvidia'])
    for k, v in b['monitors'].items(): t(f'monitor {k}', n['monitors'].get(k) == v, n['monitors'].get(k, 'missing'), v)
    for k, v in b['sound'].items(): x = n['sound'].get(k); t(f'sound {k}', bool(x) and (x['codec'], x['pins']) == (v['codec'], v['pins']) and x['play'] in ('ok', 'busy'), x or 'missing', v)
    t('CPU threads', n['threads'] == b['threads'] == 32, n['threads'], b['threads'])
    for k, w in (('boost_one_GHz', 'one core'), ('boost_all_GHz', 'all cores')): t(f'boost clock, {w}', (n[k] or 0) >= .97 * (b[k] or 99), f'{n[k]} GHz', f'{b[k]} GHz')
    t('RAM speed', n['ram'] == b['ram'] and abs(n['ram_GB'] - b['ram_GB']) < 1.5 and n['ram_GB_s'] >= .9 * b['ram_GB_s'], f"{n['ram']} {n['ram_GB']} GB, {n['ram_GB_s']} GB/s", f"{b['ram']} {b['ram_GB']} GB, {b['ram_GB_s']} GB/s")
    t('CPU temperature under load', n['temp_load'] is not None and n['temp_load'] <= max(90, b['temp_load'] + 5), n['temp_load'], b['temp_load'])
    for s, v in b['sensors'].items():
        if s in NOT_COMPARED: print(f'      sensor {s}: not compared, {NOT_COMPARED[s]}'); continue
        f = {k: x for k, x in v.items() if k.startswith('fan') and x > 0}; m = n['sensors'].get(s); ok = m is not None and all(.5 * x < m.get(k, 0) < 2 * x for k, x in f.items()); t(f'sensor {s}' + (' and fans' if f else ''), ok, 'missing' if m is None else {k: m.get(k) for k in f} or 'there', f or 'there')
    if 'desktop' in n:
        d = n['desktop']; ok = d['runs'] and not any('ypr' in x for x in d['crashed']); t('desktop', ok, 'Hyprland runs' if ok else d, 'Hyprland runs')
        if ok and d['crashed']: print(f"INFO  programs that crashed: {', '.join(d['crashed'])}")
    if n.get('android_restarts'): print(f"INFO  Android in Waydroid restarted by itself {n['android_restarts']} times")
    new = [e for e in n['errors'] if e not in b['errors']]; t('new kernel errors', not new, new or 'none', 'none')
    if 'hardware_errors' in n: t('hardware errors in the CPU', not n['hardware_errors'], n['hardware_errors'] or 'none', 'none')
    fu = [u for u in n['failed_units'] if u not in b['failed_units']]; t('failed services', not fu, fu or 'none', 'none')
    if 'boot' in n:                 # runs made before 2026-12-24 do not have these
        s = n['system']; t('started by GRUB, root on btrfs, no Limine, no snapshots', s == {'loader': 'GRUB', 'root': 'btrfs', 'limine': [], 'snapshots': False}, s)
        t('water pump', n['pump_rpm'] > 2000, f"{n['pump_rpm']} rpm", 'above 2000 rpm')
        t('Wake on LAN is on', 'g' in n['network'].get('wol', ''), n['network'].get('wol'), 'g')
        if b.get('fan_control'): t('fan control', n['fan_control'] == b['fan_control'], n['fan_control'], b['fan_control'])
        f = lambda x: ', '.join(f'{k} {v}' for k, v in x.items()) + f' = {sum(x.values()):.1f} s'
        if 'before_linux' in b.get('boot', {}): t('start time', 'before_linux' in n['boot'] and sum(n['boot'].values()) <= sum(b['boot'].values()), f(n['boot']), f(b['boot']))
        else: print('      start time: ' + f(n['boot']))
    for k in ('restart', 'poweroff'): t(k, notes.get(k) == 'ok', notes.get(k, 'not tested'), 'ok')
    if fast:
        for k, v in b['pci'].items():
            if v['link'] and k in ('0000:01:00.0', '0000:02:00.0', '0000:04:00.0', '0000:05:00.0'): t(f'PCIe link {k}', n['pci'].get(k, {}).get('link') == v['link'], n['pci'].get(k, {}).get('link'), v['link'])
        # The graphics card lowers its link when it is idle, so compare what card and slot can reach together.
        gen = lambda x: 'PCIe {} x{}'.format(*(x['nvidia'].split(', ') + ['?'] * 6)[3:5]); t('graphics card link', gen(n) == gen(b), gen(n), gen(b))
        t('Resizable BAR', n['bar1'] == b['bar1'], n['bar1'], b['bar1']); t('CPU clock driver', n['cpufreq'] == b['cpufreq'], n['cpufreq'], b['cpufreq'])
    print('ALL PASS' if not bad else f'{bad} FAIL'); print('for information, new warnings:', *[w for w in n['warnings'] if w not in b['warnings']][:15], sep='\n  '); return bad
def main():
    a = sys.argv[1:]; opt = lambda k: [a[i + 1] for i, x in enumerate(a[:-1]) if x == k]
    if len(a) == 2 and a[0] == 'serve': serve(int(a[1]))
    elif len(a) >= 2 and a[0] == 'run':
        if rd('/sys/class/dmi/id/board_name') != 'B550 AORUS ELITE V2' or os.geteuid(): sys.exit('only on the B550 AORUS ELITE V2, as root')
        os.umask(0o77); run(a[1], (opt('--net') or [None])[0])
    elif len(a) >= 3 and a[0] == 'compare': sys.exit(bool(compare(a[1], a[2], '--fast' in a, dict(x.split('=') for x in opt('--note')))))
    else: sys.exit(__doc__)
if __name__ == '__main__': main()
