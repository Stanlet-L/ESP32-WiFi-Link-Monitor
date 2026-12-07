"""Offline summary and plots from saved CSV; no network required."""
import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path
from statistics import mean


def read_csv(path):
    with path.open(newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def number(row, name, cast=float):
    v = row.get(name)
    return cast(v) if v not in (None, '') else None


def average(values):
    return mean(values) if values else None


def p95(values):
    """Nearest-rank empirical percentile."""
    return sorted(values)[math.ceil(.95 * len(values)) - 1] if values else None


def summarize(rows, events, metadata):
    rows = sorted(rows, key=lambda r: int(r['seq']))
    counts = Counter(r['status'] for r in rows)
    event_counts = Counter(e['classification'] for e in events)
    good = [r for r in rows if r['status'] == 'success']
    rtts = [number(r, 'rtt_ms') for r in good]
    variation = []
    burst = longest = 0
    previous = None
    for r in rows:
        consecutive = previous is not None and int(r['seq']) == int(previous['seq']) + 1
        if r['status'] == 'timeout':
            burst = burst + 1 if consecutive and previous['status'] == 'timeout' else 1
            longest = max(longest, burst)
        else:
            burst = 0
        if consecutive and r['status'] == previous['status'] == 'success':
            variation.append(abs(number(r, 'rtt_ms') - number(previous, 'rtt_ms')))
        previous = r
    rssis = [number(r, 'rssi_dbm', int) for r in good if number(r, 'rssi_dbm', int) is not None]
    channels = Counter(str(r['channel']) for r in good if number(r, 'channel', int) is not None)
    processing = [number(r, 'processing_us', int) for r in good]
    remaining = [number(r, 'remaining_ms') for r in good]
    completed = counts['success'] + counts['timeout']
    # Counter/timer rollback is evidence of a reboot, not proof that no other reboot occurred.
    resets = []
    for a, b in zip(good, good[1:]):
        if (number(b, 'disconnect_count', int) < number(a, 'disconnect_count', int)
                or number(b, 'esp_tx_us', int) < number(a, 'esp_tx_us', int)):
            resets.append(int(b['seq']))
    first = number(good[0], 'disconnect_count', int) if good else None
    last = number(good[-1], 'disconnect_count', int) if good else None
    planned = int(metadata['count'])
    boundary_covered = bool(good and int(good[0]['seq']) == 0 and int(good[-1]['seq']) == planned-1)
    return {
        'planned_probes': planned, 'recorded_probes': len(rows),
        'not_reached_probes': planned-len(rows),
        'sent_probes': sum(r.get('sent') in (1, '1', True) for r in rows),
        'success': counts['success'], 'timeout': counts['timeout'],
        'send_error': counts['send_error'], 'receive_error': counts['receive_error'],
        'skipped': counts['skipped'], 'interrupted': counts['interrupted'],
        'timeout_rate_pct': 100*counts['timeout']/completed if completed else None,
        'timeout_rate_denominator': completed,
        'mean_rtt_ms': average(rtts), 'p95_rtt_ms': p95(rtts),
        'min_rtt_ms': min(rtts) if rtts else None, 'max_rtt_ms': max(rtts) if rtts else None,
        'mean_rtt_variation_ms': average(variation), 'variation_pairs': len(variation),
        'max_consecutive_timeouts': longest if completed else None,
        'mean_rssi_dbm': average(rssis), 'valid_rssi_samples': len(rssis),
        'missing_ap_info_successes': len(good)-len(rssis), 'channel_counts': dict(channels),
        'mean_processing_us': average(processing), 'mean_remaining_ms': average(remaining),
        'negative_remaining_samples': sum(v < 0 for v in remaining),
        'response_events': dict(event_counts),
        'disconnect_count_first': first, 'disconnect_count_last': last,
        'observed_disconnect_delta': last-first if len(good)>=2 and not resets else None,
        'possible_reboot_at_seq': resets,
        'disconnect_boundary_covered': boundary_covered,
        'disconnect_full_run_delta': last-first if len(good)>=2 and boundary_covered and not resets else None,
        'disconnect_delta_caveat': 'Only between successful observations; reboot without rollback may be undetected. No Boot ID in v1.'
    }


def save_summary(directory):
    metadata = json.loads((directory/'metadata.json').read_text(encoding='utf-8'))
    rows = read_csv(directory/'probes.csv')
    events = read_csv(directory/'events.csv')
    summary = summarize(rows, events, metadata)
    (directory/'summary.json').write_text(json.dumps(summary, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    return summary


def plot(directory):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    rows = read_csv(directory/'probes.csv')
    def series(field):
        return [number(r, field) if r['status']=='success' and number(r, field) is not None else math.nan for r in rows]
    x = [number(r, 'scheduled_s') for r in rows]
    for field, ylabel, filename in [('rtt_ms','RTT (ms)','rtt.png'), ('rssi_dbm','RSSI (dBm)','rssi.png'), ('processing_us','ESP32 processing (us)','processing.png')]:
        fig, ax = plt.subplots(figsize=(9,4))
        ax.plot(x, series(field), marker='.', linewidth=1)
        ax.set(xlabel='Scheduled time (s)', ylabel=ylabel, title=ylabel+' vs time')
        ax.grid(alpha=.25)
        fig.tight_layout(); fig.savefig(directory/filename, dpi=160); plt.close(fig)
    fig, ax = plt.subplots(figsize=(9,4))
    statuses = ['success','timeout','send_error','receive_error','skipped','interrupted']
    for idx, status in enumerate(statuses):
        xx = [t for t,r in zip(x, rows) if r['status']==status]
        if xx: ax.scatter(xx, [idx]*len(xx), s=15, label=status)
    ax.set(yticks=range(len(statuses)), yticklabels=statuses, xlabel='Scheduled time (s)', title='Probe outcomes')
    ax.grid(alpha=.25); fig.tight_layout(); fig.savefig(directory/'outcomes.png',dpi=160); plt.close(fig)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path)
    p.add_argument('--no-plots',action='store_true')
    a=p.parse_args()
    print(json.dumps(save_summary(a.directory),indent=2))
    if not a.no_plots:
        try: plot(a.directory)
        except ImportError: p.exit(1,'Install matplotlib to create plots; summary.json was saved.\n')

if __name__=='__main__':
    main()
