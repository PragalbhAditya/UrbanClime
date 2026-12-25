"""Runs on the ESP32: measures, keeps, sends. Settings are in config.json, see README.md."""

import json
import time

import machine
import network
import ntptime

import station

with open("config.json") as file:
    config = json.load(file)
try:
    with open("ca.der", "rb") as file:
        authority = file.read()
except OSError:
    authority = None

INTERVAL = config.get("interval_s", 300)
bus = machine.I2C(0, scl=machine.Pin(config.get("scl_pin", 22)), sda=machine.Pin(config.get("sda_pin", 21)))
wifi = network.WLAN(network.STA_IF)
queue = station.Queue("queue")
dog = machine.WDT(timeout=180_000)  # starts the board again if anything hangs for three minutes
ticks, up_ms, errors, clock_set = time.ticks_ms(), 0, 0, False


def connect():
    if wifi.isconnected():
        return True
    wifi.active(True)
    try:
        wifi.connect(config["wifi_name"], config["wifi_password"])
    except OSError:
        return False
    for _ in range(60):
        if wifi.isconnected():
            return True
        time.sleep(0.5)
    return False


def post(body):
    """The clock follows the server, whose certificate was checked. Anyone nearby can fake network time."""
    global clock_set
    dog.feed()
    code, now = station.post(config["url"], config["key"], body, authority, config.get("allow_http", False))
    if now:
        if abs(time.mktime(now + (0, 0)) - time.time()) > 2:
            machine.RTC().datetime(now[:3] + (0,) + now[3:] + (0,))
        clock_set = True
    return code


def set_clock():
    """Readings without a true time are worth nothing, so none are taken until the server has told it."""
    try:
        ntptime.settime()  # only so that the certificate's dates can be checked
    except OSError as error:
        print("couldn't set the clock:", error)
    post(json.dumps({"readings": [], "status": status()}))


def count_up():
    """The board's counter begins again after 12 days, so it is added up piece by piece."""
    global ticks, up_ms
    now = time.ticks_ms()
    up_ms, ticks = up_ms + time.ticks_diff(now, ticks), now


def measure():
    global errors
    for _ in range(3):
        try:
            return station.read_sht31(bus, config.get("sensor_address", 0x44))
        except (OSError, ValueError) as error:
            errors += 1
            print("couldn't read the sensor:", error)
            time.sleep(0.5)
    return None


def status():
    count_up()
    found = {
        "firmware": station.VERSION,
        "sensor_errors": errors,
        "uptime_s": up_ms // 1000,
        "signal_dbm": wifi.status("rssi"),
    }
    if "battery_pin" in config:
        volts = machine.ADC(machine.Pin(config["battery_pin"]), atten=machine.ADC.ATTN_11DB).read_uv() / 1e6
        found["battery_v"] = round(volts * config.get("battery_ratio", 2), 2)
    return found


while True:
    dog.feed()
    count_up()
    if clock_set:
        left = station.wait_s(time.time(), INTERVAL)
        while left > 0:
            time.sleep(min(left, 30))
            dog.feed()
            left -= 30
        values, at = measure(), station.iso(time.gmtime())
        if values:
            queue.add({"at": at, "values": values})
    if connect():
        dog.feed()
        if not clock_set:
            set_clock()
        if clock_set and queue.send(post, status()):
            errors = 0
    if not clock_set:
        time.sleep(10)
