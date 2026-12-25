# Monitoring station

Software for an ESP32 with an SHT31 sensor. It measures air temperature and relative humidity, keeps the readings until the server has them, and sends them over HTTPS.

**What has been tested:** the logic, the whole loop on a pretend board, and sending with a checked certificate, under MicroPython 1.29 for Linux. **It hasn't run on a real ESP32 yet.** Do that on a bench before you put one on a roof.

## Parts

| Part | Notes |
|---|---|
| ESP32 development board | Any with MicroPython 1.24 or later and 4 MB of flash |
| SHT31 on a breakout board | The SHT30 and SHT35 work too. The [data sheet](https://sensirion.com/file/datasheet_sht3x_digital) gives ±0.2 °C and ±2 % humidity for the SHT31 |
| Radiation shield | A stack of white plates that air moves through. Sunlight can add 3 °C even in a shield without a fan, and more without a shield |
| 5 V supply | A phone charger, or a battery with a solar charger |
| Enclosure, IP65 | For the board only. The sensor goes outside it, in the shield |

## Wiring

| SHT31 | ESP32 |
|---|---|
| VIN | 3V3 |
| GND | GND |
| SCL | GPIO 22 |
| SDA | GPIO 21 |

Keep the wires under a metre. Put the sensor at least 20 cm from the board, because the board is warm.

## Setting up

1. Put [MicroPython](https://micropython.org/download/ESP32_GENERIC/) on the board.
2. In UrbanClime, open the project's **Stations** page and choose **Add station**. Fill in your Wi-Fi in the `config.json` it shows and save the file.
3. Get the root certificate that your server's certificate comes from, in DER form, and name it `ca.der`. For Let's Encrypt that is [ISRG Root X1](https://letsencrypt.org/certificates/).
4. Copy everything to the board and start it again:

   ```sh
   pip install mpremote
   mpremote cp config.json ca.der station.py main.py :
   mpremote reset
   ```

The station shows as online after its first reading. `mpremote repl` shows what it is doing.

| Setting in `config.json` | Usual value |
|---|---|
| `interval_s` | 300. Use the same value as in UrbanClime |
| `scl_pin`, `sda_pin` | 22, 21 |
| `sensor_address` | 68, which is 0x44. It is 69 when the sensor's ADDR pin is high |
| `battery_pin`, `battery_ratio` | Not set. Give the pin of a voltage divider to be told when the battery is low |
| `allow_http` | false. When true, the key and the readings can be read by anyone on the way. For tests on a bench only |

## Placing it

- Outdoors: 1.5 to 2 m above the ground, in the shield, away from walls, vents and air conditioners.
- Indoors: at the height of people's heads when they sit, out of the sun, away from machines and outside walls.
- Measure the position and height, and enter them in UrbanClime. A reading without a place can't be compared with anything.

## Calibrating

A new sensor is not a reference instrument. Leave the station beside one that was calibrated recently, for at least a day, in the shade. Enter the average difference in UrbanClime under **Calibrate**, with the date and what you compared it with. Do it again every year.

The correction is one number for each quantity. It can't put right a sensor that is wrong by different amounts when it's cold and when it's hot. Replace that one.

## How it behaves

- Readings are taken at round times (every five minutes from midnight UTC), so stations can be compared.
- It takes none until your server has told it the time. A reading with a wrong time is worse than none. Network time is only used to open the first
  secure connection, because anyone on the same Wi-Fi can fake it.
- Without a connection it keeps up to 5,000 readings, which is 17 days at one every five minutes. Then the oldest go first.
- A damaged answer from the sensor is thrown away and asked for again. How often that happened is reported.
- If anything hangs for three minutes, the board starts itself again.

## Limits

- The key and the Wi-Fi password are stored unencrypted on the board. If one is stolen, choose **New key** in UrbanClime.
- It stays awake, so it needs about 0.5 W. Running for months on a battery needs deep sleep, which isn't written yet.
- Wind, sunlight and surface temperature can be sent to the server, but this software doesn't read such sensors yet.

## Tests

```sh
python3 test_station.py && python3 test_main.py
```

`micropython` in place of `python3` works too. The server's tests also run both, and send what the station writes to the real API.
