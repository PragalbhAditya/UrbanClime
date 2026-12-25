"""Runs the station's whole loop on a pretend board with a pretend clock, under MicroPython or Python."""

import json
import os
import sys


class Module:
    pass


class Stop(Exception):
    pass


START = 1_800_000_000 - 1_800_000_000 % 300 + 100  # 100 s after a round five minutes
now, true_time = 0, None  # seconds since power-on, and what the clock says at power-on once it is set
online, sensor_ok, sent = False, True, []


def sleep(seconds):
    global now
    now += seconds
    if now > 3000:
        raise Stop
    events(now)


def events(at):
    global online, sensor_ok
    online = at > 60 and not 900 < at < 1600  # Wi-Fi comes late, and goes away for a while
    sensor_ok = not 1700 < at < 2100


def calendar(seconds):
    days, rest = int(seconds) // 86400, int(seconds) % 86400
    return (2000, 1, 1 + days, rest // 3600, rest // 60 % 60, rest % 60, 0, 0)  # the date doesn't matter here


clock = Module()
clock.sleep = sleep
clock.time = lambda: int(now + (true_time or 0))
clock.gmtime = lambda: calendar(clock.time() % 86400)
clock.ticks_ms = lambda: int(now * 1000)
clock.ticks_diff = lambda a, b: a - b


class Wlan:
    def isconnected(self):
        return online

    def active(self, on):
        pass

    def connect(self, name, password):
        assert (name, password) == ("home", "secret")

    def status(self, what):
        return -61


failures = 0


class Bus:
    def writeto(self, address, data):
        global failures
        if not sensor_ok:
            failures += 1
            raise OSError("no answer")

    def readfrom(self, address, count):
        return b"\x66\x66\x93\x80\x00\xa2"


def settime():
    global true_time
    if not online:
        raise OSError("no network")
    true_time = START


machine, network, ntptime = Module(), Module(), Module()
machine.Pin = lambda number: number
machine.I2C = lambda n, scl, sda: Bus()
fed = []
machine.WDT = lambda timeout: type("Dog", (), {"feed": lambda self: fed.append(now)})()
network.STA_IF = 0
network.WLAN = lambda kind: Wlan()
ntptime.settime = settime
sys.modules.update({"time": clock, "machine": machine, "network": network, "ntptime": ntptime})

import station  # noqa: E402 -- after the pretend modules


def post(url, key, body, authority, allow_http):
    assert (url, key, allow_http) == ("https://example.org/api/v1/readings", "k", False)
    assert online
    sent.append((now, json.loads(body)))
    return 200


station.post = post
try:
    os.mkdir("test-board")
except OSError:
    pass
with open("main.py") as file:
    program = file.read()
os.chdir("test-board")
with open("config.json", "w") as file:
    settings = {"wifi_name": "home", "wifi_password": "secret", "key": "k", "interval_s": 300}
    json.dump(dict(settings, url="https://example.org/api/v1/readings"), file)
try:
    exec(program, {"__name__": "__main__"})
except Stop:
    pass

readings = [r for _, body in sent for r in body["readings"]]
times = [r["at"][11:19] for r in readings]
assert all(int(t[3:5]) % 5 == 0 and t[6:] == "00" for t in times), times
first = "%02d:%02d:%02d" % calendar((START + 200) % 86400)[3:6]
assert times[0] == first, times  # nothing before the clock was set
assert times == sorted(times) and len(set(times)) == len(times)
assert 6 <= len(readings) <= 8, times  # none while the sensor was silent
assert all(r["values"] == {"air_temperature": 25.0, "relative_humidity": 50.0} for r in readings)
late = [body for at, body in sent if len(body["readings"]) > 1]
assert len(late) == 1  # what was measured without Wi-Fi arrived together afterwards
errors = [body["status"]["sensor_errors"] for _, body in sent]
assert failures > 0 and sum(errors) == failures and errors[-1] == 0, errors  # each is told once
assert any(not body["readings"] for _, body in sent)  # even when there was nothing else to tell
assert all(b - a <= 180 for a, b in zip(fed, fed[1:])), "the board would have started itself again"

os.rmdir("queue")
os.remove("config.json")
os.chdir("..")
os.rmdir("test-board")
print("ok")
