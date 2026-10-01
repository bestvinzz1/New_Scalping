import csv
import time

import win32com.client

from config import (
    APX_PATH,
    BUFFER_PATH,
)


class AmibrokerController:

    # ==========================================================
    # INIT
    # ==========================================================

    def __init__(self):

        self.AB = None
        self.analysis = None

    # ==========================================================
    # CONNECT
    # ==========================================================

    def connect(self):

        if self.AB is not None:
            return True

        print()
        print("Connecting to AmiBroker...")

        self.AB = win32com.client.Dispatch(
            "Broker.Application"
        )

        print("AmiBroker : CONNECTED")

        return True

    # ==========================================================
    # OPEN ANALYSIS
    # ==========================================================

    def open_analysis(self):

        if self.AB is None:
            self.connect()

        if not APX_PATH.exists():

            raise FileNotFoundError(
                f"APX tidak ditemukan:\n"
                f"{APX_PATH}"
            )

        # ------------------------------------------------------
        # Jika sudah terbuka, gunakan yang sudah ada
        # ------------------------------------------------------

        if self.analysis is not None:

            return True

        print(
            "Opening APX:",
            APX_PATH
        )

        self.analysis = (
            self.AB.AnalysisDocs.Open(
                str(APX_PATH)
            )
        )

        if self.analysis is None:

            raise RuntimeError(
                "Gagal membuka APX AmiBroker."
            )

        print(
            "APX : OPENED"
        )

        return True

    # ==========================================================
    # RUN EXPLORATION
    # ==========================================================

    def run_exploration(self):

        if self.analysis is None:
            self.open_analysis()

        print(
            "Running Exploration..."
        )

        self.analysis.Run(1)

        while self.analysis.IsBusy:

            time.sleep(0.2)

        print(
            "Exploration : DONE"
        )

        return True

    # ==========================================================
    # EXPORT RESULT
    # ==========================================================

    def export_result(self):

        # ------------------------------------------------------
        # Pastikan folder buffer ada
        # ------------------------------------------------------

        BUFFER_PATH.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        # ------------------------------------------------------
        # HAPUS BUFFER LAMA
        #
        # Supaya Python tidak pernah membaca
        # hasil scan sebelumnya.
        # ------------------------------------------------------

        if BUFFER_PATH.exists():

            try:

                BUFFER_PATH.unlink()

            except PermissionError:

                raise RuntimeError(
                    "Buffer CSV sedang digunakan "
                    "oleh program lain."
                )

        print(
            "Exporting result..."
        )

        # ------------------------------------------------------
        # EXPORT DARI AMIBROKER
        # ------------------------------------------------------

        self.analysis.Export(
            str(BUFFER_PATH),
            0
        )

        # ------------------------------------------------------
        # TUNGGU FILE BARU
        # ------------------------------------------------------

        for _ in range(100):

            if (
                BUFFER_PATH.exists()
                and BUFFER_PATH.stat().st_size > 0
            ):

                print(
                    "Buffer : READY"
                )

                return True

            time.sleep(0.1)

        raise RuntimeError(
            "AmiBroker selesai Exploration "
            "tetapi buffer CSV tidak terbentuk."
        )

    # ==========================================================
    # READ RESULT
    # ==========================================================

    def read_result(self):

        if not BUFFER_PATH.exists():

            raise FileNotFoundError(
                f"Buffer tidak ditemukan:\n"
                f"{BUFFER_PATH}"
            )

        rows = []

        with open(
            BUFFER_PATH,
            "r",
            encoding="utf-8-sig",
            newline=""
        ) as file:

            reader = csv.DictReader(file)

            if not reader.fieldnames:

                raise RuntimeError(
                    "CSV tidak mempunyai header."
                )

            for row in reader:

                clean_row = {}

                for key, value in row.items():

                    if key is None:
                        continue

                    clean_key = str(
                        key
                    ).strip()

                    clean_value = (
                        str(value).strip()
                        if value is not None
                        else ""
                    )

                    clean_row[
                        clean_key
                    ] = clean_value

                rows.append(
                    clean_row
                )

        print(
            f"Rows read : {len(rows)}"
        )

        return rows

    # ==========================================================
    # SCAN
    # ==========================================================

    def scan(self):

        # ------------------------------------------------------
        # CONNECT
        # ------------------------------------------------------

        self.connect()

        # ------------------------------------------------------
        # OPEN APX
        # ------------------------------------------------------

        self.open_analysis()

        # ------------------------------------------------------
        # RUN EXPLORATION
        # ------------------------------------------------------

        self.run_exploration()

        # ------------------------------------------------------
        # EXPORT
        # ------------------------------------------------------

        self.export_result()

        # ------------------------------------------------------
        # READ CSV
        # ------------------------------------------------------

        return self.read_result()

    # ==========================================================
    # CLOSE
    # ==========================================================

    def close(self):

        if self.analysis is not None:

            try:

                self.analysis.Close()

            except Exception:
                pass

            self.analysis = None

        self.AB = None

        print(
            "AmiBroker controller : CLOSED"
        )