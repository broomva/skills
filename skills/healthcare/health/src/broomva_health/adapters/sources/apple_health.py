"""Apple Health source — imports the iPhone's "Export All Health Data" archive.

Apple Health has no API off the phone. The owner exports it once (Health app →
profile picture → Export All Health Data), moves ``export.zip`` to this Mac, and
puts it in ``<data_dir>/exports/apple_health/`` (or sets
``[apple_health] export_path``). ``health backfill --source apple_health``
then stream-parses it over the requested window: nothing is extracted to disk
and nothing leaves the machine.

The export holds every app and device that ever wrote to Health (Apple Watch,
Oura, Whoop, Withings, phone step counts, ...). Each sample keeps its producer:
``device`` gets the manufacturer and model, ``metadata`` the writing app
(``source_name``) and its version. Mixing producers is a projection decision,
never an import one (``References/healthkit-data-model.md``).

Apple's HRV is SDNN, Garmin's and Oura's are RMSSD. They are different
statistics and are stored under different metric codes; never compare them
directly.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
import zipfile
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import IO, Any, Final, cast
from xml.etree import ElementTree as ET

from broomva_health.config.paths import HealthPaths
from broomva_health.domain.device import Device
from broomva_health.domain.errors import SourceUnavailable
from broomva_health.domain.metrics import MetricCode
from broomva_health.domain.results import BackfillResult, SourceStatus, SyncResult
from broomva_health.domain.samples import CategorySample, QuantitySample
from broomva_health.domain.source import Source
from broomva_health.domain.time import utc_now
from broomva_health.ports.mfa import MFAProvider
from broomva_health.ports.rate_limiter import RateLimiter
from broomva_health.ports.repository import TraceRepository
from broomva_health.ports.token_store import TokenStore

__all__ = [
    "AppleHealthTraceSource",
    "find_export",
    "iter_samples",
    "missing_export_reason",
]

logger = logging.getLogger(__name__)

_BATCH: Final = 5000
_HK = "HKQuantityTypeIdentifier"

# HealthKit unit -> factor to the canonical unit (None: unit not convertible, skip).
_Conv = Callable[[float, str], float | None]


def _same(units: dict[str, float]) -> _Conv:
    return lambda v, u: v * units[u] if u in units else None


_BPM = _same({"count/min": 1.0})
_MS = _same({"ms": 1.0})
_COUNT = _same({"count": 1.0})
_KCAL = _same({"kcal": 1.0, "Cal": 1.0, "kJ": 1 / 4.184})
_METRES = _same({"m": 1.0, "km": 1000.0, "cm": 0.01, "mi": 1609.344, "ft": 0.3048, "yd": 0.9144})
_KG = _same({"kg": 1.0, "g": 0.001, "lb": 0.45359237, "st": 6.35029318})
_FRACTION_PCT = _same({"%": 100.0})  # HealthKit stores percentages as 0-1 fractions in "%"
_MMHG = _same({"mmHg": 1.0})
_VO2 = _same({"mL/min·kg": 1.0, "ml/(kg*min)": 1.0, "mL/(kg·min)": 1.0})
_GLUCOSE = _same({"mg/dL": 1.0, "mmol<180.1558800000541>/L": 18.0156, "mmol/L": 18.0156})

QUANTITY_MAP: Final[dict[str, tuple[MetricCode, str, _Conv]]] = {
    f"{_HK}HeartRate": (MetricCode.HEART_RATE, "bpm", _BPM),
    f"{_HK}RestingHeartRate": (MetricCode.RESTING_HEART_RATE, "bpm", _BPM),
    f"{_HK}HeartRateVariabilitySDNN": (MetricCode.HR_VARIABILITY_SDNN, "ms", _MS),
    f"{_HK}RespiratoryRate": (MetricCode.RESPIRATION_RPM, "rpm", _BPM),
    f"{_HK}OxygenSaturation": (MetricCode.SPO2_PCT, "%", _FRACTION_PCT),
    f"{_HK}StepCount": (MetricCode.STEPS, "count", _COUNT),
    f"{_HK}FlightsClimbed": (MetricCode.FLOORS_CLIMBED, "count", _COUNT),
    f"{_HK}ActiveEnergyBurned": (MetricCode.ACTIVE_KCAL, "kcal", _KCAL),
    f"{_HK}BasalEnergyBurned": (MetricCode.BASAL_KCAL, "kcal", _KCAL),
    f"{_HK}DistanceWalkingRunning": (MetricCode.DISTANCE_M, "m", _METRES),
    f"{_HK}BodyMass": (MetricCode.WEIGHT_KG, "kg", _KG),
    f"{_HK}LeanBodyMass": (MetricCode.LEAN_MASS_KG, "kg", _KG),
    f"{_HK}BodyFatPercentage": (MetricCode.BODY_FAT_PCT, "%", _FRACTION_PCT),
    f"{_HK}BodyMassIndex": (MetricCode.BMI, "kg/m^2", _same({"count": 1.0})),
    f"{_HK}VO2Max": (MetricCode.VO2_MAX, "ml/kg/min", _VO2),
    f"{_HK}BloodPressureSystolic": (MetricCode.BLOOD_PRESSURE_SYSTOLIC, "mmHg", _MMHG),
    f"{_HK}BloodPressureDiastolic": (MetricCode.BLOOD_PRESSURE_DIASTOLIC, "mmHg", _MMHG),
    f"{_HK}BloodGlucose": (MetricCode.GLUCOSE_MG_DL, "mg/dL", _GLUCOSE),
    f"{_HK}DietaryWater": (
        MetricCode.HYDRATION_ML,
        "ml",
        _same({"mL": 1.0, "L": 1000.0, "fl_oz_us": 29.5735}),
    ),
}

SLEEP_TYPE: Final = "HKCategoryTypeIdentifierSleepAnalysis"
SLEEP_STAGES: Final[dict[str, str]] = {
    "HKCategoryValueSleepAnalysisInBed": "in_bed",
    "HKCategoryValueSleepAnalysisAsleep": "asleep",
    "HKCategoryValueSleepAnalysisAsleepUnspecified": "asleep",
    "HKCategoryValueSleepAnalysisAsleepCore": "light",
    "HKCategoryValueSleepAnalysisAsleepDeep": "deep",
    "HKCategoryValueSleepAnalysisAsleepREM": "rem",
    "HKCategoryValueSleepAnalysisAwake": "awake",
}

# A value runs to the next ", key:" (hardware ids like "Watch6,1" carry commas).
_DEVICE_FIELD = re.compile(r"(\w+):(.*?)(?=, \w+:|>\s*$|$)")

# Bumped when a sample is edited. It is not part of identity: a re-export of the
# same sample must update the row, not insert another.
_VOLATILE_METADATA: Final = frozenset({"HKMetadataKeySyncVersion"})


def parse_device(raw: str | None) -> Device | None:
    """``<<HKDevice: 0x..>, name:Apple Watch, manufacturer:Apple Inc., model:Watch, ...>``."""
    if not raw:
        return None
    fields = {k: v.strip() for k, v in _DEVICE_FIELD.findall(raw)}
    manufacturer = fields.get("manufacturer") or fields.get("name")
    if not manufacturer:
        return None
    return Device(
        manufacturer=manufacturer,
        product=fields.get("hardware") or fields.get("model") or fields.get("name"),
        software_version=fields.get("software"),
    )


def parse_ts(raw: str) -> datetime:
    """Export timestamps look like ``2024-03-01 23:14:05 -0500``."""
    return datetime.strptime(raw, "%Y-%m-%d %H:%M:%S %z")


def _local_day(raw: str) -> date:
    return date.fromisoformat(raw[:10])


@contextmanager
def open_export(path: Path) -> Iterator[IO[bytes]]:
    """Yield the export XML stream, from ``export.zip`` or an extracted ``.xml``.

    Apple localises the XML's file name, so inside a zip the HealthData document
    is found by content: the largest non-CDA ``.xml`` member whose parsed root
    element is ``<HealthData>``.
    """
    if path.suffix.lower() != ".zip":
        with path.open("rb") as fh:
            yield cast(IO[bytes], _WithoutDoctype(fh))
        return
    with zipfile.ZipFile(path) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".xml") and "cda" not in n.lower()]
        for name in sorted(names, key=lambda n: -zf.getinfo(n).file_size):
            if _root_tag(zf, name) == "HealthData":
                with zf.open(name) as fh:
                    yield cast(IO[bytes], _WithoutDoctype(fh))
                return
    raise SourceUnavailable(f"no Apple Health export XML inside {path.name}")


_DOCTYPE = re.compile(rb"<!DOCTYPE\b")
_ELEMENT = re.compile(rb"<[A-Za-z_]")
_ROOT_START = re.compile(rb"<HealthData[\s/>]")
_PREFIX_LIMIT = 4 * 1024 * 1024


class _Utf16Export(SourceUnavailable):
    """A UTF-16 file: refused with re-export guidance, but still recognisable as an export."""

    def __init__(self, head: bytes) -> None:
        super().__init__("Apple Health export is UTF-16; export it again from the iPhone (UTF-8)")
        self.head = head


def _stream_root(raw: IO[bytes]) -> str | None:
    """The stream's real root element, or None. A UTF-16 stream is decoded for this probe only."""
    try:
        for _, elem in ET.iterparse(_WithoutDoctype(raw), events=("start",)):  # noqa: S314
            return str(elem.tag)
    except _Utf16Export as exc:
        head = exc.head
        if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
            codec = "utf-16"  # the BOM names the byte order
        else:
            codec = "utf-16-be" if head[:1] == b"\x00" else "utf-16-le"  # '<' is 0x003C
        # Same rule as the UTF-8 path: a HealthData export is the one whose
        # document element <HealthData> starts in the prefix.
        text = head.decode(codec, errors="ignore").encode("utf-8")
        return "HealthData" if _ROOT_START.search(text) else None
    except (ET.ParseError, SourceUnavailable, OSError):
        return None
    return None


class _WithoutDoctype(io.RawIOBase):
    """Read a stream with its ``<!DOCTYPE ...>`` declaration removed.

    Some iOS versions wrote an invalid internal DTD (e.g. an ``ATTLIST`` with no
    default declaration), which a strict parser rejects before the first record.
    Records carry everything as attributes and need nothing from the DTD.
    """

    def __init__(self, raw: IO[bytes]) -> None:
        self._raw = raw
        self._head = self._strip(raw)

    @staticmethod
    def _strip(raw: IO[bytes]) -> bytes:
        """Read up to the root element and cut the DOCTYPE out of that prefix."""
        head = b""
        while len(head) < _PREFIX_LIMIT:
            chunk = raw.read(64 * 1024)
            if not chunk:
                return head
            head += chunk
            if head[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in head[:64]:
                # The iPhone writes UTF-8; a UTF-16 file would defeat the byte scan.
                raise _Utf16Export(head)
            m = _DOCTYPE.search(head)
            if m is None:
                if _ELEMENT.search(head):  # the root started: no DOCTYPE to strip
                    return head
                continue
            # Cut from the DOCTYPE to the root start tag. No DTD parsing: comments,
            # quoted text and entities inside the declaration cannot confuse a
            # cut that only needs to find where the document element begins.
            root = _ROOT_START.search(head, m.end())
            if root is not None:
                return head[: m.start()] + head[root.start() :]
        return head

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        n = len(buffer)
        if self._head:
            out, self._head = self._head[:n], self._head[n:]
        else:
            out = self._raw.read(n)
        buffer[: len(out)] = out
        return len(out)


def _root_tag(zf: zipfile.ZipFile, name: str) -> str | None:
    """The member's real root element (comments and the DTD are skipped), or None."""
    try:
        with zf.open(name) as probe:
            return _stream_root(probe)
    except (zipfile.BadZipFile, zlib.error, RuntimeError, OSError):
        return None


def is_export(path: Path) -> bool:
    """Whether ``path`` holds a HealthData document (checked by its root, not its name)."""
    try:
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as zf:
                return any(
                    _root_tag(zf, n) == "HealthData"
                    for n in zf.namelist()
                    if n.lower().endswith(".xml") and "cda" not in n.lower()
                )
        with path.open("rb") as fh:
            return _stream_root(fh) == "HealthData"
    except (zipfile.BadZipFile, zlib.error, RuntimeError, OSError):
        return False


def iter_samples(
    stream: IO[bytes], *, start: date, end: date
) -> Iterator[QuantitySample | CategorySample]:
    """Stream-parse top-level ``<Record>`` elements whose local start day is in ``[start, end]``.

    Records nested in a ``<Correlation>`` are skipped: Apple's export DTD states
    they also appear as top-level records, so reading both would double them.
    """
    # Exports run to gigabytes: drop every finished element from its parent, or
    # the tree keeps millions of empty nodes alive (a Correlation can hold many).
    # S314: this is the owner's own local export; expat >= 2.4.1 caps entity
    # expansion and never fetches external entities.
    stack: list[ET.Element] = []
    # MetadataEntry is removed from its Record before the Record ends, so the
    # entries are copied here first. Keyed by the Record element.
    extras: dict[int, list[tuple[str, str]]] = {}
    for event, elem in ET.iterparse(stream, events=("start", "end")):  # noqa: S314
        if event == "start":
            if not stack and elem.tag != "HealthData":
                raise SourceUnavailable(f"not an Apple Health export: root element is <{elem.tag}>")
            stack.append(elem)
            continue
        stack.pop()
        parent = stack[-1] if stack else None
        sample = None
        if elem.tag == "MetadataEntry" and parent is not None and parent.tag == "Record":
            key = elem.attrib.get("key")
            if key:
                extras.setdefault(id(parent), []).append((key, elem.attrib.get("value") or ""))
        elif elem.tag == "Record":
            metadata = extras.pop(id(elem), [])
            if parent is not None and len(stack) == 1:
                try:
                    sample = _to_sample(elem.attrib, start=start, end=end, metadata=metadata)
                except (ValueError, KeyError) as exc:
                    logger.debug("apple_health: skipped a record: %s", exc)
        if parent is not None:
            parent.remove(elem)
        if sample is not None:
            yield sample


def _utc_text(raw: str | None) -> str:
    return parse_ts(raw).astimezone(UTC).isoformat() if raw else ""


def _value_text(raw: str | None) -> str:
    try:
        return repr(float(raw)) if raw is not None else ""
    except ValueError:
        return raw or ""


def _device_identity(raw: str | None) -> str:
    """Stable device fields. The ``HKDevice`` pointer changes on every export."""
    device = parse_device(raw)
    if device is None:
        return ""
    return "\x1f".join((device.manufacturer, device.product or "", device.software_version or ""))


def _metadata_identity(metadata: list[tuple[str, str]]) -> str:
    stable = sorted((k, v) for k, v in metadata if k not in _VOLATILE_METADATA)
    return "\x1e".join(f"{k}\x1f{v}" for k, v in stable)


def record_identity(
    a: dict[str, str], kind: str, metadata: list[tuple[str, str]] | None = None
) -> str:
    """A digest of every field that makes an Apple Health record what it is.

    Apple records carry no id, so a record *is* its fields: type, producer,
    device, interval, creation time, value, unit, and metadata. Instants are
    normalised to UTC, numbers to their float form, and the device to its
    manufacturer, model and software (the ``HKDevice`` pointer is dropped), so
    the same record re-exported under another offset or rendering maps to the
    same row. ``HKMetadataKeySyncVersion`` is left out: it changes when a sample
    is edited and must update the row, not insert another. Any two records that
    differ in a remaining field, including ``HKMetadataKeySyncIdentifier``, get
    different keys.
    """
    fields = (
        kind,
        a.get("sourceName") or "",
        _device_identity(a.get("device")),
        _utc_text(a.get("startDate")),
        _utc_text(a.get("endDate")),
        _utc_text(a.get("creationDate")),
        _value_text(a.get("value")) if kind != SLEEP_TYPE else (a.get("value") or ""),
        a.get("unit") or "",
        _metadata_identity(metadata or []),
    )
    return hashlib.sha256("\x1f".join(fields).encode("utf-8")).hexdigest()


def _to_sample(
    a: dict[str, str],
    *,
    start: date,
    end: date,
    metadata: list[tuple[str, str]] | None = None,
) -> QuantitySample | CategorySample | None:
    kind = a.get("type", "")
    if kind not in QUANTITY_MAP and kind != SLEEP_TYPE:
        return None
    day = _local_day(a["startDate"])
    if day < start or day > end:
        return None
    producer = a.get("sourceName") or ""
    end_utc = parse_ts(a["endDate"]).astimezone(UTC)
    common: dict[str, Any] = {
        "source": Source.APPLE_HEALTH,
        "device": parse_device(a.get("device")),
        "start_ts": parse_ts(a["startDate"]),
        "end_ts": end_utc,
        "producer": producer,
        "record_key": record_identity(a, kind, metadata),
        "metadata": {
            k: v
            for k, v in (
                ("source_name", a.get("sourceName")),
                ("source_version", a.get("sourceVersion")),
                ("hk_type", kind),
            )
            if v
        },
    }
    if kind == SLEEP_TYPE:
        stage = SLEEP_STAGES.get(a.get("value", ""))
        if stage is None:
            return None
        return CategorySample(metric=MetricCode.SLEEP_STAGE, category=stage, **common)
    metric, unit, conv = QUANTITY_MAP[kind]
    value = conv(float(a["value"]), a.get("unit", ""))
    if value is None:
        logger.debug("apple_health: unit %r not convertible for %s", a.get("unit"), kind)
        return None
    return QuantitySample(metric=metric, value=value, unit=unit, **common)


def missing_export_reason(paths: HealthPaths, configured: str | None) -> str | None:
    """Why an explicit Apple Health backfill cannot run, or None for the generic message.

    Returned only when a path was configured and it is not a readable HealthData
    export. With no configured path, the caller keeps "source is not registered".
    """
    if find_export(paths, configured) is not None or not configured:
        return None
    path = Path(configured).expanduser()
    if path.is_file():
        return (
            f"Apple Health export {path} is unreadable or not a HealthData document; "
            "export it again from the iPhone"
        )
    return (
        f"Apple Health export configured at {path} is not there. On the iPhone: Health → "
        "profile → Export All Health Data, then put export.zip there."
    )


def find_export(paths: HealthPaths, configured: str | None = None) -> Path | None:
    """The configured export, else the newest ``.zip``/``.xml`` in ``exports/apple_health/``.

    Only files whose root element is ``<HealthData>`` count, so a stray XML in the
    folder is never picked over the real export.
    """
    if configured:
        p = Path(configured).expanduser()
        return p if p.is_file() and is_export(p) else None
    folder = paths.exports_dir / "apple_health"
    if not folder.is_dir():
        return None
    found = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".zip", ".xml")]
    for p in sorted(found, key=lambda p: p.stat().st_mtime, reverse=True):
        if is_export(p):
            return p
    return None


class AppleHealthTraceSource:
    """File-based TraceSource: no auth, no network, no rate limit."""

    def __init__(self, *, paths: HealthPaths, export_path: str | None = None) -> None:
        self._paths = paths
        self._configured = export_path

    @property
    def name(self) -> Source:
        return Source.APPLE_HEALTH

    def _export(self) -> Path:
        path = find_export(self._paths, self._configured)
        configured = Path(self._configured).expanduser() if self._configured else None
        if path is None and configured is not None and configured.is_file():
            raise SourceUnavailable(
                f"Apple Health export {configured.name} is unreadable or not a HealthData "
                "document; export it again from the iPhone"
            )
        if path is None:
            where = self._configured or str(self._paths.exports_dir / "apple_health")
            raise SourceUnavailable(
                f"no Apple Health export found at {where}. On the iPhone: Health → profile → "
                "Export All Health Data, then put export.zip there."
            )
        return path

    def authenticate(
        self,
        *,
        token_store: TokenStore,
        mfa: MFAProvider,
        email: str | None = None,
        password: str | None = None,
        profile: str = "default",
    ) -> None:
        """Nothing to authenticate: the export is a local file."""

    def backfill(
        self,
        *,
        repo: TraceRepository,
        token_store: TokenStore,  # noqa: ARG002
        rate_limiter: RateLimiter,  # noqa: ARG002
        start: date,
        end: date,
        profile: str = "default",  # noqa: ARG002
    ) -> BackfillResult:
        if end < start:
            raise SourceUnavailable(
                f"backfill end ({end.isoformat()}) precedes start ({start.isoformat()})"
            )
        n = self._ingest(repo, start, end)
        return BackfillResult(
            source=self.name,
            range_start=start,
            range_end=end,
            samples_ingested=n,
            workouts_ingested=0,
        )

    def sync(
        self,
        *,
        repo: TraceRepository,  # noqa: ARG002
        token_store: TokenStore,  # noqa: ARG002
        rate_limiter: RateLimiter,  # noqa: ARG002
        since: datetime | None = None,  # noqa: ARG002
        profile: str = "default",  # noqa: ARG002
    ) -> SyncResult:
        """No-op: Apple Health is import-only.

        An export is a full snapshot with no reliable cursor, and any progress
        marker can outlive the data it vouches for. So nothing is tracked:
        ``health backfill --source apple_health`` re-reads the export, and the
        upserts make a repeat import rewrite the same rows. Routine all-source
        syncs never re-parse a multi-gigabyte file.
        """
        now = utc_now()
        return SyncResult(
            source=self.name,
            started_at=now,
            finished_at=now,
            samples_ingested=0,
            workouts_ingested=0,
        )

    def status(self, *, token_store: TokenStore, profile: str = "default") -> SourceStatus:  # noqa: ARG002
        path = find_export(self._paths, self._configured)
        return SourceStatus(
            source=self.name,
            token_valid=path is not None,
            last_error=None if path else "no Apple Health export file",
        )

    def _ingest(self, repo: TraceRepository, start: date, end: date) -> int:
        quantity: list[QuantitySample] = []
        category: list[CategorySample] = []
        total = 0

        def flush() -> int:
            n = (repo.upsert_quantity(quantity) if quantity else 0) + (
                repo.upsert_category(category) if category else 0
            )
            quantity.clear()
            category.clear()
            return n

        path = self._export()
        try:
            with open_export(path) as stream:
                for s in iter_samples(stream, start=start, end=end):
                    (quantity if isinstance(s, QuantitySample) else category).append(s)  # type: ignore[arg-type]
                    if len(quantity) + len(category) >= _BATCH:
                        total += flush()
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            zlib.error,
            RuntimeError,
            ET.ParseError,
            OSError,
            EOFError,
        ) as exc:  # RuntimeError: an encrypted zip member
            # Samples flushed before the fault stay (idempotent); re-export and re-run.
            raise SourceUnavailable(
                f"Apple Health export {path.name} is unreadable ({type(exc).__name__}: {exc}); "
                "export it again from the iPhone"
            ) from exc
        return total + flush()
