"""Constants for the Holman Water BLE integration."""

DOMAIN = "holman_water_ble"
MANUFACTURER = "Holman Industries"
DEFAULT_DEVICE_NAME = "Holman Water Device"

# Service UUID
SERVICE_UUID = "C521F000-0D70-4D4F-8E43-40D84C50AB38"

# Characteristic UUIDs
CHAR_UUID_MAC = "0000F003-0000-1000-8000-00805F9B34FB"
CHAR_UUID_DEVICE_INFO = "0000F004-0000-1000-8000-00805F9B34FB"
CHAR_UUID_TIME = "0000F005-0000-1000-8000-00805F9B34FB"
CHAR_UUID_WATERING = "0000F006-0000-1000-8000-00805F9B34FB"
CHAR_UUID_COMMAND = "0000C001-0000-1000-8000-00805F9B34FB"
CHAR_UUID_PASSCODE = "0000C002-0000-1000-8000-00805F9B34FB"

# Profile characteristic UUID prefix (zone-specific)
PROFILE_UUID_PREFIX = "0000E00"
PROFILE_UUID_SUFFIX = "-0000-1000-8000-00805F9B34FB"

# Connection defaults
CONNECTION_TIMEOUT = 20.0  # seconds
PASSCODE_RESPONSE_TIMEOUT = 15.0  # seconds
BLE_PAIR_TIMEOUT = 10.0  # seconds, bound on BLE-level pair()
# Upper bound for one full connect/authenticate/operate/disconnect cycle.
# Prevents a hung GATT call from holding the coordinator lock forever.
OPERATION_TIMEOUT = 90.0  # seconds
# Recovery backoff while the device is unavailable. After the Nth
# consecutive failed health check the next attempt (from the poll loop or a
# BLE advertisement) waits BASE * 2**(N-1), capped at MAX: 2, 4, 8, 16, 30,
# 30... minutes. Keeps recovery fast after a short dropout without making
# repeated connection attempts through a BLE proxy when the device is gone.
RECOVERY_BACKOFF_BASE_SECONDS = 120
RECOVERY_BACKOFF_MAX_SECONDS = 1800
DEFAULT_WATERING_DURATION_MINUTES = 10
MIN_WATERING_DURATION_MINUTES = 1
MAX_WATERING_DURATION_MINUTES = 240

# Watering completion margin: extra seconds added to the timer
# to allow the device to finish its cycle before we check.
WATERING_COMPLETION_MARGIN_SECONDS = 30

# Periodic health check defaults
DEFAULT_POLL_INTERVAL_HOURS = 4
MIN_POLL_INTERVAL_HOURS = 1
MAX_POLL_INTERVAL_HOURS = 24

# Passcode range
PASSCODE_MIN = 1
PASSCODE_MAX = 65534

# Passcode storage
PASSCODE_FILENAME = "holman_water_ble_passcodes.json"

# Device type constants
DEVICE_TYPE_2CH_MANIFOLD_SOLAR = 1
DEVICE_TYPE_4CH_MANIFOLD_SOLAR = 2
DEVICE_TYPE_TAP_TIMER_RELAY = 3
DEVICE_TYPE_TAP_TIMER_COIL = 4
DEVICE_TYPE_2CH_VALVE_BOX = 5
DEVICE_TYPE_BTX2 = 6
DEVICE_TYPE_BTX4 = 7
DEVICE_TYPE_8CH_AC_CONTROLLER = 8
DEVICE_TYPE_6CH_AC_CONTROLLER = 9
DEVICE_TYPE_TAP_TIMER_MOTOR_DRV8837 = 10
DEVICE_TYPE_TAP_TIMER_MOTOR_H_BRIDGE = 12
DEVICE_TYPE_4CH_LD_CONTROLLER_MOTOR = 13
DEVICE_TYPE_0290P2012_1ZONE = 28
DEVICE_TYPE_0290P2011_2ZONE = 22
DEVICE_TYPE_0290P2011_4ZONE = 23
DEVICE_TYPE_TAP_TIMER_BX1 = 100
DEVICE_TYPE_TAP_TIMER_4_ZONES = 103
DEVICE_TYPE_BTX2X = 104

# Device type → (model, name, zones, is_ac)
DEVICE_TYPE_MAP: dict[int, tuple[str, str, int, bool]] = {
    DEVICE_TYPE_2CH_MANIFOLD_SOLAR: ("CO3112", "Manifold Solar (2 Zones)", 2, False),
    DEVICE_TYPE_4CH_MANIFOLD_SOLAR: ("CO3114", "Manifold Solar (4 Zones)", 4, False),
    DEVICE_TYPE_TAP_TIMER_RELAY: ("BTS1", "Water Cell", 1, False),
    DEVICE_TYPE_TAP_TIMER_COIL: ("BTV1", "Latching Valve Controller", 1, False),
    DEVICE_TYPE_2CH_VALVE_BOX: ("CO3012", "Valve Box (2 Zones)", 2, False),
    DEVICE_TYPE_BTX2: ("BX2", "BX2 Bluetooth Tap Timer", 2, False),
    DEVICE_TYPE_BTX4: ("BX4", "BX4 Bluetooth Tap Timer", 4, False),
    DEVICE_TYPE_8CH_AC_CONTROLLER: ("BTX8", "AC Controller (8 Zones)", 8, True),
    DEVICE_TYPE_6CH_AC_CONTROLLER: ("BTX6", "AC Controller (6 Zones)", 6, True),
    DEVICE_TYPE_TAP_TIMER_MOTOR_DRV8837: ("BTX1B", "Single Tap Timer DRV8837", 1, False),
    DEVICE_TYPE_TAP_TIMER_MOTOR_H_BRIDGE: ("BTX1A", "Single Tap Timer H-Bridge", 1, False),
    DEVICE_TYPE_4CH_LD_CONTROLLER_MOTOR: ("BTXM4", "LD Controller (Motor)", 4, False),
    DEVICE_TYPE_0290P2012_1ZONE: ("0290P2012", "0290P2012 1-Zone", 1, False),
    DEVICE_TYPE_0290P2011_2ZONE: ("0290P2011", "0290P2011 2-Zone", 2, False),
    DEVICE_TYPE_0290P2011_4ZONE: ("0290P2011", "0290P2011 4-Zone", 4, False),
    DEVICE_TYPE_TAP_TIMER_BX1: ("BX1", "BX1 Bluetooth Tap Timer", 1, False),
    DEVICE_TYPE_TAP_TIMER_4_ZONES: ("CO3314", "BX4 4 Outlet Tap timer", 4, False),
    DEVICE_TYPE_BTX2X: ("CO3312", "BX2 Bluetooth Tap Timer", 2, False),
}

# Dial position values
DIAL_POSITION_MAP: dict[int, str] = {
    1: "Valve 1",
    2: "Valve 2",
    3: "Valve 3",
    4: "Valve 4",
    5: "Valve 5",
    6: "Valve 6",
    7: "Valve 7",
    8: "Valve 8",
    9: "LOCK",
    10: "OFF",
    11: "RUN",
    12: "SYSTEST",
}

# Scan record byte offsets
SCAN_DEVICE_TYPE_OFFSET = 33
SCAN_FIRMWARE_VERSION_OFFSET = 34
SCAN_POWER_DC_OFFSET = 35
SCAN_POWER_AC_OFFSET = 36
SCAN_MAC_START_OFFSET = 37
SCAN_MAC_END_OFFSET = 42  # inclusive
SCAN_BITFIELD_OFFSET = 43
SCAN_PASSCODE_HI_OFFSET = 44
SCAN_PASSCODE_LO_OFFSET = 45

# Bitfield masks (byte 43)
BITFIELD_POWER_TYPE_AC = 0x08  # bit 3
BITFIELD_MCU_POWER = 0x40  # bit 6

# Device info byte offsets
DI_FW_VERSION_HI = 0
DI_FW_VERSION_LO = 1
DI_PROTOCOL_VERSION = 2
DI_DEVICE_TYPE = 3
DI_DIAL_POSITION = 4
DI_VOLTAGE_DC = 5
DI_VOLTAGE_AC = 6
DI_VOLTAGE_VALVE = 7
DI_BITFIELD = 8
DI_CONNECTED_VALVES = 9
DI_UNUSED = 10
DI_ACTIVE_STATION = 11
DI_DIAGNOSTIC = 16

# Device info bitfield masks (byte 8)
DI_BIT_IS_WATERING = 0x01
DI_BIT_RAIN_SENSOR_ON = 0x02
DI_BIT_RAIN_SENSOR_WET = 0x04
DI_BIT_IS_DIAL_PRESENTED = 0x20
DI_BIT_MCU_V_PROTO1 = 0x40  # protocol <= 1
DI_BIT_MCU_V_PROTO2 = 0x80  # protocol > 1

# Watering packet constants
WATERING_PACKET_SIZE = 10
WATERING_FLAG_START = 0x01
WATERING_FLAG_CYCLE = 0x02

# Profile packet constants
PROFILE_PACKET_SIZE = 20
PROFILE_MODE_DISABLED = 0
PROFILE_MODE_7_DAY = 1
PROFILE_MODE_ODD_DAYS = 2
PROFILE_MODE_EVEN_DAYS = 3
PROFILE_MODE_ODD_DAYS_31 = 4
PROFILE_MODE_INTERVAL = 5
PROFILE_MODE_CYCLE = 6

# Time packet constants
TIME_PACKET_SIZE = 8

# Command packet values
CMD_KEEP_CONNECTION = 0x03
CMD_DISCONNECT = 0x01

# Profile characteristic zone count
MAX_ZONES = 8

# Platforms
PLATFORMS = ["switch", "number", "button", "sensor"]

# Services
SERVICE_UNPAIR = "unpair"
SERVICE_READ_DIAGNOSTICS = "read_diagnostics"
SERVICE_START_WATERING = "start_watering"
SERVICE_STOP_WATERING = "stop_watering"
