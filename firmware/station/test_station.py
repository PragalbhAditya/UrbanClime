"""Runs under MicroPython and under Python: `micropython test_station.py` or `python3 test_station.py`."""

import json
import os

import station

try:
    os.mkdir("test-queue")
except OSError:
    pass
for name in os.listdir("test-queue"):
    os.remove("test-queue/" + name)


# The sensor's data sheet gives this example of its checksum.
assert station.crc8(b"\xbe\xef") == 0x92


class Bus:
    """An I2C bus with a sensor that answers with these bytes."""

    def __init__(self, answer):
        self.answer, self.sent = answer, []

    def writeto(self, address, data):
        self.sent.append((address, data))

    def readfrom(self, address, count):
        assert count == 6
        return self.answer


def answer(temperature, humidity):
    parts = [bytes([n >> 8, n & 255]) for n in (temperature, humidity)]
    return b"".join(p + bytes([station.crc8(p)]) for p in parts)


bus = Bus(answer(0x6666, 0x8000))
values = station.read_sht31(bus)
assert bus.sent == [(0x44, b"\x24\x00")]
assert values == {"air_temperature": 25.0, "relative_humidity": 50.0}, values
assert station.read_sht31(Bus(answer(0, 0)))["air_temperature"] == -45
assert station.read_sht31(Bus(answer(65535, 65535))) == {"air_temperature": 130.0, "relative_humidity": 100.0}
for broken in (b"\x66\x66\x00\x80\x00\xa2", b"\x66\x66\x93\x80\x00\x00", b"\xff" * 6, b"\x00" * 6):
    try:
        station.read_sht31(Bus(broken))
        raise AssertionError("a wrong checksum was believed")
    except ValueError:
        pass

# Times are written the way the server reads them. MicroPython on the ESP32 counts from 2000, computers from 1970.
assert station.iso((2026, 1, 9, 3, 5, 0, 4, 9)) == "2026-01-09T03:05:00Z"

# Readings wait in order, survive a restart, and leave only when the server has them.
queue = station.Queue("test-queue", per_file=3, most_files=4)
for n in range(7):
    queue.add({"at": n, "values": {"air_temperature": n}})
sent, replies = [], [200, 503]


def post(body):
    sent.append([r["at"] for r in json.loads(body)["readings"]])
    return replies.pop(0)


assert station.Queue("test-queue", 3, 4).send(post, {}) is False
assert sent == [[0, 1, 2], [3, 4, 5]]
sent, replies = [], [200, 200]
assert queue.send(post, {"firmware": "1"}) is True
assert sent == [[3, 4, 5], [6]] and os.listdir("test-queue") == []

# With nothing measured there is still something to say when the sensor doesn't answer.
sent, replies = [], [503, 200]
assert queue.send(post, {"sensor_errors": 0}) is True and sent == []
assert queue.send(post, {"sensor_errors": 3}) is False
assert queue.send(post, {"sensor_errors": 3}) is True and sent == [[], []]

# What the server will never take is dropped, so that it can't block what follows. A wrong key can be put right.
for code, stays in ((422, 0), (413, 0), (401, 1), (409, 1), (429, 1), (0, 1)):
    queue.add({"at": 1, "values": {}})
    queue.send(lambda body, code=code: code, {})
    assert len(os.listdir("test-queue")) == stays, code
    for name in os.listdir("test-queue"):
        os.remove("test-queue/" + name)

# Something wrong with the status never costs a reading.
queue.add({"at": 1, "values": {}})
bodies = []


def fussy(body):
    bodies.append(json.loads(body))
    return 422 if "status" in bodies[-1] else 200


assert queue.send(fussy, {"uptime_s": -5}) is True and os.listdir("test-queue") == []
assert [sorted(b) for b in bodies] == [["readings", "status"], ["readings"]]

# The server's answer tells the time. Whatever isn't a date is ignored.
head = b"HTTP/1.1 200 OK\r\nX: Date: no\r\ndate: Fri, 25 Dec 2026 04:05:06 GMT\r\nServer: x\r\n"
assert station.date(head) == (2026, 12, 25, 4, 5, 6)
for wrong in (b"", b"HTTP/1.1 200 OK", b"Date: soon", b"Date: Fri, 25 Foo 2026 04:05:06 GMT", b"Date: Fri, 25 Dec 2026 0405 GMT"):
    assert station.date(wrong) is None, wrong

# A full queue loses its oldest readings, never its newest.
for n in range(20):
    queue.add({"at": n, "values": {}})
sent, replies = [], [200] * 9
queue.send(post, {})
assert sent[-1][-1] == 19 and len(sent) == 4, sent

# Half a line from a power cut doesn't stop the rest.
queue.add({"at": 1, "values": {}})
with open("test-queue/" + os.listdir("test-queue")[0], "a") as file:
    file.write('{"at": 2, "val')
sent, replies = [], [200]
assert queue.send(post, {}) is True and sent == [[1]]

# The key never travels in the clear unless someone asked for that.
assert station.address("https://example.org/api/v1/readings", False) == ("example.org", 443, "/api/v1/readings", True)
assert station.address("http://10.0.0.5:8080/api/v1/readings", True) == ("10.0.0.5", 8080, "/api/v1/readings", False)
try:
    station.address("http://example.org/", False)
    raise AssertionError("a key was sent in the clear")
except ValueError:
    pass

# Measurements fall on round times, so that stations can be compared.
assert station.wait_s(1000, 300) == 200 and station.wait_s(1200, 300) == 300
os.rmdir("test-queue")
print("ok")
