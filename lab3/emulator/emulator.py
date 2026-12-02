import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
import http.client
import json
import logging
import os
import random
import signal
import struct
import threading
from urllib.parse import urlsplit, urlunsplit
import zlib


LOCATION = {"lat": 50.4501, "lon": 30.5234}
METRIC_IN_FLIGHT = 16
CONNECTIONS = threading.local()


@dataclass(frozen=True)
class Config:
    ingest_url: str
    upload_endpoint: str
    api_key: str = field(repr=False)
    duration: int


@dataclass
class Sensor:
    sensor_id: str
    sensor_type: str
    unit: str
    interval: float
    value_range: tuple[float, float] | None = None
    sent: int = 0
    errors: int = 0
    next_warning: float = 0


def integer_setting(name, default, minimum, maximum):
    try:
        value = int(os.environ.get(name, default))
        if minimum <= value <= maximum:
            return value
    except ValueError:
        pass
    raise ValueError(f"{name} має бути цілим числом від {minimum} до {maximum}")


def settings():
    ingest_url = os.environ.get("INGEST_URL", "").strip()
    address = urlsplit(ingest_url)
    if (
        address.scheme not in {"http", "https"}
        or not address.hostname
        or address.username is not None
        or address.fragment
    ):
        raise ValueError("INGEST_URL має містити повну HTTP(S)-адресу приймання")
    api_key = os.environ.get("API_KEY", "").strip()
    if not api_key:
        raise ValueError("Встановіть змінну API_KEY")

    prefix = address.path.rstrip("/").rsplit("/", 1)[0]
    upload_endpoint = urlunsplit(
        (address.scheme, address.netloc, f"{prefix}/camera/upload-url", "", "")
    )
    config = Config(
        ingest_url, upload_endpoint, api_key, integer_setting("DURATION_SECONDS", 300, 300, 600)
    )
    metrics = (
        ("temperature", "C", 80, (16, 28)),
        ("humidity", "%", 90, (35, 75)),
        ("illuminance", "lx", 100, (50, 900)),
    )
    sensors = []
    for sensor_type, unit, default_ms, limits in metrics:
        interval = integer_setting(f"{sensor_type.upper()}_MS", default_ms, 20, 100)
        sensors.append(Sensor(f"{sensor_type}-01", sensor_type, unit, interval / 1000, limits))
    if integer_setting("CAMERA_ENABLED", 1, 0, 1):
        interval = integer_setting("CAMERA_INTERVAL_SECONDS", 20, 10, 30)
        sensors.append(Sensor("camera-01", "camera", "B", interval))
    return config, sensors


def request(url, method, body, headers, operation, expected_status=None):
    address = urlsplit(url)
    origin = (address.scheme, address.netloc)
    if not hasattr(CONNECTIONS, "by_origin"):
        CONNECTIONS.by_origin = {}
    connection = CONNECTIONS.by_origin.get(origin)
    if connection is None:
        client = http.client.HTTPSConnection if address.scheme == "https" else http.client.HTTPConnection
        connection = client(address.netloc, timeout=5)
        CONNECTIONS.by_origin[origin] = connection
    path = urlunsplit(("", "", address.path or "/", address.query, ""))
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        content = response.read()
    except (OSError, http.client.HTTPException) as error:
        connection.close()
        del CONNECTIONS.by_origin[origin]
        raise RuntimeError(f"{operation}: {type(error).__name__}") from error

    accepted = response.status == expected_status if expected_status else 200 <= response.status < 300
    if not accepted:
        raise RuntimeError(f"{operation}: HTTP {response.status}")
    return content


def post(url, api_key, payload, operation, expected_status=None):
    return request(
        url,
        "POST",
        json.dumps(payload, separators=(",", ":")).encode(),
        {"Content-Type": "application/json", "x-api-key": api_key},
        operation,
        expected_status,
    )


def camera_png():
    width, height = 128, 72
    light_x = random.randrange(width)
    pixels = bytearray()
    for y in range(height):
        pixels.append(0)  # PNG filter type for this row
        for x in range(width):
            light = max(0, 150 - 4 * (abs(x - light_x) + abs(y - 24)))
            pixels.extend((25 + light, 40 + light, 65 + light))

    def chunk(kind, content):
        checksum = struct.pack(">I", zlib.crc32(kind + content))
        return struct.pack(">I", len(content)) + kind + content + checksum

    return b"".join((
        b"\x89PNG\r\n\x1a\n",
        chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)),
        chunk(b"IDAT", zlib.compress(pixels)),
        chunk(b"IEND", b""),
    ))


def send(config, sensor):
    payload = {
        "sensor_id": sensor.sensor_id,
        "sensor_type": sensor.sensor_type,
        "unit": sensor.unit,
        "location": LOCATION,
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
    }
    if sensor.value_range is None:
        image = camera_png()
        upload_request = {
            "sensor_id": sensor.sensor_id,
            "content_type": "image/png",
            "size_bytes": len(image),
        }
        ticket = json.loads(post(
            config.upload_endpoint, config.api_key, upload_request, "Отримання підписаного URL"
        ))
        request(ticket["upload_url"], "PUT", image, ticket["headers"], "Завантаження знімка")
        payload.update(value=len(image), object_key=ticket["object_key"])
    else:
        payload["value"] = round(random.uniform(*sensor.value_range), 2)
    post(config.ingest_url, config.api_key, payload, "Приймання вимірювання", 202)


def record_error(sensor, message):
    sensor.errors += 1
    now = asyncio.get_running_loop().time()
    if now >= sensor.next_warning:
        logging.warning("%s | %s", sensor.sensor_id, message)
        sensor.next_warning = now + 10


async def measure(config, sensor, executor):
    try:
        await asyncio.get_running_loop().run_in_executor(executor, send, config, sensor)
    except RuntimeError as error:
        record_error(sensor, str(error))
    except (ValueError, KeyError, TypeError) as error:
        record_error(sensor, f"Некоректна відповідь або конфігурація: {type(error).__name__}")
    else:
        sensor.sent += 1


async def wait_for_stop(stop, delay):
    try:
        await asyncio.wait_for(stop.wait(), timeout=delay)
    except asyncio.TimeoutError:
        pass


async def run_sensor(config, sensor, deadline, stop, executor):
    clock = asyncio.get_running_loop().time
    pending = set()
    capacity = 1 if sensor.value_range is None else METRIC_IN_FLIGHT
    while not stop.is_set() and clock() < deadline:
        if len(pending) < capacity:
            task = asyncio.create_task(measure(config, sensor, executor))
            pending.add(task)
            task.add_done_callback(pending.discard)
        else:
            record_error(sensor, "Пропущений такт через незавершені запити")
        await wait_for_stop(stop, min(sensor.interval, deadline - clock()))
    await asyncio.gather(*pending)


def report(sensors, label):
    details = " | ".join(f"{s.sensor_id} {s.sent}/{s.errors}" for s in sensors)
    logging.info(
        "%s | надіслано=%d помилки=%d | надіслано/помилки: %s",
        label, sum(s.sent for s in sensors), sum(s.errors for s in sensors), details,
    )


async def periodic_report(sensors, stop):
    while not stop.is_set():
        await wait_for_stop(stop, 30)
        if not stop.is_set():
            report(sensors, "Поточні результати")


async def run(config, sensors):
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stop.set)
    logging.info("Пуск на %s с | %s", config.duration, ", ".join(
        f"{s.sensor_id}: {s.interval:g} с" for s in sensors
    ))
    worker_count = sum(1 if s.value_range is None else METRIC_IN_FLIGHT for s in sensors)
    deadline = loop.time() + config.duration
    reporter = asyncio.create_task(periodic_report(sensors, stop))
    try:
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            await asyncio.gather(*(run_sensor(config, s, deadline, stop, executor) for s in sensors))
    finally:
        stop.set()
        await reporter
        report(sensors, "Підсумок")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        config, sensors = settings()
    except ValueError as error:
        logging.error("%s", error)
        raise SystemExit(2)
    asyncio.run(run(config, sensors))
