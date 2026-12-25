"""Unit tests for helper functions."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from moonraker_client.exceptions import (
    MoonrakerAPIError,
    MoonrakerAuthError,
    MoonrakerConnectionError,
    MoonrakerError,
    MoonrakerTimeoutError,
)
from moonraker_client.helpers import (
    MIN_SUPPORTED_MOONRAKER_VERSION,
    PrinterStatus,
    async_get_printer_status,
    check_server_version,
    get_print_progress,
    get_printer_status,
    get_system_health,
    get_temperatures,
    is_printing,
    list_gcode_files,
    restart_firmware,
    send_gcode,
    set_bed_temp,
    set_hotend_temp,
    start_print,
    wait_for_temps,
)


@pytest.fixture
def mock_client() -> MagicMock:
    return MagicMock()


class TestGetTemperatures:
    def test_returns_heater_readings(self, mock_client: MagicMock) -> None:
        mock_client.printer_objects_query.return_value = {
            "status": {
                "extruder": {"temperature": 200.5, "target": 210.0, "power": 0.8},
                "heater_bed": {"temperature": 60.0, "target": 60.0, "power": 0.1},
            }
        }
        temps = get_temperatures(mock_client)
        assert "extruder" in temps
        assert temps["extruder"].current == 200.5
        assert temps["extruder"].target == 210.0
        assert temps["heater_bed"].power == 0.1


class TestIsPrinting:
    def test_true_when_printing(self, mock_client: MagicMock) -> None:
        mock_client.printer_objects_query.return_value = {
            "status": {"print_stats": {"state": "printing"}}
        }
        assert is_printing(mock_client) is True

    def test_false_when_standby(self, mock_client: MagicMock) -> None:
        mock_client.printer_objects_query.return_value = {
            "status": {"print_stats": {"state": "standby"}}
        }
        assert is_printing(mock_client) is False


class TestGetPrintProgress:
    def test_returns_progress(self, mock_client: MagicMock) -> None:
        mock_client.printer_objects_query.return_value = {
            "status": {
                "print_stats": {
                    "filename": "benchy.gcode",
                    "state": "printing",
                    "print_duration": 1200.0,
                    "message": "",
                },
                "virtual_sdcard": {"progress": 0.456},
            }
        }
        progress = get_print_progress(mock_client)
        assert progress is not None
        assert progress.filename == "benchy.gcode"
        assert progress.progress_pct == 45.6
        assert progress.elapsed == 1200.0
        assert progress.state == "printing"

    def test_returns_none_when_no_file(self, mock_client: MagicMock) -> None:
        mock_client.printer_objects_query.return_value = {
            "status": {
                "print_stats": {"filename": "", "state": "standby"},
                "virtual_sdcard": {"progress": 0.0},
            }
        }
        assert get_print_progress(mock_client) is None


class TestGetPrinterStatus:
    def test_returns_full_status(self, mock_client: MagicMock) -> None:
        mock_client.printer_info.return_value = {
            "state": "ready",
            "state_message": "Printer is ready",
            "hostname": "pi",
            "software_version": "v0.12.0",
        }
        mock_client.server_info.return_value = {
            "klippy_connected": True,
            "klippy_state": "ready",
        }
        mock_client.printer_objects_query.return_value = {
            "status": {
                "extruder": {"temperature": 25.0, "target": 0.0, "power": 0.0},
                "heater_bed": {"temperature": 25.0, "target": 0.0, "power": 0.0},
                "print_stats": {"filename": "", "print_duration": 0.0},
                "virtual_sdcard": {"progress": 0.0},
            }
        }
        status = get_printer_status(mock_client)
        assert status.state == "ready"
        assert status.klippy_connected is True
        assert "extruder" in status.temperatures

    @pytest.mark.parametrize("state", ["printing", "paused", "cancelled", "complete", "error"])
    async def test_print_state(self, state: str) -> None:
        """Moonraker keeps the last job in print_stats. Only the state says that it ended."""
        answers = {
            "printer_info": {"state": "ready", "state_message": "Printer is ready"},
            "server_info": {"klippy_connected": True, "klippy_state": "ready"},
            "printer_objects_query": {
                "eventtime": 1101.5,
                "status": {
                    "print_stats": {
                        "filename": "benchy.gcode",
                        "total_duration": 4901.2,
                        "print_duration": 4823.7,
                        "filament_used": 5210.4,
                        "state": state,
                        "message": "",
                        "info": {"total_layer": None, "current_layer": None},
                    },
                    "virtual_sdcard": {
                        "file_path": None,
                        "progress": 0.0,
                        "is_active": False,
                        "file_position": 0,
                        "file_size": 0,
                    },
                },
            },
        }
        sync_client = MagicMock(**{f"{name}.return_value": a for name, a in answers.items()})
        async_client = AsyncMock(**{f"{name}.return_value": a for name, a in answers.items()})
        for status in (
            get_printer_status(sync_client),
            await async_get_printer_status(async_client),
        ):
            assert status.print_state == state
            assert status.filename == "benchy.gcode"

    def test_print_state_is_unknown_while_klipper_is_down(self, mock_client: MagicMock) -> None:
        mock_client.printer_info.return_value = {"state": "error", "state_message": "mcu"}
        mock_client.server_info.return_value = {}
        mock_client.printer_objects_query.side_effect = MoonrakerAPIError("x", status_code=503)
        assert get_printer_status(mock_client).print_state is None

    def test_print_state_is_optional_for_callers(self) -> None:
        status = PrinterStatus("ready", "", "pi", "v0.13.0", None, 0.0, 0.0, {}, True, "ready")
        assert status.print_state is None


class TestStartPrint:
    def test_starts_print_when_file_exists(self, mock_client: MagicMock) -> None:
        mock_client.files_metadata.return_value = {"filename": "test.gcode"}
        mock_client.print_start.return_value = "ok"
        result = start_print(mock_client, "test.gcode")
        assert result == "ok"
        mock_client.print_start.assert_called_once_with("test.gcode")

    def test_raises_when_file_not_found(self, mock_client: MagicMock) -> None:
        mock_client.files_metadata.side_effect = MoonrakerAPIError("not found", status_code=404)
        with pytest.raises(FileNotFoundError, match=r"test\.gcode"):
            start_print(mock_client, "test.gcode")

    @pytest.mark.parametrize(
        "error",
        [
            MoonrakerAuthError("Unauthorized", status_code=401),
            MoonrakerAPIError("Internal error", status_code=500),
            MoonrakerConnectionError("refused"),
        ],
    )
    def test_other_errors_are_not_reported_as_a_missing_file(
        self, mock_client: MagicMock, error: MoonrakerError
    ) -> None:
        mock_client.files_metadata.side_effect = error
        with pytest.raises(type(error)):
            start_print(mock_client, "test.gcode")
        mock_client.print_start.assert_not_called()


class TestGcodeHelpers:
    def test_send_gcode(self, mock_client: MagicMock) -> None:
        mock_client.gcode_script.return_value = "ok"
        result = send_gcode(mock_client, "G28")
        mock_client.gcode_script.assert_called_once_with("G28")
        assert result == "ok"

    def test_set_hotend_temp(self, mock_client: MagicMock) -> None:
        mock_client.gcode_script.return_value = "ok"
        set_hotend_temp(mock_client, 210.0)
        mock_client.gcode_script.assert_called_once_with(
            "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=210.0"
        )

    def test_set_hotend_temp_tool1(self, mock_client: MagicMock) -> None:
        mock_client.gcode_script.return_value = "ok"
        set_hotend_temp(mock_client, 200.0, tool=1)
        mock_client.gcode_script.assert_called_once_with(
            "SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=200.0"
        )

    def test_set_bed_temp(self, mock_client: MagicMock) -> None:
        mock_client.gcode_script.return_value = "ok"
        set_bed_temp(mock_client, 60.0)
        mock_client.gcode_script.assert_called_once_with(
            "SET_HEATER_TEMPERATURE HEATER=heater_bed TARGET=60.0"
        )


class TestListGcodeFiles:
    def test_sorts_by_modified_desc(self, mock_client: MagicMock) -> None:
        mock_client.files_list.return_value = [
            {"path": "old.gcode", "modified": 100.0},
            {"path": "new.gcode", "modified": 200.0},
        ]
        files = list_gcode_files(mock_client)
        assert files[0]["path"] == "new.gcode"
        assert files[1]["path"] == "old.gcode"

    def test_sorts_by_size(self, mock_client: MagicMock) -> None:
        mock_client.files_list.return_value = [
            {"path": "big.gcode", "size": 5000},
            {"path": "small.gcode", "size": 100},
        ]
        files = list_gcode_files(mock_client, sort_by="size")
        assert files[0]["path"] == "small.gcode"


class TestCheckServerVersion:
    """Version-mismatch warning on connect (Phase 4)."""

    def test_returns_supported_on_matching_version(self, mock_client: MagicMock) -> None:
        mock_client.server_info.return_value = {
            "moonraker_version": MIN_SUPPORTED_MOONRAKER_VERSION
        }
        version, supported = check_server_version(mock_client)
        assert supported is True
        assert version == MIN_SUPPORTED_MOONRAKER_VERSION

    @pytest.mark.parametrize(
        ("version", "expected"),
        [("v0.8.0-385-gabc", False), ("v0.9.0", True), ("v0.9.3-4-g1234", True)],
    )
    def test_minimum_is_0_9(self, mock_client: MagicMock, version: str, expected: bool) -> None:
        mock_client.server_info.return_value = {"moonraker_version": version}
        assert check_server_version(mock_client) == (version, expected)

    def test_returns_supported_on_newer_version(self, mock_client: MagicMock) -> None:
        mock_client.server_info.return_value = {"moonraker_version": "99.0.0"}
        _, supported = check_server_version(mock_client)
        assert supported is True

    def test_warns_on_older_version(
        self, mock_client: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        mock_client.server_info.return_value = {"moonraker_version": "0.7.0"}
        import logging

        with caplog.at_level(logging.WARNING, logger="moonraker_client.helpers"):
            version, supported = check_server_version(mock_client)
        assert supported is False
        assert version == "0.7.0"
        assert any("older than the minimum" in rec.message for rec in caplog.records)

    def test_tolerates_unparseable_version(self, mock_client: MagicMock) -> None:
        """Unparseable versions should not blow up; treat as unknown/supported."""
        mock_client.server_info.return_value = {"moonraker_version": "dev-snapshot"}
        _, supported = check_server_version(mock_client)
        # An unknown version is not *reported* as below-minimum.
        assert supported is True


class TestGetSystemHealth:
    def test_returns_health(self, mock_client: MagicMock) -> None:
        mock_client.machine_procstats.return_value = {
            "cpu_temp": 45.0,
            "system_uptime": 86400.0,
            "system_memory": {"total": 4096, "used": 2048},
            "system_cpu_usage": {"cpu": 25.0},
            "websocket_connections": 3,
        }
        mock_client.machine_systeminfo.return_value = {
            "system_info": {"cpu_info": {"cpu_count": 4}},
        }
        health = get_system_health(mock_client)
        assert health["cpu_temp"] == 45.0
        assert health["system_uptime"] == 86400.0
        assert health["websocket_connections"] == 3


class TestRestartFirmware:
    @pytest.mark.parametrize("error", [MoonrakerTimeoutError, MoonrakerConnectionError])
    def test_request_is_sent_once(self, mock_client: MagicMock, error: type[Exception]) -> None:
        """After a timeout the printer may be restarting. "ready" would not prove that it did."""
        mock_client.firmware_restart.side_effect = error("no answer")
        mock_client.printer_info.return_value = {"state": "ready"}
        with pytest.raises(error):
            restart_firmware(mock_client, timeout=0.05, poll_interval=0.01)
        mock_client.firmware_restart.assert_called_once_with()

    def test_waits_until_ready(self, mock_client: MagicMock) -> None:
        mock_client.printer_info.side_effect = [
            MoonrakerConnectionError("restarting"),
            {"state": "startup"},
            {"state": "ready"},
        ]
        assert restart_firmware(mock_client, timeout=1, poll_interval=0.01)


class TestWaitForTemps:
    def test_waits_for_the_heaters_it_is_given(self, mock_client: MagicMock) -> None:
        heaters = {
            "extruder1": {"temperature": 199.0, "target": 200.0, "power": 0.4},
            "heater_generic chamber": {"temperature": 50.0, "target": 50.0, "power": 0.1},
        }
        mock_client.printer_objects_query.side_effect = lambda objects: {
            "status": {name: heaters[name] for name in objects if name in heaters}
        }
        targets = {"extruder1": 200.0, "heater_generic chamber": 50.0}
        assert wait_for_temps(mock_client, targets, timeout=0.05, poll_interval=0.01)
