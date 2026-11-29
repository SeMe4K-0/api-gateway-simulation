import heapq, json, math, random
from collections import deque
from dataclasses import dataclass
from statistics import mean, stdev
from scipy import stats

# Параметры модели
BASE = dict(Nm=195, Nh=5, Im=3.0, Ih=0.025, ma=2, A=0.005, p=1.0, B1=50,
            C=9, R=9.0, tau=0.5, B2=200, ms=7, S=0.050, B3=55, T=600.0, T0=20.0,
            buckets=True)
REASONS = ('q1', 'auth', 'q2', 'tmo', 'q3')   # причины отказов


class Req:
    __slots__ = ('u', 'g', 't', 'st')

    def __init__(self, u, g, t):
        self.u, self.g, self.t, self.st = u, g, t, 'q1'


@dataclass(frozen=True)
class GatewayFrame:
    time: float
    auth_busy: int
    auth_queue: int
    token_waiters: int
    service_busy: int
    service_queue: int
    script_tokens: tuple
    received: tuple
    completed: tuple
    rejected: tuple
    rejections_by_reason: tuple


def simulate(seed=1, *, observe=None, frame_interval=0.1, **kw):
    frames = simulate_frames(seed, frame_interval=frame_interval if observe is not None else None, **kw)
    while True:
        try:
            frame = next(frames)
        except StopIteration as finished:
            return finished.value
        observe(frame)


def simulate_frames(seed=1, *, frame_interval=0.1, **kw):
    """Возвращает снимки по мере расчёта и итог через StopIteration.value."""
    p = {**BASE, **kw}
    if frame_interval is not None and (not math.isfinite(frame_interval) or frame_interval <= 0):
        raise ValueError('frame_interval должен быть положительным конечным числом')
    rnd = random.Random(seed)
    T, T0, R, tau = p['T'], p['T0'], p['R'], p['tau']
    N = p['Nm'] + p['Nh']
    grp = ['m'] * p['Nm'] + ['h'] * p['Nh']
    ev, seq = [], 0

    def sched(t, kind, obj):
        nonlocal seq
        seq += 1
        heapq.heappush(ev, (t, seq, kind, obj))

    st = {g: dict(inp=0, ok=0, w=0.0, **{r: 0 for r in REASONS}) for g in 'mh'}
    q1, q3 = deque(), deque()
    s = dict(auth=0, srv=0, n_wait=0, area_a=0.0, area_s=0.0)
    tok, tlast = [float(p['C'])] * N, [0.0] * N
    wait, tok_ev = [deque() for _ in range(N)], [False] * N   # ожидающие токен (Q2)

    def snapshot(t):
        # Показ уровня токенов не вызывает refill() и не меняет состояние модели.
        script_tokens = (
            tuple(min(p['C'], tok[u] + R * (t - tlast[u]))
                  for u in range(p['Nm'], min(N, p['Nm'] + 8)))
            if p['buckets'] else ()
        )
        return GatewayFrame(
            t, s['auth'], len(q1), s['n_wait'], s['srv'], len(q3), script_tokens,
            tuple(st[g]['inp'] for g in 'mh'),
            tuple(st[g]['ok'] for g in 'mh'),
            tuple(sum(st[g][reason] for reason in REASONS) for g in 'mh'),
            tuple((reason, sum(st[g][reason] for g in 'mh')) for reason in REASONS),
        )

    def reject(r, why):
        r.st = 'rej'
        if r.t >= T0:
            st[r.g][why] += 1

    def refill(u, t):                                         
        tok[u] = min(p['C'], tok[u] + R * (t - tlast[u]))
        tlast[u] = t

    def ask_token(u, t):   # запланировать появление токена
        if not tok_ev[u]:
            tok_ev[u] = True
            sched(t + max(0.0, 1 - tok[u]) / R, 'tok', u)

    def to_service(r, t):
        if s['srv'] < p['ms']:
            s['srv'] += 1
            r.st = 'srv'
            sched(t + rnd.expovariate(1 / p['S']), 'srv', r)
        elif len(q3) < p['B3']:
            r.st = 'q3'
            q3.append(r)
        else:
            reject(r, 'q3')

    def to_bucket(r, t):
        if not p['buckets']:
            return to_service(r, t)
        u = r.u
        refill(u, t)
        if not wait[u] and tok[u] >= 1 - 1e-9:
            tok[u] -= 1
            to_service(r, t)
        elif tau > 0 and s['n_wait'] < p['B2']:
            r.st = 'q2'
            wait[u].append(r)
            s['n_wait'] += 1
            sched(t + tau, 'tmo', r)
            ask_token(u, t)
        else:
            reject(r, 'q2' if tau > 0 else 'tmo')

    def start_auth(r, t):
        s['auth'] += 1
        r.st = 'auth'
        sched(t + rnd.expovariate(1 / p['A']), 'auth', r)

    for u in range(N):
        sched(rnd.expovariate(1 / (p['Im'] if grp[u] == 'm' else p['Ih'])), 'arr', u)

    last = 0.0
    frame_number = 0

    def frames_before(t):
        nonlocal frame_number
        while frame_number * frame_interval < t:
            yield snapshot(frame_number * frame_interval)
            frame_number += 1

    while ev and ev[0][0] <= T:
        if frame_interval is not None:
            yield from frames_before(ev[0][0])
        t, _, kind, obj = heapq.heappop(ev)
        if t > T0:                                            
            dt = t - max(last, T0)
            s['area_a'] += s['auth'] * dt
            s['area_s'] += s['srv'] * dt
        last = t
        if kind == 'arr':   # поступление запроса
            u = obj
            sched(t + rnd.expovariate(1 / (p['Im'] if grp[u] == 'm' else p['Ih'])), 'arr', u)
            r = Req(u, grp[u], t)
            if t >= T0:
                st[r.g]['inp'] += 1
            if s['auth'] < p['ma']:
                start_auth(r, t)
            elif len(q1) < p['B1']:
                q1.append(r)
            else:
                reject(r, 'q1')
        elif kind == 'auth':   # окончание аутентификации
            s['auth'] -= 1
            if q1:
                start_auth(q1.popleft(), t)
            if rnd.random() < p['p']:
                to_bucket(obj, t)
            else:
                reject(obj, 'auth')
        elif kind == 'tok':   # появление токена
            u = obj
            tok_ev[u] = False
            refill(u, t)
            if wait[u] and tok[u] >= 1 - 1e-9:
                tok[u] -= 1
                s['n_wait'] -= 1
                to_service(wait[u].popleft(), t)
            if wait[u]:
                ask_token(u, t)
        elif kind == 'tmo':   # таймаут ожидания токена
            r = obj
            if r.st == 'q2':           
                wait[r.u].popleft()
                s['n_wait'] -= 1
                reject(r, 'tmo')
        elif kind == 'srv':   # окончание обслуживания
            r = obj
            r.st = 'ok'
            if r.t >= T0:
                st[r.g]['ok'] += 1
                st[r.g]['w'] += t - r.t
            if q3:
                nr = q3.popleft()
                nr.st = 'srv'
                sched(t + rnd.expovariate(1 / p['S']), 'srv', nr)
            else:
                s['srv'] -= 1
    dt = T - max(last, T0)
    s['area_a'] += s['auth'] * dt
    s['area_s'] += s['srv'] * dt
    if frame_interval is not None:
        yield from frames_before(T)
        yield snapshot(T)

    res = {'K': s['area_s'] / (p['ms'] * (T - T0)), 'Ka': s['area_a'] / (p['ma'] * (T - T0))}
    for g in 'mh':
        d = st[g]
        rej = sum(d[r] for r in REASONS)
        res[g] = dict(d, rej=rej, left=d['inp'] - d['ok'] - rej,
                      P=rej / d['inp'] if d['inp'] else 0.0,
                      W=d['w'] / d['ok'] if d['ok'] else 0.0)
    res['X'] = (st['m']['ok'] + st['h']['ok']) / (T - T0)   # пропускная способность, запр/с
    return res


def flat(r):
    return dict(Pm=r['m']['P'], Wm=r['m']['W'], Ph=r['h']['P'], Wh=r['h']['W'],
                K=r['K'], Ka=r['Ka'], X=r['X'])


def replicate(n, **kw):
    runs = [flat(simulate(seed=1000 + i, **kw)) for i in range(n)]
    out = {}
    for k in runs[0]:
        xs = [x[k] for x in runs]
        h = stats.t.ppf(0.975, n - 1) * stdev(xs) / math.sqrt(n) if n > 1 else 0.0
        out[k] = (mean(xs), h)
    out['raw'] = runs
    return out


def main(n=10, n_sweep=10):
    res = {}
    out = 'results'
    import os
    os.makedirs(out, exist_ok=True)

    # 1. Сравнение режимов без корзин/с корзинами
    res['exp1'] = {m: replicate(n, buckets=(m == 'on')) for m in ('off', 'on')}

    # 2. Темп пополнения корзины R
    Rs = [5 + 0.5 * i for i in range(31)]
    res['exp2'] = {R: replicate(n_sweep, R=R) for R in Rs}
    # 3. Число скриптов
    Hs = list(range(0, 11))
    res['exp3'] = {f'{Nh}|{int(bk)}': replicate(n_sweep, Nh=Nh, buckets=bk) for Nh in Hs for bk in (0, 1)}

    # 4. Проверка адекватности
    pts = [(R, x['K']) for R in Rs if R <= 13 for x in res['exp2'][R]['raw']]
    lr = stats.linregress([q[0] for q in pts], [q[1] for q in pts])
    res['regr'] = dict(slope=lr.slope, icpt=lr.intercept, r=lr.rvalue, p=lr.pvalue,
                       se_slope=lr.stderr, se_icpt=lr.intercept_stderr,
                       slope_th=BASE['Nh'] / (BASE['ms'] / BASE['S']),
                       icpt_th=(BASE['Nm'] / BASE['Im']) / (BASE['ms'] / BASE['S']))

    plots(res, Rs, Hs, out)
    sample = simulate(seed=7)
    res['sample'] = sample
    with open(f'{out}/results.json', 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1, default=float)
    print_summary(res)


def plots(res, Rs, Hs, out):
    import matplotlib

    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    def err(ax, xs, d, key, label, fmt='o-'):
        col = 'C1' if key[-1] == 'h' or 'без' in label else 'C0'
        ax.errorbar(xs, [d[x][key][0] for x in xs], yerr=[d[x][key][1] for x in xs],
                    fmt=fmt, capsize=3, label=label, color=col)

    fig, ax = plt.subplots(1, 3, figsize=(13, 3.8))
    err(ax[0], Rs, res['exp2'], 'Ph', 'P скриптов')
    err(ax[0], Rs, res['exp2'], 'Pm', 'P клиентов')
    err(ax[1], Rs, res['exp2'], 'Wm', 'W клиентов')
    err(ax[1], Rs, res['exp2'], 'Wh', 'W скриптов', 's-')
    err(ax[2], Rs, res['exp2'], 'K', 'K')
    rg = res['regr']
    ax[2].plot(Rs, [rg['icpt'] + rg['slope'] * R for R in Rs], 'k--', lw=1, label='Регрессия')
    for a_, yl in zip(ax, ('Доля отказов P', 'Время ответа W, с', 'Загрузка сервиса K')):
        a_.set_xlabel('Темп пополнения R, токенов/с'); a_.set_ylabel(yl); a_.grid(alpha=.3); a_.legend(fontsize=8)
    fig.tight_layout(); fig.savefig(f'{out}/exp2_R.png', dpi=150); plt.close(fig)

    fig, ax = plt.subplots(1, 3, figsize=(13, 3.8))
    for bk, lab in ((False, 'без корзин'), (True, 'с корзинами')):
        d = {h: res['exp3'][f'{h}|{int(bk)}'] for h in Hs}
        err(ax[0], Hs, d, 'Pm', lab); err(ax[1], Hs, d, 'Wm', lab); err(ax[2], Hs, d, 'K', lab)
    ax[2].axhline(0.8, color='r', lw=0.8, ls=':')
    for a_, yl in zip(ax, ('P обычных пользователей', 'W обычных пользователей, с', 'Загрузка сервиса K')):
        a_.set_xlabel('Число скриптов N_h'); a_.set_ylabel(yl); a_.grid(alpha=.3); a_.legend(fontsize=8)
    fig.tight_layout(); fig.savefig(f'{out}/exp3_Nh.png', dpi=150); plt.close(fig)



def print_summary(res):
    f = lambda v: f'{v[0]:.4f}±{v[1]:.4f}'
    for m in ('off', 'on'):
        d = res['exp1'][m]
        print(f"Режим {m}: Pm={f(d['Pm'])} Wm={f(d['Wm'])} Ph={f(d['Ph'])} Wh={f(d['Wh'])} K={f(d['K'])}")
    for x, d in res['exp2'].items():
        print(f"R={x}: Pm={f(d['Pm'])} Wm={f(d['Wm'])} Ph={f(d['Ph'])} Wh={f(d['Wh'])} K={f(d['K'])}")
    for key, d in res['exp3'].items():
        print(f"Nh|корзины={key}: Pm={f(d['Pm'])} Wm={f(d['Wm'])} K={f(d['K'])}")
    print('Регрессия K(R):', res['regr'])


def cli():
    import argparse

    parser = argparse.ArgumentParser(description='Имитационная модель API-шлюза')
    parser.add_argument('--animate', action='store_true', help='показать один прогон в окне')
    parser.add_argument('--duration', type=float, help='длительность прогона, с (по умолчанию 12)')
    parser.add_argument('--speed', type=float, help='скорость модельного времени (по умолчанию 1)')
    parser.add_argument('--users', type=int, help='число обычных пользователей (по умолчанию 195)')
    parser.add_argument('--scripts', type=int, help='число скриптов (по умолчанию 5)')
    parser.add_argument('--rate', type=float, help='темп пополнения, токенов/с (по умолчанию 9)')
    parser.add_argument('--wait', type=float, help='предельное ожидание токена, с (по умолчанию 0,5)')
    parser.add_argument('--seed', type=int, help='начальное число генератора (по умолчанию 7)')
    parser.add_argument('--without-buckets', action='store_true', help='отключить личные корзины')
    parser.add_argument('--auth-ms', type=lambda value: float(value.replace(',', '.')),
                        help='среднее время аутентификации, мс')
    parser.add_argument('--auth-workers', type=int, help='число потоков аутентификации')
    parser.add_argument('--service-workers', type=int, help='число обработчиков сервиса (1–10, по умолчанию 7)')
    args = parser.parse_args()

    if not args.animate:
        if args.without_buckets or any(value is not None for value in
            (args.duration, args.speed, args.users, args.scripts, args.rate, args.wait, args.seed,
             args.auth_ms, args.auth_workers, args.service_workers)):
            parser.error('параметры прогона относятся к режиму --animate')
        main()
        return

    values = {}
    for name, default in (
        ('duration', 12.0), ('speed', 1.0), ('users', BASE['Nm']), ('scripts', BASE['Nh']),
        ('rate', BASE['R']), ('wait', BASE['tau']), ('seed', 7),
    ):
        value = getattr(args, name)
        values[name] = default if value is None else value

    for name in ('duration', 'speed', 'rate'):
        if not math.isfinite(values[name]) or values[name] <= 0:
            parser.error(f'--{name} должен быть положительным конечным числом')
    if values['users'] < 0 or values['scripts'] < 0:
        parser.error('--users и --scripts должны быть неотрицательными')
    if not math.isfinite(values['wait']) or values['wait'] < 0:
        parser.error('--wait должен быть неотрицательным конечным числом')

    auth_time = BASE['A'] if args.auth_ms is None else args.auth_ms / 1000
    auth_workers = BASE['ma'] if args.auth_workers is None else args.auth_workers
    service_workers = BASE['ms'] if args.service_workers is None else args.service_workers
    if not math.isfinite(auth_time) or auth_time <= 0 or auth_workers <= 0:
        parser.error('--auth-ms и --auth-workers должны быть положительными')

    from gateway_view import CHANNEL_DOT_LIMIT, show_run

    if not 1 <= service_workers <= CHANNEL_DOT_LIMIT:
        parser.error(f'--service-workers должен быть от 1 до {CHANNEL_DOT_LIMIT}')

    config = {
        **BASE, 'T': values['duration'], 'T0': 0.0, 'Nm': values['users'], 'Nh': values['scripts'],
        'R': values['rate'], 'tau': values['wait'], 'buckets': not args.without_buckets,
        'A': auth_time, 'ma': auth_workers, 'ms': service_workers,
    }
    try:
        show_run(simulate_frames, config, seed=values['seed'], speed=values['speed'])
    except RuntimeError as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    cli()
