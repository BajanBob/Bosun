# Bosun

Control layer for the ARGUS-Q receiver family. Binds USB audio codecs, SDR
backends, and CAT-serial radios behind one capability-gated interface.

A bosun runs the rig and pipes the signals; he does not sail the boat. The
radios do the receiving, Bosun keeps the lines straight.

## Supported radios

Built-in drivers are listed below; the app also covers IC-7300, IC-705,
IC-7610, IC-7100, IC-R8600, IC-R75, FT-710, FTDX10, FTDX101D, FT-891, Kenwood
TS-590SG / TS-890S / TS-480 / TS-2000, AOR AR-5000 / AR-DV1, Barrett and Harris
(command profile) and Radtel RT-950 Pro (audio + channel export). See
[BUILD-PACKAGES.md](BUILD-PACKAGES.md).


| Model | Vendor | Control | Audio | TX |
|---|---|---|---|---|
| IC-9100 | Icom | CI-V 0x7C | USB codec | yes |
| IC-9700 | Icom | CI-V 0xA2 | USB codec | yes |
| FT-991A | Yaesu | ASCII CAT | USB codec | yes |
| AR-8200 | AOR | ASCII 9600 8N1 | line out | **no** |
| AR-8600 | AOR | ASCII 9600 8N1 | line out | **no** |

AOR units are receive-only: `ptt()` raises, `Cap.PTT` is absent, and the
AR-8200 masks out `Cap.SQUELCH` because it has no `SQ` command.

## Install

    python -m venv .venv && . .venv/bin/activate
    pip install -e ".[test,audio]"

## Use

Desktop app: `bosun-gui` (or the Bosun app from the downloads below).

Command line:

    bosun probe
    bosun id --model IC-9700 --port /dev/ttyUSB0
    bosun set --model FT-991A --port /dev/ttyUSB0 --freq 14.225 --mode USB
    bosun scan --model IC-9700 --port /dev/ttyUSB0 --start 144.0 --stop 146.0 \
        --step 12.5 --squelch-gate
    bosun mem --model IC-9700 --port /dev/ttyUSB0 add --channel 1 --freq 145.5
    bosun mem --model IC-9700 push

Library:

    from bosun.radios import get
    from bosun.transport import SerialTransport

    radio = get("IC-9700")(SerialTransport("/dev/ttyUSB0", 19200))
    radio.connect()
    radio.set_frequency(144_300_000)

## Signal tracking (Doppler, trails, guard zones)

Ideas taken from marine Doppler radar and applied to received radio signals
(Bosun only receives; it is not a radar and does not connect to one):

- **Doppler colours.** Every tracked signal is numbered and its frequency drift
  measured. Drift means the transmitter is moving relative to you. When the
  true transmit frequency is known (ISS 145.800 / 145.825 built in, or *Set
  true freq...*), Bosun shows approaching (red, "IN") or moving away (green,
  "OUT"), the radial speed, and an estimate of the time to closest approach from
  a fly-by curve fitted to the pass. Unknown drifting signals are orange.
- **Trails.** A line on the waterfall shows where each signal has been over the
  last two minutes.
- **Strength trend.** Getting stronger or weaker, in dB per minute.
- **Guard zones.** Alert (sound and message) when a new signal appears in a
  frequency range you set.
- **Safety watch.** International distress and safety channels are always
  watched and shown in magenta: 2182 kHz and HF GMDSS voice, 121.5, 123.1,
  156.3 (Ch 6), 156.525 (Ch 70 DSC), 156.8 (Ch 16), AIS 1/2, 243 and the
  406 MHz Cospas-Sarsat beacon band.

The demo source includes a simulated satellite pass on 145.800 MHz every two
minutes so you can see it work without hardware.

## Downloads

**[Latest release: Windows, Linux and Android downloads](https://github.com/BajanBob/Bosun/releases/latest)**

Ready-built Windows, Linux and Android packages come from GitHub Actions; see
[BUILD-PACKAGES.md](BUILD-PACKAGES.md). Requires Python 3.11+ when installing
from source.

## Configuration

Reads `$XDG_CONFIG_HOME/bosun/config.json` unless `--config` or `BOSUN_CONFIG`
says otherwise. `BOSUN_MODEL`, `BOSUN_PORT`, `BOSUN_TCP`, `BOSUN_BAUD`,
`BOSUN_LOG` override the file.

## Caveats

- Bind bridges by USB serial number; the tty index moves across reboots.
- CI-V echo suppression is on by default.
- IC-9700 band scope parsing is written from the manual but **not verified
  against hardware**.
- AOR memory frame shapes assume the two-digit channel format; verify before
  trusting `push`.
- API frequencies are Hz. `--freq` on the CLI is MHz.

## Status

Tune, mode, VFO, memory, scan, gain, squelch, attenuator, preamp, AGC, filter,
PTT and scope are implemented. The desktop app adds a setup wizard, live
spectrum, automatic signal detection, a cognitive receiver, sweeps and
recording; Android has Bosun Mobile. No digital-mode decoders.

## Licence

MIT.
