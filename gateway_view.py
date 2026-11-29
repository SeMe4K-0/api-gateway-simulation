from time import monotonic

from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.widgets import Button, RadioButtons, Slider


INK = '0.08'
GRAY = '0.35'
FILL = '0.68'
LIGHT = '1.0'
CHANNEL_DOT_LIMIT = 10
SLIDER_LEVELS = {
    'Nm': range(0, 501, 5),
    'Nh': range(11),
    'R': tuple(step / 2 for step in range(10, 41)),
    'tau': tuple(step / 20 for step in range(21)),
    'A': tuple(step / 2 for step in range(1, 31)),
    'ma': range(1, 9),
    'ms': range(1, CHANNEL_DOT_LIMIT + 1),
}


class GatewayView:
    def __init__(self, figure, config):
        self.config = config
        figure.patch.set_facecolor(LIGHT)
        self.axes = figure.add_axes((0.035, 0.346, 0.93, 0.625), xlim=(0, 1), ylim=(0, 1))
        self.axes.set_axis_off()
        self._text(0.04, 0.958, 'Модель обслуживания запросов на API-шлюзе', size=16, weight='bold')
        self.clock = self._text(0.96, 0.958, '', size=12, ha='right')

        self._source(0.102, 'Обычные пользователи', config['Nm'])
        self._source(0.409, 'Скрипты выгрузки', config['Nh'])
        self.axes.plot((0.226, 0.533), (0.783, 0.783), color=INK, lw=0.9)
        self.axes.vlines((0.226, 0.533), 0.783, 0.805, color=INK, lw=0.9)
        self._arrow((0.38, 0.783), (0.38, 0.764))

        self.auth_queue = self._queue(0.161, 0.706, 0.438, 'Входная очередь Q1', config['B1'])
        self._arrow((0.38, 0.706), (0.38, 0.67))
        self.auth_busy = self._channels(0.614, 'Аутентификация', config['ma'])
        self._arrow((0.38, 0.614), (0.38, 0.579))

        self._box(0.101, 0.419, 0.558, 0.16, dotted=not config['buckets'])
        self._text(0.119, 0.558, 'Личные корзины токенов', weight='bold')
        if config['buckets']:
            self._box(0.119, 0.442, 0.224, 0.083)
            self._text(0.131, 0.506, 'Остаток у скриптов', size=9)
            count = min(config['Nh'], 8)
            self.tokens = [
                self._slot(0.131 + i * (0.197 / count), 0.454, 0.166 / count, 0.018)
                for i in range(count)
            ]
            if not count:
                self._text(0.131, 0.461, 'Скриптов нет', size=8, color=GRAY)
            elif config['Nh'] > count:
                self._text(0.131, 0.435, 'Первые 8 скриптов', size=7, color=GRAY)
            self._arrow((0.347, 0.48), (0.389, 0.48))
            self.token_queue = self._queue(
                0.394, 0.442, 0.246, 'Буфер ожидания Q2', config['B2'], height=0.083,
            )
            wait_text = f"{config['tau']:g}".replace('.', ',')
            self._text(0.406, 0.480, f'τ = {wait_text} с', size=8, color=GRAY)
        else:
            self._text(0.38, 0.485, 'Запрос направляется в сервис', ha='center')
        self._arrow((0.38, 0.419), (0.38, 0.383))

        self.service_queue = self._queue(0.161, 0.325, 0.438, 'Очередь сервиса Q3', config['B3'])
        self._arrow((0.38, 0.325), (0.38, 0.289))
        self.service_busy = self._channels(0.233, 'Обработчики сервиса', config['ms'])
        self._arrow((0.38, 0.233), (0.38, 0.197))
        self._box(0.161, 0.155, 0.438, 0.042)
        self._text(0.38, 0.176, 'Ответ пользователю', ha='center', weight='bold')

        self.failure_counts = {}
        self._failure('q1', 'Очередь Q1 заполнена', 0.734, 0.599)
        self._failure('auth', 'Проверка не пройдена', 0.642, 0.599)
        if config['buckets']:
            self._failure('q2', 'Буфер Q2 заполнен', 0.516, 0.659)
            reason = 'Таймаут токена' if config['tau'] else 'Токена нет'
            self._failure('tmo', reason, 0.458, 0.659)
        self._failure('q3', 'Очередь Q3 заполнена', 0.354, 0.599)

        self.axes.hlines(0.13, 0.04, 0.96, colors=INK, lw=0.8)
        columns = ((0.51, 'Поступило'), (0.73, 'Обслужено'), (0.95, 'Отклонено'))
        for x, label in columns:
            self._text(x, 0.103, label, ha='right', color=GRAY)
        self.counts = []
        for y, label in ((0.064, 'Обычные пользователи'), (0.027, 'Скрипты')):
            self._text(0.04, y, label)
            self.counts.append([self._text(x, y, '0', ha='right') for x, _ in columns])

    def _text(self, x, y, label, size=10, color=INK, **style):
        return self.axes.text(x, y, label, fontsize=size, color=color, va='center', **style)

    def _box(self, x, y, width, height, dotted=False):
        self.axes.add_patch(Rectangle(
            (x, y), width, height, facecolor=LIGHT, edgecolor=INK, lw=0.9,
            linestyle='--' if dotted else '-',
        ))

    def _arrow(self, start, end):
        self.axes.annotate('', xy=end, xytext=start, arrowprops={
            'arrowstyle': '->', 'color': INK, 'lw': 0.9, 'shrinkA': 0, 'shrinkB': 0,
        })

    def _source(self, x, label, count):
        self._box(x, 0.805, 0.248, 0.068)
        midpoint = x + 0.124
        self._text(midpoint, 0.850, label, ha='center')
        self._text(midpoint, 0.825, str(count), ha='center', color=GRAY)

    def _slot(self, x, y, width, height):
        fill = Rectangle((x, y), 0, height, facecolor=FILL, edgecolor='none', zorder=2)
        outline = Rectangle((x, y), width, height, facecolor='none', edgecolor=INK, lw=0.55, zorder=3)
        self.axes.add_patch(fill)
        self.axes.add_patch(outline)
        return fill, width

    def _queue(self, x, y, width, name, capacity, height=0.058):
        self._box(x, y, width, height)
        self._text(x + 0.012, y + height - 0.018, name, size=9)
        value = self._text(x + width - 0.012, y + height - 0.018, '', size=9, ha='right')
        cell_width = (width - 0.026) / 8
        slots = [self._slot(x + 0.013 + i * cell_width, y + 0.01, cell_width, 0.016)
                 for i in range(8)]
        return slots, value, capacity

    def _channels(self, y, name, capacity):
        self._box(0.161, y, 0.438, 0.056)
        self._text(0.174, y + 0.032, name, size=9)
        if capacity > CHANNEL_DOT_LIMIT:
            label = self._text(0.586, y + 0.028, '', size=9, ha='right')
            return None, label, capacity
        first_dot, last_dot = 0.406, 0.573
        spacing = (last_dot - first_dot) / (CHANNEL_DOT_LIMIT - 1)
        symbols = self.axes.scatter(
            [first_dot + spacing * i for i in range(capacity)], [y + 0.028] * capacity,
            s=32, facecolor=LIGHT, edgecolor=INK, lw=0.75, zorder=3,
        )
        return symbols, None, capacity

    def _failure(self, reason, label, y, start_x):
        self._arrow((start_x, y), (0.713, y))
        self._box(0.713, y - 0.019, 0.247, 0.038)
        self._text(0.725, y, label, size=8.5)
        self.failure_counts[reason] = self._text(0.949, y, '0', size=9, ha='right')

    @staticmethod
    def _set_slot(slot, fraction):
        fill, width = slot
        fill.set_width(width * min(1, max(0, fraction)))

    def _set_queue(self, queue, level):
        slots, value, capacity = queue
        filled = len(slots) * level / capacity if capacity else 0
        for i, slot in enumerate(slots):
            self._set_slot(slot, filled - i)
        value.set_text(f'{level} / {capacity}')

    @staticmethod
    def _set_channels(channels, busy):
        symbols, label, capacity = channels
        if symbols is not None:
            symbols.set_facecolors([INK] * busy + [LIGHT] * (capacity - busy))
        else:
            label.set_text(f'{busy} / {capacity}')

    def update(self, frame):
        duration = self.config['T']
        self.clock.set_text(f'{frame.time:.1f} / {duration:g} с')
        self._set_channels(self.auth_busy, frame.auth_busy)
        self._set_queue(self.auth_queue, frame.auth_queue)
        self._set_channels(self.service_busy, frame.service_busy)
        self._set_queue(self.service_queue, frame.service_queue)
        if self.config['buckets']:
            self._set_queue(self.token_queue, frame.token_waiters)
            for slot, balance in zip(self.tokens, frame.script_tokens):
                self._set_slot(slot, balance / self.config['C'])

        for reason, count in frame.rejections_by_reason:
            if reason in self.failure_counts:
                self.failure_counts[reason].set_text(str(count))
        for texts, values in zip(self.counts, zip(frame.received, frame.completed, frame.rejected)):
            for text, value in zip(texts, values):
                text.set_text(f'{value:,}'.replace(',', ' '))


class PlaybackClock:
    def __init__(self, speed):
        self.speed = speed
        self.restart()

    def restart(self):
        self._wall_start = monotonic()
        self._model_start = 0.0

    @property
    def paused(self):
        return self._wall_start is None

    def time(self):
        if self.paused:
            return self._model_start
        return self._model_start + (monotonic() - self._wall_start) * self.speed

    def pause(self):
        self._model_start = self.time()
        self._wall_start = None

    def resume(self):
        self._wall_start = monotonic()

    def set_speed(self, speed):
        if not self.paused:
            now = monotonic()
            self._model_start += (now - self._wall_start) * self.speed
            self._wall_start = now
        self.speed = speed


class RunControls:
    FRAME_INTERVAL = 0.1
    TIMER_INTERVAL_MS = 25
    MAX_CATCH_UP_FRAMES = 32

    def __init__(self, figure, simulate_frames, config, *, seed, speed):
        self.figure = figure
        self.simulate_frames = simulate_frames
        self.active_config = config
        self.frames = None
        self.next_frame = None
        self.seed = seed
        self.clock = PlaybackClock(speed)
        self.speeds = sorted({0.25, 0.5, 1, 2, 4, 8, speed})
        self.view = None
        self.run_status = ''

        figure.add_artist(Line2D((0.071, 0.929), (0.337, 0.337), color=INK, lw=0.8,
                                 transform=figure.transFigure))
        self.sliders = {}
        for key, y, label, value, value_format in (
            ('Nh', 0.310, 'Число скриптов', config['Nh'], '%d'),
            ('R', 0.271, 'Темп R, токенов/с', config['R'], '%g'),
            ('Nm', 0.215, 'Обычные пользователи', config['Nm'], '%d'),
            ('tau', 0.176, 'Ожидание τ, с', config['tau'], '%g'),
            ('A', 0.141, 'Аутентификация, мс', config['A'] * 1000, '%g'),
            ('ma', 0.106, 'Потоки аутентификации', config['ma'], '%d'),
            ('ms', 0.071, 'Обработчики сервиса', config['ms'], '%d'),
        ):
            figure.text(0.071, y + 0.012, label, fontsize=10, color=INK, va='center')
            choices = sorted({*SLIDER_LEVELS[key], value})
            slider = Slider(
                figure.add_axes((0.280, y, 0.243, 0.024)), '',
                choices[0], choices[-1], valinit=value, valstep=choices, valfmt=value_format,
                color=FILL, track_color='0.88', initcolor=GRAY,
                handle_style={'facecolor': LIGHT, 'edgecolor': INK, 'size': 8},
            )
            slider.valtext.set_x(1.045)
            slider.on_changed(self.show_settings_status)
            self.sliders[key] = slider

        bucket_axes = figure.add_axes((0.615, 0.258, 0.305, 0.074))
        bucket_axes.set_axis_off()
        self.bucket_mode = RadioButtons(
            bucket_axes, ['С корзинами', 'Без корзин'], active=0 if config['buckets'] else 1,
            activecolor=INK, radio_props={'edgecolor': INK},
        )
        self.bucket_mode.on_clicked(self.show_settings_status)

        figure.text(0.661, 0.214, 'Скорость', ha='right', va='center', fontsize=10, color=INK)
        self.slower_button = self._button((0.678, 0.195, 0.061, 0.038), '−')
        self.faster_button = self._button((0.859, 0.195, 0.061, 0.038), '+')
        self.slower_button.on_clicked(lambda _: self.change_speed(-1))
        self.faster_button.on_clicked(lambda _: self.change_speed(1))
        self.speed_label = figure.text(0.799, 0.214, '', ha='center', va='center', color=INK)
        self._show_speed()
        self.pause_button = self._button((0.614, 0.135, 0.116, 0.039), 'Пауза')
        self.pause_button.on_clicked(self.request_pause)
        self.continue_button = self._button((0.745, 0.135, 0.175, 0.039), 'Продолжить')
        self.continue_button.on_clicked(self.request_continue)
        self._show_run_buttons()
        self.restart_button = self._button((0.614, 0.083, 0.306, 0.039), 'Новый прогон')
        self.restart_button.on_clicked(self.request_run)
        self.status = figure.text(0.071, 0.035, '', fontsize=9, color=GRAY)
        self.pending_config = self.next_config()
        self.timer = figure.canvas.new_timer(interval=self.TIMER_INTERVAL_MS)
        self.timer.add_callback(self._tick)
        figure.canvas.mpl_connect('close_event', self._on_close)

    def _button(self, bounds, label):
        button = Button(self.figure.add_axes(bounds), label, color=LIGHT, hovercolor='0.92')
        button.label.set_color(INK)
        return button

    @staticmethod
    def _set_button_active(button, enabled):
        button.set_active(enabled)
        button.label.set_color(INK if enabled else FILL)

    def _show_run_buttons(self):
        active = self.frames is not None
        self._set_button_active(self.pause_button, active and not self.clock.paused)
        self._set_button_active(self.continue_button, active and self.clock.paused)

    def _show_speed(self):
        self.speed_label.set_text(f'×{self.clock.speed:g}')
        for button, enabled in (
            (self.slower_button, self.clock.speed != self.speeds[0]),
            (self.faster_button, self.clock.speed != self.speeds[-1]),
        ):
            self._set_button_active(button, enabled)
        self.figure.canvas.draw_idle()

    def change_speed(self, direction):
        index = self.speeds.index(self.clock.speed) + direction
        if 0 <= index < len(self.speeds):
            self.clock.set_speed(self.speeds[index])
            self._show_speed()

    def next_config(self):
        return {
            **self.active_config,
            'Nm': int(self.sliders['Nm'].val),
            'Nh': int(self.sliders['Nh'].val),
            'R': float(self.sliders['R'].val),
            'tau': float(self.sliders['tau'].val),
            'buckets': self.bucket_mode.value_selected == 'С корзинами',
            'A': float(self.sliders['A'].val) / 1000,
            'ma': int(self.sliders['ma'].val),
            'ms': int(self.sliders['ms'].val),
        }

    def show_settings_status(self, _=None):
        changed = self.next_config() != self.active_config
        message = ('Параметры изменены. Нажмите «Новый прогон», чтобы применить их.'
                   if changed else self.run_status)
        self.status.set_text(message)
        self.figure.canvas.draw_idle()

    def request_run(self, _):
        self.pending_config = self.next_config()
        if self.frames is None or self.clock.paused:
            self.timer.start()

    def request_pause(self, _):
        if self.frames is None or self.clock.paused:
            return
        self.pending_config = None
        self.timer.stop()
        self.clock.pause()
        self.run_status = ''
        self._show_run_buttons()
        self.show_settings_status()

    def request_continue(self, _):
        if self.frames is None or not self.clock.paused:
            return
        self.clock.resume()
        self.run_status = 'Идёт прогон'
        self._show_run_buttons()
        self.show_settings_status()
        self.timer.start()

    def _discard_frames(self):
        if self.frames is not None:
            self.frames.close()
        self.frames = None
        self.next_frame = None

    def _on_close(self, _=None):
        self.timer.stop()
        self._discard_frames()
        self.pending_config = None

    def _start_pending(self):
        self._discard_frames()
        self.active_config = self.pending_config
        self.pending_config = None
        if self.view is not None:
            self.view.axes.remove()
        self.view = GatewayView(self.figure, self.active_config)
        self.run_status = 'Идёт прогон'
        self.frames = self.simulate_frames(
            seed=self.seed, frame_interval=self.FRAME_INTERVAL, **self.active_config,
        )
        self.clock.restart()
        self._show_run_buttons()
        self.show_settings_status()

    def _finish(self, result):
        self.timer.stop()
        self._show_run_buttons()
        normal = result['m']
        self.run_status = (f"Прогон завершён     P = {normal['P']:.2%}"
                           f"     W = {normal['W']:.3f} с     K = {result['K']:.1%}")
        self.show_settings_status()

    def _tick(self):
        if self.pending_config is not None:
            self._start_pending()
        if self.frames is None or self.clock.paused:
            return

        target_time = self.clock.time()
        latest = result = None
        for _ in range(self.MAX_CATCH_UP_FRAMES):
            if self.next_frame is None:
                try:
                    self.next_frame = next(self.frames)
                except StopIteration as finished:
                    self.frames = None
                    result = finished.value
                    break
            if self.next_frame.time > target_time:
                break
            latest, self.next_frame = self.next_frame, None

        if latest is not None:
            self.view.update(latest)
        if result is not None:
            self._finish(result)
        elif latest is not None:
            self.figure.canvas.draw_idle()

    def run(self):
        import matplotlib.pyplot as plt

        self.timer.start()
        try:
            plt.show(block=True)
        finally:
            self._on_close()


def show_run(simulate_frames, config, *, seed, speed):
    import matplotlib.pyplot as plt

    figure = plt.figure(figsize=(9.5, 8.2))
    if figure.canvas.required_interactive_framework is None:
        plt.close(figure)
        raise RuntimeError('Для --animate нужен графический сеанс и интерактивный бэкенд Matplotlib.')
    figure.canvas.manager.set_window_title('Имитация API-шлюза')
    RunControls(figure, simulate_frames, config, seed=seed, speed=speed).run()
