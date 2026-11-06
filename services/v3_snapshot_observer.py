"""Read-only observer for snapshots produced by the existing AmiBroker scanner."""

from datetime import datetime
import threading

from core.database import DATABASE_FILE as LIVE_DATABASE_FILE
from core.v3_database import V3_DATABASE_FILE, get_v3_connection, initialize_v3_database
from services.scalpingmonitor_v3 import (
    build_candidates,
    create_signal_alerts,
    load_latest_rankings,
    load_open_positions,
    persist_live_snapshot,
    persist_live_rankings,
    read_latest_live_snapshot,
    safe_number,
    update_paper_positions,
)


DEFAULT_SETTINGS = {
    "capital": 100_000_000,
    "risk_pct": 0.3,
    "allocation_pct": 25,
    "max_positions": 8,
    "buy_fee_pct": 0.15,
    "sell_fee_pct": 0.25,
    "partial_tp_trigger_r": 3,
    "liquidity_min": 2_500_000_000,
    "volatility_min": 5,
    "scan_interval_seconds": 2,
    "observer_enabled": 1,
}


def load_settings(database_file=V3_DATABASE_FILE):
    initialize_v3_database(database_file)
    connection = get_v3_connection(database_file)
    try:
        settings = dict(DEFAULT_SETTINGS)
        settings.update({
            row["setting_key"]: safe_number(row["setting_value"])
            for row in connection.execute(
                "SELECT setting_key,setting_value FROM sm_settings"
            )
        })
        return settings
    finally:
        connection.close()


def save_settings(settings, database_file=V3_DATABASE_FILE):
    initialize_v3_database(database_file)
    connection = get_v3_connection(database_file)
    try:
        with connection:
            for key, value in settings.items():
                connection.execute(
                    """INSERT INTO sm_settings(setting_key,setting_value,updated_at)
                       VALUES(?,?,datetime('now'))
                       ON CONFLICT(setting_key) DO UPDATE SET
                       setting_value=excluded.setting_value,updated_at=excluded.updated_at""",
                    (key, str(value)),
                )
    finally:
        connection.close()


def snapshot_is_fresh(scan_time, *, max_age_seconds=45):
    try:
        timestamp = datetime.fromisoformat(str(scan_time))
        if timestamp.tzinfo is None:
            timestamp = timestamp.astimezone()
        age = (datetime.now().astimezone() - timestamp.astimezone()).total_seconds()
        return 0 <= age <= max_age_seconds
    except (TypeError, ValueError):
        return False


class V3SnapshotObserver:
    """Single in-process worker; it never creates or controls AmiBroker COM sessions."""

    def __init__(self, database_file=V3_DATABASE_FILE, source_database=LIVE_DATABASE_FILE):
        self.database_file = database_file
        self.source_database = source_database
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = None
        self._last_scan_id = None

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self, interval_seconds=2):
        with self._lock:
            if self.running:
                return False
            interval = max(2.0, min(15.0, float(interval_seconds)))
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run,
                args=(interval,),
                name="scalpingmonitor-v3-snapshot-observer",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self, timeout=5):
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._set_status("STOPPED", interval=None)

    def refresh_once(self):
        snapshot = read_latest_live_snapshot(self.source_database)
        if snapshot is None or snapshot["scan_id"] == self._last_scan_id:
            return False
        self._last_scan_id = snapshot["scan_id"]
        persist_live_snapshot(snapshot, self.database_file)
        persist_live_rankings(snapshot, self.database_file)
        if snapshot_is_fresh(snapshot["scan_time"]):
            settings = load_settings(self.database_file)
            open_positions = load_open_positions(self.database_file)
            settings["open_positions"] = open_positions
            candidates = build_candidates(
                snapshot["rows"], load_latest_rankings(self.database_file), settings
            )
            create_signal_alerts(snapshot, candidates, self.database_file)
            now = datetime.now().astimezone()
            daily_confirmed = (
                now.hour > 16 or (now.hour == 16 and now.minute >= 15)
            )
            update_paper_positions(
                snapshot["rows"],
                scan_time=snapshot["scan_time"],
                partial_tp_trigger_r=settings["partial_tp_trigger_r"],
                daily_close_confirmed=daily_confirmed,
                database_file=self.database_file,
            )
        return True

    def _set_status(self, status, *, interval=None, error=None):
        initialize_v3_database(self.database_file)
        connection = get_v3_connection(self.database_file)
        try:
            with connection:
                connection.execute(
                    """INSERT INTO sm_scanner_status (
                       id,observer_status,last_error,scan_interval_seconds,updated_at
                       ) VALUES (1,?,?,?,datetime('now'))
                       ON CONFLICT(id) DO UPDATE SET
                       observer_status=excluded.observer_status,last_error=excluded.last_error,
                       scan_interval_seconds=COALESCE(excluded.scan_interval_seconds,
                                                       sm_scanner_status.scan_interval_seconds),
                       updated_at=excluded.updated_at""",
                    (status,error,interval or 2),
                )
        finally:
            connection.close()

    def _run(self, interval):
        self._set_status("RUNNING", interval=interval)
        while not self._stop.is_set():
            try:
                self.refresh_once()
            except Exception as error:
                self._set_status("ERROR", interval=interval, error=str(error))
            self._stop.wait(interval)
        self._set_status("STOPPED", interval=interval)
