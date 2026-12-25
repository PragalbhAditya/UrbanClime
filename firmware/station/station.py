"""What a monitoring station does, apart from its pins and its Wi-Fi. Those are in main.py."""

import json
import os
import socket
import time

try:
    import ssl
except ImportError:
    ssl = None

VERSION = "1.1.0"
KEPT = (0, 401, 403, 404, 409, 429)  # answers after which the same readings are worth sending again


def crc8(data):
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x31 if crc & 0x80 else crc << 1) & 0xFF
    return crc


def read_sht31(bus, address=0x44):
    """One measurement of an SHT30, SHT31 or SHT35. Fails when what arrives was damaged on the wire."""
    bus.writeto(address, b"\x24\x00")  # once, with high repeatability
    time.sleep(0.02)
    data = bus.readfrom(address, 6)
    if crc8(data[0:2]) != data[2] or crc8(data[3:5]) != data[5]:
        raise ValueError("wrong checksum")
    temperature, humidity = data[0] << 8 | data[1], data[3] << 8 | data[4]
    return {
        "air_temperature": round(-45 + 175 * temperature / 65535, 2),
        "relative_humidity": round(100 * humidity / 65535, 2),
    }


def iso(t):
    return "%04d-%02d-%02dT%02d:%02d:%02dZ" % tuple(t[:6])


def wait_s(now, interval):
    return interval - now % interval


class Queue:
    """Readings on their way to the server, in small files. A file goes when the server has it."""

    def __init__(self, folder, per_file=100, most_files=50):
        self.folder, self.per_file, self.most_files = folder, per_file, most_files
        try:
            os.mkdir(folder)
        except OSError:
            pass  # it is there already
        self.count = per_file  # after a restart, begin a new file

    def _files(self):
        return sorted(os.listdir(self.folder))

    def add(self, reading):
        files = self._files()
        if not files or self.count >= self.per_file:
            files.append("%08d" % (int(files[-1]) + 1 if files else 0))
            self.count = 0
            for old in files[: -self.most_files]:
                os.remove(self.folder + "/" + old)
        with open(self.folder + "/" + files[-1], "a") as file:
            file.write(json.dumps(reading) + "\n")
        self.count += 1

    def send(self, post, status):
        """Oldest first. Returns whether everything has gone."""
        names = self._files()
        if not names and status.get("sensor_errors"):
            return post(json.dumps({"readings": [], "status": status})) == 200
        for name in names:
            readings = []
            with open(self.folder + "/" + name) as file:
                for line in file:
                    try:
                        readings.append(json.loads(line))
                    except ValueError:
                        pass  # cut off when the power went
            if readings:
                code = post(json.dumps({"readings": readings, "status": status}))
                if code == 422:  # perhaps only the status is wrong
                    code = post(json.dumps({"readings": readings}))
                if code in KEPT or code >= 500:
                    return False
                if code != 200:
                    print("the server refused", len(readings), "readings:", code)
            os.remove(self.folder + "/" + name)
        return True


def date(head):
    """The time in an HTTP answer, as (year, month, day, hour, minute, second), or None."""
    for line in head.split(b"\r\n"):
        if line.lower().startswith(b"date:"):
            try:
                _, day, month, year, clock, _ = line[5:].decode().split()
                month = "JanFebMarAprMayJunJulAugSepOctNovDec".index(month) // 3 + 1
                hour, minute, second = clock.split(":")
                return int(year), month, int(day), int(hour), int(minute), int(second)
            except ValueError:
                return None
    return None


def address(url, allow_http):
    scheme, rest = url.split("://", 1)
    if scheme != "https" and not (scheme == "http" and allow_http):
        raise ValueError("the address must begin with https://, or anyone nearby can read the key")
    host, _, path = rest.partition("/")
    name, _, port = host.partition(":")
    return name, int(port or (443 if scheme == "https" else 80)), "/" + path, scheme == "https"


def post(url, key, body, authority=None, allow_http=False):
    """Sends readings. Returns the HTTP status, or 0 when the server couldn't be reached, and the server's time.

    `authority` is the certificate, in DER form, that must have signed the server's.
    """
    host, port, path, secure = address(url, allow_http)
    data = body.encode()
    connection = None
    try:
        connection = raw = socket.socket()
        raw.settimeout(20)
        raw.connect(socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][-1])
        if secure:
            if not authority:
                raise ValueError("the server's root certificate is missing, put it on the station as ca.der")
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.verify_mode = ssl.CERT_REQUIRED
            context.load_verify_locations(cadata=authority)
            connection = context.wrap_socket(raw, server_hostname=host)
        head = (
            "POST %s HTTP/1.0\r\nHost: %s\r\nAuthorization: Bearer %s\r\n"
            "Content-Type: application/json\r\nContent-Length: %d\r\n\r\n" % (path, host, key, len(data))
        )
        # MicroPython's secure sockets are plain streams, Python's are sockets.
        write = connection.write if hasattr(connection, "write") else connection.send
        read = connection.read if hasattr(connection, "read") else connection.recv
        left = head.encode() + data
        while left:
            left = left[write(left) or 0 :]
        answer = b""
        while b"\r\n\r\n" not in answer and len(answer) < 4000:
            part = read(64)
            if not part:
                break
            answer += part
        return int(answer.split(b" ", 2)[1]), date(answer)
    except (OSError, ValueError, IndexError) as error:
        print("couldn't send:", error)
        return 0, None
    finally:
        if connection:
            connection.close()
