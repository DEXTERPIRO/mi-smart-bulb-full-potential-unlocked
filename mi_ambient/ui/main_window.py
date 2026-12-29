"""Dark-themed Mi Ambient main window with sidebar navigation, presets, effects, and system tray."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QColor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QSystemTrayIcon,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from mi_ambient.device.types import (
    BulbState,
    ColorFlowSpec,
    ConnectionStatus,
    hex_to_rgb,
    rgb_to_hex,
)
from mi_ambient.services.alarm_http_server import AlarmHttpServer, detect_lan_ip
from mi_ambient.services.alarm_service import (
    MIN_ALARM_FLASH_MS,
    AlarmConfig,
    AlarmService,
    SunriseSchedule,
)
from mi_ambient.services.autostart import AutoStartManager
from mi_ambient.services.bulb_controller import BulbController
from mi_ambient.services.credentials import CredentialStore, validate_ip, validate_token
from mi_ambient.services.effects import EFFECTS
from mi_ambient.services.mode_coordinator import ActiveMode, ModeCoordinator
from mi_ambient.services.music_sync import (
    MUSIC_MODES,
    MusicFrame,
    MusicSyncConfig,
    MusicSyncService,
)
from mi_ambient.services.presets import Preset, PresetStore
from mi_ambient.services.screen_sync import (
    SCREEN_SYNC_PRESETS,
    SYNC_MODES,
    ScreenSyncConfig,
    ScreenSyncPreset,
    ScreenSyncService,
    list_monitors,
)
from mi_ambient.services.settings import AppSettings, SettingsStore
from mi_ambient.services.wake_task import WAKE_LIMITS_TEXT, WakeTaskManager
from mi_ambient.ui.theme import DARK_QSS, build_app_icon

STATUS_COLORS: dict[ConnectionStatus, str] = {
    ConnectionStatus.ONLINE: "#2ecc71",
    ConnectionStatus.CONNECTING: "#f5a623",
    ConnectionStatus.RECONNECTING: "#f5a623",
    ConnectionStatus.OFFLINE: "#ef4444",
    ConnectionStatus.ERROR: "#ef4444",
    ConnectionStatus.RELEASED: "#8b94a7",
    ConnectionStatus.DISCONNECTED: "#8b94a7",
}


class _ControllerBridge(QObject):
    """Marshals BulbController worker-thread callbacks safely onto the GUI thread."""

    status_changed = Signal(object, str)
    state_changed = Signal(object)
    sync_sample = Signal(object, int)
    sync_status = Signal(bool, str)
    music_frame = Signal(object)
    music_status = Signal(bool, str)
    alarm_status = Signal(bool, str)


class MainWindow(QMainWindow):
    """Main desktop window with Controls, Presets, Effects, Settings, and system tray."""

    def __init__(
        self,
        controller: BulbController,
        settings_store: SettingsStore,
        credential_store: CredentialStore,
        preset_store: PresetStore | None = None,
        autostart_manager: AutoStartManager | None = None,
        screen_sync: ScreenSyncService | None = None,
        music_sync: MusicSyncService | None = None,
        mode_coordinator: ModeCoordinator | None = None,
        alarm_service: AlarmService | None = None,
        wake_task_manager: WakeTaskManager | None = None,
        enable_alarm_server: bool = True,
        enable_tray: bool = True,
    ) -> None:
        super().__init__()
        self._controller = controller
        self._settings_store = settings_store
        self._credentials = credential_store
        self._presets = preset_store or PresetStore()
        self._autostart = autostart_manager or AutoStartManager()
        self._enable_tray = enable_tray
        self._enable_alarm_server = enable_alarm_server
        self._wake_tasks = wake_task_manager or WakeTaskManager()

        self._updating_from_state = False
        self._current_rgb: tuple[int, int, int] = (255, 255, 255)
        self._current_power: bool = False
        self._current_mode: int = 2
        self._active_effect: str = ""
        self._quitting = False
        self._tray_hint_shown = False

        # Coalesce rapid slider drags before hitting the standard-mode token bucket
        self._bri_debounce = QTimer(self)
        self._bri_debounce.setSingleShot(True)
        self._bri_debounce.setInterval(75)
        self._bri_debounce.timeout.connect(
            lambda: self._controller.set_brightness(self.bri_slider.value())
        )
        self._ct_debounce = QTimer(self)
        self._ct_debounce.setSingleShot(True)
        self._ct_debounce.setInterval(75)
        self._ct_debounce.timeout.connect(
            lambda: self._controller.set_color_temp(self.ct_slider.value())
        )

        self.bridge = _ControllerBridge(self)
        self.bridge.status_changed.connect(self._on_status_changed)
        self.bridge.state_changed.connect(self._on_state_changed)
        self.bridge.sync_sample.connect(self._on_sync_sample)
        self.bridge.sync_status.connect(self._on_sync_status)
        self.bridge.music_frame.connect(self._on_music_frame)
        self.bridge.music_status.connect(self._on_music_status)
        self.bridge.alarm_status.connect(self._on_alarm_status)

        self._coordinator = mode_coordinator or ModeCoordinator()
        self._screen_sync = screen_sync or ScreenSyncService(
            controller=self._controller,
            on_sample=lambda rgb, bri: self.bridge.sync_sample.emit(rgb, bri),
            on_status=lambda running, msg: self.bridge.sync_status.emit(running, msg),
        )
        self._music_sync = music_sync or MusicSyncService(
            controller=self._controller,
            on_frame=lambda frame: self.bridge.music_frame.emit(frame),
            on_status=lambda running, msg: self.bridge.music_status.emit(running, msg),
        )
        self._coordinator.register_stop_handler(
            ActiveMode.SCREEN_SYNC, lambda: self._screen_sync.stop(restore_previous=False)
        )
        self._coordinator.register_stop_handler(
            ActiveMode.MUSIC_SYNC, lambda: self._music_sync.stop(restore_previous=False)
        )
        self._coordinator.register_stop_handler(
            ActiveMode.EFFECTS, self._controller.stop_effect
        )
        self._alarm_service = alarm_service or AlarmService(
            controller=self._controller,
            coordinator=self._coordinator,
            on_status=lambda active, msg: self.bridge.alarm_status.emit(active, msg),
        )
        self._alarm_server: AlarmHttpServer | None = None

        self.setWindowTitle("Mi Ambient")
        self.setWindowIcon(build_app_icon())
        self.setMinimumSize(760, 520)
        self.setStyleSheet(DARK_QSS)

        self._tray: QSystemTrayIcon | None = None
        self._build_ui()
        if self._enable_tray and QSystemTrayIcon.isSystemTrayAvailable():
            self._build_tray()
        self._load_initial_values()

    def _build_ui(self) -> None:
        root_widget = QWidget(self)
        root_widget.setObjectName("rootWidget")
        outer = QHBoxLayout(root_widget)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # --- Sidebar (finished pages only) ---
        sidebar = QFrame(root_widget)
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(185)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(14, 18, 14, 16)
        side_layout.setSpacing(6)

        brand = QLabel("Mi Ambient", sidebar)
        brand.setObjectName("brandTitle")
        sub = QLabel("MJDPL02YL · Yeelight LAN", sidebar)
        sub.setObjectName("brandSubtitle")
        side_layout.addWidget(brand)
        side_layout.addWidget(sub)
        side_layout.addSpacing(12)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        nav_items = ("Controls", "Screen Sync", "Music Sync", "Alarm", "Presets", "Effects", "Settings")
        self.nav_buttons: list[QPushButton] = []
        for idx, label in enumerate(nav_items):
            btn = QPushButton(label, sidebar)
            btn.setObjectName("navBtn")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _checked=False, i=idx: self.pages.setCurrentIndex(i))
            self.nav_group.addButton(btn, idx)
            side_layout.addWidget(btn)
            self.nav_buttons.append(btn)
        self.nav_buttons[0].setChecked(True)

        side_layout.addStretch(1)

        status_row = QHBoxLayout()
        self.status_dot = QLabel("●", sidebar)
        self.status_label = QLabel("Disconnected", sidebar)
        status_row.addWidget(self.status_dot)
        status_row.addWidget(self.status_label, 1)
        side_layout.addLayout(status_row)

        self.side_release_btn = QPushButton("Release Bulb", sidebar)
        self.side_release_btn.clicked.connect(self._handle_toggle_release)
        side_layout.addWidget(self.side_release_btn)

        outer.addWidget(sidebar)

        # --- Main content stack ---
        right_wrap = QWidget(root_widget)
        right_layout = QVBoxLayout(right_wrap)
        right_layout.setContentsMargins(20, 16, 20, 12)
        right_layout.setSpacing(10)

        self.pages = QStackedWidget(right_wrap)
        self.pages.addWidget(self._build_controls_page())
        self.pages.addWidget(self._build_screen_sync_page())
        self.pages.addWidget(self._build_music_sync_page())
        self.pages.addWidget(self._build_alarm_page())
        self.pages.addWidget(self._build_presets_page())
        self.pages.addWidget(self._build_effects_page())
        self.pages.addWidget(self._build_settings_page())
        right_layout.addWidget(self.pages, 1)

        self.message_label = QLabel("Ready.", right_wrap)
        self.message_label.setObjectName("statusBar")
        self.message_label.setWordWrap(True)
        right_layout.addWidget(self.message_label)

        outer.addWidget(right_wrap, 1)
        self.setCentralWidget(root_widget)

        self._set_swatch(self._current_rgb)
        self._set_status_dot(ConnectionStatus.DISCONNECTED)
        self._refresh_presets_ui()

    def _build_controls_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        title = QLabel("Controls", page)
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        limits = self._controller.limits
        self.controls_box = QGroupBox("Bulb State", page)
        form = QFormLayout(self.controls_box)
        form.setSpacing(12)

        # Power
        power_row = QHBoxLayout()
        self.power_on_btn = QPushButton("Turn On", self.controls_box)
        self.power_on_btn.setObjectName("primaryBtn")
        self.power_off_btn = QPushButton("Turn Off", self.controls_box)
        self.power_state_label = QLabel("Unknown", self.controls_box)
        power_row.addWidget(self.power_on_btn)
        power_row.addWidget(self.power_off_btn)
        power_row.addSpacing(8)
        power_row.addWidget(self.power_state_label, 1)
        form.addRow("Power:", power_row)
        self.power_on_btn.clicked.connect(lambda: self._controller.set_power(True))
        self.power_off_btn.clicked.connect(lambda: self._controller.set_power(False))

        # Color RGB / HEX
        color_row = QHBoxLayout()
        self.color_swatch = QLabel("      ", self.controls_box)
        self.color_swatch.setMinimumSize(46, 28)
        self.pick_color_btn = QPushButton("Pick Color...", self.controls_box)
        self.hex_edit = QLineEdit("#FFFFFF", self.controls_box)
        self.hex_edit.setMaximumWidth(96)
        self.apply_hex_btn = QPushButton("Apply HEX", self.controls_box)
        color_row.addWidget(self.color_swatch)
        color_row.addWidget(self.pick_color_btn)
        color_row.addWidget(self.hex_edit)
        color_row.addWidget(self.apply_hex_btn)
        color_row.addStretch(1)
        form.addRow("Color:", color_row)

        rgb_row = QHBoxLayout()
        self.r_spin = self._make_rgb_spin(self.controls_box)
        self.g_spin = self._make_rgb_spin(self.controls_box)
        self.b_spin = self._make_rgb_spin(self.controls_box)
        rgb_row.addWidget(QLabel("R:", self.controls_box))
        rgb_row.addWidget(self.r_spin)
        rgb_row.addWidget(QLabel("G:", self.controls_box))
        rgb_row.addWidget(self.g_spin)
        rgb_row.addWidget(QLabel("B:", self.controls_box))
        rgb_row.addWidget(self.b_spin)
        rgb_row.addStretch(1)
        form.addRow("RGB (0–255):", rgb_row)

        self.pick_color_btn.clicked.connect(self._handle_pick_color)
        self.apply_hex_btn.clicked.connect(self._handle_apply_hex)
        self.hex_edit.returnPressed.connect(self._handle_apply_hex)
        for spin in (self.r_spin, self.g_spin, self.b_spin):
            spin.valueChanged.connect(self._handle_rgb_spin_changed)

        # Brightness
        bri_row = QHBoxLayout()
        self.bri_slider = QSlider(Qt.Orientation.Horizontal, self.controls_box)
        self.bri_slider.setRange(limits.min_brightness, limits.max_brightness)
        self.bri_spin = QSpinBox(self.controls_box)
        self.bri_spin.setRange(limits.min_brightness, limits.max_brightness)
        self.bri_spin.setSuffix("%")
        bri_row.addWidget(self.bri_slider, 1)
        bri_row.addWidget(self.bri_spin)
        form.addRow(f"Brightness ({limits.min_brightness}–{limits.max_brightness}%):", bri_row)
        self.bri_slider.valueChanged.connect(self._handle_brightness_slider)
        self.bri_spin.valueChanged.connect(self._handle_brightness_spin)

        # Colour temp
        ct_row = QHBoxLayout()
        self.ct_slider = QSlider(Qt.Orientation.Horizontal, self.controls_box)
        self.ct_slider.setRange(limits.min_color_temp, limits.max_color_temp)
        self.ct_slider.setSingleStep(50)
        self.ct_slider.setPageStep(250)
        self.ct_spin = QSpinBox(self.controls_box)
        self.ct_spin.setRange(limits.min_color_temp, limits.max_color_temp)
        self.ct_spin.setSingleStep(50)
        self.ct_spin.setSuffix(" K")
        ct_row.addWidget(self.ct_slider, 1)
        ct_row.addWidget(self.ct_spin)
        form.addRow(f"Colour Temp ({limits.min_color_temp}–{limits.max_color_temp} K):", ct_row)
        self.ct_slider.valueChanged.connect(self._handle_ct_slider)
        self.ct_spin.valueChanged.connect(self._handle_ct_spin)

        self.controls_box.setEnabled(False)
        layout.addWidget(self.controls_box)
        layout.addStretch(1)
        return page

    def _build_screen_sync_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Screen Sync", page)
        title.setObjectName("pageTitle")
        self.sync_start_btn = QPushButton("Start Sync", page)
        self.sync_start_btn.setObjectName("primaryBtn")
        self.sync_stop_btn = QPushButton("Stop Sync", page)
        self.sync_stop_btn.setObjectName("dangerBtn")
        self.sync_start_btn.setEnabled(False)
        self.sync_stop_btn.setEnabled(False)
        self.sync_start_btn.clicked.connect(self._handle_start_screen_sync)
        self.sync_stop_btn.clicked.connect(self._handle_stop_screen_sync)
        header.addWidget(title, 1)
        header.addWidget(self.sync_start_btn)
        header.addWidget(self.sync_stop_btn)
        layout.addLayout(header)

        limits = self._controller.limits
        max_hz = limits.music_mode_max_hz if limits.music_mode_supported else 1
        mode_note = (
            f"Music mode enabled (COMPATIBILITY.md verified up to {max_hz} Hz). Stopping sync restores your previous light state."
            if limits.music_mode_supported
            else "Music mode did not pass — running in standard rate-limited mode."
        )
        note = QLabel(mode_note, page)
        note.setObjectName("mutedText")
        note.setWordWrap(True)
        layout.addWidget(note)

        # Live preview bar
        preview_box = QFrame(page)
        preview_box.setObjectName("card")
        preview_row = QHBoxLayout(preview_box)
        self.sync_swatch = QLabel("      ", preview_box)
        self.sync_swatch.setFixedSize(44, 28)
        self.sync_swatch.setStyleSheet("background-color: #252b3b; border: 1px solid #4a5572; border-radius: 5px;")
        self.sync_preview_label = QLabel("Idle — press Start Sync to sample screen colour.", preview_box)
        preview_row.addWidget(self.sync_swatch)
        preview_row.addWidget(self.sync_preview_label, 1)
        layout.addWidget(preview_box)

        # Quick Screen Sync presets
        preset_row = QHBoxLayout()
        preset_lbl = QLabel("Quick Presets:", page)
        preset_lbl.setObjectName("mutedText")
        preset_row.addWidget(preset_lbl)
        self.sync_preset_buttons: list[QPushButton] = []
        for preset in SCREEN_SYNC_PRESETS:
            btn = QPushButton(preset.name, page)
            btn.setToolTip(preset.description)
            btn.clicked.connect(lambda _c=False, p=preset: self._apply_sync_preset(p))
            preset_row.addWidget(btn)
            self.sync_preset_buttons.append(btn)
        preset_row.addStretch(1)
        layout.addLayout(preset_row)

        cfg_box = QGroupBox("Capture & Colour Settings", page)
        form = QFormLayout(cfg_box)
        form.setSpacing(10)

        # Monitor selection
        mon_row = QHBoxLayout()
        self.sync_monitor_combo = QComboBox(cfg_box)
        self.sync_refresh_mon_btn = QPushButton("Refresh", cfg_box)
        self.sync_refresh_mon_btn.clicked.connect(self._populate_monitors)
        mon_row.addWidget(self.sync_monitor_combo, 1)
        mon_row.addWidget(self.sync_refresh_mon_btn)
        form.addRow("Monitor:", mon_row)

        # Mode selection
        self.sync_mode_combo = QComboBox(cfg_box)
        for mode in SYNC_MODES:
            self.sync_mode_combo.addItem(mode.title(), mode)
        self.sync_mode_combo.currentIndexChanged.connect(self._push_sync_config)
        form.addRow("Mode:", self.sync_mode_combo)

        # Update Hz
        hz_row, self.sync_hz_slider, self.sync_hz_label = self._make_labeled_slider(
            cfg_box, 2 if max_hz >= 2 else 1, max_hz, min(10, max_hz), " Hz"
        )
        form.addRow("Update Rate:", hz_row)

        # Smoothing (0..95%)
        sm_row, self.sync_smooth_slider, self.sync_smooth_label = self._make_labeled_slider(
            cfg_box, 0, 95, 45, "%"
        )
        form.addRow("Smoothing:", sm_row)

        # Sensitivity (50..250%)
        sens_row, self.sync_sens_slider, self.sync_sens_label = self._make_labeled_slider(
            cfg_box, 50, 250, 120, "%"
        )
        form.addRow("Sensitivity:", sens_row)

        # Brightness multiplier (20..200%)
        bm_row, self.sync_bri_mult_slider, self.sync_bri_mult_label = self._make_labeled_slider(
            cfg_box, 20, 200, 100, "%"
        )
        form.addRow("Brightness Mult:", bm_row)

        # Change threshold (0..40)
        th_row, self.sync_thresh_slider, self.sync_thresh_label = self._make_labeled_slider(
            cfg_box, 0, 40, 6, ""
        )
        form.addRow("Change Threshold:", th_row)

        self.sync_monitor_combo.currentIndexChanged.connect(self._push_sync_config)
        for s in (
            self.sync_hz_slider,
            self.sync_smooth_slider,
            self.sync_sens_slider,
            self.sync_bri_mult_slider,
            self.sync_thresh_slider,
        ):
            s.valueChanged.connect(self._push_sync_config)

        layout.addWidget(cfg_box)
        layout.addStretch(1)
        self._populate_monitors()
        return page

    def _make_labeled_slider(
        self, parent: QWidget, minimum: int, maximum: int, value: int, suffix: str
    ) -> tuple[QHBoxLayout, QSlider, QLabel]:
        row = QHBoxLayout()
        slider = QSlider(Qt.Orientation.Horizontal, parent)
        slider.setRange(minimum, maximum)
        slider.setValue(value)
        label = QLabel(f"{value}{suffix}", parent)
        label.setMinimumWidth(48)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        slider.valueChanged.connect(lambda v, lbl=label, sfx=suffix: lbl.setText(f"{v}{sfx}"))
        row.addWidget(slider, 1)
        row.addWidget(label)
        return row, slider, label

    def _populate_monitors(self) -> None:
        self.sync_monitor_combo.blockSignals(True)
        self.sync_monitor_combo.clear()
        try:
            monitors = list_monitors()
        except Exception:
            monitors = []
        if not monitors:
            self.sync_monitor_combo.addItem("Monitor 1 (Primary)", 1)
        else:
            for mon in monitors:
                self.sync_monitor_combo.addItem(mon.name, mon.index)
        self.sync_monitor_combo.blockSignals(False)

    def _current_sync_config(self) -> ScreenSyncConfig:
        mon_idx = self.sync_monitor_combo.currentData()
        mode = self.sync_mode_combo.currentData()
        return ScreenSyncConfig(
            monitor_index=int(mon_idx) if mon_idx is not None else 1,
            mode=str(mode) if mode else "average",
            update_hz=self.sync_hz_slider.value(),
            smoothing=self.sync_smooth_slider.value() / 100.0,
            sensitivity=self.sync_sens_slider.value() / 100.0,
            brightness_multiplier=self.sync_bri_mult_slider.value() / 100.0,
            change_threshold=float(self.sync_thresh_slider.value()),
        )

    def _push_sync_config(self) -> None:
        self._screen_sync.update_config(self._current_sync_config())

    def _apply_sync_preset(self, preset: ScreenSyncPreset) -> None:
        widgets = (
            self.sync_mode_combo,
            self.sync_hz_slider,
            self.sync_smooth_slider,
            self.sync_sens_slider,
            self.sync_bri_mult_slider,
            self.sync_thresh_slider,
        )
        for w in widgets:
            w.blockSignals(True)
        try:
            idx = self.sync_mode_combo.findData(preset.mode)
            if idx >= 0:
                self.sync_mode_combo.setCurrentIndex(idx)
            self.sync_hz_slider.setValue(min(self.sync_hz_slider.maximum(), max(self.sync_hz_slider.minimum(), preset.update_hz)))
            self.sync_smooth_slider.setValue(int(round(preset.smoothing * 100)))
            self.sync_sens_slider.setValue(int(round(preset.sensitivity * 100)))
            self.sync_bri_mult_slider.setValue(int(round(preset.brightness_multiplier * 100)))
            self.sync_thresh_slider.setValue(int(round(preset.change_threshold)))
        finally:
            for w in widgets:
                w.blockSignals(False)

        # Keep numeric labels in sync with blocked signals
        self.sync_hz_label.setText(f"{self.sync_hz_slider.value()} Hz")
        self.sync_smooth_label.setText(f"{self.sync_smooth_slider.value()}%")
        self.sync_sens_label.setText(f"{self.sync_sens_slider.value()}%")
        self.sync_bri_mult_label.setText(f"{self.sync_bri_mult_slider.value()}%")
        self.sync_thresh_label.setText(f"{self.sync_thresh_slider.value()}")

        self._push_sync_config()
        self.message_label.setText(f"Screen Sync preset: {preset.name} — {preset.description}")

    def _handle_start_screen_sync(self) -> None:
        if not self._coordinator.request_mode(ActiveMode.SCREEN_SYNC):
            self.message_label.setText("Cannot start Screen Sync while Alarm is active.")
            return
        self._screen_sync.start(self._current_sync_config())

    def _handle_stop_screen_sync(self) -> None:
        self._screen_sync.stop(restore_previous=True)
        self._coordinator.release_mode(ActiveMode.SCREEN_SYNC)

    def _build_music_sync_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Music Sync", page)
        title.setObjectName("pageTitle")
        self.music_start_btn = QPushButton("Start Sync", page)
        self.music_start_btn.setObjectName("primaryBtn")
        self.music_stop_btn = QPushButton("Stop Sync", page)
        self.music_stop_btn.setObjectName("dangerBtn")
        self.music_start_btn.setEnabled(False)
        self.music_stop_btn.setEnabled(False)
        self.music_start_btn.clicked.connect(self._handle_start_music_sync)
        self.music_stop_btn.clicked.connect(self._handle_stop_music_sync)
        header.addWidget(title, 1)
        header.addWidget(self.music_start_btn)
        header.addWidget(self.music_stop_btn)
        layout.addLayout(header)

        note = QLabel(
            "Captures Windows system audio via WASAPI loopback (PyAudioWPatch) and analyses FFT bands. "
            "Settles softly when audio stops; stopping restores your previous light state.",
            page,
        )
        note.setObjectName("mutedText")
        note.setWordWrap(True)
        layout.addWidget(note)

        # Live swatch + frequency band bars
        preview_box = QFrame(page)
        preview_box.setObjectName("card")
        preview_layout = QVBoxLayout(preview_box)
        top = QHBoxLayout()
        self.music_swatch = QLabel("      ", preview_box)
        self.music_swatch.setFixedSize(44, 28)
        self.music_swatch.setStyleSheet("background-color: #252b3b; border: 1px solid #4a5572; border-radius: 5px;")
        self.music_preview_label = QLabel("Idle — play audio and press Start Sync.", preview_box)
        top.addWidget(self.music_swatch)
        top.addWidget(self.music_preview_label, 1)
        preview_layout.addLayout(top)

        bands_form = QFormLayout()
        self.music_bass_bar = self._make_band_bar(preview_box, "#ff5c70")
        self.music_mid_bar = self._make_band_bar(preview_box, "#36d399")
        self.music_treble_bar = self._make_band_bar(preview_box, "#4a7de6")
        bands_form.addRow("Bass:", self.music_bass_bar)
        bands_form.addRow("Mid:", self.music_mid_bar)
        bands_form.addRow("Treble:", self.music_treble_bar)
        preview_layout.addLayout(bands_form)
        layout.addWidget(preview_box)

        cfg_box = QGroupBox("Audio Reactivity", page)
        form = QFormLayout(cfg_box)
        form.setSpacing(10)

        self.music_mode_combo = QComboBox(cfg_box)
        mode_labels = {
            "disco": "Disco Party (Neon Jumps)",
            "bass": "Bass Reactive",
            "beat": "Beat Reactive",
            "frequency": "Frequency Colour (R/G/B)",
            "ambience": "Smooth Ambience",
        }
        for mode in MUSIC_MODES:
            self.music_mode_combo.addItem(mode_labels.get(mode, mode.title()), mode)
        self.music_mode_combo.currentIndexChanged.connect(self._push_music_config)
        form.addRow("Mode:", self.music_mode_combo)

        sens_row, self.music_sens_slider, self.music_sens_label = self._make_labeled_slider(
            cfg_box, 50, 250, 145, "%"
        )
        form.addRow("Sensitivity:", sens_row)

        limits = self._controller.limits
        max_hz = limits.music_mode_max_hz if limits.music_mode_supported else 1
        spd_row, self.music_speed_slider, self.music_speed_label = self._make_labeled_slider(
            cfg_box, 2 if max_hz >= 2 else 1, max_hz, min(15, max_hz), " Hz"
        )
        form.addRow("Speed:", spd_row)

        self.music_sens_slider.valueChanged.connect(self._push_music_config)
        self.music_speed_slider.valueChanged.connect(self._push_music_config)
        layout.addWidget(cfg_box)
        layout.addStretch(1)
        return page

    def _make_band_bar(self, parent: QWidget, color_hex: str) -> QProgressBar:
        bar = QProgressBar(parent)
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(False)
        bar.setFixedHeight(10)
        bar.setStyleSheet(
            f"QProgressBar {{ background-color: #12151d; border-radius: 5px; }}"
            f"QProgressBar::chunk {{ background-color: {color_hex}; border-radius: 5px; }}"
        )
        return bar

    def _current_music_config(self) -> MusicSyncConfig:
        mode = self.music_mode_combo.currentData()
        return MusicSyncConfig(
            mode=str(mode) if mode else "bass",
            sensitivity=self.music_sens_slider.value() / 100.0,
            speed_hz=self.music_speed_slider.value(),
        )

    def _push_music_config(self) -> None:
        self._music_sync.update_config(self._current_music_config())

    def _handle_start_music_sync(self) -> None:
        if not self._coordinator.request_mode(ActiveMode.MUSIC_SYNC):
            self.message_label.setText("Cannot start Music Sync while Alarm is active.")
            return
        self._music_sync.start(self._current_music_config())

    def _handle_stop_music_sync(self) -> None:
        self._music_sync.stop(restore_previous=True)
        self._coordinator.release_mode(ActiveMode.MUSIC_SYNC)

    def _on_music_frame(self, frame: MusicFrame) -> None:
        hex_val = rgb_to_hex(frame.rgb)
        self.music_swatch.setStyleSheet(
            f"background-color: {hex_val}; border: 1px solid #4a5572; border-radius: 5px;"
        )
        beat_tag = " · BEAT" if frame.beat else ""
        self.music_preview_label.setText(f"Streaming {hex_val} · {frame.brightness}%{beat_tag}")
        self.music_bass_bar.setValue(int(round(frame.bands.bass * 100)))
        self.music_mid_bar.setValue(int(round(frame.bands.mid * 100)))
        self.music_treble_bar.setValue(int(round(frame.bands.treble * 100)))

    def _on_music_status(self, running: bool, message: str) -> None:
        online = self._controller.status == ConnectionStatus.ONLINE
        self.music_start_btn.setEnabled(online and not running)
        self.music_stop_btn.setEnabled(running)
        if not running:
            self._coordinator.release_mode(ActiveMode.MUSIC_SYNC)
            self.music_preview_label.setText("Idle — previous light state restored.")
            self.music_bass_bar.setValue(0)
            self.music_mid_bar.setValue(0)
            self.music_treble_bar.setValue(0)
        if message:
            self.message_label.setText(message)

    def _on_sync_sample(self, rgb: tuple[int, int, int], brightness: int) -> None:
        hex_val = rgb_to_hex(rgb)
        self.sync_swatch.setStyleSheet(
            f"background-color: {hex_val}; border: 1px solid #4a5572; border-radius: 5px;"
        )
        self.sync_preview_label.setText(f"Streaming {hex_val} · {brightness}%")

    def _on_sync_status(self, running: bool, message: str) -> None:
        online = self._controller.status == ConnectionStatus.ONLINE
        self.sync_start_btn.setEnabled(online and not running)
        self.sync_stop_btn.setEnabled(running)
        if not running:
            self.sync_preview_label.setText("Idle — previous light state restored.")
        if message:
            self.message_label.setText(message)

    def _build_presets_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Presets", page)
        title.setObjectName("pageTitle")
        self.create_preset_btn = QPushButton("+ Create from Current", page)
        self.create_preset_btn.setObjectName("primaryBtn")
        self.create_preset_btn.clicked.connect(self._handle_create_preset)
        header.addWidget(title, 1)
        header.addWidget(self.create_preset_btn)
        layout.addLayout(header)

        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.presets_container = QWidget()
        self.presets_grid = QGridLayout(self.presets_container)
        self.presets_grid.setSpacing(10)
        scroll.setWidget(self.presets_container)
        layout.addWidget(scroll, 1)
        return page

    def _build_effects_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Effects", page)
        title.setObjectName("pageTitle")
        self.stop_effect_btn = QPushButton("Stop Effect", page)
        self.stop_effect_btn.setObjectName("dangerBtn")
        self.stop_effect_btn.clicked.connect(self._handle_stop_effect)
        header.addWidget(title, 1)
        header.addWidget(self.stop_effect_btn)
        layout.addLayout(header)

        note = QLabel(
            "Uses Yeelight on-bulb colour flows. Any flashing effect is capped at 2 per second or slower.",
            page,
        )
        note.setObjectName("mutedText")
        layout.addWidget(note)

        self.active_effect_label = QLabel("Active effect: None", page)
        layout.addWidget(self.active_effect_label)

        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        container = QWidget()
        grid = QGridLayout(container)
        grid.setSpacing(10)

        self.effect_start_buttons: list[QPushButton] = []
        for idx, effect in enumerate(EFFECTS):
            card = QFrame(container)
            card.setObjectName("card")
            card_layout = QVBoxLayout(card)
            name_lbl = QLabel(effect.name, card)
            name_lbl.setStyleSheet("font-weight: 600; font-size: 14px;")
            desc_lbl = QLabel(effect.description, card)
            desc_lbl.setObjectName("mutedText")
            desc_lbl.setWordWrap(True)
            start_btn = QPushButton("Start", card)
            start_btn.setObjectName("primaryBtn")
            start_btn.clicked.connect(lambda _c=False, ef=effect: self._handle_start_effect(ef))
            card_layout.addWidget(name_lbl)
            card_layout.addWidget(desc_lbl, 1)
            card_layout.addWidget(start_btn)
            grid.addWidget(card, idx // 2, idx % 2)
            self.effect_start_buttons.append(start_btn)

        scroll.setWidget(container)
        layout.addWidget(scroll, 1)
        return page

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        title = QLabel("Settings", page)
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        conn_box = QGroupBox("Bulb Connection", page)
        conn_form = QFormLayout(conn_box)
        conn_form.setSpacing(10)

        self.ip_edit = QLineEdit(conn_box)
        self.ip_edit.setPlaceholderText("e.g. 192.168.0.55")
        conn_form.addRow("Bulb IP:", self.ip_edit)

        self.token_edit = QLineEdit(conn_box)
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText("Optional 32-hex miIO token (stored in Windows Credential Manager)")
        conn_form.addRow("miIO Token:", self.token_edit)

        btn_row = QHBoxLayout()
        self.save_connect_btn = QPushButton("Save && Connect", conn_box)
        self.save_connect_btn.setObjectName("primaryBtn")
        self.test_btn = QPushButton("Test Connection", conn_box)
        self.release_btn = QPushButton("Release Bulb", conn_box)
        self.clear_token_btn = QPushButton("Clear Token", conn_box)
        btn_row.addWidget(self.save_connect_btn)
        btn_row.addWidget(self.test_btn)
        btn_row.addWidget(self.release_btn)
        btn_row.addWidget(self.clear_token_btn)
        conn_form.addRow(btn_row)

        self.save_connect_btn.clicked.connect(self._handle_save_and_connect)
        self.test_btn.clicked.connect(self._handle_test_connection)
        self.release_btn.clicked.connect(self._handle_toggle_release)
        self.clear_token_btn.clicked.connect(self._handle_clear_token)
        layout.addWidget(conn_box)

        app_box = QGroupBox("Windows & Tray", page)
        app_layout = QVBoxLayout(app_box)
        self.autostart_checkbox = QCheckBox("Start Mi Ambient with Windows", app_box)
        self.autostart_checkbox.setEnabled(self._autostart.is_supported)
        self.autostart_checkbox.setChecked(self._autostart.is_enabled())
        self.autostart_checkbox.toggled.connect(self._handle_autostart_toggled)
        app_layout.addWidget(self.autostart_checkbox)

        tray_note = QLabel(
            "Closing this window keeps Mi Ambient running in the system tray. "
            "Use Tray -> Quit to stop all effects, exit music mode, and quit cleanly.",
            app_box,
        )
        tray_note.setObjectName("mutedText")
        tray_note.setWordWrap(True)
        app_layout.addWidget(tray_note)
        layout.addWidget(app_box)

        layout.addStretch(1)
        return page

    def _build_tray(self) -> None:
        tray = QSystemTrayIcon(build_app_icon(), self)
        tray.setToolTip("Mi Ambient")
        menu = QMenu()

        show_action = QAction("Show / Hide Window", self)
        show_action.triggered.connect(self._toggle_window_visibility)
        menu.addAction(show_action)

        menu.addSeparator()
        self.tray_power_action = QAction("Toggle Power", self)
        self.tray_power_action.triggered.connect(lambda: self._controller.set_power(not self._current_power))
        menu.addAction(self.tray_power_action)

        stop_fx_action = QAction("Stop Effect", self)
        stop_fx_action.triggered.connect(self._handle_stop_effect)
        menu.addAction(stop_fx_action)

        stop_sync_action = QAction("Stop Screen Sync", self)
        stop_sync_action.triggered.connect(self._handle_stop_screen_sync)
        menu.addAction(stop_sync_action)

        stop_music_action = QAction("Stop Music Sync", self)
        stop_music_action.triggered.connect(self._handle_stop_music_sync)
        menu.addAction(stop_music_action)

        self.tray_release_action = QAction("Release bulb", self)
        self.tray_release_action.triggered.connect(self._handle_toggle_release)
        menu.addAction(self.tray_release_action)

        menu.addSeparator()
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(quit_action)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_and_raise()

    def _toggle_window_visibility(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.show_and_raise()

    def show_and_raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _make_rgb_spin(self, parent: QWidget) -> QSpinBox:
        spin = QSpinBox(parent)
        spin.setRange(0, 255)
        spin.setValue(255)
        return spin

    def _load_initial_values(self) -> None:
        settings = self._settings_store.load()
        if settings.bulb_ip:
            self.ip_edit.setText(settings.bulb_ip)

        stored_token = self._credentials.get_token()
        if stored_token:
            self.token_edit.setPlaceholderText("Token saved in Windows Credential Manager (leave blank to keep)")

        if settings.bulb_ip:
            self._controller.configure_and_connect(settings.bulb_ip, stored_token)

        self._load_alarm_settings(settings)
        self._alarm_service.start_scheduler()
        if self._enable_alarm_server:
            self._start_alarm_server(settings.alarm_port)

    def _build_alarm_page(self) -> QWidget:
        page = QWidget()
        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Alarm & Sunrise", inner)
        title.setObjectName("pageTitle")
        self.alarm_test_btn = QPushButton("Test Alarm", inner)
        self.alarm_test_btn.setObjectName("primaryBtn")
        self.alarm_stop_btn = QPushButton("Stop Alarm", inner)
        self.alarm_stop_btn.setObjectName("dangerBtn")
        self.alarm_test_btn.clicked.connect(self._handle_test_alarm)
        self.alarm_stop_btn.clicked.connect(self._handle_stop_alarm)
        header.addWidget(title, 1)
        header.addWidget(self.alarm_test_btn)
        header.addWidget(self.alarm_stop_btn)
        layout.addLayout(header)

        self.alarm_status_label = QLabel("Alarm status: Idle", inner)
        layout.addWidget(self.alarm_status_label)

        # Authenticated LAN HTTP endpoint card
        http_box = QGroupBox("LAN HTTP Endpoint (Authenticated)", inner)
        http_form = QFormLayout(http_box)
        http_form.setSpacing(8)
        self.alarm_endpoint_label = QLabel("Starting...", http_box)
        self.alarm_endpoint_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        http_form.addRow("Endpoints:", self.alarm_endpoint_label)

        secret_row = QHBoxLayout()
        self.alarm_secret_edit = QLineEdit(http_box)
        self.alarm_secret_edit.setReadOnly(True)
        self.alarm_secret_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.alarm_secret_edit.setPlaceholderText("Stored in Windows Credential Manager")
        self.alarm_show_secret_btn = QPushButton("Show", http_box)
        self.alarm_show_secret_btn.setCheckable(True)
        self.alarm_show_secret_btn.toggled.connect(self._handle_toggle_alarm_secret)
        self.alarm_copy_secret_btn = QPushButton("Copy", http_box)
        self.alarm_copy_secret_btn.clicked.connect(self._handle_copy_alarm_secret)
        self.alarm_regen_secret_btn = QPushButton("Regenerate", http_box)
        self.alarm_regen_secret_btn.clicked.connect(self._handle_regen_alarm_secret)
        secret_row.addWidget(self.alarm_secret_edit, 1)
        secret_row.addWidget(self.alarm_show_secret_btn)
        secret_row.addWidget(self.alarm_copy_secret_btn)
        secret_row.addWidget(self.alarm_regen_secret_btn)
        http_form.addRow("Shared Secret:", secret_row)

        http_note = QLabel(
            "Send header X-Mi-Ambient-Secret or Authorization: Bearer <secret> to POST /alarm/start, "
            "POST /alarm/stop, or GET /ping. Unauthenticated requests return 401.",
            http_box,
        )
        http_note.setObjectName("mutedText")
        http_note.setWordWrap(True)
        http_form.addRow(http_note)
        layout.addWidget(http_box)

        # Alarm sequence card
        seq_box = QGroupBox("Alarm Sequence (Top Priority)", inner)
        seq_form = QFormLayout(seq_box)
        self.alarm_duration_spin = QSpinBox(seq_box)
        self.alarm_duration_spin.setRange(10, 600)
        self.alarm_duration_spin.setSuffix(" s")
        self.alarm_speed_spin = QSpinBox(seq_box)
        self.alarm_speed_spin.setRange(MIN_ALARM_FLASH_MS, 2000)
        self.alarm_speed_spin.setSingleStep(50)
        self.alarm_speed_spin.setSuffix(" ms/step (≤ 2 Hz)")
        self.alarm_end_bri_spin = QSpinBox(seq_box)
        self.alarm_end_bri_spin.setRange(10, 100)
        self.alarm_end_bri_spin.setSuffix("%")
        seq_form.addRow("Flash Duration:", self.alarm_duration_spin)
        seq_form.addRow("Flash Speed:", self.alarm_speed_spin)
        seq_form.addRow("End Brightness:", self.alarm_end_bri_spin)
        layout.addWidget(seq_box)

        # Sunrise schedule card
        sun_box = QGroupBox("Sunrise Schedule (PC App)", inner)
        sun_form = QFormLayout(sun_box)
        self.sunrise_enable_cb = QCheckBox("Enable daily sunrise schedule", sun_box)
        sun_form.addRow(self.sunrise_enable_cb)
        self.sunrise_time_edit = QTimeEdit(sun_box)
        self.sunrise_time_edit.setDisplayFormat("HH:mm")
        sun_form.addRow("Alarm Time:", self.sunrise_time_edit)
        self.sunrise_mins_spin = QSpinBox(sun_box)
        self.sunrise_mins_spin.setRange(1, 60)
        self.sunrise_mins_spin.setSuffix(" min before")
        sun_form.addRow("Sunrise Lead-In:", self.sunrise_mins_spin)
        self.sunrise_curve_combo = QComboBox(sun_box)
        self.sunrise_curve_combo.addItem("Smooth (S-curve)", "smooth")
        self.sunrise_curve_combo.addItem("Linear", "linear")
        sun_form.addRow("Brightness Curve:", self.sunrise_curve_combo)
        self.sunrise_trigger_alarm_cb = QCheckBox("Start flashing alarm sequence at alarm time", sun_box)
        sun_form.addRow(self.sunrise_trigger_alarm_cb)

        self.wake_pc_cb = QCheckBox("Wake PC before sunrise using Windows scheduled task", sun_box)
        self.wake_pc_cb.setEnabled(self._wake_tasks.is_supported)
        sun_form.addRow(self.wake_pc_cb)
        self.wake_lead_spin = QSpinBox(sun_box)
        self.wake_lead_spin.setRange(1, 15)
        self.wake_lead_spin.setSuffix(" min before sunrise")
        sun_form.addRow("PC Wake Lead:", self.wake_lead_spin)

        wake_note = QLabel(WAKE_LIMITS_TEXT, sun_box)
        wake_note.setObjectName("mutedText")
        wake_note.setWordWrap(True)
        sun_form.addRow(wake_note)

        save_alarm_btn = QPushButton("Save Alarm & Sunrise Settings", sun_box)
        save_alarm_btn.setObjectName("primaryBtn")
        save_alarm_btn.clicked.connect(self._handle_save_alarm_settings)
        sun_form.addRow(save_alarm_btn)
        layout.addWidget(sun_box)
        layout.addStretch(1)

        scroll.setWidget(inner)
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        return page

    def _load_alarm_settings(self, settings: AppSettings) -> None:
        self.alarm_duration_spin.setValue(settings.alarm_duration_s)
        self.alarm_speed_spin.setValue(settings.alarm_flash_speed_ms)
        self.alarm_end_bri_spin.setValue(settings.alarm_end_brightness)
        self.sunrise_enable_cb.setChecked(settings.sunrise_enabled)
        hh, mm = (int(x) for x in settings.sunrise_alarm_time.split(":"))
        self.sunrise_time_edit.setTime(QTime(hh, mm))
        self.sunrise_mins_spin.setValue(settings.sunrise_minutes)
        idx = self.sunrise_curve_combo.findData(settings.sunrise_curve)
        if idx >= 0:
            self.sunrise_curve_combo.setCurrentIndex(idx)
        self.sunrise_trigger_alarm_cb.setChecked(settings.sunrise_trigger_alarm)
        self.wake_pc_cb.setChecked(settings.wake_pc_enabled)
        self.wake_lead_spin.setValue(settings.wake_pc_lead_minutes)

        secret = self._credentials.ensure_alarm_secret()
        self.alarm_secret_edit.setText(secret)

        self._alarm_service.update_alarm_config(
            AlarmConfig(
                duration_s=settings.alarm_duration_s,
                flash_speed_ms=settings.alarm_flash_speed_ms,
                end_brightness=settings.alarm_end_brightness,
            )
        )
        self._alarm_service.update_schedule(
            SunriseSchedule(
                enabled=settings.sunrise_enabled,
                alarm_time_hhmm=settings.sunrise_alarm_time,
                sunrise_minutes=settings.sunrise_minutes,
                trigger_alarm_at_end=settings.sunrise_trigger_alarm,
                curve=settings.sunrise_curve,
                end_brightness=settings.alarm_end_brightness,
            )
        )

    def _start_alarm_server(self, port: int) -> None:
        try:
            self._alarm_server = AlarmHttpServer(
                get_secret=self._credentials.get_alarm_secret,
                on_start=lambda: self._alarm_service.start_alarm(source="http"),
                on_stop=lambda: self._alarm_service.stop_alarm(settle_warm_white=True),
                is_active=lambda: self._alarm_service.is_active,
                port=port,
            )
            bound_port = self._alarm_server.start()
            lan_ip = detect_lan_ip()
            self.alarm_endpoint_label.setText(
                f"http://{lan_ip}:{bound_port}  (/ping, /alarm/start, /alarm/stop)"
            )
        except Exception as exc:
            self.alarm_endpoint_label.setText(f"HTTP server failed to start: {exc}")

    def _handle_toggle_alarm_secret(self, checked: bool) -> None:
        self.alarm_secret_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.alarm_show_secret_btn.setText("Hide" if checked else "Show")

    def _handle_copy_alarm_secret(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.clipboard().setText(self.alarm_secret_edit.text())
            self.message_label.setText("Copied alarm shared secret to clipboard.")

    def _handle_regen_alarm_secret(self) -> None:
        new_secret = self._credentials.regenerate_alarm_secret()
        self.alarm_secret_edit.setText(new_secret)
        self.message_label.setText("Generated a new alarm shared secret in Windows Credential Manager.")

    def _handle_test_alarm(self) -> None:
        self._handle_save_alarm_settings(quiet=True)
        self._alarm_service.start_alarm(source="manual test")

    def _handle_stop_alarm(self) -> None:
        self._alarm_service.stop_alarm(settle_warm_white=True)

    def _handle_save_alarm_settings(self, quiet: bool = False) -> None:
        existing = self._settings_store.load()
        alarm_time = self.sunrise_time_edit.time().toString("HH:mm")
        curve = str(self.sunrise_curve_combo.currentData() or "smooth")
        updated = AppSettings(
            bulb_ip=existing.bulb_ip,
            alarm_port=existing.alarm_port,
            alarm_duration_s=self.alarm_duration_spin.value(),
            alarm_flash_speed_ms=self.alarm_speed_spin.value(),
            alarm_end_brightness=self.alarm_end_bri_spin.value(),
            sunrise_enabled=self.sunrise_enable_cb.isChecked(),
            sunrise_alarm_time=alarm_time,
            sunrise_minutes=self.sunrise_mins_spin.value(),
            sunrise_trigger_alarm=self.sunrise_trigger_alarm_cb.isChecked(),
            sunrise_curve=curve,
            wake_pc_enabled=self.wake_pc_cb.isChecked(),
            wake_pc_lead_minutes=self.wake_lead_spin.value(),
        )
        self._settings_store.save(updated)
        self._alarm_service.update_alarm_config(
            AlarmConfig(
                duration_s=updated.alarm_duration_s,
                flash_speed_ms=updated.alarm_flash_speed_ms,
                end_brightness=updated.alarm_end_brightness,
            )
        )
        self._alarm_service.update_schedule(
            SunriseSchedule(
                enabled=updated.sunrise_enabled,
                alarm_time_hhmm=updated.sunrise_alarm_time,
                sunrise_minutes=updated.sunrise_minutes,
                trigger_alarm_at_end=updated.sunrise_trigger_alarm,
                curve=updated.sunrise_curve,
                end_brightness=updated.alarm_end_brightness,
            )
        )
        if not quiet and self._wake_tasks.is_supported:
            try:
                if updated.wake_pc_enabled and updated.sunrise_enabled:
                    wake_hhmm = self._wake_tasks.enable_wake_task(
                        updated.sunrise_alarm_time,
                        updated.sunrise_minutes,
                        updated.wake_pc_lead_minutes,
                    )
                    self.message_label.setText(f"Saved alarm settings. Windows wake task set for {wake_hhmm}.")
                    return
                else:
                    self._wake_tasks.disable_wake_task()
            except Exception as exc:
                QMessageBox.warning(self, "Wake Task", f"Settings saved, but wake task failed: {exc}")
                return
        if not quiet:
            self.message_label.setText("Saved alarm and sunrise settings.")

    def _on_alarm_status(self, active: bool, message: str) -> None:
        self.alarm_status_label.setText(f"Alarm status: {'ACTIVE' if active else 'Idle'}")
        if message:
            self.message_label.setText(message)

    def _refresh_presets_ui(self) -> None:
        while self.presets_grid.count():
            item = self.presets_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        presets = self._presets.list_presets()
        online = self._controller.status == ConnectionStatus.ONLINE
        for idx, preset in enumerate(presets):
            card = QFrame(self.presets_container)
            card.setObjectName("card")
            card_layout = QVBoxLayout(card)
            card_layout.setSpacing(6)

            top = QHBoxLayout()
            swatch = QLabel("  ", card)
            swatch.setFixedSize(22, 22)
            swatch_hex = preset.hex_color if preset.mode == "rgb" else "#ffd7a8"
            swatch.setStyleSheet(f"background-color: {swatch_hex}; border-radius: 11px; border: 1px solid #444;")
            name_lbl = QLabel(preset.name, card)
            name_lbl.setStyleSheet("font-weight: 600; font-size: 13px;")
            top.addWidget(swatch)
            top.addWidget(name_lbl, 1)
            card_layout.addLayout(top)

            detail_text = (
                f"RGB {preset.hex_color} · {preset.brightness}%"
                if preset.mode == "rgb"
                else f"{preset.color_temp} K · {preset.brightness}%"
            )
            detail_lbl = QLabel(detail_text, card)
            detail_lbl.setObjectName("mutedText")
            card_layout.addWidget(detail_lbl)

            actions = QHBoxLayout()
            apply_btn = QPushButton("Apply", card)
            apply_btn.setObjectName("primaryBtn")
            apply_btn.setEnabled(online)
            apply_btn.clicked.connect(lambda _c=False, p=preset: self._handle_apply_preset(p))
            rename_btn = QPushButton("Rename", card)
            rename_btn.clicked.connect(lambda _c=False, p=preset: self._handle_rename_preset(p))
            del_btn = QPushButton("Delete", card)
            del_btn.clicked.connect(lambda _c=False, p=preset: self._handle_delete_preset(p))
            actions.addWidget(apply_btn)
            actions.addWidget(rename_btn)
            actions.addWidget(del_btn)
            card_layout.addLayout(actions)

            self.presets_grid.addWidget(card, idx // 2, idx % 2)

    def _set_status_dot(self, status: ConnectionStatus) -> None:
        color = STATUS_COLORS.get(status, "#8b94a7")
        self.status_dot.setStyleSheet(f"color: {color}; font-size: 15px;")

    def _set_swatch(self, rgb: tuple[int, int, int]) -> None:
        hex_val = rgb_to_hex(rgb)
        self.color_swatch.setStyleSheet(f"background-color: {hex_val}; border: 1px solid #4a5572; border-radius: 5px;")

    def _read_and_save_credentials(self) -> tuple[str, str] | None:
        raw_ip = self.ip_edit.text().strip()
        try:
            ip = validate_ip(raw_ip)
        except ValueError:
            QMessageBox.warning(self, "Invalid IP", "Please enter a valid IPv4 address (e.g. 192.168.0.55).")
            return None

        raw_token = self.token_edit.text().strip()
        if raw_token:
            if not validate_token(raw_token):
                QMessageBox.warning(
                    self,
                    "Invalid Token",
                    "miIO token must be exactly 32 hexadecimal characters (or leave blank to keep the saved token).",
                )
                return None
            self._credentials.set_token(raw_token)
            self.token_edit.clear()
            self.token_edit.setPlaceholderText("Token saved in Windows Credential Manager (leave blank to keep)")
            token = raw_token
        else:
            token = self._credentials.get_token()

        self._settings_store.save(AppSettings(bulb_ip=ip))
        self.ip_edit.setText(ip)
        return ip, token

    def _handle_save_and_connect(self) -> None:
        creds = self._read_and_save_credentials()
        if creds is None:
            return
        ip, token = creds
        self._controller.configure_and_connect(ip, token)

    def _handle_test_connection(self) -> None:
        creds = self._read_and_save_credentials()
        if creds is None:
            return
        ip, token = creds
        self._controller.configure_and_connect(ip, token)

    def _handle_toggle_release(self) -> None:
        if self._controller.is_released:
            self._controller.resume()
        else:
            self._coordinator.stop_all()
            self._controller.release()

    def _handle_clear_token(self) -> None:
        self._credentials.delete_token()
        self.token_edit.clear()
        self.token_edit.setPlaceholderText("Optional 32-hex miIO token (stored in Windows Credential Manager)")
        self.message_label.setText("Saved miIO token deleted from Windows Credential Manager.")

    def _handle_autostart_toggled(self, checked: bool) -> None:
        try:
            self._autostart.set_enabled(checked)
            self.message_label.setText(
                "Start with Windows enabled." if checked else "Start with Windows disabled."
            )
        except Exception as exc:
            QMessageBox.warning(self, "Start with Windows", f"Could not update startup setting: {exc}")

    def _handle_apply_preset(self, preset: Preset) -> None:
        self._coordinator.stop_all()
        self._controller.apply_preset(preset)
        self.message_label.setText(f"Applied preset: {preset.name}")

    def _handle_create_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "Create Preset", "Preset name:")
        if not ok or not name.strip():
            return
        mode = "rgb" if self._current_mode == 1 else "ct"
        try:
            self._presets.create_preset(
                name=name,
                mode=mode,
                brightness=self.bri_spin.value(),
                color_temp=self.ct_spin.value(),
                rgb=self._current_rgb,
            )
            self._refresh_presets_ui()
            self.message_label.setText(f"Saved preset: {name.strip()}")
        except ValueError as exc:
            QMessageBox.warning(self, "Create Preset", str(exc))

    def _handle_rename_preset(self, preset: Preset) -> None:
        name, ok = QInputDialog.getText(self, "Rename Preset", "New name:", text=preset.name)
        if not ok or not name.strip():
            return
        try:
            self._presets.rename_preset(preset.id, name)
            self._refresh_presets_ui()
            self.message_label.setText(f"Renamed preset to: {name.strip()}")
        except ValueError as exc:
            QMessageBox.warning(self, "Rename Preset", str(exc))

    def _handle_delete_preset(self, preset: Preset) -> None:
        reply = QMessageBox.question(
            self,
            "Delete Preset",
            f"Delete preset '{preset.name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            self._presets.delete_preset(preset.id)
            self._refresh_presets_ui()
            self.message_label.setText(f"Deleted preset: {preset.name}")
        except ValueError as exc:
            QMessageBox.warning(self, "Delete Preset", str(exc))

    def _handle_start_effect(self, effect: ColorFlowSpec) -> None:
        if not self._coordinator.request_mode(ActiveMode.EFFECTS):
            self.message_label.setText("Cannot start effect while Alarm is active.")
            return
        self._controller.start_effect(effect)
        self.active_effect_label.setText(f"Active effect: {effect.name}")
        self.message_label.setText(f"Started on-bulb effect: {effect.name}")

    def _handle_stop_effect(self) -> None:
        self._controller.stop_effect()
        self._coordinator.release_mode(ActiveMode.EFFECTS)
        self.active_effect_label.setText("Active effect: None")
        self.message_label.setText("Stopped active effect.")

    def _handle_pick_color(self) -> None:
        initial = QColor(*self._current_rgb)
        chosen = QColorDialog.getColor(initial, self, "Choose Bulb Color")
        if not chosen.isValid():
            return
        self._apply_rgb_from_ui((chosen.red(), chosen.green(), chosen.blue()))

    def _handle_apply_hex(self) -> None:
        try:
            rgb = hex_to_rgb(self.hex_edit.text())
        except ValueError:
            QMessageBox.warning(self, "Invalid HEX Color", "Please enter a color like #FF6600.")
            return
        self._apply_rgb_from_ui(rgb)

    def _handle_rgb_spin_changed(self) -> None:
        if self._updating_from_state:
            return
        rgb = (self.r_spin.value(), self.g_spin.value(), self.b_spin.value())
        self._current_rgb = rgb
        self._current_mode = 1
        self._set_swatch(rgb)
        self.hex_edit.setText(rgb_to_hex(rgb))
        self._controller.set_rgb(rgb)

    def _apply_rgb_from_ui(self, rgb: tuple[int, int, int]) -> None:
        self._updating_from_state = True
        try:
            self._current_rgb = rgb
            self._current_mode = 1
            self.r_spin.setValue(rgb[0])
            self.g_spin.setValue(rgb[1])
            self.b_spin.setValue(rgb[2])
            self.hex_edit.setText(rgb_to_hex(rgb))
            self._set_swatch(rgb)
        finally:
            self._updating_from_state = False
        self._controller.set_rgb(rgb)

    def _handle_brightness_slider(self, value: int) -> None:
        if self._updating_from_state:
            return
        self.bri_spin.blockSignals(True)
        self.bri_spin.setValue(value)
        self.bri_spin.blockSignals(False)
        self._bri_debounce.start()

    def _handle_brightness_spin(self, value: int) -> None:
        if self._updating_from_state:
            return
        self.bri_slider.blockSignals(True)
        self.bri_slider.setValue(value)
        self.bri_slider.blockSignals(False)
        self._bri_debounce.stop()
        self._controller.set_brightness(value)

    def _handle_ct_slider(self, value: int) -> None:
        if self._updating_from_state:
            return
        self._current_mode = 2
        self.ct_spin.blockSignals(True)
        self.ct_spin.setValue(value)
        self.ct_spin.blockSignals(False)
        self._ct_debounce.start()

    def _handle_ct_spin(self, value: int) -> None:
        if self._updating_from_state:
            return
        self._current_mode = 2
        self.ct_slider.blockSignals(True)
        self.ct_slider.setValue(value)
        self.ct_slider.blockSignals(False)
        self._ct_debounce.stop()
        self._controller.set_color_temp(value)

    def _on_status_changed(self, status: ConnectionStatus, message: str) -> None:
        self.status_label.setText(status.value.title())
        self._set_status_dot(status)
        online = status == ConnectionStatus.ONLINE
        self.controls_box.setEnabled(online)
        for btn in self.effect_start_buttons:
            btn.setEnabled(online)
        self.stop_effect_btn.setEnabled(online)
        self.sync_start_btn.setEnabled(online and not self._screen_sync.is_running)
        self.sync_stop_btn.setEnabled(self._screen_sync.is_running)
        self.music_start_btn.setEnabled(online and not self._music_sync.is_running)
        self.music_stop_btn.setEnabled(self._music_sync.is_running)
        self._refresh_presets_ui()

        released = status == ConnectionStatus.RELEASED
        label = "Resume Bulb" if released else "Release Bulb"
        self.release_btn.setText(label)
        self.side_release_btn.setText(label)
        if self._tray is not None:
            self.tray_release_action.setText("Resume bulb" if released else "Release bulb")
            self._tray.setToolTip(f"Mi Ambient — {status.value.title()}")
        if message:
            self.message_label.setText(message)

    def _on_state_changed(self, state: BulbState) -> None:
        self._updating_from_state = True
        try:
            self._current_power = state.power
            self._current_mode = state.color_mode
            self._active_effect = state.active_effect
            self.power_state_label.setText("On" if state.power else "Off")
            self._current_rgb = state.rgb
            self.r_spin.setValue(state.rgb[0])
            self.g_spin.setValue(state.rgb[1])
            self.b_spin.setValue(state.rgb[2])
            self.hex_edit.setText(rgb_to_hex(state.rgb))
            self._set_swatch(state.rgb)
            self.bri_slider.setValue(state.brightness)
            self.bri_spin.setValue(state.brightness)
            self.ct_slider.setValue(state.color_temp)
            self.ct_spin.setValue(state.color_temp)
            fx_label = state.active_effect if state.active_effect else ("On-bulb flow" if state.flowing else "None")
            self.active_effect_label.setText(f"Active effect: {fx_label}")
        finally:
            self._updating_from_state = False

    def quit_app(self) -> None:
        """Stop alarm, HTTP server, sync & effects, exit music mode, and exit cleanly."""
        self._quitting = True
        if self._alarm_server is not None:
            self._alarm_server.stop()
        self._alarm_service.stop_scheduler()
        self._alarm_service.stop_alarm(settle_warm_white=False)
        self._coordinator.stop_all()
        self._screen_sync.stop(restore_previous=True)
        self._music_sync.stop(restore_previous=True)
        self._controller.stop(timeout=3.0)
        if self._tray is not None:
            self._tray.hide()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._quitting and self._tray is not None and self._tray.isVisible():
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self._tray.showMessage(
                    "Mi Ambient",
                    "Still running in the system tray. Right-click the tray icon to Release bulb or Quit.",
                    QSystemTrayIcon.MessageIcon.Information,
                    2500,
                )
            return
        self._controller.stop(timeout=3.0)
        super().closeEvent(event)
