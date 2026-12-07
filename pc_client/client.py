"""Formal ESP32-S3 UDP link quality monitor (Python 3.10+)."""
import argparse
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import secrets
import select
import socket
import time

from protocol import make_request, decode_response, ProtocolError, PACKET_SIZE, VERSION
from analysis import save_summary, plot

NS = 1_000_000_000
DEFAULT_ROOT = Path(__file__).resolve().parent.parent / 'results' / 'raw'
PROBE_FIELDS = ['seq','status','sent','scheduled_s','send_s','send_lateness_ms','deadline_s','receive_s',
                'rtt_ms','flags','rssi_dbm','channel','esp_rx_us','esp_tx_us','processing_us',
                'remaining_ms','disconnect_count','error']
EVENT_FIELDS = ['receive_s','source_ip','source_port','length','seq','session_id','classification','reason']


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class Monitor:
    def __init__(self, sock, target, session, args, probe_writer, event_writer, probe_file, event_file):
        self.sock, self.target, self.session, self.args = sock, target, session, args
        self.probe_writer, self.event_writer = probe_writer, event_writer
        self.probe_file, self.event_file = probe_file, event_file
        self.interval = round(args.interval * NS)
        self.timeout = round(args.timeout * NS)
        self.start = time.monotonic_ns()
        self.history = {}  # seq -> final status for already-recorded probes
        self.late_seen = set()
        self.active = None
        self.deadline = None
        self.last_send = None

    def relative(self, stamp):
        return (stamp-self.start)/NS

    def finish(self, row):
        self.probe_writer.writerow(row)
        self.probe_file.flush()
        self.history[row['seq']] = row['status']
        self.active = None
        if row['status'] == 'success':
            print(f"seq={row['seq']:04d} RTT={row['rtt_ms']:.3f} ms "
                  f"RSSI={row['rssi_dbm']} CH={row['channel']} "
                  f"processing={row['processing_us']} us disconnects={row['disconnect_count']}", flush=True)
        else:
            print(f"seq={row['seq']:04d} {row['status']} {row.get('error','')}", flush=True)

    def receive_event(self, data, source, now):
        event = dict(receive_s=self.relative(now), source_ip=source[0], source_port=source[1], length=len(data))
        if source != self.target:
            event.update(classification='invalid', reason='wrong_source')
        else:
            try:
                response = decode_response(data)
            except ProtocolError as exc:
                event.update(classification='invalid', reason=str(exc))
            else:
                seq = response.seq
                event.update(seq=seq, session_id=response.session_id)
                if response.session_id != self.session:
                    event.update(classification='invalid', reason='wrong_session')
                elif self.active is not None and seq == self.active['seq'] and self.active['status'] == 'pending':
                    if now <= self.deadline:
                        row = self.active
                        processing = response.tx_timestamp_us-response.rx_timestamp_us
                        rtt = (now-self.last_send)/1_000_000
                        row.update(status='success', receive_s=self.relative(now), rtt_ms=rtt,
                                   flags=response.flags, rssi_dbm=response.rssi, channel=response.channel,
                                   esp_rx_us=response.rx_timestamp_us, esp_tx_us=response.tx_timestamp_us,
                                   processing_us=processing, remaining_ms=rtt-processing/1000,
                                   disconnect_count=response.disconnect_count)
                        event.update(classification='accepted', reason='on_time')
                    else:
                        self.late_seen.add(seq)
                        self.active['status'] = 'timeout'
                        event.update(classification='late', reason='after_deadline')
                elif self.history.get(seq) == 'success' or seq in self.late_seen or (
                        self.active is not None and seq == self.active['seq'] and self.active['status']=='success'):
                    event.update(classification='duplicate', reason='already_seen')
                elif self.history.get(seq) == 'timeout':
                    self.late_seen.add(seq)
                    event.update(classification='late', reason='after_deadline')
                else:
                    event.update(classification='unmatched', reason='no_matching_sent_probe')
        self.event_writer.writerow(event)
        self.event_file.flush()

    def wait_until(self, end, awaiting=False):
        """Observe incoming packets even when idle. Do not extend the deadline."""
        while True:
            if awaiting and self.active['status'] != 'pending':
                return
            remaining = end-time.monotonic_ns()
            if remaining <= 0:
                return
            try:
                ready, _, _ = select.select([self.sock], [], [], remaining/NS)
                if not ready:
                    return
                data, source = self.sock.recvfrom(65535)
                now = time.monotonic_ns()
            except (BlockingIOError, InterruptedError):
                continue
            except OSError as exc:
                if awaiting:
                    self.active.update(status='receive_error', error=str(exc))
                else:
                    self.event_writer.writerow(dict(receive_s=self.relative(time.monotonic_ns()),
                        classification='socket_error', reason=str(exc)))
                    self.event_file.flush()
                    # Avoid a tight loop on persistent socket errors.
                    time.sleep(min(.01, max(0,(end-time.monotonic_ns())/NS)))
                if awaiting:
                    return
                continue
            self.receive_event(data, source, now)

    def run(self):
        for seq in range(self.args.count):
            target_time = self.start + seq*self.interval
            row = dict(seq=seq, status='skipped', sent=0, scheduled_s=self.relative(target_time))
            # Preserve the absolute schedule; never catch up a missed slot in a burst.
            if seq and time.monotonic_ns() >= target_time:
                row['error'] = 'previous_slot_overrun'
                self.finish(row)
                continue
            self.wait_until(target_time)
            if time.monotonic_ns() >= target_time+self.interval:
                row['error'] = 'scheduler_overrun'
                self.finish(row)
                continue
            request = make_request(self.session, seq)
            self.active = row
            self.last_send = time.monotonic_ns()
            self.deadline = self.last_send+self.timeout
            row.update(status='pending', send_s=self.relative(self.last_send),
                       send_lateness_ms=(self.last_send-target_time)/1_000_000,
                       deadline_s=self.relative(self.deadline))
            try:
                sent = self.sock.sendto(request, self.target)
                if sent != PACKET_SIZE:
                    raise OSError(f'short send: {sent}')
            except OSError as exc:
                row.update(status='send_error', error=str(exc))
            else:
                row['sent'] = 1
                self.wait_until(self.deadline, awaiting=True)
                if row['status']=='pending':
                    row['status']='timeout'
            self.finish(row)
        # Observe late/duplicate packets after the final deadline without changing outcomes.
        end = max(time.monotonic_ns(), self.deadline or self.start) + round(self.args.drain*NS)
        self.wait_until(end)

    def interrupt(self):
        if self.active is not None:
            row = self.active
            if row['status']=='pending':
                row['status']='interrupted'
            self.finish(row)


def parse_args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('ip', help='ESP32 IPv4 address or hostname')
    p.add_argument('--port',type=int,default=3333)
    p.add_argument('--count',type=int,default=120)
    p.add_argument('--interval',type=float,default=1.0,help='Probe interval in seconds')
    p.add_argument('--timeout',type=float,default=.8,help='Response deadline in seconds')
    p.add_argument('--drain',type=float,default=1.0,help='Extra observation after final deadline (seconds)')
    p.add_argument('--environment',default='unspecified')
    p.add_argument('--distance',type=float,help='Manually measured ESP32-to-AP distance (m)')
    p.add_argument('--trial',default='1')
    p.add_argument('--pc-link',choices=['ethernet','wifi','unknown'],default='unknown')
    p.add_argument('--notes',default='')
    p.add_argument('--output',type=Path,help='New output directory; existing directories are not overwritten')
    p.add_argument('--no-plots',action='store_true')
    a=p.parse_args()
    if not all(math.isfinite(x) for x in (a.interval,a.timeout,a.drain)) or not 0 < round(a.timeout*NS) < round(a.interval*NS) or a.drain<0:
        p.error('Require finite 0 < timeout < interval, drain >= 0')
    if not 1<=a.port<=65535 or not 1<=a.count<=2**32:
        p.error('Invalid port or count')
    if a.distance is not None and (not math.isfinite(a.distance) or a.distance<0):
        p.error('Distance must be finite and nonnegative')
    return a


def main():
    args=parse_args()
    target=(socket.gethostbyname(args.ip),args.port)
    session=secrets.randbits(64)
    directory=args.output or DEFAULT_ROOT / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+f'_{session:016x}')
    directory.mkdir(parents=True,exist_ok=False)
    metadata=dict(protocol_version=VERSION, packet_size_bytes=PACKET_SIZE, target_ip=target[0], port=target[1],
                  session_id=str(session), count=args.count, interval_s=args.interval, timeout_s=args.timeout,
                  final_drain_s=args.drain, environment=args.environment, distance_m=args.distance,
                  trial=args.trial, pc_link=args.pc_link, notes=args.notes, started_utc=utc_now(), run_status='running')
    def save_metadata():
        (directory/'metadata.json').write_text(json.dumps(metadata,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
    save_metadata()
    print(f'Target: {target}, session: {session:016x}, output: {directory}',flush=True)
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock, \
            (directory/'probes.csv').open('w',newline='',encoding='utf-8') as pf, \
            (directory/'events.csv').open('w',newline='',encoding='utf-8') as ef:
        sock.setblocking(False)
        pw=csv.DictWriter(pf,fieldnames=PROBE_FIELDS); pw.writeheader(); pf.flush()
        ew=csv.DictWriter(ef,fieldnames=EVENT_FIELDS); ew.writeheader(); ef.flush()
        monitor=Monitor(sock,target,session,args,pw,ew,pf,ef)
        try:
            monitor.run()
            metadata['run_status']='completed'
        except KeyboardInterrupt:
            monitor.interrupt()
            metadata['run_status']='interrupted'
        except Exception:
            metadata['run_status']='error'
            raise
        finally:
            metadata['finished_utc']=utc_now()
            save_metadata()
    summary=save_summary(directory)
    print(json.dumps(summary,indent=2))
    if not args.no_plots:
        try:
            plot(directory)
        except ImportError:
            print('Matplotlib unavailable. CSV/JSON saved; install matplotlib and run analysis.py later.')
    print(f'Results: {directory.resolve()}')


if __name__=='__main__':
    main()
