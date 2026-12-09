# U30 Air: radio dashboard, modem traces and the SIB experiment

Date: 8-9 December 2026.

This is the history of one investigation on a ZTE U30 Air running MU300 Linux/Ubuntu. It deliberately separates
verified results, failed hypotheses and unfinished work. Raw captures, partition dumps, device identifiers and local
credentials are not part of the public repository.

## 1. Radio dashboard

The radio dashboard is installed under `/opt/mu300/radio-dashboard` and listens on `192.168.78.1:8080`. It provides a
single-page interface with tabs and server-sent events. Over the course of the work it gained:

- LTE and NR serving and neighboring cells, with band, ARFCN, frequency, PCI, RSRP, RSRQ and SINR where available;
- LTE and NR bandwidth, NR MCS and LTE/NR BLER;
- LTE MCS histograms when the modem supplies them, without inventing empty values;
- bearer CID, QCI and the raw AMBR values, explicitly labelled as modem limits rather than measured throughput;
- LTE ECI, eNodeB, sector and TAC;
- LTE Timing Advance and its distance estimate, with the quantization and the distinction between LTE and NR stated in
  the interface;
- Wi-Fi hotspot and client controls, and Tailscale state.

The physical-diagnostics change was published in commit
[`37a913b`](https://github.com/DeeJayMX/mu300-linux/commit/37a913b3001bd1ac4dfc4a9ae64baff9c2e2c3ee).
The server, JavaScript and fifteen dashboard tests passed. The change was then deployed to the U30 and checked through
`/healthz`, `/api/state` and the live `/events` stream. The modem AT daemon, log drain and Tailscale remained active.

## 2. Why the modem traces were investigated

AT commands expose useful measurements but not the base station's broadcast configuration. The goal was to recover LTE
MIB/SIB messages, and possibly their NR equivalents, directly from the modem. Such messages could contain radio
parameters that are not exposed by the dashboard's existing AT probes.

The following commands were found to be safe in this investigation when used as documented reads or short logging
switches:

```sh
mu300-at 'AT+SPENGMD=0,6,0'
mu300-at 'AT+SPENGMD=0,0,6'
mu300-at 'AT+SPENGMD=0,14,1'
mu300-at 'AT+SPENGMD=0,6,6'
mu300-at 'AT+SPQ5GNCELLEX'
mu300-at 'AT+CCED=0,1'
mu300-at 'AT+CCED=0,8'
mu300-at 'AT+CGEQOSRDP=1'
```

Do not turn this into a list of commands to fuzz. In particular, `AT+SPENGMD=0,1,*`, `AT+SPENGMD=0,2,3` and arbitrary
SPLOGLEVEL changes had already caused modem/channel failures during earlier work and were not used here.

## 3. Finding the real log switch

The existing `mu300-modem-log` service continuously drains `/dev/slog_nr`. That drainage is essential: an earlier
investigation showed that a full modem log ring can stop SIPC and the AT channel. Every capture therefore replaced the
reader briefly and restored the service immediately afterwards; no persistent undrained state was left behind.

The first attempts produced no live data:

- `AT+SPCAPLOG=1` alone did not produce a capture on `slog_nr`;
- `AT+SPATCPLOG=1,1`, documented as `ModemToPC` in a Unisoc tool, returned `+CME ERROR: 4` on this firmware;
- `/dev/slog_phy` initially returned about 90 KiB, but those were old boot messages already present in its ring. Once
  drained, it was silent;
- a short simultaneous read of `slog_nr`, `slog_phy`, `slog_ch` and `slog_pm` confirmed that only the old PHY backlog
  was present.

The decisive query was:

```text
AT+ARMLOG?
+ARMLOG: 0;com debug:14
OK
```

Enabling `ARMLOG` for a short capture finally produced live traffic. One 15-second attempt produced approximately
4.0 MiB on `slog_nr` and 8.3 MiB on `slog_phy`. `SPCAPLOG` was not required for the LTE broadcast packets subsequently
identified. `ARMLOG=0` was restored and read back after every attempt.

## 4. What the captures contain

The streams use Unisoc `UNILOG` framing, with `7e 7e 7e 7e` block markers and `5a 5a` in the block header. The captures
include:

- NR RRC state and procedure messages;
- NR intra-frequency measurement events;
- NR RLC allocator messages;
- NR and LTE PHY configuration messages;
- LTE broadcast diagnostic packets with an internal `0x30` header and nested `0x1C` and `0x28` blocks.

Firmware analysis of `nr_modem_a.bin` identified `FUN_012100b6` as a broadcast log constructor. Its message types
include `0x202` and `0x203`. A misleading initial signature used module `0xa8`; later instructions overwrite part of
that header, including a `0xfc` field, so the actual search had to be corrected.

Thirty-three structurally consistent LTE broadcast packets were extracted from the first two captures. Their metadata
contained the value 171, matching the LTE serving PCI at that time. A later clean capture contained packets associated
with another PCI visible in the radio environment. This supports the metadata interpretation, but does not by itself
validate an ASN.1 decode of the payload.

## 5. The ASN.1 problem

Pycrate was installed only as local research tooling. Its LTE and NR `BCCH-DL-SCH-Message` definitions were tried on the
payloads. A second pycrate version was tested to rule out a simple release mismatch.

Some transformations produced apparently decodable messages, including a SIB3, but other transformations produced empty
`messageClassExtension` values or plausible-looking fields without enough corroboration. These were rejected as false
positives. Known PLMN/TAC/ECI values were searched at every bit offset and under common byte/bit permutations, without a
consistent match.

The payload copy routines in the firmware were then inspected. `FUN_017e85be` is an optimized memory copy, not an
endian conversion or a decryptor. The log submission path also copies the diagnostic payload directly. Therefore no
transformation was invented merely to make the external decoder accept a packet.

**Result:** broadcast packets were captured and their container and PCI metadata were identified, but a general,
validated ASN.1 payload decode was not achieved.

## 6. Running the firmware decoder offline

To avoid guessing further, the actual Thumb firmware decoder was run locally with Unicorn. The raw modem image is loaded
at address zero in this analysis. Only allocation, reallocation, logging and selected RTOS cleanup functions were
simulated; the PER decoder itself was the firmware's code.

A known valid pycrate message was decoded successfully by this emulator. A synthetic LTE SIB1 was also generated with
these known values:

- PLMN 20801;
- TAC `cda7`;
- ECI `01903603`;
- q-RxLevMin -62;
- frequency band 7.

The firmware decoder returned the expected TAC, ECI and q-RxLevMin. The ECI bit string is left-aligned, so its 28 bits
need the corresponding four-bit alignment when converted to an integer. This established a working reference for the
emulator and for field offsets.

## 7. The SIB1 hook and what went wrong

A next step attempted to avoid the external ASN.1 problem altogether: a hook would invoke the firmware decoder and print
TAC, ECI, q-RxLevMin and the decoder error into the modem log.

The first targeting mixed the `0x202` and `0x203` paths. This was corrected before the final test image. The final hook
used a branch at `0x013ad408`, called the original `0x014e8838` wrapper, and ran the root decoder at `0x016968ee` on a
separate buffer. Its code was placed at `0x02200000`, in a zero-filled region of the file. Offline, it printed exactly:

```text
MU300 SIB1 TAC=cda7 ECI=1903603
MU300 SIB1 qrx=-62 err=0
```

That was only an emulation result. It did not prove that the code region, static buffers, logging path or calling
convention were safe on the running modem.

The patched image was first written to `nr_modem_b`. The device booted, but no hook output was observed during an
initial capture or after a CFUN radio cycle. The same image was then written to `nr_modem_a` to eliminate slot
ambiguity. During the following test the device became unstable and entered a boot loop, with USB repeatedly appearing
and disappearing.

### What is known

- Both modem slots originally had SHA-256
  `1945f9b0a8969d2f09505acbd431849a09ea8ebf345584e30cfe2c18b35bfa9a`.
- The hook passed its synthetic offline test.
- The real device did not produce the expected hook lines before the instability.
- Restoring the original modem images ended the boot loop.

### What is not proven

There is no serial trace establishing the exact crash instruction. The following are design risks identified in the
hook, not a claimed root cause:

- the zero-filled file region was assumed to be safe executable and writable memory without proving the SCI1 load map;
- the hook saved 20 bytes of registers and 16 bytes of arguments, leaving the stack only four-byte aligned at calls,
  whereas the ARM calling convention normally requires eight-byte alignment;
- the additional root decode allocated decoder/list objects without a complete owner and cleanup path;
- calling the logger from that radio context and reusing static decode buffers had not been validated for reentrancy.

Consequently, the hook must not be reused or presented as a working patch. No modem firmware patch remains on the
device.

## 8. Recovery

ADB windows eventually became unusable. The device was restored with the already available low-level Unisoc recovery
path, independently of Android, Fastboot or Ubuntu:

```sh
spd_dump --kickto 2 exec path <backup-directory> \
  w nr_modem_a <original-nr_modem_a.bin> \
  w nr_modem_b <original-nr_modem_b.bin> reset
```

Both 50 MiB writes completed. The device then booted into its Android fallback. Internet access was checked successfully
with ICMP requests through the cellular connection. The bootloader still reported unlocked/orange, and the Magisk
application was still installed; however, that Android session did not expose `su`.

Ubuntu was then restored without another modem change. Fastboot was reachable, the known Linux image was verified and
written to `boot_b`, and slot b was selected. The initial Fastboot command eventually waited unnecessarily after USB had
already switched modes, while Ubuntu and the dashboard had in fact returned.

Final checks on Ubuntu 24.04.5 confirmed:

- root ADB and the dashboard;
- active AT daemon, modem log drain and Tailscale;
- LTE/NR registration and visible cells;
- both modem partitions back to the original SHA-256 above;
- Linux as the default boot system, with the failed-boot Android fallback still configured.

## 9. Current state and rules for any continuation

- The dashboard changes are deployed and published.
- The modem captures and firmware decoder emulator remain local research artifacts; they are not a finished SIB decoder.
- No firmware modification is active.
- Do not flash the experimental SIB1 hook again.
- Prefer offline emulation, a proven load map and serial observability before any future firmware instrumentation.
- Never stop the modem log drain without replacing it immediately, and always restore `ARMLOG=0` after a capture.

## 10. Next hardware topic, not investigated yet

A separate request was recorded for later work: using a USB-C multiport adapter while keeping Ubuntu, including HDMI,
a webcam and a headset; the feasibility of GSM voice calls through that headset; and possible use of the SoC GPU and
hardware video encoder/decoder. No compatibility or capability claim has been made for those items yet.
