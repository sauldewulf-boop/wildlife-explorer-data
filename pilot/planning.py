"""Nightly country pack selection shared by Windows and hosted validation."""
import datetime as dt


def select_night(today, plan, preview, stages):
    # At most four sequential starts, and never two large packs on the same night.
    quota = min(4, (len(preview)+59)//60)
    jobs = plan['jobs']
    started = plan['started']
    def large(key):
        return preview.get(key, {}).get('size_bytes',0) >= 100_000_000

    def due(key):
        j = jobs[key]
        if 'last' not in j:
            return True
        days = 30 if j['state']=='verified' else 7 if j['state'].startswith('blocked:') else 1
        return (today-dt.date.fromisoformat(j['last'])).days >= days

    def order(key):
        j = jobs[key]
        # Among equally old packs, drain outstanding requests first.
        return (j['state']!='waiting for GBIF', j.get('last',''),
                not (stages/j.get('version','')/key/'validated.json').exists(),
                j['state'].startswith('blocked:'), key)

    queue = []
    for key in sorted(preview, key=order):
        if len(started)+len(queue) >= quota:
            break
        if key in started or not due(key) or (large(key) and any(map(large,started+queue))):
            continue
        queue.append(key)
    return queue


